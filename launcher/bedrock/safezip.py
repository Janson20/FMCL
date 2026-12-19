"""压缩包安全层 —— 基岩版世界与附加包导入导出共用的 ZIP 校验与解压。

所有来自用户或网络的压缩包都先经过 ``inspect_archive``：拒绝绝对路径、盘符、
``..``、符号链接与加密条目，限制条目数与解压后总大小；解压前检查磁盘剩余空间，
逐个条目流式写出并校验最终路径仍在目标目录内。取消时抛 ``ArchiveCancelled``，
安全或格式问题抛带错误码的 ``ArchiveError``，由服务层转成界面文案。
"""

from __future__ import annotations

import io
import os
import shutil
import stat
import zipfile
from pathlib import Path
from typing import Any, Callable, List, Optional, Tuple, Union

MAX_ENTRIES = 20000
PACK_MAX_BYTES = 512 * 1024 * 1024
CHUNK_SIZE = 1024 * 1024


class ArchiveError(Exception):
    """压缩包不可用：``code`` 是机器可读错误码，``detail`` 是诊断细节。"""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.code = str(code)
        self.detail = str(detail or "")


class ArchiveCancelled(Exception):
    """调用方通过 ``cancel()`` 取消了压缩包操作。"""


def _normalize_member(name: str) -> str:
    text = str(name or "").replace("\\", "/")
    if text.endswith("/"):
        text = text[:-1]
    if not text:
        return ""
    if "\x00" in text or text.startswith("/") or (len(text) >= 2 and text[1] == ":"):
        raise ArchiveError("zip_unsafe", f"unsafe zip member: {name!r}")
    parts = text.split("/")
    if any(part in ("", ".", "..") for part in parts):
        raise ArchiveError("zip_unsafe", f"unsafe zip member: {name!r}")
    return "/".join(parts)


def _zip_source(source: Any) -> zipfile.ZipFile:
    try:
        return zipfile.ZipFile(source)
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise ArchiveError("invalid_archive", str(exc)) from exc


def inspect_archive(
    source: Any, *, max_entries: int = MAX_ENTRIES, max_total_bytes: Optional[int] = None
) -> Tuple[List[Tuple[zipfile.ZipInfo, str, bool]], int]:
    """校验压缩包并返回 ``([(info, 相对路径, 是否目录)], 解压后总字节数)``。"""
    with _zip_source(source) as archive:
        infos = archive.infolist()
        if len(infos) > int(max_entries):
            raise ArchiveError("too_many_entries", f"{len(infos)} entries")
        plan: List[Tuple[zipfile.ZipInfo, str, bool]] = []
        total = 0
        for info in infos:
            if info.flag_bits & 0x1:
                raise ArchiveError("invalid_archive", "encrypted zip member")
            mode = (info.external_attr >> 16) & 0xFFFF
            if mode and stat.S_ISLNK(mode):
                raise ArchiveError("zip_unsafe", f"symlink member: {info.filename!r}")
            is_dir = bool(info.is_dir()) or str(info.filename).endswith("/")
            rel = _normalize_member(info.filename)
            if not rel:
                continue
            size = 0 if is_dir else int(info.file_size or 0)
            if size < 0:
                raise ArchiveError("invalid_archive", "negative member size")
            total += size
            if max_total_bytes is not None and total > int(max_total_bytes):
                raise ArchiveError("too_large", f"uncompressed size over {max_total_bytes} bytes")
            plan.append((info, rel, is_dir))
        return plan, total


