"""基岩版世界 —— 扫描、导入导出与按世界启停附加包。

只读 ``level.dat`` 元数据（不写 NBT）；世界身份用 ``minecraftWorlds`` 下的目录名。
导入先解压到同目录暂存，校验唯一世界根（``level.dat`` + ``db/``）后再一步改名落位；
导出与压缩包安全校验复用 ``launcher.bedrock.safezip``。世界级启停读写世界目录里的
``world_resource_packs.json`` / ``world_behavior_packs.json``，保留其他条目、顺序与未知字段。
"""

from __future__ import annotations

import json
import os
import secrets
import shutil
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Mapping, Optional

from logzero import logger

from launcher.bedrock import nbt, safezip
from launcher.bedrock.data import ContentPaths

ICON_MAX_BYTES = 2 * 1024 * 1024
WORLD_ICON_NAME = "world_icon.jpeg"
WORLD_LEVEL_NAME = "levelname.txt"
WORLD_PACK_FILES = {"resource": "world_resource_packs.json", "behavior": "world_behavior_packs.json"}


def _read_icon(path: Path) -> Optional[bytes]:
    try:
        if not path.is_file() or path.stat().st_size > ICON_MAX_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def _format_timestamp(seconds: float) -> str:
    try:
        return datetime.fromtimestamp(float(seconds)).strftime("%Y-%m-%d %H:%M")
    except (OverflowError, OSError, ValueError):
        return ""


def _last_played_seconds(raw: Any, fallback_mtime: float) -> float:
    if isinstance(raw, int) and not isinstance(raw, bool) and raw > 0:
        if raw > 10**17:
            return raw / 1_000_000_000.0
        if raw > 10**14:
            return raw / 1_000_000.0
        if raw > 10**11:
            return raw / 1000.0
        if raw > 10**8:
            return float(raw)
    return float(fallback_mtime)


def read_world_meta(world_dir: Path) -> Dict[str, Any]:
    """读取单个世界的展示元数据；解析失败写入 ``metaError`` 并尽量回退到文件名与 mtime。"""
    folder = Path(world_dir)
    try:
        mtime = folder.stat().st_mtime
    except OSError:
        mtime = 0.0
    meta: Dict[str, Any] = {
        "name": "",
        "lastPlayedSeconds": mtime,
        "lastPlayed": _format_timestamp(mtime),
        "gameMode": None,
        "difficulty": None,
        "cheats": None,
        "inventoryVersion": "",
        "metaError": "",
    }
    text_name = ""
    try:
        text_name = (folder / WORLD_LEVEL_NAME).read_text(encoding="utf-8", errors="replace").strip()
    except OSError:
        pass
    try:
        _header, root = nbt.read_level_dat(folder / "level.dat")
    except (nbt.NbtError, OSError) as exc:
        meta["metaError"] = str(exc)
        meta["name"] = text_name or folder.name
        return meta

    level_name = root.get("LevelName")
    if not isinstance(level_name, str):
        level_name = ""
    meta["name"] = text_name or level_name.strip() or folder.name
    played = _last_played_seconds(root.get("LastPlayed"), mtime)
    meta["lastPlayedSeconds"] = played
    meta["lastPlayed"] = _format_timestamp(played)
    meta["gameMode"] = nbt.as_int(root.get("GameType"))
    meta["difficulty"] = nbt.as_int(root.get("Difficulty"))
    cheats = nbt.as_bool(root.get("cheatsEnabled"))
    if cheats is None:
        cheats = nbt.as_bool(root.get("commandsEnabled"))
    meta["cheats"] = cheats
    inventory = root.get("InventoryVersion")
    meta["inventoryVersion"] = inventory if isinstance(inventory, str) else ""
    return meta


def _scan_one(world_dir: Path, *, with_size: bool = True) -> Dict[str, Any]:
    meta = read_world_meta(world_dir)
    meta["id"] = world_dir.name
    meta["path"] = str(world_dir)
    meta["sizeBytes"] = safezip.directory_size(world_dir) if with_size else None
    meta["iconBytes"] = _read_icon(world_dir / WORLD_ICON_NAME)
    return meta


