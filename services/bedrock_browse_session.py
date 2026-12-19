"""基岩版在线资源浏览会话 —— 搜索、筛选、分页、详情、下载单飞与目标实例解析。

不 import Qt、不拼译文；桥负责把长任务交给 TaskRunner 并把结果回投到本会话。
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Callable, Dict, List, Optional, Tuple

from logzero import logger

from services.bedrock_content_service import BedrockContentService

STATE_IDLE = "idle"
STATE_LOADING = "loading"
STATE_READY = "ready"
STATE_ERROR = "error"

SORTS: Tuple[str, ...] = ("popularity", "downloads", "updated")
PAGE_SIZE = 20
CALLBACK_NAMES: Tuple[str, ...] = ("bedrock_get_installed_versions", "bedrock_is_running")


class BedrockBrowseSession:
    """在线资源页的全部状态（不含任何 UI 引用）。"""

    def __init__(self, service: Any, *, content_service: Any = None, launcher: Any = None) -> None:
        self._service = service
        self._content_service = content_service or BedrockContentService()
        self._state_lock = threading.RLock()
        self._op_lock = threading.Lock()
        self._busy_kind = ""
        self._busy_name = ""
        self._launcher: Any = None
        self._callbacks: Dict[str, Callable[..., Any]] = {}
        self._configured = bool(getattr(service, "configured", lambda: False)())
        self._categories: List[Dict[str, Any]] = []
        self._categories_state = STATE_IDLE
        self._categories_error = ""
        self._query = ""
        self._category_id = 0
        self._sort = "popularity"
        self._index = 0
        self._page_size = PAGE_SIZE
        self._total_count = 0
        self._items: List[Dict[str, Any]] = []
        self._state = STATE_IDLE
        self._error = ""
        self._search_token = 0
        self._target_name = ""
        self._target_info: Dict[str, Any] = {}
        self._data_root: Any = None
        self._paths: Any = None
        self._instance_error = ""
        self._instances: List[Dict[str, Any]] = []
        self._detail_project_id = 0
        self._detail: Dict[str, Any] = {}
        self._detail_files: List[Dict[str, Any]] = []
        self._detail_state = STATE_IDLE
        self._detail_error = ""
        self._files_error = ""
        self._detail_all_count = 0
        self._detail_compatible_count = 0
        self._pending: Dict[str, Any] = {}
        self._progress: Dict[str, Any] = {}
        self.use_launcher(launcher)

    # ─── 启动器回调 ─────────────────────────────────────────

    def use_launcher(self, launcher: Any) -> None:
        self._launcher = launcher
        callbacks: Dict[str, Callable[..., Any]] = {}
        if launcher is not None:
            source: Dict[str, Any] = {}
            getter = getattr(launcher, "get_callbacks", None)
            if callable(getter):
                try:
                    raw = getter()
                except Exception as exc:  # noqa: BLE001
                    logger.warning("取 launcher.get_callbacks() 失败，在线资源页回调不可用: %s", exc)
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
    def launcher(self) -> Any:
        return self._launcher

    @property
    def callbacks(self) -> Dict[str, Callable[..., Any]]:
        return dict(self._callbacks)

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
        handler = self._callbacks.get("bedrock_is_running")
        if not callable(handler):
            return True
        try:
            return bool(handler())
        except Exception as exc:  # noqa: BLE001
            logger.warning("检查基岩版运行状态失败: %s", exc)
            return True

    # ─── 基本属性 ───────────────────────────────────────────

    @property
    def configured(self) -> bool:
        return self._configured

    def refresh_configured(self) -> bool:
        try:
            self._configured = bool(self._service.configured())
        except Exception:  # noqa: BLE001
            self._configured = False
        return self._configured

    @property
    def categories(self) -> List[Dict[str, Any]]:
        return list(self._categories)

    @property
    def categories_state(self) -> str:
        return self._categories_state

    @property
    def categories_error(self) -> str:
        return self._categories_error

    @property
    def query(self) -> str:
        return self._query

    @property
    def category_id(self) -> int:
        return self._category_id

    @property
    def sort(self) -> str:
        return self._sort

    @property
    def index(self) -> int:
        return self._index

    @property
    def page_size(self) -> int:
        return self._page_size

    @property
    def page(self) -> int:
        return self._index // self._page_size + 1

    @property
    def total_count(self) -> int:
        return self._total_count

    @property
    def page_count(self) -> int:
        if self._total_count <= 0:
            return 1
        return max(1, (self._total_count + self._page_size - 1) // self._page_size)

    @property
    def items(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._items]

    @property
    def state(self) -> str:
        return self._state

    @property
    def error(self) -> str:
        return self._error

    @property
    def target_name(self) -> str:
        return self._target_name

    @property
    def target_info(self) -> Dict[str, Any]:
        return dict(self._target_info)

    @property
    def data_root(self) -> Any:
        return self._data_root

    @property
    def paths(self) -> Any:
        return self._paths

    @property
    def instance_error(self) -> str:
        return self._instance_error

    @property
    def instances(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._instances]

    @property
    def game_version(self) -> str:
        return str(self._target_info.get("version", "") or "")

    @property
    def game_type(self) -> str:
        return str(self._target_info.get("game_type", "release") or "release")

    @property
    def root_available(self) -> bool:
        return bool(self._data_root is not None and getattr(self._data_root, "available", False))

    @property
    def detail_project_id(self) -> int:
        return self._detail_project_id

    @property
    def detail(self) -> Dict[str, Any]:
        return dict(self._detail)

    @property
    def detail_files(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._detail_files]

    @property
    def detail_state(self) -> str:
        return self._detail_state

    @property
    def detail_error(self) -> str:
        return self._detail_error

    @property
    def files_error(self) -> str:
        return self._files_error

    @property
    def detail_all_count(self) -> int:
        return self._detail_all_count

    @property
    def detail_compatible_count(self) -> int:
        return self._detail_compatible_count

    @property
    def pending(self) -> Dict[str, Any]:
        return dict(self._pending)

    @property
    def busy(self) -> bool:
        with self._op_lock:
            return bool(self._busy_kind)

    @property
    def busy_kind(self) -> str:
        with self._op_lock:
            return self._busy_kind

    @property
    def busy_name(self) -> str:
        with self._op_lock:
            return self._busy_name

    @property
    def progress(self) -> Dict[str, Any]:
        return dict(self._progress)

    @property
    def search_token(self) -> int:
        return self._search_token

    def next_search_token(self) -> int:
        self._search_token += 1
        return self._search_token

    # ─── 目标实例 ───────────────────────────────────────────

    def clear_target(self) -> None:
        with self._state_lock:
            self._target_name = ""
            self._target_info = {}
            self._data_root = None
            self._paths = None
            self._instances = []
            self._pending = {}
            self._detail_project_id = 0
            self._detail = {}
            self._detail_files = []
            self._detail_state = STATE_IDLE

    def activate(self, name: str = "") -> Dict[str, Any]:
        """选择目标实例：显式 name 优先，否则第一个 GDK 实例，再否则第一个实例。"""
        try:
            installed = self.load_installed()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取已安装基岩版失败: %s", exc)
            with self._state_lock:
                self.clear_target()
                self._instance_error = "load_failed"
            return {"ok": False, "error": "load_failed"}
        with self._state_lock:
            self._instances = [dict(row) for row in installed if isinstance(row, dict)]
            self._instance_error = ""
            wanted = str(name or "").strip()
            if not wanted:
                gdk = next(
                    (row for row in self._instances if str(row.get("build_type", "") or "").upper() == "GDK"), None
                )
                wanted = str((gdk or (self._instances[0] if self._instances else {})).get("name", "") or "")
            if not wanted:
                self.clear_target()
                self._instance_error = "no_instances"
                return {"ok": False, "error": "no_instances"}
            self._instances = [dict(row) for row in installed if isinstance(row, dict)]
            result = self._content_service.resolve_instance(installed, wanted)
            if not result.get("ok"):
                self._target_name = wanted
                self._target_info = {}
                self._data_root = None
                self._paths = None
                self._instance_error = str(result.get("error", "instance_missing"))
                return result
            from launcher.bedrock import data as data_module

            self._target_name = str((result.get("instance") or {}).get("name", wanted) or wanted)
            self._target_info = dict(result.get("instance") or {})
            self._data_root = result.get("data_root")
            self._paths = data_module.content_paths(self._data_root) if self._data_root is not None else None
            self._pending = {}
            self._detail_project_id = 0
            self._detail = {}
            self._detail_files = []
            self._detail_state = STATE_IDLE
            self._detail_error = ""
            self._files_error = ""
            return {"ok": True, "instance": self.target_info, "data_root": self._data_root}

    # ─── 搜索/筛选/分页 ─────────────────────────────────────

    def set_query(self, query: str) -> bool:
        value = str(query or "")
        if value == self._query:
            return False
        self._query = value
        self._index = 0
        return True

    def set_category(self, category_id: Any) -> bool:
        try:
            value = int(category_id or 0)
        except (TypeError, ValueError):
            value = 0
        if value == self._category_id:
            return False
        self._category_id = max(0, value)
        self._index = 0
        return True

    def set_sort(self, sort: str) -> bool:
        value = str(sort or "popularity")
        if value not in SORTS:
            value = "popularity"
        if value == self._sort:
            return False
        self._sort = value
        self._index = 0
        return True

    def go_to_page(self, page: Any) -> bool:
        try:
            target = max(1, min(int(page or 1), self.page_count))
        except (TypeError, ValueError):
            target = 1
        new_index = (target - 1) * self._page_size
        if new_index == self._index:
            return False
        self._index = new_index
        return True

    def reset_search(self) -> None:
        self._index = 0
        self._total_count = 0
        self._items = []
        self._state = STATE_IDLE
        self._error = ""

    def search_params(self) -> Dict[str, Any]:
        return {
            "query": self._query,
            "category_id": self._category_id or None,
            "game_version": "",
            "sort_field": self._sort,
            "index": self._index,
            "page_size": self._page_size,
        }

    def mark_search_loading(self) -> None:
        with self._state_lock:
            self._state = STATE_LOADING
            self._error = ""

    def apply_search(self, result: Dict[str, Any]) -> None:
        data = result if isinstance(result, dict) else {}
        with self._state_lock:
            self._items = [dict(row) for row in (data.get("items") or []) if isinstance(row, dict)]
            self._total_count = max(0, int(data.get("totalCount", 0) or 0))
            self._index = max(0, int(data.get("index", self._index) or 0))
            self._page_size = max(1, int(data.get("pageSize", self._page_size) or self._page_size))
            self._error = str(data.get("error", "") or "")
            self._state = STATE_ERROR if self._error else STATE_READY

    def fail_search(self, error: str) -> None:
        with self._state_lock:
            self._state = STATE_ERROR
            self._error = str(error or "network_error")

    def apply_categories(self, result: Dict[str, Any]) -> None:
        data = result if isinstance(result, dict) else {}
        with self._state_lock:
            if data.get("ok"):
                self._categories = [dict(row) for row in (data.get("items") or []) if isinstance(row, dict)]
                self._categories_state = STATE_READY
                self._categories_error = ""
            else:
                self._categories = []
                self._categories_state = STATE_ERROR
                self._categories_error = str(data.get("error", "") or "network_error")

    def mark_categories_loading(self) -> None:
        with self._state_lock:
            self._categories_state = STATE_LOADING
            self._categories_error = ""

    def fail_categories(self, error: str) -> None:
        with self._state_lock:
            self._categories_state = STATE_ERROR
            self._categories_error = str(error or "network_error")

    # ─── 详情 ───────────────────────────────────────────────

    def open_project(self, project_id: Any) -> bool:
        try:
            wanted = int(project_id or 0)
        except (TypeError, ValueError):
            wanted = 0
        if wanted <= 0:
            return False
        with self._state_lock:
            self._detail_project_id = wanted
            self._detail = {}
            self._detail_files = []
            self._detail_state = STATE_LOADING
            self._detail_error = ""
            self._files_error = ""
            self._detail_all_count = 0
            self._detail_compatible_count = 0
        return True

    def close_project(self) -> None:
        with self._state_lock:
            self._detail_project_id = 0
            self._detail = {}
            self._detail_files = []
            self._detail_state = STATE_IDLE
            self._detail_error = ""
            self._files_error = ""
            self._detail_all_count = 0
            self._detail_compatible_count = 0

    def apply_project_bundle(self, bundle: Dict[str, Any]) -> None:
        data = bundle if isinstance(bundle, dict) else {}
        detail = data.get("detail") if isinstance(data.get("detail"), dict) else {}
        files = data.get("files") if isinstance(data.get("files"), dict) else {}
        with self._state_lock:
            if not detail.get("ok"):
                self._detail = {}
                self._detail_files = []
                self._detail_state = STATE_ERROR
                self._detail_error = str(detail.get("error", "not_found") or "not_found")
                self._files_error = ""
                return
            project = dict(detail)
            project.pop("ok", None)
            project.pop("error", None)
            self._detail = project
            self._detail_error = ""
            if files.get("ok"):
                self._detail_files = [dict(row) for row in (files.get("files") or []) if isinstance(row, dict)]
                self._files_error = ""
                self._detail_all_count = max(0, int(files.get("allCount", len(self._detail_files)) or 0))
                self._detail_compatible_count = max(0, int(files.get("compatibleCount", 0) or 0))
            else:
                self._detail_files = []
                self._files_error = str(files.get("error", "network_error") or "network_error")
                self._detail_all_count = 0
                self._detail_compatible_count = 0
            self._detail_state = STATE_READY

    def fail_project(self, error: str) -> None:
        with self._state_lock:
            self._detail_state = STATE_ERROR
            self._detail_error = str(error or "network_error")

    # ─── 下载单飞 / 进度 / 待确认重复项 ─────────────────────

    def begin_download(self, name: str = "") -> bool:
        with self._op_lock:
            if self._busy_kind:
                return False
            self._busy_kind = "download"
            self._busy_name = str(name or "")
            self._progress = {"message": "", "current": 0, "total": 0, "fraction": 0.0, "indeterminate": True}
            return True

    def finish_download(self) -> None:
        with self._op_lock:
            self._busy_kind = ""
            self._busy_name = ""
            self._progress = {}

    def update_progress(self, current: Any, total: Any, message: str = "") -> None:
        try:
            cur = max(0, int(current or 0))
            tot = max(0, int(total or 0))
        except (TypeError, ValueError):
            cur = 0
            tot = 0
        fraction = (float(cur) / float(tot)) if tot > 0 else 0.0
        with self._op_lock:
            self._progress = {
                "message": str(message or self._progress.get("message", "") or ""),
                "current": cur,
                "total": tot,
                "fraction": min(1.0, max(0.0, fraction)),
                "indeterminate": tot <= 0,
            }

    def set_pending(self, data: Dict[str, Any]) -> None:
        with self._state_lock:
            self._pending = dict(data or {})

    def clear_pending(self) -> None:
        with self._state_lock:
            self._pending = {}


__all__ = [
    "BedrockBrowseSession",
    "CALLBACK_NAMES",
    "PAGE_SIZE",
    "SORTS",
    "STATE_ERROR",
    "STATE_IDLE",
    "STATE_LOADING",
    "STATE_READY",
]
