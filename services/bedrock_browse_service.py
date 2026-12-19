"""基岩版在线内容服务 —— CurseForge 浏览、分类、详情、文件匹配、下载与安装。

复用阶段 1 的 ``addons.plan_import / import_files`` 与安全解压；下载文件先写 `.part`，
校验 SHA1 后再安装，成功才写来源记录。所有错误返回普通字典错误码，不持有译文、不 import Qt。
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import unquote, urlparse

from logzero import logger

from launcher.archive_store import sanitize_filename
from launcher.bedrock import addon_sources, addons, data
from launcher.bedrock.version_compat import is_compatible
from services.base import Service

_ALLOWED_EXTENSIONS = tuple(addons.SUPPORTED_EXTENSIONS)
_RESERVED_NAMES = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}


def safe_file_name(raw_name: str, file_id: int) -> str:
    """清理下载文件名并保留扩展名；空名回退为 ``<fileId>.bin``。"""
    base = sanitize_filename(Path(str(raw_name or "")).name).strip().rstrip(". ")
    if not base:
        base = f"{file_id}.bin"
    stem = Path(base).stem.strip()
    if stem.lower() in _RESERVED_NAMES:
        base = "_" + base
    return base


def file_sha1(path: Path) -> str:
    digest = hashlib.sha1()
    with open(path, "rb") as reader:
        for chunk in iter(lambda: reader.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def download_verified_file(
    cf: Any,
    base_dir: Path,
    project_id: int,
    file_record: Dict[str, Any],
    *,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """下载文件到缓存目录、校验 SHA1 并返回最终路径；失败/取消清理临时文件。"""
    try:
        file_id = int(file_record.get("id") or file_record.get("fileId") or 0)
    except (TypeError, ValueError):
        file_id = 0
    if file_id <= 0:
        return {"ok": False, "error": "file_missing"}
    raw_name = str(file_record.get("fileName", "") or "")
    if not raw_name:
        url_path = urlparse(str(file_record.get("downloadUrl", "") or "")).path
        raw_name = unquote(Path(url_path).name)
    name = safe_file_name(raw_name, file_id)
    extension = Path(name).suffix.lower()
    if extension not in _ALLOWED_EXTENSIONS:
        return {"ok": False, "error": "unsupported_file"}
    url = str(file_record.get("downloadUrl", "") or "")
    getter = getattr(cf, "get_bedrock_file_download_url", None)
    if callable(getter):
        try:
            url = str(getter(project_id, file_id) or url)
        except Exception as exc:  # noqa: BLE001
            logger.debug("获取基岩版下载链接失败，尝试文件内直链: %s", type(exc).__name__)
    if not url:
        return {"ok": False, "error": "download_url_failed"}
    cache_dir = Path(base_dir) / "cache" / "bedrock_addons"
    try:
        cache_dir.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        logger.warning("创建基岩版下载缓存目录失败: %s", exc)
        return {"ok": False, "error": "permission_denied"}
    part = cache_dir / f"{file_id}-{name}.part"
    final = cache_dir / f"{file_id}-{name}"
    try:
        part.unlink(missing_ok=True)
        final.unlink(missing_ok=True)
    except OSError:
        pass
    downloader = getattr(cf, "_download_file", None)
    if not callable(downloader):
        return {"ok": False, "error": "download_failed"}
    try:
        ok = bool(downloader(url, part, progress=progress, cancel=cancel))
    except Exception as exc:  # noqa: BLE001
        logger.warning("下载基岩版内容失败: %s", type(exc).__name__)
        ok = False
    if not ok:
        cancelled = bool(callable(cancel) and cancel())
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": "cancelled" if cancelled else "download_failed"}
    expected = str(file_record.get("sha1") or (file_record.get("hashes") or {}).get("sha1") or "").strip().lower()
    try:
        actual = file_sha1(part)
    except OSError as exc:
        logger.warning("计算下载文件哈希失败: %s", exc)
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": "download_failed"}
    if expected and actual.lower() != expected:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": "hash_mismatch"}
    try:
        os.replace(part, final)
    except OSError as exc:
        try:
            part.unlink(missing_ok=True)
        except OSError:
            pass
        logger.warning("保存下载文件失败: %s", exc)
        return {"ok": False, "error": "download_failed"}
    return {"ok": True, "path": final, "fileName": name, "sha1": actual, "fileId": file_id}


class BedrockBrowseService(Service):
    """基岩版 CurseForge 内容浏览与安装（注册名 ``bedrock_browse``）。"""

    name = "bedrock_browse"
    label = "基岩版在线内容"

    def __init__(
        self,
        context: Any = None,
        *,
        config_provider: Optional[Callable[[], Any]] = None,
        curseforge_module: Any = None,
        addon_sources_module: Any = None,
        trash_provider: Optional[Callable[[], Any]] = None,
    ) -> None:
        super().__init__(context)
        self._config_provider = config_provider
        self._curseforge_module = curseforge_module
        self._sources_module = addon_sources_module
        self._trash_provider = trash_provider

    def _config(self) -> Any:
        if self._config_provider is not None:
            return self._config_provider()
        if self.attached:
            return self.context.config
        from config import config

        return config

    def _base_dir(self) -> Path:
        try:
            return Path(getattr(self._config(), "base_dir", Path.cwd()) or Path.cwd())
        except Exception:  # noqa: BLE001
            return Path.cwd()

    def _cf(self) -> Any:
        if self._curseforge_module is not None:
            return self._curseforge_module
        import curseforge

        return curseforge

    def _sources(self) -> Any:
        if self._sources_module is not None:
            return self._sources_module
        return addon_sources

    def configured(self) -> bool:
        try:
            return bool(self._cf().is_configured())
        except Exception:  # noqa: BLE001
            return False

    @staticmethod
    def _error_code(exc: Exception, fallback: str = "network_error") -> str:
        code = getattr(exc, "code", "")
        return str(code or fallback)

    # ─── 分类 / 搜索 / 详情 ─────────────────────────────────

    def categories_payload(self) -> Dict[str, Any]:
        if not self.configured():
            return {"ok": False, "error": "not_configured", "items": []}
        cf = self._cf()
        game_id = int(getattr(cf, "BEDROCK_GAME_ID", 78022) or 78022)
        try:
            rows = list(cf.get_curseforge_categories(game_id) or [])
        except Exception as exc:  # noqa: BLE001
            code = self._error_code(exc)
            logger.warning("读取 CurseForge 基岩版分类失败: %s", code)
            return {"ok": False, "error": code, "items": []}
        return {"ok": True, "error": "", "items": rows}

    def categories(self) -> List[Dict]:
        return list(self.categories_payload().get("items") or [])

    def search(
        self,
        query: str,
        *,
        class_id: Optional[int] = None,
        category_id: Optional[int] = None,
        game_version: str = "",
        sort_field: str = "popularity",
        index: int = 0,
        page_size: int = 20,
    ) -> Dict[str, Any]:
        base = {
            "items": [],
            "totalCount": 0,
            "index": max(0, int(index or 0)),
            "pageSize": int(page_size or 20),
            "error": "",
        }
        if not self.configured():
            base["error"] = "not_configured"
            return base
        cf = self._cf()
        try:
            result = cf.search_bedrock_content(
                query,
                class_id=class_id,
                category_id=category_id,
                game_version=game_version,
                sort_field=sort_field,
                index=max(0, int(index or 0)),
                page_size=int(page_size or 20),
            )
        except Exception as exc:  # noqa: BLE001
            code = self._error_code(exc)
            logger.warning("CurseForge 基岩版搜索失败: %s", code)
            base["error"] = code
            return base
        if not isinstance(result, dict):
            base["error"] = "network_error"
            return base
        items = [row for row in (result.get("items") or []) if isinstance(row, dict)]
        return {
            "items": items,
            "totalCount": int(result.get("totalCount", len(items)) or 0),
            "index": int(result.get("index", base["index"]) or 0),
            "pageSize": int(result.get("pageSize", base["pageSize"]) or base["pageSize"]),
            "error": "",
        }

    def _project_detail(self, project_id: int) -> Dict[str, Any]:
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        cf = self._cf()
        getter = getattr(cf, "get_project_info", None)
        if not callable(getter):
            return {"ok": False, "error": "not_found"}
        try:
            raw = getter(int(project_id))
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取 CurseForge 项目详情失败: %s", type(exc).__name__)
            return {"ok": False, "error": "network_error"}
        if not isinstance(raw, dict):
            return {"ok": False, "error": "not_found"}
        game_id = raw.get("gameId")
        if game_id not in (None, "", 0, "0"):
            try:
                if int(game_id) != 78022:
                    return {"ok": False, "error": "not_bedrock"}
            except (TypeError, ValueError):
                pass
        try:
            project = cf.normalize_bedrock_project(raw)
        except Exception as exc:  # noqa: BLE001
            logger.warning("归一 CurseForge 基岩版项目失败: %s", type(exc).__name__)
            return {"ok": False, "error": "network_error"}
        return {"ok": True, "error": "", "project": project}

    def project_detail(self, project_id: int) -> Dict[str, Any]:
        result = self._project_detail(project_id)
        if not result.get("ok"):
            return {"ok": False, "error": str(result.get("error", "not_found") or "not_found")}
        return {**dict(result.get("project") or {}), "ok": True, "error": ""}

    def project_files_payload(self, project_id: int, *, game_version: str = "") -> Dict[str, Any]:
        if not self.configured():
            return {"ok": False, "error": "not_configured", "files": [], "compatibleCount": 0}
        cf = self._cf()
        try:
            rows = list(cf.get_bedrock_files(int(project_id)) or [])
        except Exception as exc:  # noqa: BLE001
            code = self._error_code(exc)
            logger.warning("获取 CurseForge 基岩版文件列表失败: %s", code)
            return {"ok": False, "error": code, "files": [], "compatibleCount": 0}
        files: List[Dict[str, Any]] = []
        for row in rows:
            if not isinstance(row, dict):
                continue
            item = dict(row)
            item.setdefault("id", item.get("fileId", 0))
            item["gameVersions"] = list(item.get("gameVersions") or [])
            item["compatible"] = bool(is_compatible(item["gameVersions"], game_version))
            item["versionLabel"] = str(item.get("displayName") or item.get("fileName") or "")
            item["sizeText"] = ""
            files.append(item)
        try:
            files.sort(key=lambda row: (str(row.get("fileDate", "") or ""), int(row.get("id", 0) or 0)), reverse=True)
        except Exception:  # noqa: BLE001
            pass
        compatible_files = [row for row in files if row.get("compatible")]
        if str(game_version or "").strip():
            if compatible_files:
                visible = compatible_files
            else:
                visible = files
        else:
            visible = files
        return {
            "ok": True,
            "error": "",
            "files": visible,
            "allCount": len(files),
            "compatibleCount": len(compatible_files),
        }

    def project_files(self, project_id: int, *, game_version: str = "") -> List[Dict[str, Any]]:
        payload = self.project_files_payload(project_id, game_version=game_version)
        return list(payload.get("files") or [])

    # ─── 下载与安装 ─────────────────────────────────────────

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

    def download_and_install(
        self,
        project_id: int,
        file_id: int,
        *,
        root_dir: Path,
        game_type: str,
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
        replace_uuids: Any = (),
        title: str = "",
        game_version: str = "",
    ) -> Dict[str, Any]:
        if callable(cancel) and cancel():
            return {"ok": False, "error": "cancelled"}
        if not self.configured():
            return {"ok": False, "error": "not_configured"}
        cf = self._cf()
        detail = self._project_detail(int(project_id))
        if not detail.get("ok") and detail.get("error") in ("not_configured", "not_bedrock"):
            return {"ok": False, "error": str(detail.get("error"))}
        project = dict(detail.get("project") or {}) if detail.get("ok") else {}
        if detail.get("error") == "network_error":
            return {"ok": False, "error": "network_error"}
        files_payload = self.project_files_payload(int(project_id), game_version="")
        if not files_payload.get("ok"):
            return {"ok": False, "error": str(files_payload.get("error", "network_error"))}
        record = next(
            (row for row in files_payload.get("files") or [] if int(row.get("id", 0) or 0) == int(file_id)), None
        )
        if record is None:
            return {"ok": False, "error": "file_missing"}
        record_game = record.get("gameId")
        if record_game not in (None, "", 0, "0"):
            try:
                if int(record_game) != 78022:
                    return {"ok": False, "error": "not_bedrock"}
            except (TypeError, ValueError):
                pass
        downloaded = download_verified_file(
            cf, self._base_dir(), int(project_id), record, progress=progress, cancel=cancel
        )
        if not downloaded.get("ok"):
            return {"ok": False, "error": str(downloaded.get("error", "download_failed"))}
        archive_path = Path(downloaded["path"])
        paths = data.content_paths(Path(root_dir))
        try:
            plan = addons.plan_import(paths, [archive_path])
            plan_files = plan.get("files") or []
            if plan_files and plan_files[0].get("error"):
                return {"ok": False, "error": str(plan_files[0].get("error", "invalid_archive"))}
            replace_set = {str(item or "").strip().lower() for item in (replace_uuids or ()) if str(item or "").strip()}
            duplicates = list(plan.get("duplicates") or [])
            unresolved = [
                item
                for item in duplicates
                if str(item.get("uuidLower") or item.get("uuid") or "").lower() not in replace_set
            ]
            if unresolved:
                return {"ok": False, "error": "duplicate", "duplicates": unresolved}
            outcome = addons.import_files(
                paths,
                [archive_path],
                replace_uuids=list(replace_set),
                replace_hook=self._replace_hook(),
                progress=progress,
                cancel=cancel,
            )
            results = list(outcome.get("results") or [])
            failed = next((row for row in results if row.get("status") in ("failed", "invalid")), None)
            if failed is not None:
                return {"ok": False, "error": str(failed.get("error") or "import_failed")}
            skipped = next((row for row in results if row.get("status") == "skipped_duplicate"), None)
            if skipped is not None:
                return {"ok": False, "error": "duplicate", "duplicates": [skipped]}
            successful = [row for row in results if row.get("status") in ("installed", "replaced")]
            if not successful:
                return {"ok": False, "error": "import_failed"}
            pack_uuids: List[str] = []
            packs: List[Dict[str, Any]] = []
            for row in successful:
                pack_uuid = str(row.get("uuid", "") or "").strip().lower()
                if pack_uuid and pack_uuid not in pack_uuids:
                    pack_uuids.append(pack_uuid)
                packs.append(
                    {
                        "uuid": str(row.get("uuid", "") or ""),
                        "kind": str(row.get("kind", "") or ""),
                        "name": str(row.get("name", "") or ""),
                        "version": list(row.get("version") or []),
                    }
                )
            display_title = str(title or project.get("name") or project.get("title") or "").strip()
            if not display_title:
                display_title = str(record.get("displayName") or record.get("fileName") or archive_path.name)
            source_entry = {
                "provider": "curseforge",
                "projectId": int(project_id),
                "fileId": int(file_id),
                "title": display_title,
                "fileName": str(downloaded.get("fileName", "") or record.get("fileName", "") or ""),
                "sha1": str(downloaded.get("sha1", "") or ""),
                "packUuids": pack_uuids,
                "gameVersion": str(game_version or ""),
                "versionLabel": str(record.get("displayName") or record.get("fileName") or ""),
            }
            source_saved = False
            write_error = ""
            try:
                source_mod = self._sources()
                # 替换已有在线包时清掉覆盖同一批 UUID 的旧来源，避免同一包留下多条记录
                if pack_uuids and hasattr(source_mod, "read_sources") and hasattr(source_mod, "write_sources"):
                    target_uuids = set(pack_uuids)
                    try:
                        existing_rows = list(source_mod.read_sources(self._base_dir()) or [])
                        kept_rows = [
                            row for row in existing_rows if not (set(row.get("packUuids") or []) & target_uuids)
                        ]
                        if len(kept_rows) != len(existing_rows):
                            source_mod.write_sources(kept_rows, self._base_dir())
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("清理被替换附加包的旧来源记录失败: %s", exc)
                add_fn = source_mod.add_install
                try:
                    import inspect

                    accepts_base = "base_dir" in inspect.signature(add_fn).parameters
                except (TypeError, ValueError):
                    accepts_base = False
                if accepts_base:
                    saved = add_fn(source_entry, base_dir=self._base_dir())
                else:
                    saved = add_fn(source_entry)
                source_saved = saved is not None
                if not source_saved:
                    write_error = "source_write_failed"
            except Exception as exc:  # noqa: BLE001 - 来源写失败不回滚已安装包
                logger.warning("写入附加包来源记录失败: %s", exc)
                write_error = "source_write_failed"
            if not source_saved:
                logger.warning("来源记录写入失败，包已安装但无法检查更新: %s", display_title)
            first_kind = str(successful[0].get("kind", "") or "")
            return {
                "ok": True,
                "error": "",
                "title": display_title,
                "fileName": str(downloaded.get("fileName", "") or ""),
                "packs": packs,
                "packUuids": pack_uuids,
                "firstKind": first_kind,
                "sourceSaved": source_saved,
                "sourceError": write_error,
            }
        finally:
            try:
                archive_path.unlink(missing_ok=True)
            except OSError:
                pass


__all__ = ["BedrockBrowseService", "download_verified_file", "file_sha1", "safe_file_name"]