def scan_worlds(paths: ContentPaths, *, with_size: bool = True) -> List[Dict[str, Any]]:
    """列出 ``minecraftWorlds`` 下所有含 ``level.dat`` 的直接子目录。

    ``with_size=False`` 时只读元数据与图标，``sizeBytes`` 为 ``None``，由
    ``scan_world_sizes`` 在后台补算（大存档遍历 ``db/`` 可能较慢）。
    """
    root = Path(paths.worlds)
    try:
        entries = list(root.iterdir())
    except OSError:
        return []
    rows: List[Dict[str, Any]] = []
    for entry in entries:
        try:
            if entry.name.startswith(".") or not entry.is_dir() or not (entry / "level.dat").is_file():
                continue
            rows.append(_scan_one(entry, with_size=with_size))
        except OSError as exc:
            logger.warning("扫描世界失败 %s: %s", entry, exc)
            continue
    rows.sort(
        key=lambda row: (float(row.get("lastPlayedSeconds") or 0.0), str(row.get("name", "")).lower()), reverse=True
    )
    return rows


def scan_world_sizes(paths: ContentPaths) -> Dict[str, int]:
    """补算每个世界的目录字节数，返回 ``{世界目录名: 字节数}``。"""
    root = Path(paths.worlds)
    try:
        entries = list(root.iterdir())
    except OSError:
        return {}
    sizes: Dict[str, int] = {}
    for entry in entries:
        try:
            if entry.name.startswith(".") or not entry.is_dir() or not (entry / "level.dat").is_file():
                continue
            sizes[entry.name] = safezip.directory_size(entry)
        except OSError as exc:
            logger.warning("统计世界大小失败 %s: %s", entry, exc)
            continue
    return sizes


def world_dir_for(paths: ContentPaths, world_id: str) -> Optional[Path]:
    """按世界目录名校验并返回世界目录；非法路径或不存在返回 ``None``。"""
    raw = str(world_id or "").strip()
    if not raw or raw in (".", "..") or any(sep in raw for sep in ("/", "\\", "\x00")):
        return None
    root = Path(paths.worlds)
    folder = root / raw
    try:
        resolved_root = root.resolve()
        resolved = folder.resolve()
    except OSError:
        return None
    if resolved.parent != resolved_root or not folder.is_dir() or not (folder / "level.dat").is_file():
        return None
    return folder


def _pack_file_entries(path: Path) -> Dict[str, Any]:
    if not path.is_file():
        return {"entries": [], "error": ""}
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        return {"entries": [], "error": "world_packs_invalid", "detail": str(exc)}
    if not isinstance(raw, list):
        return {"entries": [], "error": "world_packs_invalid", "detail": "not a list"}
    entries: List[Dict[str, Any]] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        pack_id = str(item.get("pack_id", "") or "").strip()
        if not pack_id:
            continue
        version = item.get("version")
        if isinstance(version, list):
            version_list = [int(v) for v in version if isinstance(v, int) and not isinstance(v, bool)]
        else:
            version_list = []
        entries.append({"packId": pack_id, "packIdLower": pack_id.lower(), "version": version_list})
    return {"entries": entries, "error": ""}


def read_world_packs(world_dir: Path) -> Dict[str, Dict[str, Any]]:
    """读取世界的资源包 / 行为包启用条目。"""
    folder = Path(world_dir)
    result: Dict[str, Dict[str, Any]] = {}
    for kind, filename in WORLD_PACK_FILES.items():
        result[kind] = _pack_file_entries(folder / filename)
    return result


