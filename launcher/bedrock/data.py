"""基岩版数据根 —— 按构建类型与版本类型解析游戏自己的 com.mojang 目录。

数据根与 FMCL 的实例安装目录（``<minecraft_dir>/bedrock_versions/<名称>``）无关：
GDK 在 ``%APPDATA%`` 下，UWP 在 ``%LOCALAPPDATA%\\Packages`` 下；同一构建、同一版本
类型的实例共用一份数据。本模块只做路径计算与存在性判断，不创建目录、不缓存结果，
也不读写任何配置文件。候选路径集中在这里维护。
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Tuple, Union

from logzero import logger

GDK_RELEASE_DIR = "Minecraft Bedrock"
GDK_PREVIEW_DIR = "Minecraft Bedrock Preview"
UWP_RELEASE_FAMILY = "Microsoft.MinecraftUWP_8wekyb3d8bbwe"
UWP_PREVIEW_FAMILY = "Microsoft.MinecraftWindowsBeta_8wekyb3d8bbwe"

GAME_TYPES = ("release", "preview", "beta")


@dataclass(frozen=True)
class DataRoot:
    """一个解析完成的数据根；``available`` 只由 ``com.mojang`` 目录是否存在决定。"""

    build_type: str
    game_type: str
    user: str
    root: Path
    available: bool
    users: Tuple[str, ...] = ()


@dataclass(frozen=True)
class ContentPaths:
    """数据根下的内容目录约定（目录可以尚不存在）。"""

    worlds: Path
    resource_packs: Path
    behavior_packs: Path
    skin_packs: Path
    world_templates: Path
    minecraftpe: Path
    servers_file: Path


def _env_value(env: Optional[Mapping[str, str]], key: str) -> str:
    source: Mapping[str, str] = env if env is not None else os.environ
    return str(source.get(key, "") or "").strip()


def normalize_build_type(value: Any) -> str:
    """规范构建类型；不认识的缺省按 UWP 处理并记警告。"""
    text = str(value or "").strip().upper()
    if text in ("GDK", "UWP"):
        return text
    if text:
        logger.warning("未知的基岩版构建类型 %r，按 UWP 处理", value)
    return "UWP"


def normalize_game_type(value: Any) -> str:
    """规范版本类型（release / preview / beta），未知缺省按 release。"""
    text = str(value or "").strip().lower()
    if text in GAME_TYPES:
        return text
    return "release"


def config_key(game_type: str) -> str:
    """配置 ``bedrock_data_users`` 使用的键：beta 与 preview 共用 preview 数据根。"""
    return "release" if normalize_game_type(game_type) == "release" else "preview"


def _is_preview(game_type: str) -> bool:
    return normalize_game_type(game_type) != "release"


def _gdk_base(game_type: str, env: Optional[Mapping[str, str]]) -> Path:
    appdata = _env_value(env, "APPDATA")
    roam = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
    return roam / (GDK_PREVIEW_DIR if _is_preview(game_type) else GDK_RELEASE_DIR)


def _uwp_package_dir(game_type: str, env: Optional[Mapping[str, str]]) -> Path:
    local = _env_value(env, "LOCALAPPDATA")
    base = Path(local) if local else Path.home() / "AppData" / "Local"
    family = UWP_PREVIEW_FAMILY if _is_preview(game_type) else UWP_RELEASE_FAMILY
    return base / "Packages" / family


def list_users(users_root: Path) -> List[str]:
    """列出 GDK 的 ``Users`` 目录名，最近修改的排前面；读不到的条目跳过。"""
    try:
        entries = [entry for entry in Path(users_root).iterdir() if entry.is_dir()]
    except OSError:
        return []

    def _mtime(path: Path) -> int:
        try:
            return int(path.stat().st_mtime_ns)
        except OSError:
            return 0

    entries.sort(key=lambda item: (-_mtime(item), item.name.lower()))
    return [item.name for item in entries]


def resolve_root(
    info: Mapping[str, Any], preferred_user: str = "", *, env: Optional[Mapping[str, str]] = None
) -> DataRoot:
    """按实例字典里的 ``build_type`` / ``game_type`` 解析数据根。"""
    build_type = normalize_build_type(info.get("build_type") or info.get("buildType"))
    game_type = normalize_game_type(info.get("game_type") or info.get("gameType"))
    if build_type == "UWP":
        root = _uwp_package_dir(game_type, env) / "LocalState" / "games" / "com.mojang"
        return DataRoot(build_type, game_type, "Shared", root, root.is_dir(), ())

    users_root = _gdk_base(game_type, env) / "Users"
    users = list_users(users_root)
    wanted = str(preferred_user or "").strip()
    if wanted and wanted in users:
        user = wanted
    elif users:
        user = users[0]
    else:
        user = ""
    root = users_root / user / "games" / "com.mojang" if user else users_root
    return DataRoot(build_type, game_type, user, root, bool(user) and root.is_dir(), tuple(users))


def content_paths(root: Union[DataRoot, Path]) -> ContentPaths:
    """由数据根得到约定的内容目录。"""
    base = root.root if isinstance(root, DataRoot) else Path(root)
    minecraftpe = base / "minecraftpe"
    return ContentPaths(
        worlds=base / "minecraftWorlds",
        resource_packs=base / "resource_packs",
        behavior_packs=base / "behavior_packs",
        skin_packs=base / "skin_packs",
        world_templates=base / "world_templates",
        minecraftpe=minecraftpe,
        servers_file=minecraftpe / "external_servers.txt",
    )


__all__ = [
    "ContentPaths",
    "DataRoot",
    "config_key",
    "content_paths",
    "list_users",
    "normalize_build_type",
    "normalize_game_type",
    "resolve_root",
]
