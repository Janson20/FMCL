"""配置文件管理模块"""

import os
import platform
import uuid
from pathlib import Path
from typing import Any, Dict, Optional

import logzero
from logzero import logger

from secure_storage import decrypt_token, encrypt_token, set_key_dir

# 高性能 JSON 解析：orjson 比 stdlib json 快 3-10 倍
try:
    import orjson as _json_mod

    def _json_loads(data: bytes | str):
        return _json_mod.loads(data)

    def _json_dumps(obj, indent: int = 2, ensure_ascii: bool = False) -> str:
        # orjson.dumps 返回 bytes，需解码
        opts = _json_mod.OPT_INDENT_2 if indent == 2 else 0
        if not ensure_ascii:
            opts |= _json_mod.OPT_NON_STR_KEYS
        return _json_mod.dumps(obj, option=opts).decode("utf-8")

except ImportError:
    import json as _json_mod  # type: ignore[no-redef]

    def _json_loads(data: bytes | str):
        if isinstance(data, bytes):
            data = data.decode("utf-8")
        return _json_mod.loads(data)

    def _json_dumps(obj, indent: int = 2, ensure_ascii: bool = False) -> str:
        return _json_mod.dumps(obj, indent=indent, ensure_ascii=ensure_ascii)


def _is_writable_dir(path: Path) -> bool:
    """检测目录是否可写（通过创建临时探针文件测试）

    Args:
        path: 待检测目录

    Returns:
        目录存在且可写返回 True，否则返回 False
    """
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / f".fmcl_write_probe_{os.getpid()}"
        probe.write_bytes(b"ok")
        try:
            probe.unlink()
        except Exception:
            pass
        return True
    except (PermissionError, OSError):
        return False


def _get_user_data_dir() -> Path:
    """获取用户可写的数据目录（cwd 不可写时的回退位置）

    Windows: %LOCALAPPDATA%\\FMCL
    macOS:   ~/Library/Application Support/FMCL
    Linux:   ~/.fmcl（与常规路径一致）
    """
    system = platform.system().lower()
    if system == "windows":
        local_appdata = os.environ.get("LOCALAPPDATA")
        if local_appdata:
            return Path(local_appdata) / "FMCL"
        return Path.home() / "AppData" / "Local" / "FMCL"
    if system == "darwin":
        return Path.home() / "Library" / "Application Support" / "FMCL"
    return Path.home() / ".fmcl"


# 回退模式下需要迁移的用户数据项（密钥文件优先，保证 config.json 解密可用）
_MIGRATABLE_ITEMS = [
    ".fmcl_key",
    ".fmcl_salt",
    "config.json",
    "accounts.json",
    "achievements.db",
    "latest.log",
    "latest_structured.log",
    ".minecraft",
    "themes",
    "plugins",
    "backups",
    "logs",
    "authlib-injector",
]


def _migrate_user_data_if_needed(src: Path, dst: Path) -> bool:
    """将旧目录中的 FMCL 数据复制迁移到新目录（仅复制，不删除原目录）

    触发条件：回退模式首次启动，新目录尚无 FMCL 数据，且旧目录存在
    config.json 或 .minecraft。旧目录（如 Program Files）对普通用户
    通常不可写，因此只读复制并保留原目录。

    Args:
        src: 旧数据目录（通常是不可写的 cwd）
        dst: 新数据目录（用户可写）

    Returns:
        是否发生了迁移
    """
    if src == dst or not src.exists():
        return False
    if not (src / "config.json").exists() and not (src / ".minecraft").exists():
        return False
    if dst.exists() and (dst / "config.json").exists():
        return False

    import shutil

    dst.mkdir(parents=True, exist_ok=True)
    migrated: list = []
    for item in _MIGRATABLE_ITEMS:
        s = src / item
        d = dst / item
        if not s.exists() or d.exists():
            continue
        try:
            if s.is_dir():
                shutil.copytree(s, d)
            else:
                shutil.copy2(s, d)
            migrated.append(item)
        except Exception as e:
            # 复制失败（如部分文件无读权限）时清理残留，下次启动重试
            shutil.rmtree(d, ignore_errors=True)
            logger.warning(f"迁移数据失败 ({item}): {e}")
    if migrated:
        logger.info(f"已将旧数据从 {src} 迁移到 {dst}: {', '.join(migrated)}")
    return bool(migrated)


# ─── 多 .minecraft 目录 ──────────────────────────────────────
#
# 数据模型（只持久化用户添加的部分与"当前选中项"）：
#   * 内置目录由 base_dir 与平台规则**每次启动现算**，不写进 config.json ——
#     程序移动到别的目录后，内置目录会自动跟着走，不会留下一份过期路径；
#   * 自定义目录必须由用户命名，不可重命名/删除内置目录；
#   * "当前目录"由 id 指向，真正给全仓使用的仍是 config.minecraft_dir
#     （切换时同步更新，所有旧代码无需感知多目录）。

