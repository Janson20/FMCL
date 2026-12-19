"""基岩版在线附加包来源记录 —— 非敏感普通 JSON，原子写。

只记录阶段 3 从 CurseForge 安装的来源；手动导入的包没有记录。
一个 `.mcaddon` 安装出的多个包共用一条 install，全部 UUID 记在 ``packUuids``。
读取逐条容错；找不到对应已安装包的来源由上层视为过期，不自动删除。
"""

from __future__ import annotations

import json
import os
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional

from logzero import logger

SOURCES_FILE_NAME = "bedrock_addon_sources.json"
SCHEMA_VERSION = 1
_store_dir: Optional[Path] = None


def set_store_dir(directory: Optional[Path]) -> None:
    global _store_dir
    _store_dir = Path(directory) if directory else None


def _base_dir() -> Path:
    if _store_dir is not None:
        return _store_dir
    try:
        from config import config

        return Path(config.base_dir)
    except Exception:  # noqa: BLE001
        return Path.cwd()


def _sources_path(base_dir: Optional[Path] = None) -> Path:
    return (Path(base_dir) if base_dir is not None else _base_dir()) / SOURCES_FILE_NAME


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def _normalize_install(raw: Any) -> Optional[Dict[str, Any]]:
    if not isinstance(raw, dict):
        return None
    uuids: List[str] = []
    for item in raw.get("packUuids") or []:
        value = str(item or "").strip().lower()
        if value and value not in uuids:
            uuids.append(value)
    return {
        "id": str(raw.get("id", "") or "").strip() or uuid.uuid4().hex,
        "provider": str(raw.get("provider", "curseforge") or "curseforge"),
        "projectId": _as_int(raw.get("projectId"), 0),
        "fileId": _as_int(raw.get("fileId"), 0),
        "title": str(raw.get("title", "") or ""),
        "fileName": str(raw.get("fileName", "") or ""),
        "sha1": str(raw.get("sha1", "") or "").lower(),
        "packUuids": uuids,
        "installedAt": str(raw.get("installedAt", "") or ""),
        "gameVersion": str(raw.get("gameVersion", "") or ""),
        "versionLabel": str(raw.get("versionLabel", "") or ""),
    }


def read_sources(base_dir: Optional[Path] = None) -> List[Dict[str, Any]]:
    path = _sources_path(base_dir)
    if not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        logger.warning("读取基岩版附加包来源记录失败（按空记录处理）: %s", exc)
        return []
    rows = payload.get("installs") if isinstance(payload, dict) else []
    result: List[Dict[str, Any]] = []
    for raw in rows if isinstance(rows, list) else []:
        item = _normalize_install(raw)
        if item is not None:
            result.append(item)
    return result


def write_sources(installs: Iterable[Dict[str, Any]], base_dir: Optional[Path] = None) -> bool:
    path = _sources_path(base_dir)
    temp = path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex[:8]}")
    rows: List[Dict[str, Any]] = []
    for raw in installs or []:
        item = _normalize_install(raw)
        if item is not None:
            rows.append(item)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"schema": SCHEMA_VERSION, "installs": rows}
        temp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("保存基岩版附加包来源记录失败: %s", exc)
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def add_install(entry: Dict[str, Any], base_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    data = dict(entry or {})
    data.setdefault("id", uuid.uuid4().hex)
    data.setdefault("installedAt", _now_iso())
    item = _normalize_install(data)
    if item is None:
        return None
    rows = read_sources(base_dir)
    rows.append(item)
    if not write_sources(rows, base_dir):
        return None
    return item


def get_install(install_id: str, base_dir: Optional[Path] = None) -> Optional[Dict[str, Any]]:
    wanted = str(install_id or "")
    return next((row for row in read_sources(base_dir) if row.get("id") == wanted), None)


def update_install(
    install_id: str, changes: Dict[str, Any], base_dir: Optional[Path] = None
) -> Optional[Dict[str, Any]]:
    rows = read_sources(base_dir)
    target = next((row for row in rows if row.get("id") == str(install_id or "")), None)
    if target is None:
        return None
    allowed = {"title", "fileName", "sha1", "packUuids", "installedAt", "gameVersion", "versionLabel", "fileId"}
    for key, value in (changes or {}).items():
        if key in allowed:
            target[key] = value
    normalized = _normalize_install(target)
    if normalized is None:
        return None
    rows = [normalized if row.get("id") == normalized["id"] else row for row in rows]
    if not write_sources(rows, base_dir):
        return None
    return normalized


def remove_install(install_id: str, base_dir: Optional[Path] = None) -> bool:
    rows = read_sources(base_dir)
    kept = [row for row in rows if row.get("id") != str(install_id or "")]
    if len(kept) == len(rows):
        return False
    return write_sources(kept, base_dir)


def index_by_uuid(installs: Iterable[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    index: Dict[str, Dict[str, Any]] = {}
    for row in installs or []:
        for pack_uuid in row.get("packUuids") or []:
            key = str(pack_uuid or "").strip().lower()
            if key:
                index.setdefault(key, row)
    return index


load_installs = read_sources
save_installs = write_sources


__all__ = [
    "SCHEMA_VERSION",
    "SOURCES_FILE_NAME",
    "add_install",
    "get_install",
    "index_by_uuid",
    "load_installs",
    "read_sources",
    "remove_install",
    "save_installs",
    "set_store_dir",
    "update_install",
    "write_sources",
]
