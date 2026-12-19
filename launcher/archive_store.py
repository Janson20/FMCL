"""备份归档基础 —— 备份条目、索引、目录指纹与带进度的原子复制。

从 ``services/backup_manager.py`` 下沉出来的通用部分（无 Config / Java 路径假设）：
Java 世界备份与基岩版世界备份共用同一套 ``BackupEntry`` / ``BackupIndex`` 结构；
额外字段都有默认值，旧索引反序列化、序列化都不破坏原有字段。
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional
from uuid import uuid4

from logzero import logger

COPY_CHUNK = 1024 * 1024


class CopyCancelled(Exception):
    """调用方取消了文件复制。"""


class BackupEntry:
    """单条备份记录。"""

    def __init__(self, data: Dict[str, Any]):
        self.id: str = str(data.get("id", str(uuid4())))
        self.world_name: str = str(data.get("world_name", "") or "")
        self.timestamp: str = str(data.get("timestamp", "") or "")
        self.size_bytes: int = int(data.get("size_bytes", 0) or 0)
        self.game_version: str = str(data.get("game_version", "") or "")
        self.note: str = str(data.get("note", "") or "")
        self.file_name: str = str(data.get("file_name", "") or "")
        self.world_id: str = str(data.get("world_id", "") or "")
        self.kind: str = str(data.get("kind", "manual") or "manual")
        self.trigger: str = str(data.get("trigger", "") or "")
        self.source_fingerprint: str = str(data.get("source_fingerprint", "") or "")

    def to_dict(self) -> Dict[str, Any]:
        return {
            "id": self.id,
            "world_name": self.world_name,
            "timestamp": self.timestamp,
            "size_bytes": self.size_bytes,
            "game_version": self.game_version,
            "note": self.note,
            "file_name": self.file_name,
            "world_id": self.world_id,
            "kind": self.kind,
            "trigger": self.trigger,
            "source_fingerprint": self.source_fingerprint,
        }

    @property
    def timestamp_dt(self) -> datetime:
        try:
            return datetime.fromisoformat(self.timestamp)
        except (ValueError, TypeError):
            return datetime.now(timezone.utc)

    @property
    def size_display(self) -> str:
        return format_size(self.size_bytes)


class BackupIndex:
    """备份索引文件管理（原子写；损坏时按空索引处理，不抛异常）。"""

    def __init__(self, index_path: Path):
        self.index_path = Path(index_path)
        self._entries: List[BackupEntry] = []
        self._load()

    def _load(self) -> None:
        if not self.index_path.exists():
            return
        try:
            payload = json.loads(self.index_path.read_text(encoding="utf-8"))
            entries = payload.get("backups", []) if isinstance(payload, dict) else []
            self._entries = [BackupEntry(item) for item in entries if isinstance(item, dict)]
        except Exception as exc:  # noqa: BLE001 - 索引损坏不能拖垮备份流程
            logger.error("加载备份索引失败: %s", exc)
            self._entries = []

    def _save(self) -> None:
        temp = self.index_path.with_name(f"{self.index_path.name}.tmp-{uuid4().hex[:6]}")
        try:
            self.index_path.parent.mkdir(parents=True, exist_ok=True)
            data = {"backups": [entry.to_dict() for entry in self._entries]}
            temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(temp, self.index_path)
        except Exception as exc:  # noqa: BLE001
            logger.error("保存备份索引失败: %s", exc)
            try:
                temp.unlink(missing_ok=True)
            except OSError:
                pass

    @property
    def entries(self) -> List[BackupEntry]:
        return list(self._entries)

    def add(self, entry: BackupEntry) -> None:
        self._entries.append(entry)
        self._save()

    def remove(self, entry_id: str) -> None:
        self._entries = [entry for entry in self._entries if entry.id != entry_id]
        self._save()

    def find_by_world(self, world_name: str) -> List[BackupEntry]:
        return [entry for entry in self._entries if entry.world_name == world_name]


def sanitize_filename(name: str) -> str:
    """清理文件名中的非法字符。"""
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", str(name or ""))


def format_size(size_bytes: int) -> str:
    """格式化文件大小（与界面其余地方口径一致：1 位小数 + 单位）。"""
    if size_bytes >= 1024**3:
        return f"{size_bytes / (1024 ** 3):.1f} GB"
    if size_bytes >= 1024**2:
        return f"{size_bytes / (1024 ** 2):.1f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes} B"


def directory_fingerprint(path: Path) -> str:
    """目录指纹：``最大 mtime_ns:文件总字节数``；读不到返回空串。"""
    root = Path(path)
    max_mtime = 0
    total = 0
    try:
        if root.is_file():
            stat = root.stat()
            return f"{int(stat.st_mtime_ns)}:{int(stat.st_size)}"
        for directory, _dirs, files in os.walk(root):
            for name in files:
                try:
                    stat = os.stat(os.path.join(directory, name), follow_symlinks=False)
                except OSError:
                    continue
                max_mtime = max(max_mtime, int(stat.st_mtime_ns))
                total += int(stat.st_size)
    except OSError as exc:
        logger.warning("计算目录指纹失败 %s: %s", root, exc)
        return ""
    return f"{max_mtime}:{total}"


def copy_file_atomic(
    source: Path,
    target: Path,
    *,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> int:
    """把文件流式复制到目标：先写同目录 ``.part`` 再改名；取消或失败清理临时文件。"""
    src = Path(source)
    dst = Path(target)
    total = int(src.stat().st_size)
    temp = dst.with_name(dst.name + ".part")
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        current = 0
        with open(src, "rb") as reader, open(temp, "wb") as writer:
            while True:
                if callable(cancel) and cancel():
                    raise CopyCancelled()
                chunk = reader.read(COPY_CHUNK)
                if not chunk:
                    break
                writer.write(chunk)
                current += len(chunk)
                if callable(progress):
                    progress(current, total)
        os.replace(temp, dst)
        if callable(progress):
            progress(total, total)
        return total
    except CopyCancelled:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise
    except OSError:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


__all__ = [
    "BackupEntry",
    "BackupIndex",
    "CopyCancelled",
    "copy_file_atomic",
    "directory_fingerprint",
    "format_size",
    "sanitize_filename",
]