#: 目录种类（持久化值，改名等于改数据格式）
GAME_DIR_KIND_INSTALL = "install"
GAME_DIR_KIND_OFFICIAL = "official"
GAME_DIR_KIND_CUSTOM = "custom"

#: 两个内置目录的稳定 id（自定义目录用 custom-<hex>）
GAME_DIR_ID_INSTALL = "builtin-install"
GAME_DIR_ID_OFFICIAL = "builtin-official"

#: 自定义目录名称的最大字符数（服务层校验，防止列表被一行超长文本撑坏）
GAME_DIR_NAME_MAX = 64

#: 内置目录的显示名 i18n 键（自定义目录直接使用用户输入的名字）
GAME_DIR_BUILTIN_NAME_KEYS = {
    GAME_DIR_KIND_INSTALL: "game_dir_builtin_install",
    GAME_DIR_KIND_OFFICIAL: "game_dir_builtin_official",
}


def get_official_minecraft_dir() -> Path:
    """官方启动器的 .minecraft 目录（与 Mojang 启动器保持一致）。

    * Windows: %APPDATA%\\.minecraft（注意是 Roaming，不是 Local）
    * macOS:   ~/Library/Application Support/minecraft
    * Linux:   ~/.minecraft
    """
    system = platform.system().lower()
    if system == "windows":
        appdata = os.environ.get("APPDATA")
        base = Path(appdata) if appdata else Path.home() / "AppData" / "Roaming"
        return base / ".minecraft"
    if system == "darwin":
        return Path.home() / "Library" / "Application Support" / "minecraft"
    return Path.home() / ".minecraft"


def normalize_game_dir_path(path: Any) -> Path:
    """把用户输入/配置里的路径归一成绝对路径（不要求存在）。

    支持 ~ 与环境变量：用户在 QML 里手打 %APPDATA% 或 ~/mc 都应当能用。
    """
    text = os.path.expandvars(os.path.expanduser(str(path or "").strip()))
    return Path(os.path.abspath(text))


def _game_dir_path_key(path: Any) -> str:
    """目录去重键：Windows 大小写不敏感，其他平台保持原样。"""
    text = os.path.normpath(str(normalize_game_dir_path(path)))
    return os.path.normcase(text)


def _get_platform_paths():
    """
    根据操作系统返回平台特定的路径配置

    Returns:
        dict: {
            'base_dir': 基础目录（Windows/macOS: 可写的当前目录, 否则用户数据目录;
                        Linux: ~/.fmcl）,
            'minecraft_dir': Minecraft 目录,
            'log_file': 日志文件路径,
            'config_file': 配置文件路径,
            'used_fallback': 是否回退到了用户数据目录（cwd 不可写）
        }
    """
    system = platform.system().lower()

    if system == "linux":
        # Linux: 遵循 XDG Base Directory 规范
        home = Path.home()
        xdg_config_home = Path(os.environ.get("XDG_CONFIG_HOME", home / ".config"))
        xdg_data_home = Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share"))

        # 配置文件: ~/.config/fmcl/config.json
        config_dir = xdg_config_home / "fmcl"
        config_file = config_dir / "config.json"

        # 日志文件: ~/.local/share/fmcl/fmcl.log
        log_dir = xdg_data_home / "fmcl"
        log_file = log_dir / "fmcl.log"

        # Minecraft 目录: ~/.minecraft
        minecraft_dir = home / ".minecraft"

        # 基础目录: ~/.fmcl (用于其他运行时文件)
        base_dir = home / ".fmcl"

        return {
            "base_dir": base_dir,
            "minecraft_dir": minecraft_dir,
            "log_file": log_file,
            "config_file": config_file,
            "used_fallback": False,
        }
    else:
        # Windows/macOS: 优先使用当前工作目录（便携模式，数据跟随 exe）。
        # 当 cwd 不可写时（如安装到 Program Files），回退到用户可写目录，
        # 否则启动器必须管理员运行才能创建数据目录（issue #10）。
        cwd = Path.cwd()
        used_fallback = not _is_writable_dir(cwd)
        base_dir = _get_user_data_dir() if used_fallback else cwd
        return {
            "base_dir": base_dir,
            "minecraft_dir": base_dir / ".minecraft",
            "log_file": base_dir / "latest.log",
            "config_file": base_dir / "config.json",
            "used_fallback": used_fallback,
        }


