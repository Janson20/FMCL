"""基岩版内容工作台会话 —— 实例数据根、扫描结果、页签与单飞状态。

链路：``BedrockContentBridge`` -> 本模块 -> ``BedrockContentService``。
不 import Qt、不弹窗、不拼译文；只保存当前实例、数据根、扫描列表、页签与忙锁。
长任务（扫描、导入、导出、删除）由桥交给 ``TaskRunner``，worker 只调服务并回投结果。
"""

from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from launcher.bedrock.data import ContentPaths, DataRoot

logger = logging.getLogger("services.bedrock_content_session")

STATE_IDLE = "idle"
STATE_LOADING = "loading"
STATE_READY = "ready"
STATE_ERROR = "error"

TABS: Tuple[str, ...] = ("worlds", "resource", "behavior", "skin", "template", "servers")
PACK_TABS: Tuple[str, ...] = ("resource", "behavior", "skin", "template")

CALLBACK_NAMES: Tuple[str, ...] = ("bedrock_get_installed_versions", "bedrock_is_running")


class BedrockContentSession:
    """内容工作台的全部页面状态（不含任何 UI 引用）。"""

    def __init__(self, service: Any, *, launcher: Any = None) -> None:
        self._service = service
        self._launcher: Any = None
        self._callbacks: Dict[str, Callable[..., Any]] = {}
        self._state_lock = threading.RLock()
        self._op_lock = threading.Lock()
        self._busy_kind = ""
        self._busy_name = ""
        self._instance_name = ""
        self._info: Dict[str, Any] = {}
        self._data_root: Optional[DataRoot] = None
        self._paths: Optional[ContentPaths] = None
        self._tab = "worlds"
        self._scan_state = STATE_IDLE
        self._scan_error = ""
        self._worlds: List[Dict[str, Any]] = []
        self._packs: Dict[str, List[Dict[str, Any]]] = {kind: [] for kind in PACK_TABS}
        self._invalid: List[Dict[str, Any]] = []
        self._update_map: Dict[str, Dict[str, Any]] = {}
        self._update_state = STATE_IDLE
        self._update_error = ""
        self._update_checked = 0
        self._update_failed = 0
        self._update_expired = 0
        self.use_launcher(launcher)

    # ─── 启动器回调（与 BedrockSession 同一取法）─────────────

    def use_launcher(self, launcher: Any) -> None:
        self._launcher = launcher
        callbacks: Dict[str, Callable[..., Any]] = {}
        if launcher is not None:
            source: Dict[str, Any] = {}
            getter = getattr(launcher, "get_callbacks", None)
            if callable(getter):
                try:
                    raw = getter()
                except Exception as exc:  # noqa: BLE001 - 取字典失败只影响就绪状态，必须留诊断
                    logger.warning("取 launcher.get_callbacks() 失败，内容工作台回调不可用: %s", exc)
                    raw = None
                if isinstance(raw, dict):
                    source = raw
            for name in CALLBACK_NAMES:
                fn = source.get(name)
                if not callable(fn):
                    fn = getattr(launcher, name, None)
                if callable(fn):
                    callbacks[name] = fn
        self._callbacks = callbacks

    @property
    def callbacks(self) -> Dict[str, Callable[..., Any]]:
        return dict(self._callbacks)

    @property
    def launcher(self) -> Any:
        return self._launcher

    @property
    def core_ready(self) -> bool:
        return all(name in self._callbacks for name in CALLBACK_NAMES)

    def load_installed(self) -> List[Dict[str, Any]]:
        handler = self._callbacks.get("bedrock_get_installed_versions")
        if not callable(handler):
            return []
        rows = handler()
        return list(rows or [])

    def game_running(self) -> bool:
        """保守判定：回调缺失或抛异常都按运行中处理，避免写坏世界。"""
        handler = self._callbacks.get("bedrock_is_running")
        if not callable(handler):
            return True
        try:
            return bool(handler())
        except Exception as exc:  # noqa: BLE001
            logger.warning("检查基岩版运行状态失败: %s", exc)
            return True

    # ─── 实例 / 数据根 ──────────────────────────────────────

    @property
    def instance_name(self) -> str:
        return self._instance_name

    @property
    def info(self) -> Dict[str, Any]:
        return dict(self._info)

    @property
    def data_root(self) -> Optional[DataRoot]:
        return self._data_root

    @property
    def paths(self) -> Optional[ContentPaths]:
        return self._paths

    @property
    def root_available(self) -> bool:
        return bool(self._data_root is not None and self._data_root.available)

    @property
    def data_users(self) -> Tuple[str, ...]:
        return tuple(self._data_root.users) if self._data_root is not None else ()

    @property
    def data_user(self) -> str:
        return self._data_root.user if self._data_root is not None else ""

    @property
    def build_type(self) -> str:
        return self._data_root.build_type if self._data_root is not None else ""

    @property
    def game_type(self) -> str:
        return self._data_root.game_type if self._data_root is not None else ""

    def clear(self) -> None:
        with self._state_lock:
            self._instance_name = ""
            self._info = {}
            self._data_root = None
            self._paths = None
            self._scan_state = STATE_IDLE
            self._scan_error = ""
            self._worlds = []
            self._packs = {kind: [] for kind in PACK_TABS}
            self._invalid = []
            self._update_map = {}
            self._update_state = STATE_IDLE
            self._update_error = ""
            self._update_checked = 0
            self._update_failed = 0
            self._update_expired = 0

    def activate(self, name: str, installed: List[Dict[str, Any]]) -> Dict[str, Any]:
        """选中实例并解析数据根；失败时清空内容并保留错误码。"""
        wanted = str(name or "").strip()
        result = self._service.resolve_instance(installed, wanted)
        with self._state_lock:
            self._instance_name = wanted
            self._scan_error = ""
            if not result.get("ok"):
                self._info = {}
                self._data_root = None
                self._paths = None
                self._worlds = []
                self._packs = {kind: [] for kind in PACK_TABS}
                self._invalid = []
                self._scan_state = STATE_IDLE
                return result
            self._info = dict(result.get("instance") or {})
            self._data_root = result.get("data_root")
            self._paths = None
            if self._data_root is not None:
                from launcher.bedrock import data as data_module

                self._paths = data_module.content_paths(self._data_root)
            self._worlds = []
            self._packs = {kind: [] for kind in PACK_TABS}
            self._invalid = []
            self._update_map = {}
            self._update_state = STATE_IDLE
            self._update_error = ""
            self._update_checked = 0
            self._update_failed = 0
            self._update_expired = 0
            self._scan_state = STATE_LOADING if self.root_available else STATE_IDLE
        return result

    # ─── 页签 ────────────────────────────────────────────────

    @property
    def tab(self) -> str:
        return self._tab

    def set_tab(self, key: str) -> bool:
        value = str(key or "")
        if value not in TABS or value == self._tab:
            return False
        self._tab = value
        return True

    # ─── 扫描状态 ────────────────────────────────────────────

    @property
    def scan_state(self) -> str:
        return self._scan_state

    @property
    def scan_error(self) -> str:
        return self._scan_error

    @property
    def worlds(self) -> List[Dict[str, Any]]:
        return list(self._worlds)

    @property
    def packs(self) -> Dict[str, List[Dict[str, Any]]]:
        return {kind: list(rows) for kind, rows in self._packs.items()}

    @property
    def invalid_addons(self) -> List[Dict[str, Any]]:
        return list(self._invalid)

    def mark_scan_loading(self) -> None:
        with self._state_lock:
            self._scan_state = STATE_LOADING
            self._scan_error = ""

    def apply_scan(self, result: Dict[str, Any]) -> None:
        with self._state_lock:
            self._worlds = list(result.get("worlds") or [])
            packs = result.get("packs") or {}
            self._packs = {kind: list(packs.get(kind) or []) for kind in PACK_TABS}
            self._invalid = list(result.get("invalid") or packs.get("invalid") or [])
            self._merge_updates_locked()
            self._scan_state = STATE_READY
            self._scan_error = ""

    def fail_scan(self, message: str) -> None:
        with self._state_lock:
            self._scan_state = STATE_ERROR
            self._scan_error = str(message or "")

    def apply_world_sizes(self, sizes: Dict[str, Any]) -> None:
        """把第二阶段算出的世界大小回填到当前列表（只改匹配的 id）。"""
        mapping = sizes if isinstance(sizes, dict) else {}
        with self._state_lock:
            for row in self._worlds:
                world_id = str(row.get("id", ""))
                if world_id in mapping:
                    row["sizeBytes"] = mapping[world_id]

    def load_scan(self) -> Dict[str, Any]:
        paths = self._paths
        if paths is None:
            raise RuntimeError("instance_not_selected")
        return self._service.scan(paths)

    def load_world_sizes(self) -> Dict[str, int]:
        paths = self._paths
        if paths is None:
            raise RuntimeError("instance_not_selected")
        return self._service.scan_world_sizes(paths)

    # ─── 在线来源更新状态 ────────────────────────────────────

    def _merge_updates_locked(self) -> None:
        for kind in PACK_TABS:
            for row in self._packs.get(kind) or []:
                install_id = str(row.get("sourceInstallId", "") or "")
                info = self._update_map.get(install_id) if install_id else None
                if not info:
                    row["updatable"] = False
                    row["latestFileId"] = 0
                    row["latestVersionLabel"] = ""
                    row["latestFileName"] = ""
                    row["latestFileDate"] = ""
                    row["worldCount"] = 0
                    continue
                latest_id = int(info.get("latestFileId", 0) or 0)
                current_id = int(row.get("sourceFileId", 0) or 0)
                updatable = bool(info.get("ok") and info.get("updatable") and latest_id and latest_id != current_id)
                row["updatable"] = updatable
                row["latestFileId"] = latest_id if updatable else 0
                row["latestVersionLabel"] = str(info.get("latestVersionLabel", "") or "") if updatable else ""
                row["latestFileName"] = str(info.get("latestFileName", "") or "") if updatable else ""
                row["latestFileDate"] = str(info.get("latestFileDate", "") or "") if updatable else ""
                row["worldCount"] = int(info.get("worldCount", 0) or 0) if updatable else 0

    @property
    def update_state(self) -> str:
        return self._update_state

    @property
    def update_error(self) -> str:
        return self._update_error

    @property
    def update_checked(self) -> int:
        return self._update_checked

    @property
    def update_failed(self) -> int:
        return self._update_failed

    @property
    def update_expired(self) -> int:
        return self._update_expired

    def mark_update_checking(self) -> None:
        with self._state_lock:
            self._update_state = STATE_LOADING
            self._update_error = ""

    def apply_update_check(self, result: Dict[str, Any]) -> None:
        data = result if isinstance(result, dict) else {}
        with self._state_lock:
            if not data.get("ok"):
                self._update_map = {}
                self._update_state = STATE_ERROR
                self._update_error = str(data.get("error", "network_error") or "network_error")
                self._update_checked = 0
                self._update_failed = 0
                self._update_expired = len(data.get("expired") or [])
                self._merge_updates_locked()
                return
            mapping: Dict[str, Dict[str, Any]] = {}
            failed = 0
            for row in data.get("results") or []:
                if not isinstance(row, dict):
                    continue
                install_id = str(row.get("installId", "") or "")
                if not install_id:
                    continue
                mapping[install_id] = dict(row)
                if not row.get("ok"):
                    failed += 1
            self._update_map = mapping
            self._update_checked = len(mapping)
            self._update_failed = failed
            self._update_expired = len(data.get("expired") or [])
            self._update_state = STATE_READY
            self._update_error = ""
            self._merge_updates_locked()

    def fail_update_check(self, error: str) -> None:
        with self._state_lock:
            self._update_state = STATE_ERROR
            self._update_error = str(error or "network_error")

    def clear_update_for(self, install_id: str) -> None:
        with self._state_lock:
            self._update_map.pop(str(install_id or ""), None)
            self._merge_updates_locked()

    def update_info(self, install_id: str) -> Dict[str, Any]:
        wanted = str(install_id or "")
        with self._state_lock:
            info = self._update_map.get(wanted)
            if not info:
                return {}
            result = dict(info)
            for kind in PACK_TABS:
                row = next(
                    (
                        item
                        for item in self._packs.get(kind) or []
                        if str(item.get("sourceInstallId", "") or "") == wanted
                    ),
                    None,
                )
                if row is not None:
                    result.setdefault("packKind", str(row.get("kind", "") or kind))
                    result.setdefault("packName", str(row.get("name", "") or ""))
                    break
            return result

    def updatable_count(self) -> int:
        with self._state_lock:
            total = 0
            for kind in PACK_TABS:
                for row in self._packs.get(kind) or []:
                    if row.get("updatable"):
                        total += 1
            return total

    def update_install_ids(self) -> list:
        with self._state_lock:
            ids: list = []
            for kind in PACK_TABS:
                for row in self._packs.get(kind) or []:
                    install_id = str(row.get("sourceInstallId", "") or "")
                    if install_id and row.get("updatable") and install_id not in ids:
                        ids.append(install_id)
            return ids

    # ─── 单飞 ────────────────────────────────────────────────

    @property
    def busy(self) -> bool:
        with self._op_lock:
            return bool(self._busy_kind)

    @property
    def busy_kind(self) -> str:
        with self._op_lock:
            return self._busy_kind

    def begin(self, kind: str, name: str = "") -> bool:
        with self._op_lock:
            if self._busy_kind:
                return False
            self._busy_kind = str(kind or "")
            self._busy_name = str(name or "")
            return True

    def finish(self) -> None:
        with self._op_lock:
            self._busy_kind = ""
            self._busy_name = ""


__all__ = [
    "BedrockContentSession",
    "CALLBACK_NAMES",
    "PACK_TABS",
    "STATE_ERROR",
    "STATE_IDLE",
    "STATE_LOADING",
    "STATE_READY",
    "TABS",
]
