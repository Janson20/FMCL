"""基岩版版本兼容匹配 —— CurseForge 标签与实例版本的宽松比较。"""

from __future__ import annotations

from typing import Any, Iterable


def version_prefix(value: Any) -> tuple:
    """取版本号前两段数字，如 `1.21.120.21` -> `("1", "21")`。"""
    text = str(value or "").strip()
    if not text:
        return ()
    parts = [part.strip() for part in text.replace(",", ".").split(".") if part.strip().isdigit()]
    return tuple(parts[:2])


def is_compatible(game_versions: Iterable[Any], game_version: Any) -> bool:
    """任一游戏版本标签与实例版本前两段一致即视为宽松匹配；实例版本为空不限制。"""
    prefix = version_prefix(game_version)
    if not prefix:
        return True
    tags = [str(item or "").strip() for item in (game_versions or []) if str(item or "").strip()]
    return any(version_prefix(tag) == prefix for tag in tags)


__all__ = ["is_compatible", "version_prefix"]
