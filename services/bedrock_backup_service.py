"""基岩版世界备份服务 —— 手动 / 自动备份、还原、校验、导出、删除与保留策略。"""

from __future__ import annotations

import os
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from logzero import logger

from launcher.archive_store import (
    BackupEntry,
    BackupIndex,
    CopyCancelled,
    copy_file_atomic,
    directory_fingerprint,
    sanitize_filename,
)
from launcher.bedrock import safezip, worlds
from launcher.bedrock.data import ContentPaths
from services.base import Service

DEFAULT_MAX_PER_WORLD = 5
MAX_AUTO_BACKUPS_LIMIT = 50


class BedrockBackupService(Service):
    """基岩版世界备份（注册名 ``bedrock_backup``）。"""

    name = "bedrock_backup"
    label = "基岩版世界备份"

    def __init__(
        self,
        context: Any = None,
        *,
        config_provider: Optional[Callable[[], Any]] = None,
        trash_provider: Optional[Callable[[], Any]] = None,
    ) -> None:
        super().__init__(context)
        self._config_provider = config_provider
        self._trash_provider = trash_provider
        self._busy_guard = threading.Lock()
        self._busy_keys: set = set()
        self._indices: Dict[str, BackupIndex] = {}

    # ─── 依赖与路径 ──────────────────────────────────────────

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

    def _backup_base(self) -> Path:
        cfg = self._config()
        configured = getattr(cfg, "backup_dir", None)
        root = Path(configured) if configured else Path(cfg.base_dir) / "backups"
        return root / "bedrock"

    def _world_backup_dir(self, world_id: str, *, create: bool = False) -> Path:
        name = sanitize_filename(world_id).strip(" .") or "world"
        folder = self._backup_base() / name
        if create:
            folder.mkdir(parents=True, exist_ok=True)
        return folder

    def _get_index(self, world_id: str, *, prune: bool = True) -> BackupIndex:
        key = sanitize_filename(world_id).strip(" .") or "world"
        index = self._indices.get(key)
        if index is None:
            folder = self._world_backup_dir(world_id, create=False)
            index = BackupIndex(folder / "index.json")
            self._indices[key] = index
        if prune:
            folder = self._world_backup_dir(world_id, create=False)
            for entry in index.entries:
                if entry.file_name and not (folder / entry.file_name).is_file():
                    index.remove(entry.id)
        return index

    def _max_per_world(self) -> int:
        try:
            value = int(getattr(self._config(), "bedrock_backup_max_per_world", DEFAULT_MAX_PER_WORLD))
        except (TypeError, ValueError):
            return DEFAULT_MAX_PER_WORLD
        if value < 1 or value > MAX_AUTO_BACKUPS_LIMIT:
            return DEFAULT_MAX_PER_WORLD
        return value

    # ─── 单飞锁 ──────────────────────────────────────────────

    def _try_enter(self, world_id: str) -> bool:
        key = sanitize_filename(world_id).strip(" .") or "world"
        with self._busy_guard:
            if key in self._busy_keys:
                return False
            self._busy_keys.add(key)
            return True

    def _leave(self, world_id: str) -> None:
        key = sanitize_filename(world_id).strip(" .") or "world"
        with self._busy_guard:
            self._busy_keys.discard(key)

    # ─── 设置 ────────────────────────────────────────────────

    def get_settings(self) -> Dict[str, Any]:
        cfg = self._config()
        return {
            "autoLaunch": bool(getattr(cfg, "bedrock_backup_auto_launch", False)),
            "autoExit": bool(getattr(cfg, "bedrock_backup_auto_exit", False)),
            "maxPerWorld": self._max_per_world(),
        }

    def save_settings(self, auto_launch: Any, auto_exit: Any, max_per_world: Any) -> Dict[str, Any]:
        if isinstance(max_per_world, bool):
            return {"ok": False, "error": "invalid_max"}
        try:
            max_value = int(str(max_per_world).strip())
        except (TypeError, ValueError):
            return {"ok": False, "error": "invalid_max"}
        if max_value < 1 or max_value > MAX_AUTO_BACKUPS_LIMIT:
            return {"ok": False, "error": "invalid_max"}
        cfg = self._config()
        try:
            cfg.bedrock_backup_auto_launch = bool(auto_launch)
            cfg.bedrock_backup_auto_exit = bool(auto_exit)
            cfg.bedrock_backup_max_per_world = max_value
            cfg.save_config()
        except Exception as exc:  # noqa: BLE001
            logger.warning("保存基岩版备份设置失败: %s", exc)
            return {"ok": False, "error": "save_failed", "detail": str(exc)}
        return {"ok": True}

    # ─── 列表 / 查询 ─────────────────────────────────────────

    def list_backups(self, world_id: str) -> List[Dict[str, Any]]:
        index = self._get_index(world_id)
        entries = sorted(index.entries, key=lambda item: item.timestamp_dt, reverse=True)
        return [entry.to_dict() for entry in entries]

    def _find_entry(self, world_id: str, entry_id: str) -> Optional[BackupEntry]:
        wanted = str(entry_id or "")
        for entry in self._get_index(world_id).entries:
            if entry.id == wanted:
                return entry
        return None

    # ─── 创建 / 自动备份 / 保留策略 ─────────────────────────

    def create_backup(
        self,
        world_dir: Any,
        *,
        kind: str = "manual",
        trigger: str = "",
        note: str = "",
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        world = Path(str(world_dir))
        if not world.is_dir() or not (world / "level.dat").is_file():
            return {"ok": False, "error": "world_missing"}
        world_id = world.name
        if not self._try_enter(world_id):
            return {"ok": False, "error": "busy"}
        temp_path: Optional[Path] = None
        try:
            backup_dir = self._world_backup_dir(world_id, create=True)
            estimate = safezip.directory_size(world)
            try:
                free = int(shutil.disk_usage(backup_dir).free)
            except OSError as exc:
                return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            if free < estimate:
                return {"ok": False, "error": "disk_full"}
            fingerprint = directory_fingerprint(world)
            meta = worlds.read_world_meta(world)
            try:
                level = int(getattr(self._config(), "backup_compress_level", 6))
            except (TypeError, ValueError):
                level = 6
            entry_id = uuid4().hex
            file_name = f"{entry_id}.zip"
            target = backup_dir / file_name
            temp_path = target.with_name(target.name + ".part")
            try:
                safezip.zip_directory(world, target, compress_level=level, progress=progress, cancel=cancel)
            except safezip.ArchiveCancelled:
                return {"ok": False, "error": "cancelled"}
            except safezip.ArchiveError as exc:
                return {"ok": False, "error": exc.code, "detail": exc.detail}
            except OSError as exc:
                return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            try:
                size_bytes = int(target.stat().st_size)
            except OSError as exc:
                return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            safe_kind = "auto" if str(kind) == "auto" else "manual"
            entry = BackupEntry(
                {
                    "id": entry_id,
                    "world_name": str(meta.get("name") or world.name),
                    "world_id": world_id,
                    "timestamp": datetime.now(timezone.utc).isoformat(),
                    "size_bytes": size_bytes,
                    "game_version": str(meta.get("inventoryVersion") or ""),
                    "note": str(note or "")[:200],
                    "file_name": file_name,
                    "kind": safe_kind,
                    "trigger": str(trigger or "") if safe_kind == "auto" else "",
                    "source_fingerprint": fingerprint,
                }
            )
            self._get_index(world_id).add(entry)
            if safe_kind == "auto":
                self._prune_auto(world_id)
            return {"ok": True, "entry": entry.to_dict()}
        finally:
            if temp_path is not None and temp_path.exists():
                try:
                    temp_path.unlink()
                except OSError:
                    pass
            self._leave(world_id)

    def _prune_auto(self, world_id: str) -> None:
        limit = self._max_per_world()
        index = self._get_index(world_id)
        folder = self._world_backup_dir(world_id, create=False)
        auto_entries = sorted(
            [entry for entry in index.entries if entry.kind == "auto"], key=lambda item: item.timestamp_dt, reverse=True
        )
        for entry in auto_entries[limit:]:
            zip_path = folder / entry.file_name
            if zip_path.exists():
                try:
                    zip_path.unlink()
                except OSError as exc:
                    logger.warning("清理自动备份文件失败 %s: %s", zip_path, exc)
                    continue
            index.remove(entry.id)

    def auto_backup_before_launch(self, paths: ContentPaths) -> Dict[str, Any]:
        return self._auto_backup(paths, "launch")

    def auto_backup_after_exit(self, paths: ContentPaths) -> Dict[str, Any]:
        return self._auto_backup(paths, "exit")

    def _auto_backup(self, paths: ContentPaths, trigger: str) -> Dict[str, Any]:
        cfg = self._config()
        if trigger == "launch":
            enabled = bool(getattr(cfg, "bedrock_backup_auto_launch", False))
        else:
            enabled = bool(getattr(cfg, "bedrock_backup_auto_exit", False))
        if not enabled:
            return {"ok": True, "skipped": True, "count": 0, "failed": 0}
        created = 0
        failed = 0
        try:
            rows = worlds.scan_worlds(paths, with_size=False)
        except Exception as exc:  # noqa: BLE001 - 自动备份失败不能阻断启动
            logger.warning("自动备份扫描世界失败: %s", exc)
            return {"ok": False, "error": "scan_failed", "count": 0, "failed": 0}
        for row in rows:
            world_dir = Path(str(row.get("path", "")))
            world_id = str(row.get("id", ""))
            if not world_id or not world_dir.is_dir():
                continue
            try:
                latest = self.list_backups(world_id)
                current_fp = directory_fingerprint(world_dir)
                latest_fp = str(latest[0].get("source_fingerprint", "") or "") if latest else ""
                if latest_fp and current_fp and current_fp == latest_fp:
                    continue
                outcome = self.create_backup(world_dir, kind="auto", trigger=trigger)
                if outcome.get("ok"):
                    created += 1
                else:
                    failed += 1
                    logger.warning("自动备份世界失败 %s: %s", world_id, outcome.get("error", ""))
            except Exception as exc:  # noqa: BLE001
                failed += 1
                logger.warning("自动备份世界异常 %s: %s", world_id, exc)
        return {"ok": True, "skipped": False, "count": created, "failed": failed}

    # ─── 校验 / 还原 / 导出 / 删除 ──────────────────────────

    def verify_backup(self, world_id: str, entry_id: str) -> Dict[str, Any]:
        entry = self._find_entry(world_id, entry_id)
        if entry is None:
            return {"ok": False, "error": "backup_missing"}
        folder = self._world_backup_dir(world_id, create=False)
        zip_path = folder / entry.file_name
        if not zip_path.is_file():
            return {"ok": False, "error": "backup_missing"}
        ok, error = safezip.verify_zip(zip_path)
        if not ok:
            return {"ok": False, "error": "invalid_archive", "detail": error}
        try:
            import zipfile

            with zipfile.ZipFile(zip_path) as archive:
                names = archive.namelist()
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": "invalid_archive", "detail": str(exc)}
        if not any(name == "level.dat" or name.endswith("/level.dat") for name in names):
            return {"ok": False, "error": "world_invalid"}
        return {"ok": True, "error": ""}

    def _restore_target(self, paths: ContentPaths, world_id: str) -> Optional[Path]:
        raw = str(world_id or "").strip()
        if not raw or raw in (".", "..") or any(sep in raw for sep in ("/", "\\", "\x00")):
            return None
        root = Path(paths.worlds)
        target = root / raw
        try:
            resolved_root = root.resolve() if root.exists() else root
            resolved = target.resolve()
        except OSError:
            return None
        if resolved.parent != resolved_root:
            return None
        return target

    def restore_backup(
        self,
        paths: ContentPaths,
        world_id: str,
        entry_id: str,
        *,
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        target = self._restore_target(paths, world_id)
        if target is None:
            return {"ok": False, "error": "world_missing"}
        if not self._try_enter(world_id):
            return {"ok": False, "error": "busy"}
        staging = Path(paths.worlds) / f".fmcl-restore-{uuid4().hex[:10]}"
        old_saved: Optional[Path] = None
        trash_entry: Optional[Dict[str, Any]] = None
        try:
            entry = self._find_entry(world_id, entry_id)
            if entry is None:
                return {"ok": False, "error": "backup_missing"}
            folder = self._world_backup_dir(world_id, create=False)
            zip_path = folder / entry.file_name
            if not zip_path.is_file():
                return {"ok": False, "error": "backup_missing"}
            try:
                plan, total = safezip.inspect_archive(zip_path)
            except safezip.ArchiveError as exc:
                return {"ok": False, "error": "invalid_archive", "detail": exc.detail}
            if not any(rel == "level.dat" or rel.endswith("/level.dat") for _info, rel, is_dir in plan if not is_dir):
                return {"ok": False, "error": "world_invalid"}
            try:
                Path(paths.worlds).mkdir(parents=True, exist_ok=True)
                free = int(shutil.disk_usage(Path(paths.worlds)).free)
            except OSError as exc:
                return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            if free < total:
                return {"ok": False, "error": "disk_full"}
            try:
                safezip.extract_archive(zip_path, staging, progress=progress, cancel=cancel)
            except safezip.ArchiveCancelled:
                return {"ok": False, "error": "cancelled"}
            except safezip.ArchiveError as exc:
                return {"ok": False, "error": exc.code, "detail": exc.detail}
            roots: List[Path] = []
            for base, dirs, files in os.walk(staging):
                dirs[:] = [name for name in dirs if not name.startswith(".")]
                if "level.dat" in files:
                    roots.append(Path(base))
                    dirs[:] = []
            if len(roots) != 1:
                return {"ok": False, "error": "world_invalid"}
            new_root = roots[0]
            if not (new_root / "db").is_dir():
                return {"ok": False, "error": "world_incomplete"}
            if target.exists():
                trash = self._trash()
                if trash is not None:
                    try:
                        trash_entry = trash.send(target, "bedrock_world", name=str(entry.world_name or world_id))
                    except Exception as exc:  # noqa: BLE001
                        logger.warning("还原前移入回收站失败，改用 replaced: %s", exc)
                        trash_entry = None
                if trash_entry is None:
                    replaced_dir = self._backup_base() / "replaced"
                    try:
                        replaced_dir.mkdir(parents=True, exist_ok=True)
                        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
                        old_saved = replaced_dir / f"{sanitize_filename(world_id)}-{stamp}-{uuid4().hex[:4]}"
                        shutil.move(str(target), str(old_saved))
                    except OSError as exc:
                        return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            try:
                os.replace(new_root, target)
            except OSError as exc:
                if trash_entry is not None:
                    try:
                        trash = self._trash()
                        if trash is not None:
                            trash.restore(str(trash_entry.get("id", "")), mode="rename")
                    except Exception as rollback_error:  # noqa: BLE001
                        logger.error("还原失败且回收站回滚失败: %s", rollback_error)
                elif old_saved is not None and old_saved.exists():
                    try:
                        shutil.move(str(old_saved), str(target))
                    except OSError as rollback_error:  # noqa: BLE001
                        logger.error("还原失败且旧世界回滚失败: %s", rollback_error)
                return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            return {
                "ok": True,
                "mode": "trash" if trash_entry is not None else ("replaced" if old_saved is not None else "created"),
            }
        finally:
            if staging.exists():
                shutil.rmtree(staging, ignore_errors=True)
            self._leave(world_id)

    def export_backup(
        self,
        world_id: str,
        entry_id: str,
        target: Any,
        *,
        progress: Optional[Callable[[int, int], None]] = None,
        cancel: Optional[Callable[[], bool]] = None,
    ) -> Dict[str, Any]:
        entry = self._find_entry(world_id, entry_id)
        if entry is None:
            return {"ok": False, "error": "backup_missing"}
        source = self._world_backup_dir(world_id, create=False) / entry.file_name
        if not source.is_file():
            return {"ok": False, "error": "backup_missing"}
        text = str(target or "").strip()
        if not text:
            return {"ok": False, "error": "invalid_target"}
        destination = Path(text)
        if destination.suffix.lower() != ".mcworld":
            destination = Path(str(destination) + ".mcworld")
        try:
            total = copy_file_atomic(source, destination, progress=progress, cancel=cancel)
        except CopyCancelled:
            return {"ok": False, "error": "cancelled"}
        except OSError as exc:
            return {"ok": False, "error": "permission_denied", "detail": str(exc)}
        return {"ok": True, "path": str(destination), "sizeBytes": total}

    def delete_backup(self, world_id: str, entry_id: str) -> Dict[str, Any]:
        if not self._try_enter(world_id):
            return {"ok": False, "error": "busy"}
        try:
            entry = self._find_entry(world_id, entry_id)
            if entry is None:
                return {"ok": False, "error": "backup_missing"}
            zip_path = self._world_backup_dir(world_id, create=False) / entry.file_name
            if zip_path.exists():
                try:
                    zip_path.unlink()
                except OSError as exc:
                    return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            self._get_index(world_id).remove(entry.id)
            return {"ok": True}
        finally:
            self._leave(world_id)


__all__ = ["BedrockBackupService", "DEFAULT_MAX_PER_WORLD", "MAX_AUTO_BACKUPS_LIMIT"]
