# Linux 文件存储位置

本文说明 FMCL 在 Linux 上的文件位置。Linux 遵循 XDG Base Directory 规范，
运行期数据都在用户主目录下，不需要 root 权限（安装脚本写 `/opt` 与 `/usr/local/bin` 时才需要 sudo）。

---

## 1. 配置、日志与运行时目录

```mermaid
flowchart LR
    XDG["XDG_CONFIG_HOME"] --> CFG["~/.config/fmcl/config.json"]
    XDGD["XDG_DATA_HOME"] --> LOG["~/.local/share/fmcl/fmcl.log"]
    HOME["$HOME"] --> BASE["~/.fmcl 运行时数据"]
    HOME --> MC["~/.minecraft 默认游戏目录"]
```

| 内容 | 路径 |
| --- | --- |
| 配置 | `~/.config/fmcl/config.json` |
| 密钥 | `~/.fmcl/.fmcl_key` |
| 日志 | `~/.local/share/fmcl/fmcl.log` |
| 结构化日志 | `~/.fmcl/latest_structured.log` |
| 运行时数据 | `~/.fmcl/`（账号、成就、插件、备份、音乐） |
| 游戏目录 | 默认 `~/.minecraft/`，可在「设置 → 游戏目录」切换或新增 |
| 桌面入口 | `~/.local/share/applications/fmcl.desktop`（安装脚本创建） |
| 命令 | `/usr/local/bin/fmcl`（安装脚本注册） |

两个 XDG 变量都可以覆盖：`$XDG_CONFIG_HOME` 与 `$XDG_DATA_HOME`（默认 `~/.config`、
`~/.local/share`）。

### 1.1 运行时数据布局

`~/.fmcl/` 下按用途分目录：

| 路径 | 内容 |
| --- | --- |
| `accounts.json` | 账号（Token 加密） |
| `achievements.db` | 成就（SQLite WAL） |
| `plugins/` | 插件，配置与数据按插件 id 分目录 |
| `backups/` | 存档备份（可在设置中改路径） |
| `data/music/` | 歌单、播放历史、歌词与封面缓存 |
| `data/agent/skills/` | AGENT 技能 |
| `latest_structured.log` | JSONL 结构化日志 |

游戏数据始终位于**当前游戏目录**（默认 `~/.minecraft/`）：`versions/`、`mods/`、
`resourcepacks/`、`saves/`、`shaderpacks/`、`skins/` 等。

---

## 2. Windows / macOS 对照

Windows 与 macOS 优先便携模式，数据跟随程序所在目录：

| 内容 | Windows / macOS |
| --- | --- |
| 配置 | `config.json`（程序目录） |
| 日志 | `latest.log`（程序目录） |
| 游戏数据 | `<程序目录>/.minecraft/` 或官方启动器目录 |
| 回退目录 | Windows `%LOCALAPPDATA%\FMCL`；macOS `~/Library/Application Support/FMCL` |

程序目录不可写时自动回退，并把已有数据复制到回退目录，原目录保留。

---

## 3. 首次运行

所有目录在首次启动时自动创建。只需先装好 Qt 运行库与 Python 环境（源码运行时）：

```bash
# Debian / Ubuntu
sudo apt install python3-venv libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0

# Fedora
sudo dnf install python3 mesa-libGL libxkbcommon xcb-util-cursor
```

发行包用户用安装脚本即可，脚本会处理系统依赖、Qt 与桌面入口。

---

## 4. 已知限制

| 限制 | 说明 |
| --- | --- |
| 全局热键 | 依赖 `keyboard` 库，通常需要 root 才能在任意窗口生效；其他音乐与监控功能不受影响 |
| 基岩版 / 陶瓦联机 | 仅 Windows，Linux 上不显示对应入口 |
| 自动更新 | 仅 Windows；Linux 用安装脚本、tarball 或源码更新 |
| 不要用 sudo 启动 GUI | 配置、日志与游戏数据会变成 root 所有，后续普通用户无法读写 |

---

## 5. 相关文档

- [XDG Base Directory 规范](https://specifications.freedesktop.org/basedir-spec/latest/)
- [配置说明](CONFIGURATION.md)
- [使用指南](USAGE.md)
- [README](../README.md)