def set_world_pack(
    world_dir: Path, kind: str, pack_uuid: str, enabled: bool, installed: Iterable[Mapping[str, Any]]
) -> Dict[str, Any]:
    """启停世界级附加包。``installed`` 是同类型的已安装包（需含 uuid/version）。"""
    folder = Path(world_dir)
    target = str(pack_uuid or "").strip().lower()
    filename = WORLD_PACK_FILES.get(str(kind or ""))
    if filename is None:
        return {"ok": False, "error": "invalid_kind"}
    if not target:
        return {"ok": False, "error": "pack_missing"}
    if not folder.is_dir() or not (folder / "level.dat").is_file():
        return {"ok": False, "error": "world_missing"}
    path = folder / filename
    raw_list: List[Any] = []
    if path.is_file():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError) as exc:
            return {"ok": False, "error": "world_packs_invalid", "detail": str(exc)}
        if not isinstance(loaded, list):
            return {"ok": False, "error": "world_packs_invalid", "detail": "not a list"}
        raw_list = list(loaded)

    def _entry_id(item: Any) -> str:
        return str(item.get("pack_id", "") or "").strip().lower() if isinstance(item, dict) else ""

    kept = [item for item in raw_list if _entry_id(item) != target]
    if enabled:
        pack = next((row for row in installed if str(row.get("uuid", "")).strip().lower() == target), None)
        if pack is None:
            return {"ok": False, "error": "pack_missing"}
        version = pack.get("version")
        version_list = (
            [int(v) for v in version if isinstance(v, int) and not isinstance(v, bool)]
            if isinstance(version, list)
            else []
        )
        if not version_list:
            return {"ok": False, "error": "invalid_manifest"}
        entry = {"pack_id": str(pack.get("uuid", "")).strip(), "version": version_list}
        kept.append(entry)
    changed = len(kept) != len(raw_list) or bool(enabled)
    if not changed:
        return {"ok": True, "changed": False}
    temp = path.with_name(f"{path.name}.tmp-{secrets.token_hex(4)}")
    try:
        payload = json.dumps(kept, ensure_ascii=False, indent=2)
        temp.write_text(payload, encoding="utf-8")
        os.replace(temp, path)
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        return {"ok": False, "error": "permission_denied", "detail": str(exc)}
    return {"ok": True, "changed": True}


def import_world(
    paths: ContentPaths,
    archive: Path,
    *,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """导入 ``.mcworld``：暂存解压 -> 校验唯一世界根 -> 改名落入 ``minecraftWorlds``。"""
    worlds_root = Path(paths.worlds)
    staging = worlds_root / f".fmcl-tmp-{secrets.token_hex(6)}"
    try:
        worlds_root.mkdir(parents=True, exist_ok=True)
        staging.mkdir(parents=True, exist_ok=False)
        try:
            safezip.extract_archive(archive, staging, progress=progress, cancel=cancel)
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
            return {"ok": False, "error": "world_invalid", "detail": f"{len(roots)} world roots"}
        world_root = roots[0]
        if not (world_root / "db").is_dir():
            return {"ok": False, "error": "world_incomplete", "detail": "missing db directory"}
        final_name = ""
        final_path: Optional[Path] = None
        for _attempt in range(8):
            candidate = f"world_{secrets.token_hex(6)}"
            target = worlds_root / candidate
            if target.exists():
                continue
            try:
                os.replace(world_root, target)
            except OSError as exc:
                return {"ok": False, "error": "permission_denied", "detail": str(exc)}
            final_name = candidate
            final_path = target
            break
        if final_path is None:
            return {"ok": False, "error": "permission_denied", "detail": "cannot allocate world folder"}
        world = _scan_one(final_path)
        return {"ok": True, "id": final_name, "world": world}
    finally:
        if staging.exists():
            shutil.rmtree(staging, ignore_errors=True)


def export_world(
    world_dir: Path,
    target: Path,
    *,
    compress_level: int = 6,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """把世界目录导出为 ``.mcworld``（ZIP）。"""
    folder = Path(world_dir)
    if not folder.is_dir() or not (folder / "level.dat").is_file():
        return {"ok": False, "error": "world_missing"}
    try:
        total = safezip.zip_directory(folder, target, compress_level=compress_level, progress=progress, cancel=cancel)
    except safezip.ArchiveCancelled:
        return {"ok": False, "error": "cancelled"}
    except safezip.ArchiveError as exc:
        return {"ok": False, "error": exc.code, "detail": exc.detail}
    except OSError as exc:
        return {"ok": False, "error": "permission_denied", "detail": str(exc)}
    return {"ok": True, "path": str(Path(target)), "sizeBytes": total}


__all__ = [
    "export_world",
    "import_world",
    "read_world_meta",
    "read_world_packs",
    "scan_world_sizes",
    "scan_worlds",
    "set_world_pack",
    "world_dir_for",
]
