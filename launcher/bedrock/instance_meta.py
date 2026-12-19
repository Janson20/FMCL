"""基岩版实例 sidecar —— 实例级启动参数与游玩统计（``fmcl_instance.json``）。

文件放在实例安装目录根下，随实例目录一起移动 / 进回收站；不修改 BedrockBoot 的
``config/BedrockBoot2/config.json``。读取容错（文件缺失或损坏按默认值），写入用
临时文件加原子替换；启动参数校验与生效参数拼接在这里统一处理。
"""

from __future__ import annotations

import json
import os
import secrets
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

from logzero import logger

META_FILE = "fmcl_instance.json"
SCHEMA = 1
MAX_ARGS_LENGTH = 2000
EDITOR_URI = "minecraft://creator/?Editor=true"


def meta_path(instance_dir: Any) -> Path:
    return Path(str(instance_dir)) / META_FILE


def default_meta() -> Dict[str, Any]:
    return {
        "schema": SCHEMA,
        "launch": {"args": "", "editorMode": False},
        "play": {"totalSeconds": 0, "sessions": 0, "firstLaunchedAt": "", "lastLaunchedAt": "", "lastExitCode": None},
    }


def _as_int(value: Any, default: int = 0) -> int:
    if isinstance(value, bool):
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def normalize_meta(raw: Any) -> Dict[str, Any]:
    """把任意读入值规整成当前 schema；缺字段 / 类型错误用默认值。"""
    result = default_meta()
    if not isinstance(raw, dict):
        return result
    launch = raw.get("launch") if isinstance(raw.get("launch"), dict) else {}
    args = launch.get("args")
    if isinstance(args, str):
        result["launch"]["args"] = args.replace("\x00", "").replace("\r", "").replace("\n", "").strip()
    result["launch"]["editorMode"] = bool(launch.get("editorMode", False))
    play = raw.get("play") if isinstance(raw.get("play"), dict) else {}
    result["play"]["totalSeconds"] = max(0, _as_int(play.get("totalSeconds"), 0))
    result["play"]["sessions"] = max(0, _as_int(play.get("sessions"), 0))
    for key in ("firstLaunchedAt", "lastLaunchedAt"):
        value = play.get(key)
        result["play"][key] = value if isinstance(value, str) else ""
    exit_code = play.get("lastExitCode")
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        result["play"]["lastExitCode"] = None
    else:
        result["play"]["lastExitCode"] = int(exit_code)
    return result


def read_meta(instance_dir: Any) -> Dict[str, Any]:
    """读取 sidecar；不存在 / 损坏 / 权限不足都返回默认值并记警告。"""
    path = meta_path(instance_dir)
    if not path.is_file():
        return default_meta()
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as exc:
        logger.warning("读取基岩版实例 sidecar 失败 %s: %s", path, exc)
        return default_meta()
    return normalize_meta(raw)


def write_meta(instance_dir: Any, meta: Dict[str, Any]) -> Dict[str, Any]:
    """原子写回 sidecar；返回 ``{"ok", "meta"}`` 或 ``{"ok": False, "error"}``。"""
    folder = Path(str(instance_dir))
    normalized = normalize_meta(meta)
    path = folder / META_FILE
    temp = folder / f"{META_FILE}.tmp-{secrets.token_hex(4)}"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        temp.write_text(json.dumps(normalized, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temp, path)
        return {"ok": True, "meta": normalized}
    except OSError as exc:
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        logger.warning("写入基岩版实例 sidecar 失败 %s: %s", path, exc)
        return {"ok": False, "error": "permission_denied", "detail": str(exc)}


def validate_launch_args(text: Any) -> Tuple[str, str]:
    """清理并校验自定义启动参数，返回 ``(清理后的参数, 错误码)``。"""
    cleaned = str(text or "").replace("\x00", "").replace("\r", "").replace("\n", "").strip()
    if len(cleaned) > MAX_ARGS_LENGTH:
        return cleaned, "args_too_long"
    return cleaned, ""


def effective_args(meta: Dict[str, Any]) -> str:
    """编辑模式开启时在自定义参数前拼接 creator editor URI。"""
    launch = meta.get("launch") if isinstance(meta.get("launch"), dict) else {}
    args = str(launch.get("args", "") or "").strip()
    if bool(launch.get("editorMode", False)):
        return f"{EDITOR_URI} {args}".strip() if args else EDITOR_URI
    return args


def save_launch_settings(instance_dir: Any, editor_mode: Any, args: Any) -> Dict[str, Any]:
    """保存实例的编辑模式与自定义启动参数。"""
    cleaned, error = validate_launch_args(args)
    if error:
        return {"ok": False, "error": error}
    meta = read_meta(instance_dir)
    meta["launch"]["args"] = cleaned
    meta["launch"]["editorMode"] = bool(editor_mode)
    return write_meta(instance_dir, meta)


def _iso_utc(epoch: float) -> str:
    try:
        return datetime.fromtimestamp(float(epoch), timezone.utc).isoformat(timespec="seconds")
    except (OverflowError, OSError, ValueError):
        return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record_session(
    instance_dir: Any, started_epoch: float, ended_epoch: float, exit_code: Optional[int] = None
) -> Dict[str, Any]:
    """结算一次游玩：重新读 sidecar 后合并统计并写回（保留期间改过的启动参数）。"""
    meta = read_meta(instance_dir)
    duration = max(0, int(round(float(ended_epoch) - float(started_epoch))))
    play = meta["play"]
    play["totalSeconds"] = int(play.get("totalSeconds", 0)) + duration
    play["sessions"] = int(play.get("sessions", 0)) + 1
    started_text = _iso_utc(started_epoch)
    if not play.get("firstLaunchedAt"):
        play["firstLaunchedAt"] = started_text
    play["lastLaunchedAt"] = _iso_utc(ended_epoch)
    if isinstance(exit_code, int) and not isinstance(exit_code, bool):
        play["lastExitCode"] = int(exit_code)
    else:
        play["lastExitCode"] = None
    return write_meta(instance_dir, meta)


__all__ = [
    "EDITOR_URI",
    "MAX_ARGS_LENGTH",
    "META_FILE",
    "SCHEMA",
    "default_meta",
    "effective_args",
    "meta_path",
    "normalize_meta",
    "read_meta",
    "record_session",
    "save_launch_settings",
    "validate_launch_args",
    "write_meta",
]
