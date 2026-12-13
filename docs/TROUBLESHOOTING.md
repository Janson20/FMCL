# 常见问题排查

> 先看状态栏提示，再看日志：启动器日志为 `latest.log`（Linux 为 `~/.local/share/fmcl/fmcl.log`），
> 结构化日志为 `latest_structured.log`。构建问题另见 [BUILD_FIXES.md](BUILD_FIXES.md)。

---

## 1. 启动与运行

### 启动后没有界面

1. 查看 `latest.log` 末尾是否有 QML 加载错误或 Qt 平台插件错误。
2. Linux 确认已安装 XCB/OpenGL 运行库并处于图形会话；远程或无显示环境可用 `QT_QPA_PLATFORM=offscreen`
   做启动检查，但这不会显示窗口。
3. Linux Wayland 会话可临时用 `QT_QPA_PLATFORM=xcb` 排除平台插件问题。
4. Windows 检查杀毒软件是否隔离了 `FMCL.exe` 或 `_internal/` 下的 DLL。
5. 仍无法启动时用 `QT_DEBUG_PLUGINS=1` 运行，查看缺失的 Qt 插件。

### 数据没有保存在程序目录

程序目录不可写时，启动器会自动回退到用户数据目录并把已有数据复制过去：

- Windows：`%LOCALAPPDATA%\FMCL`
- macOS：`~/Library/Application Support/FMCL`
- Linux：XDG 路径（`~/.config/fmcl` 与 `~/.fmcl`），不参与回退判断

把程序目录换成可写位置即可恢复便携模式。详见 [CONFIGURATION.md](CONFIGURATION.md)。

### 切换游戏目录被拒绝

游戏或服务器运行期间禁止切换目录，避免路径在运行中被替换。关闭游戏/服务器后再切换。
自定义目录只从列表移除，不会删除磁盘文件。

### 下载速度慢

1. 在「设置 → 启动器」确认国内镜像开关与下载线程数。
2. 部分资源站点不受镜像影响，可关闭镜像改用 Mojang 官方源重试。
3. 查看日志中的具体失败 URL，确认不是 DNS 或证书问题。

---

## 2. 游戏与版本

### 找不到 Java / 启动失败

1. 确认系统已安装 Java：`java -version`。Minecraft 1.17+ 需要 Java 17+，1.20.5+ 需要 Java 21。
2. 启动器会自动扫描并按游戏版本匹配；扫描结果不对时在「设置 → Java」切换到自定义路径。
3. 检查游戏目录权限与可用磁盘空间。
4. 查看游戏日志 `logs/latest.log` 与启动器日志。

### 启动失败提示找不到主类 `@C:\...`

Java 8 不支持 `@参数文件`，启动器已自动回退为直接命令行启动；如仍失败，检查所选 Java 版本是否过低。

### 游戏异常退出

退出码非 0，或退出码为 0 但本次启动后新生成崩溃报告 / `hs_err` 时会弹出诊断窗。诊断窗可以：

- 查看退出码、崩溃报告、游戏日志与 JVM 崩溃日志；
- 导出 ZIP（含启动器日志与系统信息）；
- 上传日志到 LogShare.CN 并复制分享链接；
- 登录净读账号后让 AI 分析（结果可保存为 TXT）。

正常退出与强制结束不会误报；旧崩溃报告按启动时间过滤。

### 版本安装失败

1. 确认网络可访问所选源（镜像或 Mojang / 加载器官方源）。
2. 安装前会先查询兼容性，不兼容时换游戏版本或加载器版本。
3. 查看 `latest.log` 中的失败文件与 HTTP 状态。
4. 已下载的部分文件可复用，重试不需要从头开始。

---

## 3. 联机（陶瓦）

### EasyTier 无法启动

1. EasyTier 需要访问 STUN/TURN 服务器，检查网络连接。
2. 确认系统防火墙未阻止 EasyTier 进程。
3. 关闭 VPN 或代理软件，可能干扰 P2P 连接。
4. 查看联机页面的日志面板（最多保留 5000 行）。

### 无法加入好友大厅

1. 确认编号正确（`U/` 前缀的 21 位编码，或传统五段式编号）。
2. 确认好友的大厅仍在运行（主机离线时大厅自动销毁）。
3. 对称 NAT 环境可能无法直连，EasyTier 会自动尝试中继。
4. 延迟可在成员列表查看，过高时换网络或关闭占用带宽的程序。

---

## 4. 音乐

### 在线搜索无结果

1. 换关键词或换音源重试；个别平台接口可能临时变动。
2. 确认网络可访问对应平台域名。
3. B 站触发风控时会弹出验证窗口，完成滑块后自动重试。

### 在线播放失败

播放失败或链接无效（VIP、无版权、HTML 错误页、试听片段）时，播放器会自动跨源搜索同曲，
并用时长 ±15 秒校验排除翻唱与伴奏；切换结果会在状态栏提示。若多个音源都失败，通常是网络或版权限制。

### 桌面歌词不显示

1. 确认当前曲目有歌词元数据（LRC / 翻译 / 罗马音）。
2. 检查透明度是否过低。
3. 解锁拖拽后把窗口移回屏幕范围。

### 全局热键没反应

全局热键依赖 `keyboard` 库，Linux 非 root 用户下可能不可用；音乐与监控的其他功能不受影响。

---

## 5. 插件

### 插件安装失败

1. 确认 `.fmpl` 是有效 ZIP，包含 `plugin.json` 与入口模块。
2. 检查 `min_fmcl_version` 是否与当前版本兼容。
3. 插件 ID 必须全局唯一，先卸载同 ID 的旧版本。
4. 查看 `latest.log` 中的详细错误。

### 插件启用后报错

