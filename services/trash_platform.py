"""把文件 / 目录移入**系统**回收站的平台实现。

## 为什么单独一个模块

这段平台代码原先长在 `services/backup_manager.py`（`_send_to_trash`），只服务于
"恢复存档时把旧存档挪走"这一条路径。批次 2 引入应用内回收站后，同一个能力要供
两处使用（应用内回收站的"彻底删除"兜底、备份恢复的旧档处置），所以抽成一份实现：
**一份平台代码，两个调用方**，不在两个文件里各写一遍。

## 失败语义

平台能力不可用时返回 `False`，**不抛异常**——调用方各自决定怎么降级
（备份恢复会改成同名重命名并提示，回收站会退化成直接删除）。
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def move_to_os_trash(path: Path) -> bool:
    """把目录移入系统回收站；平台能力不可用时返回 `False`，由调用方降级。"""
    target = str(Path(path).resolve())
    try:
        if os.name == "nt":
            import ctypes
            from ctypes import wintypes

            class _SHFILEOPSTRUCTW(ctypes.Structure):
                _fields_ = [
                    ("hwnd", wintypes.HWND),
                    ("wFunc", wintypes.UINT),
                    ("pFrom", wintypes.LPCWSTR),
                    ("pTo", wintypes.LPCWSTR),
                    ("fFlags", ctypes.c_ushort),
                    ("fAnyOperationsAborted", wintypes.BOOL),
                    ("hNameMappings", ctypes.c_void_p),
                    ("lpszProgressTitle", wintypes.LPCWSTR),
                ]

            op = _SHFILEOPSTRUCTW()
            op.wFunc = 3  # FO_DELETE
            op.pFrom = target + "\0\0"
            op.fFlags = 0x40 | 0x10 | 0x4 | 0x400  # ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI
            result = ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op))
            return result == 0 and not bool(op.fAnyOperationsAborted)
        if sys.platform == "darwin":
            import json

            script = 'tell application "Finder" to delete POSIX file ' + json.dumps(target)
            return subprocess.run(["osascript", "-e", script], capture_output=True, timeout=30).returncode == 0
        return subprocess.run(["gio", "trash", target], capture_output=True, timeout=30).returncode == 0
    except Exception:  # noqa: BLE001 - 平台能力缺失一律降级，不打断调用方
        return False


def same_volume(a: Path, b: Path) -> bool:
    """两个路径是否在同一设备上（同设备时搬移是 rename，跨设备会退化成复制）。"""
    try:
        return os.stat(str(a)).st_dev == os.stat(str(b)).st_dev
    except OSError:
        return False


__all__ = ["move_to_os_trash", "same_volume"]
