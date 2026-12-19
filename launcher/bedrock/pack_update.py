"""基岩版附加包事务更新 —— 暂存、逐包替换、世界启用版本同步与失败回滚。

只接收已经下载并校验过哈希的本地压缩包；旧包目录在事务期间改名保留，成功后交给回收站回调。
任何一步失败都按相反顺序撤销新目录、恢复旧目录和世界 JSON 原文；不修改来源记录。
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from logzero import logger

from launcher.bedrock import addons, safezip, worlds


class _UpdateCancelled(Exception):
    pass


def _atomic_write_bytes(path: Path, payload: bytes) -> None:
    temp = path.with_name(f"{path.name}.tmp-{secrets.token_hex(4)}")
    try:
        temp.write_bytes(payload)
        os.replace(temp, path)
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


def _world_sync(worlds_root: Path, versions: Dict[str, List[int]], snapshots: List[tuple]) -> int:
    """同步世界启用的附加包版本；快照追加到 snapshots，返回受影响世界数。"""
    changed_worlds = set()
    if not worlds_root.is_dir():
        return 0
    try:
        children = [entry for entry in worlds_root.iterdir() if entry.is_dir() and not entry.name.startswith(".")]
    except OSError as exc:
        raise OSError("worlds_unreadable") from exc
    for world_dir in children:
        if not (world_dir / "level.dat").is_file():
            continue
        for filename in worlds.WORLD_PACK_FILES.values():
            path = world_dir / filename
            if not path.is_file():
                continue
            try:
                raw_bytes = path.read_bytes()
                loaded = json.loads(raw_bytes.decode("utf-8-sig"))
            except (OSError, ValueError, UnicodeDecodeError):
                continue
            if not isinstance(loaded, list):
                continue
            changed = False
            for entry in loaded:
                if not isinstance(entry, dict):
                    continue
                pack_id = str(entry.get("pack_id", "") or "").strip().lower()
                if pack_id in versions and entry.get("version") != versions[pack_id]:
                    entry["version"] = list(versions[pack_id])
                    changed = True
            if not changed:
                continue
            payload = json.dumps(loaded, ensure_ascii=False, indent=2).encode("utf-8")
            snapshots.append((path, raw_bytes))
            _atomic_write_bytes(path, payload)
            changed_worlds.add(world_dir.name)
    return len(changed_worlds)


def transactional_update(
    paths: Any,
    archive: Path,
    old_uuids: List[str],
    *,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
    trash_callback: Optional[Callable[[Path], bool]] = None,
) -> Dict[str, Any]:
    """用 archive 更新旧 UUID 对应的附加包；失败时回滚已做的文件变更。"""
    old_order: List[str] = []
    for item in old_uuids or []:
        key = str(item or "").strip().lower()
        if key and key not in old_order:
            old_order.append(key)
    if not old_order:
        return {"ok": False, "error": "structure_changed", "missing": []}
    archive_path = Path(archive)
    token = secrets.token_hex(6)
    work_root = Path(paths.worlds).parent / f".fmcl-update-{token}"
    staged: List[Dict[str, Any]] = []
    swapped: List[Dict[str, Any]] = []
    world_snapshots: List[tuple] = []

    def _cancelled() -> bool:
        return bool(callable(cancel) and cancel())

    def _early_fail(error: str, **extra: Any) -> Dict[str, Any]:
        for item in staged:
            temp = Path(item.get("temp", ""))
            if str(temp) and temp.exists():
                shutil.rmtree(temp, ignore_errors=True)
        if work_root.exists():
            shutil.rmtree(work_root, ignore_errors=True)
        return {"ok": False, "error": error, **extra}

    try:
        if _cancelled():
            return _early_fail("cancelled")
        extracted = work_root / "extracted"
        safezip.extract_archive(
            archive_path, extracted, max_total_bytes=safezip.PACK_MAX_BYTES, progress=progress, cancel=cancel
        )
        nested_root = work_root / "nested"
        roots = addons._collect_extracted_pack_roots(extracted, nested_root, tag="update", cancel=cancel)
        entries: List[tuple] = []
        seen_ids: set = set()
        for root in roots:
            manifest = root / "manifest.json"
            if not manifest.is_file():
                continue
            try:
                entry = addons._entry_from_manifest(manifest, root, with_icon=False)
            except addons.ManifestError:
                return _early_fail("invalid_manifest")
            key = str(entry.get("uuid", "")).lower()
            if not key or key in seen_ids:
                return _early_fail("invalid_manifest")
            seen_ids.add(key)
            entries.append((root, entry))
        if not entries:
            return _early_fail("invalid_manifest")
        new_ids = {str(entry.get("uuid", "")).lower() for _root, entry in entries}
        missing = [uuid for uuid in old_order if uuid not in new_ids]
        if missing:
            return _early_fail("structure_changed", missing=missing)
        installed_now = addons._installed_index(paths)
        for uuid in old_order:
            if uuid not in installed_now:
                return _early_fail("pack_missing")
        # 预暂存：全部新包进入各自目标目录的隐藏目录并重新读取 manifest 校验
        for index, (root, entry) in enumerate(entries):
            if _cancelled():
                return _early_fail("cancelled")
            kind = str(entry.get("kind", ""))
            if kind not in addons.KINDS:
                return _early_fail("invalid_manifest")
            target_dir = addons._kind_dir(paths, kind)
            target_dir.mkdir(parents=True, exist_ok=True)
            temp_dir = target_dir / f".fmcl-tmp-{token}-{index}"
            if temp_dir.exists():
                shutil.rmtree(temp_dir, ignore_errors=True)
            shutil.move(str(root), str(temp_dir))
            try:
                checked = addons._entry_from_manifest(temp_dir / "manifest.json", temp_dir, with_icon=False)
            except addons.ManifestError:
                shutil.rmtree(temp_dir, ignore_errors=True)
                return _early_fail("invalid_manifest")
            if str(checked.get("uuid", "")).lower() != str(entry.get("uuid", "")).lower():
                shutil.rmtree(temp_dir, ignore_errors=True)
                return _early_fail("invalid_manifest")
            staged.append(
                {
                    "uuid": str(entry.get("uuid", "")),
                    "uuidLower": str(entry.get("uuid", "")).lower(),
                    "kind": kind,
                    "name": str(entry.get("name", "") or ""),
                    "version": list(entry.get("version") or []),
                    "versionText": str(entry.get("versionText", "") or ""),
                    "temp": temp_dir,
                    "target": target_dir / str(entry.get("uuid", "")).lower(),
                }
            )
        if _cancelled():
            return _early_fail("cancelled")
        # 逐包替换：旧目录先改名保留，再把暂存目录改成正式目录
        for index, item in enumerate(staged):
            if _cancelled():
                raise _UpdateCancelled()
            uuid = item["uuidLower"]
            old_row = installed_now.get(uuid)
            old_path = Path(str(old_row.get("folderPath", ""))) if old_row else None
            backup_path: Optional[Path] = None
            if old_path is not None and old_path.exists():
                backup_path = old_path.with_name(f".fmcl-old-{token}-{index}")
                os.replace(old_path, backup_path)
            record = {
                "uuid": item["uuid"],
                "uuidLower": uuid,
                "oldPath": old_path,
                "backupPath": backup_path,
                "newPath": item["target"],
            }
            try:
                os.replace(item["temp"], item["target"])
            except OSError:
                if backup_path is not None and old_path is not None and backup_path.exists():
                    os.replace(backup_path, old_path)
                raise
            swapped.append(record)
        versions = {item["uuidLower"]: item["version"] for item in staged}
        changed_worlds = _world_sync(Path(paths.worlds), versions, world_snapshots)
        # 成功：旧目录交给回收站；没有回调或失败时删除事务备份
        for record in swapped:
            backup = record.get("backupPath")
            if backup is None or not Path(backup).exists():
                continue
            handled = False
            if callable(trash_callback):
                try:
                    handled = bool(trash_callback(Path(backup)))
                except Exception as exc:  # noqa: BLE001
                    logger.warning("旧附加包移入回收站失败 %s: %s", backup, exc)
                    handled = False
            if not handled:
                shutil.rmtree(backup, ignore_errors=True)
            elif Path(backup).exists():
                # 回调声称已处理但事务备份仍在原位置（例如测试替身只记录不搬移）时清掉，避免遗留隐藏目录
                shutil.rmtree(backup, ignore_errors=True)
        return {
            "ok": True,
            "error": "",
            "worldCount": int(changed_worlds),
            "packUuids": [item["uuidLower"] for item in staged],
            "packs": [
                {
                    "uuid": item["uuid"],
                    "uuidLower": item["uuidLower"],
                    "kind": item["kind"],
                    "name": item["name"],
                    "version": item["version"],
                    "versionText": item["versionText"],
                }
                for item in staged
            ],
        }
    except safezip.ArchiveCancelled:
        error = "cancelled"
    except _UpdateCancelled:
        error = "cancelled"
    except safezip.ArchiveError as exc:
        error = exc.code
    except OSError as exc:
        logger.warning("基岩版附加包更新文件操作失败: %s", exc)
        error = "permission_denied"
    except Exception as exc:  # noqa: BLE001
        logger.exception("基岩版附加包更新失败: %s", exc)
        error = "update_failed"

    # 回滚世界 JSON（按相反顺序）
    for path, raw_bytes in reversed(world_snapshots):
        try:
            _atomic_write_bytes(path, raw_bytes)
        except OSError as exc:
            logger.error("回滚世界附加包配置失败 %s: %s", path, exc)
    # 回滚包目录：移走新目录，旧目录改回原名
    for record in reversed(swapped):
        new_path = Path(record["newPath"])
        try:
            if new_path.exists():
                shutil.rmtree(new_path, ignore_errors=True)
            backup = record.get("backupPath")
            old_path = record.get("oldPath")
            if backup is not None and old_path is not None and Path(backup).exists():
                os.replace(Path(backup), Path(old_path))
        except OSError as exc:
            logger.error("回滚附加包目录失败 %s: %s", record.get("uuid"), exc)
    for item in staged:
        temp = Path(item["temp"])
        if temp.exists():
            shutil.rmtree(temp, ignore_errors=True)
    if work_root.exists():
        shutil.rmtree(work_root, ignore_errors=True)
    return {"ok": False, "error": error}


__all__ = ["transactional_update"]