1. 在「设置 → 插件」中禁用该插件。
2. 检查它请求的高风险权限是否被拒绝（如 `core.process`、`network.socket`）。
3. 查看 `latest.log` 中的 Python 异常堆栈。

### 插件页面没有出现

插件页面要求声明 `ui_api: 2` 并登记 `ui.page.register` 钩子；`ui_api: 1` 的插件只提供非 UI 钩子。

---

## 6. AGENT

### 无法连接 AI 服务

1. 确认已在「设置 → AI」登录净读账号，或配置了自定义提供商。
2. 检查网络与 API Key 余额。
3. 查看 `latest.log` 中的 API 错误详情。

### 工具执行失败

1. 确认工具权限不是 deny（三级权限在 AGENT → 工具中配置）。
2. 文件写/改/删需要在确认弹窗中预览 diff 后确认。
3. 工具循环上限为 50 轮，长任务可拆成多轮对话。

---

## 7. 开发环境

### 导入错误

```bash
uv sync --reinstall               # 以锁文件为准重建虚拟环境
uv sync --reinstall-package <包名> # 只重建某一个包
```

不要用 `pip install` 直接改写项目虚拟环境，否则 `uv.lock` 与实际环境会不一致。

### 依赖冲突

```bash
rm -rf .venv
uv sync
uv lock --check
```

Windows PowerShell 删除虚拟环境：`Remove-Item -Recurse -Force .venv`。

### 权限错误

```bash
chmod +x dist/FMCL/FMCL      # 目录产物给入口文件执行权限
bash scripts/install.sh ~/.local/share/fmcl   # 安装目录无写权限时改装到用户目录
```

不要用 `sudo` 启动图形界面：配置、日志与游戏数据会写入 root 所有的目录，后续普通用户无法读写。

### Git hooks 不工作

```bash
npm install
npm run prepare
```

### 构建报错

Qt 版本、FluentUI 前置、NSIS 与系统依赖等问题见 [BUILD_FIXES.md](BUILD_FIXES.md)，
开发命令与依赖安装见 [SETUP.md](SETUP.md)。

---

## 8. GitHub Actions

### 测试任务报 `unrecognized arguments: -n --dist loadfile`

`pyproject.toml` 的 `addopts` 里写死了 `-n 8 --dist loadfile`，这两个参数由
`pytest-xdist` 提供。CI 装的是 `requirements-dev.txt`，而 `pytest-xdist` 只声明在
`pyproject.toml` 的 dev 组里（那份清单服务 `uv sync`）—— 少了它 pytest 连收集都不会
开始，直接以 exit 4 退出。错误里同时打印 `inifile` 与 `rootdir`，看着像配置写错，
其实只是少装一个包。

**两份清单必须同步**：改测试依赖时 `pyproject.toml` 的 dev 组与 `requirements-dev.txt`
要一起改。测试任务另外还需要两样不在 `requirements-*.txt` 里的东西：

- `pyside6`（版本钉在 `pyproject.toml` 的 ui 组）：缺它时 `tests/` 里有 39 个文件在
  import 阶段就 ImportError，整批测试收集期即 error；
- 编译好的 FluentUI QML 模块（见下一条）。

系统库清单与 `release.yml` 的 Linux 构建任务同源（测试任务多 `xvfb` / `scrot` /
`python3-tk` 与 CJK 字体）。`libcups2-dev` 是最容易漏的一个：Qt6PrintSupport 是上游
`find_package` 的 REQUIRED 组件，缺 Cups 头文件时 CMake 报的是「Qt6 未找到」，
看不出真正缺的是 CUPS。

### FluentUI 插件构建缓存

`ci.yml` 的测试任务与 `release.yml` 的两个构建任务都要从 pin 的源码编译 FluentUI QML
插件。产物缓存到 `third_party/_install`，key 由「pin 的 commit + 取源/构建脚本的哈希」
决定，命中时取源、装 Qt SDK、编译三步全部跳过（约 8 分钟）；未命中时再看 Qt SDK 缓存
（`~/Qt` 或 `C:\Qt`），SDK 缓存也没命中时才真的下载。

key 里那段 `-r2-` 是**缓存世代**：改了编译方式、或者缓存里躺过一份半成品，就把它加一
（`r2` → `r3`）—— `ci.yml` 的测试任务与 `release.yml` 的两个构建任务要一起改。

半成品缓存是有先例的：`actions/cache` 的保存步骤不看上面步骤的成败，编译失败的那一次
也会把 `third_party/_install` 存进去（只剩一个空的 `qml/FluentUI` 目录）。所以三个任务都在
还原之后加了 `Check restored FluentUI module`：判不可用就删掉、按未命中重新编译 ——
半成品最多浪费一次时间，不会把流水线钉死。也可以直接在仓库的 Actions → Caches 页面
删掉对应条目。

### Node.js 弃用警告

各 Action 已升级到 v4/v5（`actions/checkout@v4`、`actions/setup-python@v5`、`actions/upload-artifact@v4`），
不会再出现 Node.js 20 弃用警告。新引入旧版 Action 时升级到对应 v4+ 版本即可。

### 构建超时 / Artifacts 上传失败

1. 确认构建步骤没有卡在 Qt 下载或 NSIS 安装。
2. 检查产物路径与文件名是否与 workflow 中的 `path` 匹配。
3. 单个 artifact 上限 2GB，超出需拆分或压缩。

---

## 9. 获取帮助

1. 查看 `latest.log` 与 `latest_structured.log`。
2. 搜索 [GitHub Issues](https://github.com/Janson20/FMCL/issues)。
3. 提交 Issue 时附上：操作系统与版本、启动器版本、日志片段、复现步骤。
4. 在 [Discussions](https://github.com/Janson20/FMCL/discussions) 讨论使用问题。