class Config:
    """启动器配置类"""

    # 默认配置
    DEFAULT_MIRROR_ENABLED = True
    DEFAULT_MINIMIZE_ON_GAME_LAUNCH = False
    DEFAULT_AUTO_CHECK_UPDATE = True
    DEFAULT_PLAYER_NAME = "Steve"
    DEFAULT_LANGUAGE = "zh_CN"

    # 配置错误回调（由 UI 层注册，用于显示错误弹窗）
    _error_callback: Any = None

    def __init__(self, base_dir: Optional[str] = None):
        """
        初始化配置

        Args:
            base_dir: 基础目录,默认为根据平台自动检测
        """
        # 获取平台特定路径
        platform_paths = _get_platform_paths()

        # 如果手动指定了 base_dir，则覆盖自动检测的路径（仅非 Linux 平台有效）
        if base_dir is not None and platform.system().lower() != "linux":
            self.base_dir = Path(base_dir)
            self.minecraft_dir = self.base_dir / ".minecraft"
            self.log_file = self.base_dir / "latest.log"
            self.config_file = self.base_dir / "config.json"
        else:
            self.base_dir = platform_paths["base_dir"]
            self.minecraft_dir = platform_paths["minecraft_dir"]
            self.log_file = platform_paths["log_file"]
            self.config_file = platform_paths["config_file"]

        # 旧数据迁移：cwd 不可写回退到用户数据目录时，
        # 将原 cwd 中已有的 FMCL 数据复制到新目录（仅首次运行）
        if base_dir is None and platform_paths.get("used_fallback"):
            _migrate_user_data_if_needed(Path.cwd(), self.base_dir)

        # 设置密钥存储目录
        set_key_dir(self.base_dir)

        # ── 多 .minecraft 目录 ──
        # 自定义目录由用户添加并命名；内置目录由 base_dir / 平台规则现算，不落盘。
        # 这些字段必须在 _load_config() 之前初始化：配置读取只填数据，不做解析。
        self.custom_game_dirs: list = []
        #: 旧配置没有这个键时按平台给默认值（Windows/macOS 保持旧的"程序目录"行为，
        #: Linux 旧版用的就是 ~/.minecraft，因此默认选官方目录）。
        self.current_game_dir_id: str = (
            GAME_DIR_ID_OFFICIAL if platform.system().lower() == "linux" else GAME_DIR_ID_INSTALL
        )
        #: 每个游戏目录各自记住"最近启动的版本"（切目录时首页不会串版本）
        self._last_launched_versions: Dict[str, str] = {}
        self._legacy_last_launched_version: str = ""

        # 下载配置
        self.download_threads = 4
        self.chunk_size = 8192

        # 镜像源配置
        self.mirror_enabled = self.DEFAULT_MIRROR_ENABLED

        # 启动行为配置
        self.minimize_on_game_launch = self.DEFAULT_MINIMIZE_ON_GAME_LAUNCH

        # 更新配置
        self.auto_check_update = self.DEFAULT_AUTO_CHECK_UPDATE

        # 玩家配置
        self.player_name = self.DEFAULT_PLAYER_NAME
        self.skin_path: Optional[str] = None

        # 日志配置
        self.log_level = logzero.INFO

        # 净读 AI Token
        self.jdz_token: Optional[str] = None

        # 净读 AI 用户名（加密存储，禁止修改）
        self._jdz_username: Optional[str] = None

        # 净读 AI 用户信息缓存（内存缓存，不持久化）
        self._jdz_user_info: Optional[dict] = None

        # AI 隐私同意
        self.ai_privacy_consent: bool = False

        # 使用条款同意（Minecraft EULA + 净读协议）
        self.terms_consent: bool = False

        # 基岩版 MCAPPX 条款同意（首次下载基岩版时确认）
        self.bedrock_terms_accepted: bool = False

        # 基岩版 GDK 闭源认证组件下载同意（首次使用认证注入时确认）
        self.bedrock_components_consented: bool = False

        # 基岩版数据根用户选择：release / preview -> GDK Users 下的用户目录名
        self.bedrock_data_users: Dict[str, str] = {}

        # 基岩版世界备份（与 Java 版 backup_auto_* 独立）
        self.bedrock_backup_auto_launch: bool = False
        self.bedrock_backup_auto_exit: bool = False
        self.bedrock_backup_max_per_world: int = 5

        # 语言设置
        self.language: str = self.DEFAULT_LANGUAGE

        #: 用户**是否已经选过**界面语言（QML 版首次启动会问一次）。
        #: 与 `language` 分开是必须的：`language` 有默认值（zh_CN），光看它分不出
        #: "从没选过"和"选了中文"。迁移规则见 `_load()`：老配置里只要有 `language` 键，
        #: 就视为已选过（否则所有老用户升级后都会被问一次，而他们的语言本来就是对的）。
        self.language_chosen: bool = False

        # 主题设置
        self.theme_name: str = "default"
        self.accent_color: Optional[str] = None
        self.dynamic_version_theme: bool = False

        # Java 运行时配置
        self.java_mode: str = "auto"
        self.java_custom_path: Optional[str] = None

        # 备份配置
        self.backup_dir: Optional[str] = None
        self.backup_compress_level: int = 6
        self.backup_max_per_world: int = 10
        self.backup_restore_mode: str = "rename"
        self.backup_auto_launch: bool = False
        self.backup_auto_exit: bool = False

        # MultiMC 整合包配置
        self.mmc_configurations: Dict[str, dict] = {}

        # 账号系统配置
        self.accounts_file: Optional[str] = None
        self.current_account_id: Optional[str] = None

        # 旧配置迁移标记
        self._account_migration_done: bool = False

        # 音乐播放器状态
        self.music_state: dict = {}

        # 悬浮窗几何（阶段 2 任务 2.15 新增，**唯一**的位置存储，不新造第二份）：
        #   {"monitor": {"x": .., "y": .., "width": .., "height": .., "opacity": ..}, "lyric": {...}, ...}
        # 坐标一律是**逻辑像素**（QML `Window.x/y` 的坐标系），物理像素只用于与
        # Win32 的窗口矩形/光标换算，永不落盘（阶段 0 第 12.4 节的双重语义）。
        self.overlay_geometry: dict = {}

        # 网易云音乐百度百科原唱兜底（算法无法判定原唱时，异步查询百度百科回填）
        self.music_baike_original_enabled: bool = True

        # 网易云音乐登录 Cookie（加密存储，用于 VIP 歌曲播放与 VIP 歌词）
        self.wy_cookie: Optional[str] = None

        # 从配置文件加载
        self._load_config()
        self._init_game_dirs()

    @property
    def jdz_username(self) -> Optional[str]:
        return self._jdz_username

    @jdz_username.setter
    def jdz_username(self, value: Optional[str]) -> None:
        self._jdz_username = value

    @property
    def jdz_user_info(self) -> Optional[dict]:
        return self._jdz_user_info

    @jdz_user_info.setter
    def jdz_user_info(self, value: Optional[dict]) -> None:
        self._jdz_user_info = value

    # ─── 多 .minecraft 目录 ──────────────────────────────────

    @staticmethod
    def _default_game_dir_id() -> str:
        """没有已保存选择时的默认目录 id（保持各平台旧行为）。"""
        if platform.system().lower() == "linux":
            return GAME_DIR_ID_OFFICIAL
        return GAME_DIR_ID_INSTALL

    def _builtin_game_dirs(self) -> list:
        """两个内置目录（每次现算，不落盘）。"""
        return [
            {
                "id": GAME_DIR_ID_INSTALL,
                "kind": GAME_DIR_KIND_INSTALL,
                "name": "",
                "path": str(self.base_dir / ".minecraft"),
            },
            {
                "id": GAME_DIR_ID_OFFICIAL,
                "kind": GAME_DIR_KIND_OFFICIAL,
                "name": "",
                "path": str(get_official_minecraft_dir()),
            },
        ]

    def _sanitize_custom_game_dirs(self, raw: Any) -> list:
        """把 config.json 里的自定义目录清洗成内部结构。

        坏数据（缺 id/name/path、路径重复、id 与内置目录冲突）一律跳过或补 id，
        不让一份手工改坏的配置把启动流程拖垮。
        """
        if not isinstance(raw, (list, tuple)):
            return []
        seen_ids = {GAME_DIR_ID_INSTALL, GAME_DIR_ID_OFFICIAL}
        seen_paths = {_game_dir_path_key(item["path"]) for item in self._builtin_game_dirs()}
        result: list = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or "").strip()[:GAME_DIR_NAME_MAX]
            path_text = str(item.get("path") or "").strip()
            if not name or not path_text or "\x00" in path_text:
                continue
            try:
                path = normalize_game_dir_path(path_text)
            except (OSError, ValueError):
                continue
            path_key = _game_dir_path_key(path)
            if path_key in seen_paths:
                continue
            dir_id = str(item.get("id") or "").strip()
            if not dir_id or dir_id in seen_ids:
                dir_id = f"custom-{uuid.uuid4().hex}"
            seen_ids.add(dir_id)
            seen_paths.add(path_key)
            result.append({"id": dir_id, "kind": GAME_DIR_KIND_CUSTOM, "name": name, "path": str(path)})
        return result

    def _init_game_dirs(self) -> None:
        """在配置读完之后解析目录列表与当前目录。

        顺序很重要：_load_config() 只负责把原始数据塞进 custom_game_dirs /
        current_game_dir_id，这里才做归一化并同步 minecraft_dir。
        """
        self.custom_game_dirs = self._sanitize_custom_game_dirs(self.custom_game_dirs)
        known_ids = {item["id"] for item in self._builtin_game_dirs()}
        known_ids.update(item["id"] for item in self.custom_game_dirs)
        if self.current_game_dir_id not in known_ids:
            logger.warning("配置里的当前游戏目录 %r 不可用，回退到默认目录", self.current_game_dir_id)
            self.current_game_dir_id = self._default_game_dir_id()
        self.minecraft_dir = Path(self.current_game_dir()["path"])
        if self._legacy_last_launched_version and not self._last_launched_versions:
            self._last_launched_versions[self.current_game_dir_id] = self._legacy_last_launched_version
        self._legacy_last_launched_version = ""

    def all_game_dirs(self) -> list:
        """内置 + 自定义目录的只读快照（供界面/服务列举）。

        每项含 id/kind/name/path/active/exists；内置目录的 name 为空串，
        显示名走 GAME_DIR_BUILTIN_NAME_KEYS 的 i18n 键。
        """
        result: list = []
        for entry in self._builtin_game_dirs() + [dict(item) for item in self.custom_game_dirs]:
            item = dict(entry)
            item["active"] = item["id"] == self.current_game_dir_id
            try:
                item["exists"] = Path(item["path"]).is_dir()
            except (OSError, ValueError):
                item["exists"] = False
            result.append(item)
        return result

    def find_game_dir(self, dir_id: str) -> Optional[dict]:
        """按 id 找目录（返回副本；找不到返回 None）。"""
        wanted = str(dir_id or "").strip()
        if not wanted:
            return None
        for entry in self._builtin_game_dirs() + [dict(item) for item in self.custom_game_dirs]:
            if entry["id"] == wanted:
                item = dict(entry)
                item["active"] = item["id"] == self.current_game_dir_id
                return item
        return None

    def current_game_dir(self) -> dict:
        """当前选中的目录（永远返回一项；配置异常时回退默认目录）。"""
        for entry in self._builtin_game_dirs() + [dict(item) for item in self.custom_game_dirs]:
            if entry["id"] == self.current_game_dir_id:
                return dict(entry)
        fallback_id = self._default_game_dir_id()
        for entry in self._builtin_game_dirs():
            if entry["id"] == fallback_id:
                return dict(entry)
        return dict(self._builtin_game_dirs()[0])

    def set_current_game_dir(self, dir_id: str) -> dict:
        """切换当前目录并同步 minecraft_dir（不负责落盘，由调用方决定）。"""
        target = self.find_game_dir(dir_id)
        if target is None:
            raise KeyError(f"未知的游戏目录 id: {dir_id!r}")
        self.current_game_dir_id = target["id"]
        self.minecraft_dir = Path(target["path"])
        logger.info("当前游戏目录已切换为 %s (%s)", target.get("name") or target["id"], self.minecraft_dir)
        return target

    def add_custom_game_dir(self, name: str, path: Any) -> dict:
        """添加一个自定义目录（调用方负责名称/路径的业务校验与落盘）。"""
        clean_name = str(name or "").strip()
        path_text = str(path or "").strip()
        if not clean_name:
            raise ValueError("name_required")
        if len(clean_name) > GAME_DIR_NAME_MAX:
            raise ValueError("name_too_long")
        if not path_text:
            raise ValueError("path_required")
        normalized = normalize_game_dir_path(path_text)
        path_key = _game_dir_path_key(normalized)
        for entry in self._builtin_game_dirs() + [dict(item) for item in self.custom_game_dirs]:
            if _game_dir_path_key(entry["path"]) == path_key:
                raise ValueError("path_duplicate")
        item = {
            "id": f"custom-{uuid.uuid4().hex}",
            "kind": GAME_DIR_KIND_CUSTOM,
            "name": clean_name,
            "path": str(normalized),
        }
        self.custom_game_dirs.append(item)
        return dict(item)

    def rename_custom_game_dir(self, dir_id: str, name: str) -> dict:
        """重命名自定义目录（内置目录不可改名）。"""
        clean_name = str(name or "").strip()
        if not clean_name:
            raise ValueError("name_required")
        if len(clean_name) > GAME_DIR_NAME_MAX:
            raise ValueError("name_too_long")
        for item in self.custom_game_dirs:
            if item["id"] == str(dir_id or "").strip():
                item["name"] = clean_name
                return dict(item)
        raise KeyError(f"自定义游戏目录不存在或不可重命名: {dir_id!r}")

    def remove_custom_game_dir(self, dir_id: str) -> str:
        """移除自定义目录（只移除列表项，磁盘文件不动）。

        Returns:
            移除后实际选中的目录 id（移除的正好是当前目录时会切回默认目录）。
        """
        wanted = str(dir_id or "").strip()
        if wanted not in {item["id"] for item in self.custom_game_dirs}:
            raise KeyError(f"自定义游戏目录不存在或不可删除: {dir_id!r}")
        self.custom_game_dirs = [item for item in self.custom_game_dirs if item["id"] != wanted]
        self._last_launched_versions.pop(wanted, None)
        if self.current_game_dir_id == wanted:
            self.set_current_game_dir(self._default_game_dir_id())
        return self.current_game_dir_id

    # ─── 最近启动版本（按目录隔离）───────────────────────────

    @property
    def last_launched_version(self) -> str:
        """当前游戏目录下最近启动成功的版本 id。

        以前这个字段是全局的：切换目录后首页会显示另一个目录里的版本，
        点启动必然失败。现在按目录保存，旧配置里的全局值在首次启动时迁到当前目录。
        """
        return self._last_launched_versions.get(self.current_game_dir_id, "")

    @last_launched_version.setter
    def last_launched_version(self, value: Optional[str]) -> None:
        text = str(value or "").strip()
        if text:
            self._last_launched_versions[self.current_game_dir_id] = text
        else:
            self._last_launched_versions.pop(self.current_game_dir_id, None)

    @classmethod
    def set_error_callback(cls, callback):
        """设置配置错误回调（由 UI 层注册，用于显示错误弹窗）

        Args:
            callback: 接受 (title: str, message: str) 的回调函数
        """
        cls._error_callback = callback

    @classmethod
    def _notify_error(cls, title: str, message: str):
        """通知配置错误"""
        if cls._error_callback:
            try:
                cls._error_callback(title, message)
            except Exception:
                pass

    def _load_config(self) -> None:
        """从配置文件加载配置"""
        if not self.config_file.exists():
            return

        try:
            with open(self.config_file, "rb") as f:
                data = _json_loads(f.read())

            if "mirror_enabled" in data:
                self.mirror_enabled = data["mirror_enabled"]
            if "download_threads" in data:
                self.download_threads = data["download_threads"]
            if "minimize_on_game_launch" in data:
                self.minimize_on_game_launch = data["minimize_on_game_launch"]
            if "auto_check_update" in data:
                self.auto_check_update = data["auto_check_update"]
            if "player_name" in data:
                self.player_name = data["player_name"]
            if "skin_path" in data:
                self.skin_path = data["skin_path"]
            if "jdz_token" in data:
                stored = data["jdz_token"]
                if stored:
                    self.jdz_token = decrypt_token(stored)
                else:
                    self.jdz_token = None
            if "jdz_username" in data:
                stored = data["jdz_username"]
                if stored:
                    self._jdz_username = decrypt_token(stored)
                else:
                    self._jdz_username = None
            if "backup_dir" in data:
                self.backup_dir = data["backup_dir"]
            if "backup_compress_level" in data:
                self.backup_compress_level = data["backup_compress_level"]
            if "backup_max_per_world" in data:
                self.backup_max_per_world = data["backup_max_per_world"]
            if "backup_restore_mode" in data:
                self.backup_restore_mode = data["backup_restore_mode"]
            if "backup_auto_launch" in data:
                self.backup_auto_launch = data["backup_auto_launch"]
            if "backup_auto_exit" in data:
                self.backup_auto_exit = data["backup_auto_exit"]
            if "language" in data:
                self.language = data["language"]
                # 迁移：老配置（没有 `language_chosen` 键）里出现过 `language` ⇒ 视为已选过。
                # 显式写了 `language_chosen` 的以它为准（新配置两条都会有）。
                if "language_chosen" not in data:
                    self.language_chosen = True
            if "language_chosen" in data:
                self.language_chosen = bool(data["language_chosen"])
            if "theme_name" in data:
                self.theme_name = data["theme_name"]
            if "accent_color" in data:
                self.accent_color = data["accent_color"]
            if "dynamic_version_theme" in data:
                self.dynamic_version_theme = data["dynamic_version_theme"]
            if "java_mode" in data:
                self.java_mode = data["java_mode"]
            if "java_custom_path" in data:
                self.java_custom_path = data["java_custom_path"]
            if "ai_privacy_consent" in data:
                self.ai_privacy_consent = data["ai_privacy_consent"]
            if "terms_consent" in data:
                self.terms_consent = data["terms_consent"]
            if "bedrock_terms_accepted" in data:
                self.bedrock_terms_accepted = data["bedrock_terms_accepted"]
            if "bedrock_components_consented" in data:
                self.bedrock_components_consented = data["bedrock_components_consented"]
            if "bedrock_data_users" in data and isinstance(data["bedrock_data_users"], dict):
                self.bedrock_data_users = {
                    str(key): str(value)
                    for key, value in data["bedrock_data_users"].items()
                    if str(key).strip() and str(value).strip()
                }
            if "bedrock_backup_auto_launch" in data:
                self.bedrock_backup_auto_launch = bool(data["bedrock_backup_auto_launch"])
            if "bedrock_backup_auto_exit" in data:
                self.bedrock_backup_auto_exit = bool(data["bedrock_backup_auto_exit"])
            if "bedrock_backup_max_per_world" in data:
                try:
                    self.bedrock_backup_max_per_world = int(data["bedrock_backup_max_per_world"])
                except (TypeError, ValueError):
                    self.bedrock_backup_max_per_world = 5
            if "accounts_file" in data:
                self.accounts_file = data["accounts_file"]
            if "current_account_id" in data:
                self.current_account_id = data["current_account_id"]
            if "account_migration_done" in data:
                self._account_migration_done = data["account_migration_done"]
            if "music_state" in data:
                self.music_state = data["music_state"]
            if "overlay_geometry" in data:
                # 坏值（非 dict）由读取方 `app/bridges/overlay_bridge.py` 容错，
                # 这里原样搬过来，不在配置层做业务判定
                self.overlay_geometry = data["overlay_geometry"]
            if "music_baike_original_enabled" in data:
                self.music_baike_original_enabled = bool(data["music_baike_original_enabled"])
            if "wy_cookie" in data:
                stored = data["wy_cookie"]
                if stored:
                    self.wy_cookie = decrypt_token(stored)
                else:
                    self.wy_cookie = None
            # ── 多 .minecraft 目录 ──
            if "custom_game_dirs" in data:
                self.custom_game_dirs = data["custom_game_dirs"]
            if "current_game_dir_id" in data:
                self.current_game_dir_id = str(data["current_game_dir_id"] or "").strip()
            if "last_launched_versions" in data and isinstance(data["last_launched_versions"], dict):
                self._last_launched_versions = {
                    str(key): str(value)
                    for key, value in data["last_launched_versions"].items()
                    if str(key).strip() and str(value).strip()
                }
            #: 旧版本只记了一个全局的"最近使用版本"；先留着，等目录解析完再迁到当前目录
            if "last_launched_version" in data:
                self._legacy_last_launched_version = str(data["last_launched_version"] or "").strip()

            logger.info(
                f"配置已加载: 镜像源={'启用' if self.mirror_enabled else '禁用'}, 启动后最小化={'启用' if self.minimize_on_game_launch else '禁用'}, 自动检查更新={'启用' if self.auto_check_update else '禁用'}, 玩家名={self.player_name}, 语言={self.language}"
            )

        except Exception as e:
            logger.error(f"加载配置文件失败: {e}")
            Config._notify_error("配置加载失败", f"配置文件可能已损坏，已恢复默认设置:\n{e}")

    def save_config(self) -> None:
        """保存配置到文件（使用原子写入防止文件损坏）"""
        import tempfile

        try:
            data = {
                "mirror_enabled": self.mirror_enabled,
                "download_threads": self.download_threads,
                "minimize_on_game_launch": self.minimize_on_game_launch,
                "auto_check_update": self.auto_check_update,
                "player_name": self.player_name,
                "skin_path": self.skin_path,
                "jdz_token": encrypt_token(self.jdz_token) if self.jdz_token else None,
                "jdz_username": encrypt_token(self._jdz_username) if self._jdz_username else None,
                "language": self.language,
                "language_chosen": self.language_chosen,
                "theme_name": self.theme_name,
                "accent_color": self.accent_color,
                "dynamic_version_theme": self.dynamic_version_theme,
                "ai_privacy_consent": self.ai_privacy_consent,
                "terms_consent": self.terms_consent,
                "bedrock_terms_accepted": self.bedrock_terms_accepted,
                "bedrock_components_consented": self.bedrock_components_consented,
                "bedrock_data_users": dict(self.bedrock_data_users),
                "bedrock_backup_auto_launch": self.bedrock_backup_auto_launch,
                "bedrock_backup_auto_exit": self.bedrock_backup_auto_exit,
                "bedrock_backup_max_per_world": self.bedrock_backup_max_per_world,
                "backup_dir": self.backup_dir,
                "backup_compress_level": self.backup_compress_level,
                "backup_max_per_world": self.backup_max_per_world,
                "backup_restore_mode": self.backup_restore_mode,
                "backup_auto_launch": self.backup_auto_launch,
                "backup_auto_exit": self.backup_auto_exit,
                "java_mode": self.java_mode,
                "java_custom_path": self.java_custom_path,
                "accounts_file": self.accounts_file,
                "current_account_id": self.current_account_id,
                "account_migration_done": self._account_migration_done,
                "music_state": self.music_state,
                "overlay_geometry": self.overlay_geometry,
                "music_baike_original_enabled": self.music_baike_original_enabled,
                "wy_cookie": encrypt_token(self.wy_cookie) if self.wy_cookie else None,
                "custom_game_dirs": [
                    {"id": item["id"], "name": item["name"], "path": item["path"]} for item in self.custom_game_dirs
                ],
                "current_game_dir_id": self.current_game_dir_id,
                "last_launched_versions": dict(self._last_launched_versions),
            }
            content = _json_dumps(data, indent=2, ensure_ascii=False)
            # 原子写入：先写临时文件，再重命名，防止写入过程中崩溃导致配置文件损坏
            fd, tmp_path = tempfile.mkstemp(dir=str(self.config_file.parent), suffix=".tmp")
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as f:
                    f.write(content)
                os.replace(tmp_path, str(self.config_file))
            except Exception:
                try:
                    os.unlink(tmp_path)
                except Exception:
                    pass
                raise
            logger.info("配置已保存")
        except Exception as e:
            logger.error(f"保存配置文件失败: {e}")
            Config._notify_error("配置保存失败", f"无法保存配置文件:\n{e}")

    def ensure_directories(self) -> None:
        """确保必要的目录存在（失败时记录日志并重新抛出）。

        自定义游戏目录**不会**在这里被凭空创建：它可能是移动硬盘/网络盘，
        离线时 mkdir 会安静地造出一个空目录，比直接报"目录不存在"更难排查。
        内置目录不受影响（安装目录与官方目录本来就该由启动器负责创建）。
        """
        targets = [self.base_dir, self.config_file.parent, self.log_file.parent]
        active = self.current_game_dir()
        if active.get("kind") != GAME_DIR_KIND_CUSTOM or self.minecraft_dir.exists():
            targets.insert(0, self.minecraft_dir)
        else:
            logger.warning("自定义游戏目录不存在，跳过创建: %s", self.minecraft_dir)
        for d in targets:
            try:
                d.mkdir(parents=True, exist_ok=True)
            except (PermissionError, OSError) as e:
                logger.error(f"创建目录失败: {d}: {e}")
                Config._notify_error("目录创建失败", f"无法创建目录:\n{d}\n\n请检查磁盘空间与目录权限。\n错误: {e}")
                raise

    def get_versions_dir(self) -> Path:
        """获取版本目录路径"""
        return self.minecraft_dir / "versions"

    def get_mmc_config_path(self, version_id: str) -> Path:
        """获取 MultiMC 整合包配置文件的路径

        Args:
            version_id: 版本 ID

        Returns:
            mmc_config.json 的完整路径
        """
        return self.get_versions_dir() / version_id / "mmc_config.json"

    def save_mmc_config(self, version_id: str, config_data: dict) -> None:
        """保存 MultiMC 整合包配置到版本目录

        Args:
            version_id: 版本 ID
            config_data: 配置字典（ModpackConfiguration.to_dict() 的输出）
        """
        import json

        config_path = self.get_mmc_config_path(version_id)
        try:
            config_path.parent.mkdir(parents=True, exist_ok=True)
            with open(config_path, "w", encoding="utf-8") as f:
                json.dump(config_data, f, ensure_ascii=False, indent=2)
        except Exception as e:
            logger.error(f"保存 MultiMC 配置失败 ({version_id}): {e}")
            Config._notify_error("配置保存失败", f"无法保存整合包配置:\n{e}")
        self.mmc_configurations[version_id] = config_data
        logger.info(f"MultiMC 配置已保存: {version_id}")

    def load_mmc_config(self, version_id: str) -> Optional[dict]:
        """加载 MultiMC 整合包配置

        Args:
            version_id: 版本 ID

        Returns:
            配置字典或 None
        """
        import json

        config_path = self.get_mmc_config_path(version_id)
        if not config_path.is_file():
            return None
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            logger.warning(f"加载 MultiMC 配置失败 {version_id}: {e}")
            return None

    def migrate_accounts(self) -> bool:
        """旧配置自动迁移：将旧 player_name 迁移为离线账号"""
        from launcher.account import AccountType, create_offline_account, get_account_system, init_account_system

        account_system = init_account_system(self.base_dir)

        if self._account_migration_done:
            return False

        existing = account_system.get_accounts_by_type(AccountType.OFFLINE)
        if existing:
            self._account_migration_done = True
            self.save_config()
            return False

        old_name = self.player_name
        if old_name and old_name != "Steve":
            logger.info(f"\u6b63\u5728\u5c06\u65e7\u914d\u7f6e\u8fc1\u79fb\u4e3a\u8d26\u53f7: {old_name}")
            account = create_offline_account(old_name)
            account_system.add_account(account)
            account_system.set_current_account(account.id)
        elif not account_system.accounts:
            default_account = create_offline_account("Steve")
            account_system.add_account(default_account)
            account_system.set_current_account(default_account.id)

        self._account_migration_done = True
        self.save_config()
        logger.info("\u65e7\u914d\u7f6e\u8fc1\u79fb\u5b8c\u6210")
        return True

    def __repr__(self) -> str:
        return f"Config(base_dir={self.base_dir}, minecraft_dir={self.minecraft_dir}, mirror={'ON' if self.mirror_enabled else 'OFF'}, minimize={'ON' if self.minimize_on_game_launch else 'OFF'}, auto_update={'ON' if self.auto_check_update else 'OFF'})"


# 全局配置实例
config = Config()
