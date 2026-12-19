<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/logo-dark.png">
    <img src="docs/assets/logo.png" width="128" alt="FMCL Logo">
  </picture>
</p>

<h1 align="center">FMCL - Fusion Minecraft Launcher</h1>

<p align="center"><strong>用 Qt Quick（QML）写的 Minecraft 桌面启动器</strong>。版本安装与启动、模组与整合包、开服与 P2P 联机、存档备份、音乐播放、成就、工具箱与 AI 助手，都在同一个窗口里完成。</p>

<p align="center">
  <a href="https://github.com/Janson20/FMCL/releases"><img src="https://img.shields.io/github/v/release/Janson20/FMCL?include_prereleases&amp;sort=semver" alt="GitHub Release"></a>
  <a href="https://github.com/Janson20/FMCL/blob/main/LICENSE"><img src="https://img.shields.io/github/license/Janson20/FMCL?color=blue" alt="License"></a>
  <a href="https://github.com/Janson20/FMCL/blob/main/pyproject.toml"><img src="https://img.shields.io/badge/Python-3.10--3.11-blue?logo=python&amp;logoColor=white" alt="Python"></a>
  <a href="#环境要求"><img src="https://img.shields.io/badge/platform-Windows%20%7C%20Linux-lightgrey" alt="Platform"></a>
  <a href="https://github.com/Janson20/FMCL/releases"><img src="https://img.shields.io/github/downloads/Janson20/FMCL/total?color=orange" alt="Downloads"></a>
  <a href="https://github.com/Janson20/FMCL/stargazers"><img src="https://img.shields.io/github/stars/Janson20/FMCL?style=social" alt="Stars"></a>
</p>

<p align="center">稳定版 · 最新版本与发布包见 <a href="https://github.com/Janson20/FMCL/releases">Releases</a> · 界面由 QML 自绘 · 命令行模式保留在 <code>main.py</code></p>

<div align="center">