def extract_archive(
    archive_path: Union[str, Path],
    dest_dir: Union[str, Path],
    *,
    max_entries: int = MAX_ENTRIES,
    max_total_bytes: Optional[int] = None,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> int:
    """把压缩包安全解压到 ``dest_dir``，返回解压后的总字节数。"""
    archive_file = Path(archive_path)
    plan, total = inspect_archive(archive_file, max_entries=max_entries, max_total_bytes=max_total_bytes)
    dest = Path(dest_dir)
    try:
        dest.mkdir(parents=True, exist_ok=True)
        free = int(shutil.disk_usage(dest).free)
    except OSError as exc:
        raise ArchiveError("permission_denied", str(exc)) from exc
    if free < total:
        raise ArchiveError("disk_full", f"need {total} bytes, free {free} bytes")
    dest_resolved = dest.resolve()
    current = 0
    try:
        with zipfile.ZipFile(archive_file) as archive:
            for info, rel, is_dir in plan:
                if callable(cancel) and cancel():
                    raise ArchiveCancelled()
                target = (dest / rel).resolve()
                if target != dest_resolved and dest_resolved not in target.parents:
                    raise ArchiveError("zip_unsafe", f"member escapes destination: {info.filename!r}")
                if is_dir:
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                written = 0
                with archive.open(info, "r") as src, open(target, "wb") as dst:
                    while True:
                        if callable(cancel) and cancel():
                            raise ArchiveCancelled()
                        chunk = src.read(CHUNK_SIZE)
                        if not chunk:
                            break
                        dst.write(chunk)
                        written += len(chunk)
                        current += len(chunk)
                        if callable(progress):
                            progress(current, total)
                if written != int(info.file_size or 0):
                    raise ArchiveError("invalid_archive", f"size mismatch: {info.filename!r}")
    except ArchiveError:
        raise
    except ArchiveCancelled:
        raise
    except (zipfile.BadZipFile, EOFError, RuntimeError, OSError) as exc:
        raise ArchiveError("invalid_archive", str(exc)) from exc
    if callable(progress):
        progress(total, total)
    return total


def directory_size(root: Union[str, Path]) -> int:
    """不跟随符号链接的目录字节数；读不到的条目按 0 计。"""
    total = 0
    base = Path(root)
    if base.is_file():
        try:
            return int(base.stat().st_size)
        except OSError:
            return 0
    for directory, _dirs, files in os.walk(base):
        for name in files:
            try:
                total += int(os.stat(os.path.join(directory, name), follow_symlinks=False).st_size)
            except OSError:
                continue
    return total


def zip_directory(
    source_dir: Union[str, Path],
    target: Union[str, Path],
    *,
    compress_level: int = 6,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> int:
    """把目录内容打成 ZIP：先写 ``.part`` 再改名；取消或失败清理临时文件。"""
    src = Path(source_dir)
    dst = Path(target)
    if not src.is_dir():
        raise ArchiveError("not_found", str(src))
    files: List[Tuple[Path, str]] = []
    total = 0
    for directory, _dirs, names in os.walk(src):
        for name in names:
            full = Path(directory) / name
            try:
                if full.is_symlink():
                    continue
                size = int(full.stat().st_size)
            except OSError:
                continue
            files.append((full, full.relative_to(src).as_posix()))
            total += size
    temp = dst.with_name(dst.name + ".part")
    try:
        dst.parent.mkdir(parents=True, exist_ok=True)
        current = 0
        with zipfile.ZipFile(temp, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=int(compress_level)) as archive:
            for full, rel in files:
                if callable(cancel) and cancel():
                    raise ArchiveCancelled()
                archive.write(full, rel)
                current += int(full.stat().st_size) if full.exists() else 0
                if callable(progress):
                    progress(min(current, total), total)
        os.replace(temp, dst)
        if callable(progress):
            progress(total, total)
        return total
    except ArchiveCancelled:
        _remove_quiet(temp)
        raise
    except ArchiveError:
        _remove_quiet(temp)
        raise
    except OSError as exc:
        _remove_quiet(temp)
        raise ArchiveError("permission_denied", str(exc)) from exc


def _remove_quiet(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def verify_zip(path: Union[str, Path], required_members: Tuple[str, ...] = ()) -> Tuple[bool, str]:
    """校验 ZIP 完整性：``testzip`` 无坏条目且包含必需条目。返回 ``(ok, 错误码)``。"""
    file_path = Path(path)
    if not file_path.is_file():
        return False, "not_found"
    try:
        with zipfile.ZipFile(file_path) as archive:
            bad = archive.testzip()
            if bad is not None:
                return False, "corrupt"
            names = set(archive.namelist())
            for member in required_members:
                if member not in names:
                    return False, f"missing:{member}"
        return True, ""
    except (zipfile.BadZipFile, OSError, ValueError):
        return False, "invalid_archive"


def open_zip_bytes(data: bytes) -> zipfile.ZipFile:
    return _zip_source(io.BytesIO(data))


__all__ = [
    "ArchiveCancelled",
    "ArchiveError",
    "CHUNK_SIZE",
    "MAX_ENTRIES",
    "PACK_MAX_BYTES",
    "directory_size",
    "extract_archive",
    "inspect_archive",
    "open_zip_bytes",
    "verify_zip",
    "zip_directory",
]
