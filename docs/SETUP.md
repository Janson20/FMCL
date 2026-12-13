# 本地开发与构建

> 面向想改代码、跑测试或自行打包的开发者。用户安装见 [README.md](../README.md)；
> 配置项见 [CONFIGURATION.md](CONFIGURATION.md)；构建报错见 [BUILD_FIXES.md](BUILD_FIXES.md)。

---

## 1. 前置要求

| 依赖 | 版本 | 用途 |
| --- | --- | --- |
| Python | 3.10–3.11 | 运行与测试；`pyproject.toml` 锁定 `>=3.10,<3.12` |
| [uv](https://docs.astral.sh/uv/) | 最新 | 依赖与虚拟环境管理（以 `uv.lock` 为准） |
| Node.js | 18+ | Husky + Commitlint 提交钩子；不参与运行 |
| Git | 任意近期版本 | 克隆与提交 |
| Qt 6.7.3 SDK | 6.7.3 | 仅打包时需要；`scripts/install.sh` 会用 aqtinstall 安装 |
| C++ 工具链 + CMake + Ninja | — | 仅打包时需要，用于编译 FluentUI 插件 |

Linux 还需要 Qt 运行库与 XCB/OpenGL 开发包，Debian/Ubuntu 下可执行：

```bash
sudo apt install -y build-essential cmake ninja-build pkg-config git curl python3 python3-venv \
    libgl1-mesa-dev libegl1 libxkbcommon-dev libxkbcommon-x11-0 libxcb-cursor0 \
    libxcb-xinerama0 libxcb-icccm4 libxcb-image0 libxcb-keysyms1 libxcb-randr0 \
    libxcb-render-util0 libxcb-shape0 libxcb-xfixes0 libfontconfig1 libdbus-1-3 \
    libportaudio2 libcups2-dev
```

---

## 2. 获取源码与依赖

```bash
git clone https://github.com/Janson20/FMCL.git
cd FMCL

# 按 uv.lock 安装全部依赖（dev + ui 都是默认组，含 PySide6 6.7.3）
uv sync

# Git hooks（可选但推荐）
npm install
npm run prepare
```

> 不要用 `pip install` 直接改 `.venv`，否则 `uv.lock` 与实际环境会漂移。新增依赖用
> `uv add 包名`，开发期依赖用 `uv add --group dev 包名`。

---

## 3. 运行

```bash
uv run python main.py                 # 启动 QML 界面
uv run python main.py --agent "..."   # AGENT 单次指令
uv run python main.py -A              # AGENT 交互模式
uv run python main.py login -name <用户名>   # 净读账号登录
```

Windows 也可以直接用虚拟环境解释器：`.\.venv\Scripts\python.exe main.py`。

---

## 4. 测试与检查

```bash
uv run pytest -q                       # 全量（pytest-xdist 并行）
uv run pytest -q -n0                   # 串行，用于排查并行偶发失败
uv run pytest -q -m "not slow"         # 跳过需起子进程/遍历页面的重度用例

uv run make lint                       # flake8 + mypy
uv run python scripts/check_services_purity.py
uv run python scripts/check_callback_keys.py --fail-on-soft
uv run python scripts/check_i18n.py
uv run python scripts/check_qml_rules.py
```

> 并行是默认配置（`addopts` 中的 `-n 8 --dist loadfile`）。写会装配真应用的测试时，
> 用 `tests/config_isolation.py` 隔离配置写盘、`tests/single_instance_isolation.py` 隔离单实例守卫。

---

## 5. 构建

产物为 PyInstaller **onedir** 目录 `dist/FMCL/`（入口 `main_qml.py`），不是单文件 exe。

### 5.1 补齐 FluentUI 前置

`third_party/` 下自编译的 FluentUI 模块不入库（体积原因只保留来源记录与脚本）。缺失时
`build.spec` 会直接报错停下并打印补救命令，不会产出没有界面的包。

Windows：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File third_party/fetch_sources.ps1
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build_fluentui.ps1 -QtDir <Qt6.7.3 目录>
```

Linux：

```bash
bash scripts/fetch_sources_linux.sh
bash scripts/build_fluentui_linux.sh --qt-dir "$HOME/Qt/6.7.3/gcc_64"
```

### 5.2 构建命令

```bash
make build                    # 执行 pyinstaller build.spec --noconfirm
make build-installer          # Windows x64 NSIS 安装包（需要 NSIS 的 makensis）
```

Linux 发布用目录产物 tarball：

```bash
tar -C dist -czf FMCL-<版本>-linux-x86_64.tar.gz FMCL
```

CI 的 Windows 产物为 `FMCL-Setup-<版本>.exe` 与 `FMCL-Setup-<版本>-without-dotnetsdk.exe`
（`installer.nsi` 的 `NO_DOTNET_SDK` 分支），安装包内置 7-Zip 与 .NET 10 SDK。

### 5.3 在容器里构建 Linux 产物

仓库根的 `Dockerfile` 是 **构建环境**（manylinux_2_28 + 带 `--enable-shared` 的 Python 3.11），
用于产出 GLIBC 兼容的 Linux 二进制，不是可运行的图形界面容器。GUI 需要真实显示会话，
不要在容器里直接 `docker run` 期待窗口出现。

---

## 6. Linux 一键安装脚本

```bash
# 从源码构建并安装到 /opt/fmcl
curl -fsSL https://raw.githubusercontent.com/Janson20/FMCL/main/scripts/install.sh | bash

# 自定义目录
curl -fsSL https://raw.githubusercontent.com/Janson20/FMCL/main/scripts/install.sh | bash -s -- ~/.local/share/fmcl

# 安装已构建的 tarball，不编译
bash scripts/install.sh /opt/fmcl --version <版本>
bash scripts/install.sh /opt/fmcl --tarball ./FMCL-<版本>-linux-x86_64.tar.gz
```

脚本会按发行版安装依赖（Debian/Ubuntu/Fedora/RHEL/CentOS/Arch/openSUSE）、安装 uv、取得源码或
tarball、构建 FluentUI 与 PyInstaller 产物，最后注册 `fmcl` 命令与桌面入口。

---

## 7. 发布流程

1. 更新版本号：`pyproject.toml`、`package.json` 与 `updater.py` 的 `CURRENT_VERSION`。
   也可用脚本一次改完：`make release VERSION=x.y.z`（内部调用 `scripts/release.py`）。
2. 提交：`git commit -m "chore: release vX.Y.Z"`。
3. 打标签并推送：`git tag vX.Y.Z && git push origin main --tags`。

GitHub Actions 在 tag 推送时构建 Windows x64 安装包与 Linux x86_64 tarball，并创建 Release；
手动触发 `workflow_dispatch` 只构建并上传 Actions artifacts，不创建 Release，可用于验证安装包与 Linux 构建。
macOS 二进制暂不随发布提供。

Release 正文由 `release.yml` 的 `Generate changelog` 生成：取上一个 tag 到当前 tag 之间的提交
（不含合并提交与发布提交自身），按约定式前缀分成「新功能 / 问题修复 / 改进与文档 / 其他变更」，
再附产物下载表与 `compare` 链接。所以提交标题要按 `AGENTS.md` 第 11 节写 —— 前缀写错就会
整条掉进「其他变更」，而正文是给用户看的。

---

## 8. 常见构建问题

| 现象 | 处理 |
| --- | --- |
| `build.spec` 报缺少 FluentUI | 按 5.1 补齐 `third_party/`，并确认 Qt 版本为 6.7.3 |
| 找不到 Qt 或 `qmake` | 用 aqtinstall 安装 Qt 6.7.3，并把 `-QtDir` / `--qt-dir` 指向正确目录 |
| `ModuleNotFoundError` | `uv sync`；仍失败用 `uv sync --reinstall`，不要用 pip 补装 |
| Linux 打包缺 CUPS / zlib / portaudio | 安装 5.1 列出的系统依赖（含 `libcups2-dev`） |
| 产物能启动但没有界面 | 检查 `dist/FMCL/_internal` 下是否缺 QML 模块或插件 DLL；用 `QT_DEBUG_PLUGINS=1` 排查 |
| NSIS 打包失败 | 确认 `makensis` 在 PATH 中，且已先执行 `make build` |

更多运行时与 CI 问题见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)。
