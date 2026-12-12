# 构建与打包问题排查

> 本文只讲构建链路：前置条件、产物校验、CI 行为与常见报错。开发环境的安装与命令见
> [SETUP.md](SETUP.md)，运行时问题见 [TROUBLESHOOTING.md](TROUBLESHOOTING.md)。

---

## 1. 构建链路

产物只有一种形态：PyInstaller **onedir** 目录 `dist/FMCL/`（入口 `main_qml.py`）。
没有 onefile 包，也没有独立的 Tk 产物。

```mermaid
flowchart LR
    A["third_party 源码 fetch_sources"] --> B["编译 FluentUI 插件"]
    B --> C["build.spec 前置检查"]
    C --> D["PyInstaller Analysis 裁剪未用 Qt 模块"]
    D --> E["dist/FMCL/ 目录产物"]
    E --> F["NSIS 安装包（Windows）"]
    E --> G["tarball（Linux）"]
```

| 阶段 | 命令 | 说明 |
| --- | --- | --- |
| 取源码 | `third_party/fetch_sources.ps1` / `scripts/fetch_sources_linux.sh` | 拉取 FluentUI 源码，产物不入库 |
| 编译插件 | `scripts/build_fluentui.ps1` / `scripts/build_fluentui_linux.sh` | 需要 Qt 6.7.3 SDK 与 C++ 工具链 |
| 打包 | `make build` | 执行 `pyinstaller build.spec --noconfirm`；在 uv 环境中用 `uv run make build` |
| 安装包 | `make build-installer` | 需要 NSIS 的 `makensis`，仅 Windows |

---

## 2. 构建前置检查

`build.spec` 在 Analysis 之前调用 `scripts/build_plan.py::missing_qml_requirements`，缺前置时
直接抛出并打印补救命令，而不是产出一个启动后没有界面的包。检查项包括：

- `third_party/` 下的 FluentUI 源码与自编译模块；
- `qml/` 入口与页面目录；
- Qt 6.7.3 的 QML 模块可被发现。

报错形如：

```text
[build.spec] missing QML build prerequisites:
  - ...
Fetch and build the third-party sources first:
  powershell -NoProfile -ExecutionPolicy Bypass -File third_party/fetch_sources.ps1
  powershell -NoProfile -ExecutionPolicy Bypass -File scripts/build_fluentui.ps1
```

按提示补齐后重新构建即可，不需要清理 `build/` 或 `dist/`。

---

## 3. 产物校验

CI 在打包后执行 `Verify QML payload`，人工构建时可用同样的四项检查确认产物完整：

| 路径 | 含义 |
| --- | --- |
| `dist/FMCL/FMCL.exe`（Linux 为 `dist/FMCL/FMCL`） | 入口可执行文件存在 |
| `dist/FMCL/_internal/qml/FluentUI/qmldir` | FluentUI QML 模块已收集 |
| `dist/FMCL/_internal/qml/FluentUI/fluentuiplugin.dll` | FluentUI 插件 DLL（Linux 为 `.so`）已收集 |
| `dist/FMCL/_internal/app_qml/App.qml` | QML 界面资源已收集 |

缺任何一项都意味着界面不会出现；优先回查 FluentUI 编译步骤与 Qt 路径，而不是重装依赖。

---

## 4. 常见报错

| 报错 | 原因 | 处理 |
| --- | --- | --- |
| `missing QML build prerequisites` | `third_party/` 为空或 FluentUI 未编译 | 按第 2 节补齐 |
| `Qt6 ... could not be found` / `qmake` 不存在 | Qt 目录不是 6.7.3 或未加入 PATH | 用 aqtinstall 安装，并把 `-QtDir` / `--qt-dir` 指向 6.7.3 的版本目录 |
| `Could not find a generator for Visual Studio` | Windows 缺少 C++ 生成器 | 安装 VS Build Tools（C++ 工作负载），或显式传 `-Generator` |
| `CUPS` / `zlib` / `portaudio` 缺失 | Linux 构建机系统依赖不全 | 安装 SETUP.md 列出的开发包 |
| `UnicodeEncodeError` / 日志乱码 | Windows 控制台编码 | 用 PowerShell 7 执行，或设置 `PYTHONIOENCODING=utf-8` |
| `makensis: command not found` | NSIS 未安装或不在 PATH | 安装 NSIS，CI 用 `choco install nsis -y` |
| 产物启动即退出 | 缺少 Qt 平台插件或 QML 模块 | 用 `QT_DEBUG_PLUGINS=1` 运行，检查 `_internal/platforms` 与 `_internal/qml` |
| 包体异常大 | 收集了未使用的 Qt 模块 | 确认走的是 `build.spec`（含 `build_plan.py` 的裁剪规则），而不是手写参数 |

---

## 5. CI 构建矩阵

`.github/workflows/release.yml` 当前只构建两个平台：

| Job | Runner | 产物 |
| --- | --- | --- |
| Build Windows x64 | `windows-latest` | `FMCL-Setup-<版本>.exe`、`FMCL-Setup-<版本>-without-dotnetsdk.exe` |
| Build Linux x86_64 | `ubuntu-latest` | `FMCL-<版本>-linux-x86_64.tar.gz`、`SHA256SUMS` |

流程要点：

- 安装 Qt 6.7.3 SDK、编译 FluentUI、执行 `pyinstaller build.spec`，再校验 QML 载荷；
- Windows 额外下载 7-Zip 与 .NET 10 SDK 安装包，用 `installer.nsi` 生成两个安装包；
- 只有 tag 推送（`refs/tags/*`）才创建 Release；`workflow_dispatch` 只上传 artifacts。

macOS 不参与发布构建。

---

## 6. 本地验证构建

```bash
make build

# Windows：直接运行目录产物
dist\FMCL\FMCL.exe

# Linux：确认可执行权限后运行
chmod +x dist/FMCL/FMCL
./dist/FMCL/FMCL
```

提交前建议先跑 `uv run pytest -q` 与 `make lint`，构建问题往往在测试阶段就能暴露。
