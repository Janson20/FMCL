"""基岩版内容服务 —— 世界与附加包管理的编排层。

负责实例到数据根的解析、扫描、导入计划与执行、世界导出、世界级附加包启停、删除入回收站
和打开目录；文件格式与解压细节都在 ``launcher/bedrock`` 里。本服务不 import Qt、不弹窗、
不持有译文：返回带错误码的普通字典，长任务由桥交给 ``TaskRunner``，进度/取消通过参数注入。
"""

from __future__ import annotations

import json
import os
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional, Sequence

from logzero import logger

from launcher.bedrock import addon_sources, addons, data, pack_update, version_compat, worlds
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
        self._game_version = ""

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
        if root.available:
            self._game_version = str(info.get("version", "") or "")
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

    def _base_dir(self) -> Path:
        try:
            return Path(getattr(self._config(), "base_dir", Path.cwd()) or Path.cwd())
        except Exception:  # noqa: BLE001
            return Path.cwd()

    def _attach_sources(self, pack_data: Dict[str, Any]) -> None:
        """给扫描出的附加包标注在线来源；手动导入的显示为手动安装。"""
        try:
            installs = addon_sources.read_sources(self._base_dir())
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取附加包来源记录失败: %s", exc)
            installs = []
        index = addon_sources.index_by_uuid(installs)
        for kind in addons.KINDS:
            for row in pack_data.get(kind) or []:
                row.setdefault("sourceProvider", "manual")
                row.setdefault("sourceTitle", "")
                row.setdefault("sourceInstallId", "")
                row.setdefault("sourceVersionLabel", "")
                row.setdefault("sourceProjectId", 0)
                row.setdefault("sourceFileId", 0)
                source = index.get(str(row.get("uuid", "") or "").strip().lower())
                if source is None:
                    continue
                row["sourceProvider"] = str(source.get("provider", "curseforge") or "curseforge")
                row["sourceTitle"] = str(source.get("title", "") or "")
                row["sourceInstallId"] = str(source.get("id", "") or "")
                row["sourceVersionLabel"] = str(source.get("versionLabel", "") or "")
                row["sourceProjectId"] = int(source.get("projectId", 0) or 0)
                row["sourceFileId"] = int(source.get("fileId", 0) or 0)

    def scan(self, paths: ContentPaths) -> Dict[str, Any]:
        pack_data = addons.scan_installed(paths)
        self._attach_sources(pack_data)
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

    # ─── 来源、检查更新与事务更新 ───────────────────────────

    def _pack_trash_callback(self) -> Callable[[Path], bool]:
        def callback(path: Path) -> bool:
            trash = self._trash()
            if trash is None:
                return False
            try:
                trash.send(path, "bedrock_pack", name=path.name)
                return True
            except Exception as exc:  # noqa: BLE001
                logger.warning("旧附加包移入回收站失败 %s: %s", path, exc)
                return False

        return callback

    def count_affected_worlds(self, paths: ContentPaths, pack_uuids: Iterable[str]) -> int:
        wanted = {str(item or "").strip().lower() for item in (pack_uuids or ()) if str(item or "").strip()}
        if not wanted:
            return 0
        root = Path(paths.worlds)
        try:
            children = [entry for entry in root.iterdir() if entry.is_dir() and not entry.name.startswith(".")]
        except OSError:
            return 0
        count = 0
        for world in children:
            if not (world / "level.dat").is_file():
                continue
            matched = False
            for filename in worlds.WORLD_PACK_FILES.values():
                path = world / filename
                if not path.is_file():
                    continue
                try:
                    loaded = json.loads(path.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                if not isinstance(loaded, list):
                    continue
                for entry in loaded:
                    if isinstance(entry, dict) and str(entry.get("pack_id", "") or "").strip().lower() in wanted:
                        matched = True
                        break
                if matched:
                    break
            if matched:
                count += 1
        return count

    def check_updates(
        self,
        paths: ContentPaths,
        *,
        game_version: str = "",
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """逐个在线来源检查可用更新；单个来源失败不影响其他来源。"""
        base = self._base_dir()
        try:
            installs = addon_sources.read_sources(base)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取附加包来源记录失败: %s", exc)
            installs = []
        scan = addons.scan_installed(paths, with_icons=False)
        installed_uuids = {
            str(entry.get("uuid", "") or "").strip().lower()
            for kind in addons.KINDS
            for entry in (scan.get(kind) or [])
        }
        active: List[Dict[str, Any]] = []
        expired: List[str] = []
        for install in installs:
            uuids = [str(item or "").strip().lower() for item in install.get("packUuids") or [] if str(item or "")]
            if uuids and any(item in installed_uuids for item in uuids):
                active.append(install)
            else:
                expired.append(str(install.get("id", "") or ""))
        try:
            import curseforge as cf
        except Exception as exc:  # noqa: BLE001
            logger.warning("加载 CurseForge 模块失败: %s", exc)
            return {"ok": False, "error": "network_error", "results": [], "expired": expired}
        try:
            configured = bool(cf.is_configured())
        except Exception:  # noqa: BLE001
            configured = False
        if not configured:
            return {"ok": False, "error": "not_configured", "results": [], "expired": expired}
        version = str(game_version or self._game_version or "").strip()
        total = len(active)

        def _check_one(index: int, install: Dict[str, Any]) -> Dict[str, Any]:
            title = str(install.get("title", "") or "")
            row: Dict[str, Any] = {
                "installId": str(install.get("id", "") or ""),
                "projectId": int(install.get("projectId", 0) or 0),
                "title": title,
                "currentFileId": int(install.get("fileId", 0) or 0),
                "currentVersionLabel": str(install.get("versionLabel", "") or ""),
                "ok": True,
                "error": "",
                "updatable": False,
                "latestFileId": 0,
                "latestVersionLabel": "",
                "latestFileName": "",
                "latestFileDate": "",
                "worldCount": 0,
            }
            if callable(cancel) and cancel():
                row["ok"] = False
                row["error"] = "cancelled"
                return row
            try:
                files = list(cf.get_bedrock_files(int(install.get("projectId", 0) or 0)) or [])
                compatible = [
                    item
                    for item in files
                    if isinstance(item, dict) and version_compat.is_compatible(item.get("gameVersions") or [], version)
                ]
                current_id = int(install.get("fileId", 0) or 0)
                current_file = next((item for item in files if int(item.get("id", 0) or 0) == current_id), None)
                candidates = [
                    item
                    for item in compatible
                    if int(item.get("id", 0) or 0) != current_id and int(item.get("id", 0) or 0) > 0
                ]
                if candidates:
                    latest = max(
                        candidates, key=lambda item: (str(item.get("fileDate", "") or ""), int(item.get("id", 0) or 0))
                    )
                    latest_id = int(latest.get("id", 0) or 0)
                    latest_date = str(latest.get("fileDate", "") or "")
                    current_date = str((current_file or {}).get("fileDate", "") or "")
                    newer = current_file is None or not current_date or latest_date > current_date
                    if newer and latest_id != current_id:
                        row["updatable"] = True
                        row["latestFileId"] = latest_id
                        row["latestVersionLabel"] = str(
                            latest.get("displayName") or latest.get("fileName") or latest_id
                        )
                        row["latestFileName"] = str(latest.get("fileName", "") or "")
                        row["latestFileDate"] = latest_date
                        row["worldCount"] = self.count_affected_worlds(paths, install.get("packUuids") or [])
            except Exception as exc:  # noqa: BLE001
                code = str(getattr(exc, "code", "") or "network_error")
                row["ok"] = False
                row["error"] = code
                logger.warning("检查附加包更新失败 project=%s code=%s", install.get("projectId", 0), code)
            if callable(progress):
                progress(index + 1, total)
            return row

        rows: List[Dict[str, Any]] = []
        if active:
            with ThreadPoolExecutor(max_workers=4, thread_name_prefix="bedrock-update-check") as pool:
                futures = [pool.submit(_check_one, idx, install) for idx, install in enumerate(active)]
                for future in futures:
                    try:
                        rows.append(future.result())
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("检查附加包更新任务失败: %s", exc)
                        rows.append(
                            {
                                "installId": "",
                                "ok": False,
                                "error": "network_error",
                                "updatable": False,
                                "worldCount": 0,
                            }
                        )
        return {"ok": True, "error": "", "results": rows, "expired": expired}

    def update_install(
        self,
        paths: ContentPaths,
        install_id: str,
        file_id: int,
        *,
        game_version: str = "",
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
        is_running: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        """下载并校验目标文件，事务替换已安装包并同步世界启用版本。"""
        if callable(is_running):
            try:
                if is_running():
                    return {"ok": False, "error": "game_running"}
            except Exception as exc:  # noqa: BLE001
                logger.warning("检查基岩版运行状态失败（按运行中处理）: %s", exc)
                return {"ok": False, "error": "game_running"}
        if callable(cancel) and cancel():
            return {"ok": False, "error": "cancelled"}
        base = self._base_dir()
        install = addon_sources.get_install(str(install_id or ""), base)
        if install is None:
            return {"ok": False, "error": "source_missing"}
        old_uuids = [str(item or "").strip().lower() for item in install.get("packUuids") or [] if str(item or "")]
        if not old_uuids:
            return {"ok": False, "error": "structure_changed"}
        try:
            import curseforge as cf
        except Exception as exc:  # noqa: BLE001
            logger.warning("加载 CurseForge 模块失败: %s", exc)
            return {"ok": False, "error": "network_error"}
        try:
            if not cf.is_configured():
                return {"ok": False, "error": "not_configured"}
        except Exception:  # noqa: BLE001
            return {"ok": False, "error": "not_configured"}
        project_id = int(install.get("projectId", 0) or 0)
        try:
            raw_project = cf.get_project_info(project_id)
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取更新项目信息失败: %s", type(exc).__name__)
            return {"ok": False, "error": str(getattr(exc, "code", "") or "network_error")}
        if isinstance(raw_project, dict):
            raw_game = raw_project.get("gameId")
            if raw_game not in (None, "", 0, "0"):
                try:
                    if int(raw_game) != 78022:
                        return {"ok": False, "error": "not_bedrock"}
                except (TypeError, ValueError):
                    pass
        try:
            files = list(cf.get_bedrock_files(project_id) or [])
        except Exception as exc:  # noqa: BLE001
            code = str(getattr(exc, "code", "") or "network_error")
            logger.warning("获取更新文件列表失败: %s", code)
            return {"ok": False, "error": code}
        record = next((item for item in files if int(item.get("id", 0) or 0) == int(file_id or 0)), None)
        if record is None:
            return {"ok": False, "error": "file_missing"}
        raw_game = record.get("gameId")
        if raw_game not in (None, "", 0, "0"):
            try:
                if int(raw_game) != 78022:
                    return {"ok": False, "error": "not_bedrock"}
            except (TypeError, ValueError):
                pass
        from services.bedrock_browse_service import download_verified_file

        downloaded = download_verified_file(cf, base, project_id, record, progress=progress, cancel=cancel)
        if not downloaded.get("ok"):
            return {"ok": False, "error": str(downloaded.get("error", "download_failed"))}
        archive_path = Path(downloaded["path"])
        try:
            outcome = pack_update.transactional_update(
                paths,
                archive_path,
                old_uuids,
                progress=progress,
                cancel=cancel,
                trash_callback=self._pack_trash_callback(),
            )
            if not outcome.get("ok"):
                return {
                    "ok": False,
                    "error": str(outcome.get("error", "update_failed")),
                    "missing": outcome.get("missing", []),
                }
            changes: Dict[str, Any] = {
                "fileId": int(file_id or 0),
                "fileName": str(downloaded.get("fileName", "") or ""),
                "sha1": str(downloaded.get("sha1", "") or ""),
                "versionLabel": str(record.get("displayName") or record.get("fileName") or ""),
                "packUuids": list(outcome.get("packUuids") or []),
                "installedAt": datetime.now(timezone.utc).isoformat(),
            }
            if game_version:
                changes["gameVersion"] = str(game_version)
            updated = addon_sources.update_install(str(install.get("id", "")), changes, base)
            source_saved = updated is not None
            if not source_saved:
                logger.warning("更新后写入来源记录失败 install=%s", install.get("id", ""))
            return {
                "ok": True,
                "error": "",
                "title": str((updated or install).get("title", "") or ""),
                "versionLabel": changes["versionLabel"],
                "packs": list(outcome.get("packs") or []),
                "packUuids": changes["packUuids"],
                "worldsUpdated": int(outcome.get("worldCount", 0) or 0),
                "sourceSaved": source_saved,
                "sourceError": "" if source_saved else "source_write_failed",
            }
        finally:
            try:
                archive_path.unlink(missing_ok=True)
            except OSError:
                pass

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