[功能特点](#功能特点) · [界面结构](#界面结构) · [环境要求](#环境要求) · [安装](#安装) · [快速开始](#快速开始) · [项目结构](#项目结构) · [文档](#文档索引) · [常见问题](#常见问题) · [参与贡献](#参与贡献) · [许可证](#许可证)

</div>

---

## 这是什么

FMCL（Fusion Minecraft Launcher）是面向 Windows 与 Linux 桌面的 Minecraft 启动器，用 Python 处理业务逻辑、用 QML 构建界面，两者通过 `app/bridges/` 的上下文属性连接。

它把日常开服、玩整合包和折腾模组时散落在多个工具里的操作收进一个窗口：装版本、装加载器、逛 Modrinth 与 CurseForge、开服、联机、备份存档、听歌、看成就、问 AI。数据默认跟随程序目录（便携模式），也可以指向任意多个 `.minecraft` 目录。

界面按 12 个一级领域组织，分成「游戏 / 资源与联机 / 工具与扩展」三组；第三方插件页面单独归入「插件」组。

---

## 功能特点

### 版本与启动

- 原版与 8 种模组加载器一键安装：Forge、Fabric、NeoForge、Quilt、LiteLoader、LegacyFabric、Cleanroom、OptiFine；版本列表识别 9 种加载器（额外含只做检测的 LabyMod）。
- 版本列表支持搜索、排序（名称 / 原版版本 / 加载器）、重命名、文件校验、打开目录与删除；实例信息直接读 `versions/<实例名>/<实例名>.json`，不靠文件夹名猜版本。
- 删除可逆：实例、模组、资源包、光影、服务端模组与基岩版版本先进回收站（保留 30 天），可在「设置 → 存储」恢复、彻底删除或清空；同名恢复可选改名或覆盖。
- 启动前体检：缺库、实例 JSON 损坏、没有可用 Java 这类确定起不来的情况，点启动时先给检查表，可一键修复或仍然启动；崩溃弹窗另有「禁用最近模组 / 重试启动 / 打开实例目录 / 去设置 Java / 校验文件」五个下一步动作。
- Java 运行时自动扫描并按游戏版本匹配；BMCLAPI 国内镜像一键切换，覆盖版本清单、游戏资源、库文件与加载器安装器。
- 启动异常诊断：退出码、崩溃报告、JVM 崩溃日志与游戏日志；按「致命 → 主要 → 堆栈 → 次要」四阶段判定 38 类已知原因（Java 版本、内存、显卡驱动、Forge/Fabric 安装、OptiFine 冲突、模组点名、缺失依赖与重复模组等），并从崩溃报告/加载器日志里定位疑似模组；缺失前置可一键跳到资源搜索安装，也可导出 ZIP、上传 LogShare.CN 或让 AI 分析。
- 多 `.minecraft` 目录：默认内置程序安装目录与官方启动器目录，还可添加任意命名目录；顶栏切换后版本、资源、存档、服务器与基岩版列表一起跟随，每个目录各自记住最近启动的版本。

### 资源与整合包

- 模组、资源包、地图、光影四类资源统一管理：模组卡片读取 jar 内图标与元数据，支持拖拽安装、启停、批量更新与复制到剪贴板。
- Modrinth + CurseForge 双源在线浏览；详情页可选版本、预览并递归安装 `required` 依赖，未配置 CurseForge API Key 时自动只走 Modrinth。
- 六种客户端整合包来源：Modrinth `.mrpack`、MultiMC/Prism、CurseForge、HMCL、MCBBS 与通用压缩包；`.mrpack` 还支持直接开服。
- 自定义实例名会生成该实例自己的版本 JSON，装完即可启动，也能直接进入资源管理。

### 服务器与联机

- 服务器安装、启动、停止、控制台、每服独立内存与端口防冲突；`server.properties` 按 7 类 49 项可视化编辑，保存只写改动过的键。
- 控制台按服务器隔离日志，显示在线玩家与每 2 秒一次的内存采样；服务器意外退出时任意页面都会弹出退出质量确认。
- 服务器模组与资源包独立管理，可导出清单、检查更新、剔除纯客户端模组。
- 陶瓦联机（仅 Windows）：基于 EasyTier 虚拟组网做 P2P 穿透，支持创建/加入大厅、成员列表、延迟显示与局域网世界扫描。

### 存档备份

- 自动扫描全局与各版本隔离目录下的存档；手动/自动备份、校验、恢复、导出 ZIP 与删除。
- 压缩等级 1 / 3 / 6 / 9，每存档保留 5 / 10 / 20 / 30 / 50 / 不限，恢复时旧存档可重命名、覆盖或移入回收站。
- 备份前检查磁盘空间，恢复前校验 ZIP 完整性；索引使用 `index.json`，兼容旧版索引。

### 音乐

- 本地音乐扫描（MP3 / FLAC / OGG / WAV / M4A / AAC）与六个在线音源：网易云、QQ、酷我、酷狗、咪咕五个主音源，B 站作为跨源兜底。
- 播放队列、顺序/循环/随机模式、播放历史、音量均衡（-14 LUFS 归一）、歌单与网易云远程歌单、逐行歌词与桌面歌词。
- 播放失败时自动跨源找同曲，并用时长 ±15 秒校验排除翻唱与伴奏；B 站风控会弹出验证窗口并在完成后自动重试。
- Windows 集成 SMTC 系统媒体控制，全局热键覆盖播放、切歌、音量与静音。

### 工具箱、成就与个性化

- 9 个实用工具：清理游戏垃圾、端口检测（含 MC Server List Ping）、Hash 计算、坐标转换、今日人品、冷知识、知识问答、多线程下载、相关网站目录。
- 性能监控悬浮窗（CPU / 内存 / GPU，全局热键 `Ctrl+Shift+M`），以及 47 项成就、9 大分类与云存档同步。
- 5 套主题、自定义强调色与版本动态主题；界面颜色只来自主题变量，不使用渐变。
- 四种界面语言：简体中文、English、繁體中文、日本語，切换即时生效。

### AGENT 与语音

- 三栏对话界面，Markdown 渲染、思考块折叠、SSE 流式输出与工具调用卡片。
- 四类提供商：净读、OpenAI、Anthropic 与自定义 OpenAI 兼容端点；33 个工具，每个工具可设 allow / ask / deny 三级权限。
- 高危命令、文件写/改/删都要二次确认，文件改动先预览 diff；Skills 以 `data/agent/skills/{name}/SKILL.md` 注入系统上下文。
- SenseVoice-Small 离线语音输入，自带标点与数字转换，DirectML / CPU 自适应。

### 基岩版（仅 Windows）

- 支持 UWP（AppX 注册）与 GDK（XVD 解压后裸启动）两种构建，版本库来自 McAppx 多源回退。
- 微软设备码登录、多线程断点续传与 MD5 校验；环境检测覆盖开发者模式、Gaming Services、VC++ 运行库与 GameInput。
- 实例卡片「管理内容」进入内容工作台：查看与管理世界、资源包、行为包、皮肤包和世界模板，支持 `.mcworld` / `.mcpack` / `.mcaddon` / `.mctemplate` 导入、导出、按世界启停附加包，删除先进入回收站；同构建、同版本类型的实例共用游戏数据目录。
- 世界备份与还原（手动或启动前 / 退出后自动、按份数清理自动备份、校验、导出 `.mcworld`）；服务器列表维护与 RakNet 延迟探测；每个实例独立保存启动参数、编辑模式与游玩统计。
- 多微软账户管理：设备码添加账户、查看 Xbox Gamertag 资料、切换启动账户、重新登录与删除；可选择跟随系统 Xbox 身份，或指定 FMCL 账户在 GDK 版中强制认证注入启动（UWP 始终使用系统身份）。账户文件整体加密，令牌不进入界面与日志。
- 在线内容与更新：通过 CurseForge 基岩版（gameId 78022）浏览、搜索、分类筛选、分页与详情，下载并安装附加包（带进度、取消与 SHA1 校验）；在线安装的附加包记录来源，可检查更新并事务替换，同步世界启用版本号，失败自动回滚。
- 需要 Windows 10 19041 及以上；GDK 版首次使用会引导安装 .NET 10 SDK；在线资源功能需要配置 `CURSEFORGE_API_KEY`。

### 插件与更新

- 插件以 `.fmpl` 分发（ZIP + `plugin.json`），支持本地安装与在线市场、热加载、三级风险权限、20+ 钩子点和 UI API v2。
- 插件异常被隔离，更新失败自动回滚；每个插件有独立的 `data/` 与 `configs/` 目录。
- Windows 支持从 GitHub Release 自动更新；Linux 与 macOS 通过安装脚本、tarball 或源码更新。

> 完整交互、边界与平台限制见 [docs/FEATURES.md](docs/FEATURES.md)。

---

## 界面结构

```mermaid
flowchart TB
    App["FMCL 主窗口"] --> Bar["顶栏：面包屑 / 搜索 / 公告 / 设置"]
    App --> Nav["一级导航（分组）"]
    App --> Page["页面栈：12 个领域页面"]
    App --> Status["状态栏：任务进度与操作结果"]

    Nav --> G1["游戏"]
    Nav --> G2["资源与联机"]
    Nav --> G3["工具与扩展"]
    Nav --> G4["插件"]

    G1 --> P1["首页 / 已安装版本 / 已安装基岩版"]
    G2 --> P2["资源浏览 / 服务器 / 陶瓦联机 / 存档"]
    G3 --> P3["音乐 / 工具 / 成就总览 / AGENT / 设置"]
    G4 --> P4["第三方插件页面（ui_api 2）"]

    Page --> P1
    Page --> P2
    Page --> P3
    Page --> P4
```

页面以导航栈切换，支持面包屑返回与 `fmcl://` 深链；基岩版与陶瓦联机在非 Windows 平台不出现在导航里。

---

## 环境要求

| 依赖 | 说明 |
| --- | --- |
| Python 3.10–3.11 | 运行启动器；`pyproject.toml` 锁定 `>=3.10,<3.12` |
| Java 8+ | 运行 Minecraft；启动器自动扫描系统 Java，并按游戏版本匹配所需版本 |
| Qt 6 运行库 / 构建工具（Linux 源码构建） | C++ 编译器、cmake、ninja、OpenGL/XCB 头文件与 Qt 6.7.3 SDK；`scripts/install.sh` 会自动安装 |

发行包平台支持：

| 平台 | 状态 |
| --- | --- |
| Windows x64 | 提供 NSIS 安装包，功能完整 |
| Linux x86_64 | 提供 tarball 与一键安装脚本 |
| macOS | 只支持从源码运行，暂不提供 `.dmg` |
| Windows 32 位 | QML 版不提供（PySide6 无 win32 轮子）；请到 Releases 下载仍提供 win32 产物的旧版安装包，数据目录一致 |

---

## 安装

### 方式一：下载发行包（推荐）

前往 [Releases](https://github.com/Janson20/FMCL/releases) 下载：

| 平台 | 文件 | 说明 |
| --- | --- | --- |
| Windows x64 | `FMCL-Setup-<版本>.exe` | NSIS 安装包，内置 7-Zip 与 .NET 10 SDK，按当前用户安装，无需管理员权限 |
| Windows x64（精简） | `FMCL-Setup-<版本>-without-dotnetsdk.exe` | 体积更小；GDK 版首次使用时可另行引导安装 .NET 10 SDK |
| Linux x86_64 | `FMCL-<版本>-linux-x86_64.tar.gz` | 目录产物（`FMCL/FMCL` + `_internal/`），可配合安装脚本使用 |

安装包默认装到 `%LOCALAPPDATA%\Programs\FMCL`；卸载只删程序文件，保留 `config.json`、`.minecraft`、账号、歌单与成就等用户数据。

> **数据目录**：启动器优先使用自身所在目录（便携模式）。若目录不可写（如手动放进 `C:\Program Files`），会自动回退到用户数据目录（Windows：`%LOCALAPPDATA%\FMCL`，macOS：`~/Library/Application Support/FMCL`）并迁移已有数据。

### 方式二：Linux 一键安装

```bash
curl -fsSL https://raw.githubusercontent.com/Janson20/FMCL/main/scripts/install.sh | bash
```

脚本会安装系统依赖、安装 uv、取得源码、`uv sync`、拉取第三方源码、用 aqtinstall 安装 Qt 6.7.3 SDK、编译 FluentUI 插件、用 PyInstaller 构建 `dist/FMCL`，最后装到 `<安装目录>/runtime` 并注册 `fmcl` 命令。支持 Debian / Ubuntu / Fedora / RHEL / CentOS / Arch / openSUSE。

```bash
# 自定义安装目录
curl -fsSL https://raw.githubusercontent.com/Janson20/FMCL/main/scripts/install.sh | bash -s -- ~/.local/share/fmcl

# 直接安装 Release 产出的 tarball（不编译）
bash scripts/install.sh /opt/fmcl --version <版本>
bash scripts/install.sh /opt/fmcl --tarball ./FMCL-<版本>-linux-x86_64.tar.gz
```

### 方式三：从源码运行

依赖统一由 [uv](https://docs.astral.sh/uv/) 管理（`pyproject.toml` + `uv.lock`），不要用 `pip` 直接装进 `.venv`，否则锁文件与实际环境会漂移。

```bash
git clone https://github.com/Janson20/FMCL.git
cd FMCL
uv sync
uv run python main.py
```

Windows 也可以用虚拟环境里的解释器直接运行：`.\.venv\Scripts\python.exe main.py`。

Linux 首次运行前安装 Qt 运行库（Debian/Ubuntu）：

```bash
sudo apt install python3-venv libegl1 libgl1 libxkbcommon-x11-0 libxcb-cursor0
```

> `ui` 依赖组（PySide6 6.7.3）已写进 `[tool.uv] default-groups`，`uv sync` / `uv run` 会一并安装，也不会把它卸掉。
> Linux 配置文件在 `~/.config/fmcl/config.json`，日志在 `~/.local/share/fmcl/fmcl.log`；全局热键在非 root 用户下不可用。

---

## 快速开始

### 1. 选择游戏目录

顶栏右侧的目录选择器可在「程序安装目录」「官方启动器目录」与自定义目录之间切换；新增目录在「设置 → 游戏目录」中完成。

### 2. 安装一个版本

1. 左侧导航进入「已安装版本」，点「安装新版本」。
2. 手动输入版本 ID（如 `1.20.4`），或从「正式版 / 测试版」列表点选回填（每页 20 条）。
3. 按需选择模组加载器：Forge / Fabric / NeoForge / Quilt / LiteLoader / LegacyFabric / Cleanroom / OptiFine。
4. 点「安装版本」，进度卡显示下载与安装状态，可随时取消。

### 3. 启动游戏

1. 回到「游戏」页，在「最近使用版本」卡片点「启动游戏」；或进入「已安装版本」选择实例后启动。
2. 运行中可点「强制结束游戏」；退出后会依据退出码与新生成的崩溃报告决定是否弹出诊断。

### 4. 常用操作

| 想做 | 入口 |
| --- | --- |
| 安装模组 / 资源 | 「已安装版本」→ 选中实例 → 「模组」或「资源管理」；也可从「资源浏览」在线查找 |
| 安装整合包 | 「已安装版本」→「安装新版本」→「安装整合包」，支持 `.mrpack`、MultiMC、CurseForge、HMCL、MCBBS 与通用压缩包 |
| 开服 | 「服务器」→「安装服务器」；或从「整合包开服」用 `.mrpack` 创建服务器 |
| 编辑服务器配置 | 服务器列表行或详情页的配置按钮，按 7 类可视化编辑 `server.properties` |
| 备份存档 | 「存档」→ 选择存档 → 创建 / 恢复 / 校验 / 导出 / 删除备份 |
| 联机 | 「陶瓦联机」→ 创建或加入大厅（仅 Windows） |
| 听歌 / 用工具 / 看成就 / 问 AI | 左侧导航对应领域 |

### 5. 命令行模式

```bash
# AGENT 单次指令
uv run python main.py --agent "帮我安装最新版"

# 交互式 AGENT
uv run python main.py -A

# 净读账号登录
uv run python main.py login -name <用户名>
```

---

## 项目结构

> **分层约定**：`界面 → app（服务定位 / 任务调度 / UI 端口 / 事件总线） → services（业务逻辑，零界面依赖） → launcher 与根模块`。
> `services/` 里不允许出现 `tkinter` / `customtkinter` / `PySide6` / `ui.*` 的导入，由 `python scripts/check_services_purity.py` 在 CI 中固化。

```mermaid
flowchart TB
    QML["qml/ 界面：壳层 / 页面 / 组件 / 浮层"] --> BR["app/bridges/ QML 适配：属性 / 信号 / 命令"]
    BR --> APP["app/ AppContext / TaskRunner / EventBus / UIPort / 启动时序"]
    APP --> SVC["services/ 业务服务（零界面依赖）"]
    SVC --> CORE["launcher / fusion_music / plugin_manager / 根级核心模块"]
```

| 目录 | 职责 |
| --- | --- |
| `main.py` / `main_qml.py` | 程序入口（日志、CLI、界面分发）与 QML 装配 |
| `qml/` | QML 界面：`shell/` 壳层、`pages/` 领域页面、`components/` 自研组件、`overlays/` 独立窗口 |
| `app/` | 应用层：服务定位、后台任务、UI 端口、事件总线、启动控制器 |
| `app/bridges/` | QML 上下文属性与 Qt 信号适配，桥接层不复制业务规则 |
| `services/` | 版本、安装、资源、服务器、备份、音乐、主题、i18n、监控、崩溃诊断、工具、联机、成就等域服务 |
| `launcher/` | Minecraft 安装、启动、服务器、整合包与文件校验 |
| `fusion_music/` | 音乐子系统：播放核心、6 个音源、歌单、歌词与凭据处理 |
| `plugin_manager/` | 插件清单、权限、钩子、加载、安装与市场 |
| `ui/` | 共享数据：`locales/` 四语言与 `static/` 静态资源 |
| `scripts/` | 构建、发布、安装脚本与分层、i18n、QML 规则静态检查器 |
| `tests/` | 单元、接口、QML 冒烟与视觉回归测试 |
| `docs/` | 用户与开发者文档 |

完整的模块边界、启动链路与数据流见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

## 开发

```bash
uv sync                       # 按 uv.lock 安装全部依赖（含 dev 与 ui 组）
uv run pytest -q              # 默认批（pytest-xdist 并行）；慢测单独串行：uv run pytest -q -m slow -n0
uv run make lint              # flake8 + mypy
make check                    # 检查环境与依赖
make build                    # PyInstaller 构建 QML 目录产物 dist/FMCL/（在 uv 环境中用 uv run make build）
```

> `make` 目标调用虚拟环境里的 `python` / `pyinstaller`，用 `uv run make lint` 这类写法可以确保用的是锁文件环境。

新增依赖用 `uv add`（开发期用 `uv add --group dev`），会同时更新 `pyproject.toml` 与 `uv.lock`。Git hooks 由 Husky + Commitlint 提供：`npm install && npm run prepare`。

> QML 产物有个不入库的构建前置：`third_party/` 下自编译的 FluentUI 模块。缺失时 `build.spec` 会直接报错并打印补救命令，不会产出没有界面的包。Windows 与 Linux 的补齐命令见 [docs/SETUP.md](docs/SETUP.md)。

### 发布流程

1. 更新版本号：`pyproject.toml`、`package.json` 与 `updater.py` 的 `CURRENT_VERSION`；也可运行 `make release VERSION=x.y.z`。
2. 提交：`git commit -m "chore: release vX.Y.Z"`。
3. 打标签并推送：`git tag vX.Y.Z && git push origin main --tags`。

GitHub Actions 在 tag 推送时构建 Windows x64 安装包与 Linux x86_64 tarball 并创建 Release；手动触发 `workflow_dispatch` 只上传 Actions artifacts，不创建 Release。

---

## 文档索引

| 文档 | 内容 |
| --- | --- |
| [docs/FEATURES.md](docs/FEATURES.md) | 完整功能列表：交互细节、边界与平台限制 |
| [docs/USAGE.md](docs/USAGE.md) | 按任务组织的界面使用指南 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 分层、启动链路、模块边界与技术栈 |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | 配置文件位置、全部配置项与运行时目录 |
| [docs/SETUP.md](docs/SETUP.md) | 本地开发、构建前置与发布流程 |
| [docs/PLUGIN_DEV.md](docs/PLUGIN_DEV.md) | 插件清单、生命周期、权限、钩子与 UI API v2 |
| [docs/LINUX_FILE_LOCATIONS.md](docs/LINUX_FILE_LOCATIONS.md) | Linux 下的 XDG 路径与数据布局 |
| [docs/BUILD_FIXES.md](docs/BUILD_FIXES.md) | 构建与打包问题排查 |
| [docs/TROUBLESHOOTING.md](docs/TROUBLESHOOTING.md) | 构建、运行时、联机、音乐与插件问题排查 |
| [CONTRIBUTING.md](CONTRIBUTING.md) | 开发准备、代码规范与提交约定 |

---

## 常见问题

### 安装包被 Windows Defender 报毒

PyInstaller 产物没有数字签名时容易被启发式规则误判。请把安装包或安装目录加入排除项；若确认来源可信，可在 Windows 安全中心提交误报。

### 启动后没有界面

先看 `latest.log` 末尾是否有 QML 加载错误或 Qt 平台插件错误。Linux 确认已安装 XCB/OpenGL 运行库并处于图形会话；需要排查平台插件时可临时设置 `QT_QPA_PLATFORM=xcb`，或用 `QT_DEBUG_PLUGINS=1` 查看缺失插件。

### 找不到 Java / 游戏起不来

启动器会自动扫描系统 Java 并按游戏版本匹配；扫描结果不对时可在「设置 → Java」切换到自定义路径。Java 8 不支持参数文件，启动器会自动回退为直接命令行启动。

### macOS 有安装包吗

暂不提供 `.dmg`。macOS 用户请按「方式三：从源码运行」操作，首次运行如被 Gatekeeper 拦截，执行 `xattr -cr FMCL.app` 移除隔离属性。

### 32 位 Windows 能用吗

QML 版只提供 64 位产物（PySide6 没有 win32 轮子）。32 位系统请到 Releases 下载仍提供 win32 产物的旧版安装包，数据目录与新版一致。

### 开镜像后下载还是慢

部分资源站点的速度不受 BMCLAPI 影响。可关闭「国内镜像」切回 Mojang 官方源重试，或调整下载线程数；日志里能看到具体失败的 URL。

### 重装会删掉存档和账号吗

不会。安装器卸载只删除程序文件与快捷方式，`config.json`、`.minecraft`、`accounts.json`、歌单与成就数据都会保留。

### Linux 全局热键没反应

全局热键依赖 `keyboard` 库，非 root 用户下可能不可用；音乐与性能监控的其他功能不受影响。

### 插件安全吗

插件运行在启动器进程内，因此按风险分级授权：低风险一次性确认、中风险可撤销、高风险每次弹窗。只从可信来源安装 `.fmpl`，并在授权前看清权限列表。

---

## 参与贡献

欢迎提交 Issue 与 Pull Request。动手前请先读 [CONTRIBUTING.md](CONTRIBUTING.md)，其中约定：

- 代码风格：`black`（行宽 120）+ `isort`（profile: black），`flake8` 与 `mypy` 通过 CI。
- 提交信息使用约定式提交（中文描述），如 `feat: 添加多游戏目录`、`fix(ui): 修复版本列表刷新`。
- 功能更新必须同步 README 与 `docs/`；界面文本必须走 i18n，并补齐四语言键。
- 测试默认并行（`pytest-xdist`）；涉及真实应用装配的测试需隔离配置写盘与单实例守卫。

[Issues](https://github.com/Janson20/FMCL/issues) · [Discussions](https://github.com/Janson20/FMCL/discussions) · [SECURITY.md](SECURITY.md)

---

## 许可证

- **v2.8.4 及以前版本**：[MIT License](LICENSE)
- **v2.8.4 以后版本**：[GNU General Public License v3.0](LICENSE)

Copyright (c) 2026 FMCL Team
