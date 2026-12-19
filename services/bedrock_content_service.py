"""基岩版内容服务 —— 世界与附加包管理的编排层。

负责实例到数据根的解析、扫描、导入计划与执行、世界导出、世界级附加包启停、删除入回收站
和打开目录；文件格式与解压细节都在 ``launcher/bedrock`` 里。本服务不 import Qt、不弹窗、
不持有译文：返回带错误码的普通字典，长任务由桥交给 ``TaskRunner``，进度/取消通过参数注入。
"""

from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from logzero import logger

from launcher.bedrock import addons, data, worlds
from launcher.bedrock.data import ContentPaths, DataRoot
from services.base import Service


class BedrockContentService(Service):
    """基岩版内容工作台的业务入口（注册名 ``bedrock_content``）。"""

    name = "bedrock_content"
    label = "基岩版内容"

    def __init__(
        self,
        context: Any = None,
        *,
        startfile: Optional[Callable[[str], Any]] = None,
        config_provider: Optional[Callable[[], Any]] = None,
        trash_provider: Optional[Callable[[], Any]] = None,
    ) -> None:
        super().__init__(context)
        self._startfile = startfile
        self._config_provider = config_provider
        self._trash_provider = trash_provider

    # ─── 惰性依赖 ────────────────────────────────────────────

    def _config(self) -> Any:
        if self._config_provider is not None:
            return self._config_provider()
        if self.attached:
            return self.context.config
        from config import config

        return config

    def _trash(self) -> Any:
        if self._trash_provider is not None:
            try:
                return self._trash_provider()
            except Exception as exc:  # noqa: BLE001
                logger.warning("取回收站服务失败: %s", exc)
                return None
        if not self.attached:
            return None
        try:
            return self.try_get("trash")
        except Exception as exc:  # noqa: BLE001
            logger.warning("取回收站服务失败: %s", exc)
            return None

    # ─── 实例与数据根 ────────────────────────────────────────

    def preferred_user(self, info: Mapping[str, Any]) -> str:
        try:
            mapping = getattr(self._config(), "bedrock_data_users", {}) or {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取 bedrock_data_users 失败: %s", exc)
            return ""
        if not isinstance(mapping, dict):
            return ""
        key = data.config_key(str(info.get("game_type", "release") or "release"))
        return str(mapping.get(key, "") or "").strip()

    def resolve_instance(self, installed: Sequence[Mapping[str, Any]], name: str) -> Dict[str, Any]:
        """按实例名找到安装信息并解析数据根。"""
        wanted = str(name or "").strip()
        row = next((item for item in installed if str(item.get("name", "")) == wanted), None)
        if row is None:
            return {"ok": False, "error": "instance_missing"}
        info = {
            "name": str(row.get("name", "") or ""),
            "version": str(row.get("version", "") or ""),
            "build_type": data.normalize_build_type(row.get("build_type")),
            "game_type": data.normalize_game_type(row.get("game_type")),
            "path": str(row.get("path", "") or ""),
        }
        root = data.resolve_root(info, self.preferred_user(info))
        return {"ok": True, "instance": info, "data_root": root}

    def select_data_user(self, info: Mapping[str, Any], user: str) -> Dict[str, Any]:
        """保存该构建 / 版本类型选中的 GDK 用户目录名。"""
        wanted = str(user or "").strip()
        root = data.resolve_root(info, "")
        if root.build_type == "GDK" and wanted not in root.users:
            return {"ok": False, "error": "invalid_user"}
        if root.build_type == "UWP" and wanted and wanted != "Shared":
            return {"ok": False, "error": "invalid_user"}
        cfg = self._config()
        try:
            mapping = dict(getattr(cfg, "bedrock_data_users", {}) or {})
            mapping[data.config_key(root.game_type)] = wanted or "Shared"
            cfg.bedrock_data_users = mapping
            cfg.save_config()
        except Exception as exc:  # noqa: BLE001
            logger.warning("保存基岩版数据用户失败: %s", exc)
            return {"ok": False, "error": "save_failed", "detail": str(exc)}
        return {"ok": True}

    # ─── 扫描 / 导入 / 导出 ──────────────────────────────────

    def scan(self, paths: ContentPaths) -> Dict[str, Any]:
        pack_data = addons.scan_installed(paths)
        world_rows = worlds.scan_worlds(paths, with_size=False)
        return {"worlds": world_rows, "packs": pack_data, "invalid": list(pack_data.get("invalid", []))}

    def scan_world_sizes(self, paths: ContentPaths) -> Dict[str, int]:
        """扫描第二阶段：补算世界目录字节数（按目录名返回）。"""
        return worlds.scan_world_sizes(paths)

    def plan_import(self, paths: ContentPaths, files: Sequence[Any]) -> Dict[str, Any]:
        try:
            return addons.plan_import(paths, files)
        except Exception as exc:  # noqa: BLE001 - 异常转错误码，界面不空白
            logger.exception("基岩版导入计划失败: %s", exc)
            return {"files": [], "duplicates": [], "error": "operation_failed", "detail": str(exc)}

    def _replace_hook(self) -> Callable[[Path, Dict[str, Any]], bool]:
        def hook(old_path: Path, entry: Dict[str, Any]) -> bool:
            trash = self._trash()
            if trash is None:
                return False
            try:
                trash.send(old_path, "bedrock_pack", name=str(entry.get("name") or old_path.name))
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("旧附加包移入回收站失败 %s: %s", old_path, exc)
                return False

        return hook

    def import_files(
        self,
        paths: ContentPaths,
        files: Sequence[Any],
        *,
        replace_uuids: Iterable[str] = (),
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        try:
            return addons.import_files(
                paths,
                files,
                replace_uuids=replace_uuids,
                replace_hook=self._replace_hook(),
                progress=progress,
                cancel=cancel,
            )
        except Exception as exc:  # noqa: BLE001
            logger.exception("基岩版导入失败: %s", exc)
            return {
                "ok": False,
                "results": [
                    {
                        "status": "failed",
                        "kind": "",
                        "name": "",
                        "uuid": "",
                        "version": [],
                        "error": "operation_failed",
                        "detail": str(exc),
                    }
                ],
            }

    def _world_dir(self, paths: ContentPaths, world_id: str) -> tuple[Optional[Path], str]:
        raw = str(world_id or "").strip()
        if not raw or raw in (".", "..") or any(sep in raw for sep in ("/", "\\", "\x00")):
            return None, "world_missing"
        root = Path(paths.worlds).resolve() if Path(paths.worlds).exists() else Path(paths.worlds)
        folder = root / raw
        try:
            resolved = folder.resolve()
        except OSError:
            return None, "world_missing"
        if resolved.parent != root or not folder.is_dir() or not (folder / "level.dat").is_file():
            return None, "world_missing"
        return folder, ""

    def export_world(
        self,
        paths: ContentPaths,
        world_id: str,
        target: str,
        *,
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        folder, error = self._world_dir(paths, world_id)
        if folder is None:
            return {"ok": False, "error": error}
        text = str(target or "").strip()
        if not text:
            return {"ok": False, "error": "invalid_target"}
        destination = Path(text)
        if destination.suffix.lower() != ".mcworld":
            destination = Path(str(destination) + ".mcworld")
        try:
            level = int(getattr(self._config(), "backup_compress_level", 6) or 6)
        except Exception as exc:  # noqa: BLE001
            logger.debug("读取压缩级别失败，使用默认 6: %s", exc)
            level = 6
        return worlds.export_world(folder, destination, compress_level=level, progress=progress, cancel=cancel)

    def read_world_packs(self, paths: ContentPaths, world_id: str) -> Dict[str, Any]:
        folder, error = self._world_dir(paths, world_id)
        if folder is None:
            return {"ok": False, "error": error}
        return {"ok": True, "packs": worlds.read_world_packs(folder)}

    def set_world_pack(
        self, paths: ContentPaths, world_id: str, kind: str, pack_uuid: str, enabled: bool
    ) -> Dict[str, Any]:
        folder, error = self._world_dir(paths, world_id)
        if folder is None:
            return {"ok": False, "error": error}
        if kind not in ("resource", "behavior"):
            return {"ok": False, "error": "invalid_kind"}
        scanned = addons.scan_installed(paths, with_icons=False)
        installed = list(scanned.get(kind, []))
        outcome = worlds.set_world_pack(folder, kind, pack_uuid, bool(enabled), installed)
        return outcome

    # ─── 删除 / 打开 ────────────────────────────────────────

    def _send_to_trash(self, path: Path, kind: str, name: str) -> Dict[str, Any]:
        trash = self._trash()
        if trash is None:
            return {"ok": False, "error": "trash_unavailable"}
        try:
            trash.send(path, kind, name=name)
        except Exception as exc:  # noqa: BLE001
            logger.warning("移入回收站失败 %s: %s", path, exc)
            return {"ok": False, "error": "trash_failed", "detail": str(exc)}
        return {"ok": True}

    def delete_world(self, paths: ContentPaths, world_id: str) -> Dict[str, Any]:
        folder, error = self._world_dir(paths, world_id)
        if folder is None:
            return {"ok": False, "error": error}
        name = worlds.read_world_meta(folder).get("name") or folder.name
        return self._send_to_trash(folder, "bedrock_world", str(name))

    def delete_pack(self, paths: ContentPaths, kind: str, pack_uuid: str) -> Dict[str, Any]:
        if kind not in addons.KINDS:
            return {"ok": False, "error": "invalid_kind"}
        scanned = addons.scan_installed(paths, with_icons=False)
        target_uuid = str(pack_uuid or "").strip().lower()
        entry = next(
            (row for row in scanned.get(kind, []) if str(row.get("uuid", "")).strip().lower() == target_uuid), None
        )
        if entry is None:
            return {"ok": False, "error": "pack_missing"}
        folder = Path(str(entry.get("folderPath", "")))
        root = Path(getattr(paths, addons.KIND_DIRS[kind]))
        try:
            resolved_root = root.resolve()
            resolved_folder = folder.resolve()
        except OSError:
            return {"ok": False, "error": "pack_missing"}
        if resolved_root not in resolved_folder.parents or not folder.is_dir():
            return {"ok": False, "error": "pack_missing"}
        name = str(entry.get("name") or folder.name)
        return self._send_to_trash(folder, "bedrock_pack", name)

    # ─── 服务器列表 / 实例 sidecar ──────────────────────────

    def read_servers(self, paths: ContentPaths) -> Dict[str, Any]:
        from launcher.bedrock import servers as servers_module

        try:
            payload = servers_module.read_servers(paths.servers_file)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取服务器列表失败: %s", exc)
            return {"ok": False, "error": "operation_failed", "rows": [], "malformed": []}
        return {"ok": True, "rows": list(payload.get("rows") or []), "malformed": list(payload.get("malformed") or [])}

    def save_server(self, paths: ContentPaths, action: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        from launcher.bedrock import servers as servers_module

        try:
            current = servers_module.read_servers(paths.servers_file)
            rows = [dict(row) for row in current.get("rows") or []]
            malformed = list(current.get("malformed") or [])
            kind = str(action or "")
            data = dict(payload or {})
            if kind == "add":
                checked = servers_module.validate_server(data.get("name"), data.get("address"), data.get("port"))
                if not checked.get("ok"):
                    return {"ok": False, "error": checked.get("error", "server_invalid")}
                rows.append(
                    {"index": 0, "name": checked["name"], "address": checked["address"], "port": checked["port"]}
                )
            elif kind in ("update", "delete"):
                original = data.get("original") if isinstance(data.get("original"), dict) else {}
                target = None
                for row in rows:
                    if (
                        str(row.get("name", "")) == str(original.get("name", ""))
                        and str(row.get("address", "")) == str(original.get("address", ""))
                        and str(row.get("port", "")) == str(original.get("port", ""))
                    ):
                        target = row
                        break
                if target is None:
                    return {"ok": False, "error": "server_missing"}
                if kind == "delete":
                    rows.remove(target)
                else:
                    checked = servers_module.validate_server(data.get("name"), data.get("address"), data.get("port"))
                    if not checked.get("ok"):
                        return {"ok": False, "error": checked.get("error", "server_invalid")}
                    target["name"] = checked["name"]
                    target["address"] = checked["address"]
                    target["port"] = checked["port"]
            else:
                return {"ok": False, "error": "operation_failed"}
            servers_module.write_servers(paths.servers_file, rows, malformed)
            return {"ok": True}
        except servers_module.ServerFileError as exc:
            return {"ok": False, "error": exc.code}
        except Exception as exc:  # noqa: BLE001
            logger.warning("保存服务器列表失败: %s", exc)
            return {"ok": False, "error": "operation_failed", "detail": str(exc)}

    def ping_server(self, address: str, port: Any) -> Dict[str, Any]:
        from launcher.bedrock import servers as servers_module

        return servers_module.ping_server(address, port)

    def read_instance_meta(self, instance_path: str) -> Dict[str, Any]:
        from launcher.bedrock import instance_meta

        return instance_meta.read_meta(instance_path)

    def save_launch_settings(self, instance_path: str, editor_mode: Any, args: Any) -> Dict[str, Any]:
        from launcher.bedrock import instance_meta

        return instance_meta.save_launch_settings(instance_path, editor_mode, args)

    def open_folder(self, path_text: str) -> Dict[str, Any]:
        target = Path(str(path_text or ""))
        if not target.is_dir():
            return {"ok": False, "error": "not_found"}
        opener = self._startfile if self._startfile is not None else getattr(os, "startfile", None)
        if not callable(opener):
            return {"ok": False, "error": "not_supported"}
        try:
            opener(str(target))
        except Exception as exc:  # noqa: BLE001
            logger.warning("打开目录失败 %s: %s", target, exc)
            return {"ok": False, "error": "open_failed", "detail": str(exc)}
        return {"ok": True}


__all__ = ["BedrockContentService"]
