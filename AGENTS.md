<!--
  本文件是仓库内唯一的 agent 指令源。
  CLAUDE.md / GEMINI.md / .cursor/rules 只允许 symlink 或一行指针，禁止复制内容。
  最后校验：2026-12-13
-->

# AGENTS.md

## 1. 这是什么

FMCL（Fusion Minecraft Launcher）是 Python 3.10-3.11 + Qt Quick(QML) 的桌面启动器：
Python 侧是业务服务与系统集成，QML 侧只做界面，两者通过 `app/bridges/` 的上下文属性连接。
依赖用 `uv`（`pyproject.toml` + `uv.lock`），格式化用 black/isort（行宽 120）。

**最容易搞错的一点**：本仓库有**四道独立静态闸门**，它们不在 `pytest` 里。
改过 `.qml`、`app/bridges/` 或 `services/` 之后只跑 `pytest` 等于没检查。
闸门 + lint + 全量测试**当前全绿**，这是基线：任何一项变红都算你引入的，
不能按"存量问题"放过。交付证明是第 2 节最末那行全部退出码 0。

## 2. 命令（复制即用；右列是"算通过"的定义）

| 意图 | 命令 | 通过标准 |
| --- | --- | --- |
| 装依赖 | `uv sync` | 无失败；`uv.lock` 无非预期变更 |
| 跑界面 | `uv run python main.py` | 窗口出现。长驻，别反复重启（它不认 `--help`，会真启动启动器） |
| 闸门 1 | `uv run python scripts/check_qml_rules.py` | 退出码 0 |
| 闸门 2 | `uv run python scripts/check_i18n.py` | 退出码 0 |
| 闸门 3 | `uv run python scripts/check_services_purity.py` | 退出码 0 |
| 闸门 4 | `uv run python scripts/check_callback_keys.py --fail-on-soft` | 退出码 0 |
| 格式与静态检查 | `uv run python -m black --check --line-length=120 .`；`uv run python -m isort --check-only --profile=black --line-length=120 .`；`uv run python -m flake8 .` | 三条都退出码 0（排除清单只在 `.flake8` / `pyproject.toml` 里，别在命令行另写一套） |
| 单文件快测 | `uv run pytest tests/test_i18n_gate.py -q` | 退出码 0 |
| 全量测试·默认批 | `uv run pytest -q` | **全绿：0 failed / 0 error**（约 1.7 分钟；`not slow` 已写在 `addopts` 里） |
| 全量测试·慢批 | `uv run pytest -q -m slow -n0` | **全绿**（约 1 分钟，必须串行：真 Qt 走查与并行批抢内存会崩） |
| **提交前必过** | 闸门 1-4 + "格式与静态检查" + 两批测试 | 全部退出码 0 / 两批全绿 |

偶发红先 `-n0` 串行复核再判断：并行跑时同机的重任务会挤掉计时断言。

## 3. 仓库地图

| 关注点 | 位置 |
| --- | --- |
| 入口 | `main.py`（日志、CLI 分发、`--agent` / `-A` / `login`）；QML 装配在 `main_qml.py` |
| QML 界面 | `qml/shell/` 壳层、`qml/pages/<领域>/` 页面、`qml/components/` 自研件、`qml/overlays/` 独立窗口 |
| 桥（QML 唯一入口） | `app/bridges/*.py`；上下文属性 `Theme` `Tr` `Nav` `Shell` `Dialogs` `Tasks` `Events` 等 |
| 应用层 | `app/`：`context.py` 服务注册、`tasks.py` 后台任务、`ports.py` UIPort、`events.py` 事件总线、`startup.py` 启动时序 |
| 业务服务 | `services/`（零界面依赖）；Minecraft 核心 `launcher/`；音乐 `fusion_music/`；插件 `plugin_manager/` |
| 组件白名单 | `qml/components/COMPONENTS.md`——闸门 R5 的数据源，也是选件依据 |
| 闸门夹具 | `poc/qml_rules_fixtures/`（R1-R9 的正负例，**故意违规**，别"修"） |
| 只读上游 | `third_party/`（FluentUI 源码与自编译产物）、`minecraft_launcher_lib/`（BSD-2-Clause） |

## 4. 三档边界

### 4.1 绝不

- 不要在 QML 里写颜色字面量、渐变、emoji，或把中文写进字符串字面量（闸门 R1/R2/R3/R8 会拦）。
- 不要让 worker 线程碰 QML 引擎或 `Q_PROPERTY` 背后存储；只许写普通 Python 属性 + `emit` 信号（R7）。
- 不要在 `qml/pages/**` 里声明 Qt 原生视觉控件或白名单外的自研件，一律用 `qml/components/` 的 `Fm*`（R9/R5）。
- 不要手改 `third_party/`、`minecraft_launcher_lib/`、`dist/`、`build/` 与 `*.spec` 产物。
- 不要用 `pip install` 改 `.venv`；新增依赖只走 `uv add`（开发期 `uv add --group dev`），提交 `uv.lock`。
- 不要提交 `config.json`、`accounts.json`、`.fmcl_key`、`*.log`、`data/`、`plugins/`、`.minecraft/`、`backups/`；
  它们已在 `.gitignore` 里，不要用 `git add -f` 绕过。
- 不要 `git commit` / `push` / 打 tag / 开 PR，除非我明确要求；不要 `--no-verify` 跳过 husky + commitlint。
- 不要把"测试红了"写成"存量问题"就收工：基线是全绿，红了就修到绿。

### 4.2 先问我

- 新增或升级依赖（会动 `uv.lock` 与打包体积）。
- 改 `config.json` 字段、`server.properties` 映射、插件清单或 UI API 契约。
- 改上下文属性名、删文件、重命名公开导出——会静默打断 QML 绑定。
- 新增 `Fm*` 组件（要同时进 `COMPONENTS.md` 白名单、Gallery 与 R9 包装器表）。
- 跑 `make build` / NSIS / DMG / deb：需要 Qt 6.7.3 SDK 与 C++ 工具链，耗时长。

### 4.3 总是

- 动手前先读同目录两侧的文件，跟随现有写法，不引入"更好的写法"。
- 写 QML 前先翻 `qml/components/COMPONENTS.md`；有件就复用，缺件按它第四节四步补一个通用件。
- 改完跑第 2 节"提交前必过"，在回复里贴命令与退出码。
- 功能变化同步 `README.md`，并按第 12 节同步对应深文档。

## 5. 代码规范（以 `.py` / `.qml` 的文件头注释为准）

本仓库的规范不是另一份清单，而是**每个文件开头的注释块**——新文件照抄同目录邻居的头部结构。
现状：本项目源码（不含 `third_party/`、`tmp/`）中 360/361 个 `.py` 与 140/140 个 `.qml` 都有文件头注释，这是硬惯例。

### 5.1 Python 文件头

首行（shebang 之后）是模块 docstring，**不是** `#` 注释块（仓库内 `#` 头只出现在上游源码里）。
首行格式 `"""<对象> —— <一句话职责>。"""`，破折号用 `——`（老文件的 ` - ` 改造时顺手统一）。
需要展开时空一行接正文，按需加 `## ` 小节：它是什么 / 职责 / 它验证什么 / 线程约定 / 边界 /
为什么另起进程 / 三处容易误改的行为。重点用 `**粗体**`，标识符用双反引号。

```python
"""12 色调色板 —— 全进程唯一的可变颜色字典。

**关键语义**：``COLORS`` 必须是唯一一个 dict 对象，被 ``ThemeEngine.apply_theme()``
原地 ``clear()`` / ``update()`` 修改，所有 import 它的模块才会看到新值。
"""
```

### 5.2 QML 文件头

首行固定 `// <文件名>.qml —— <一句话>。`（文件名必须出现：140 个文件里 128 个如此），第二行是单独的 `//`。
`qml/components/` 下的件**必须**同时有 `什么时候用它` 与 `什么时候不要用` 两段，
`tests/test_components_qml.py` 会逐个文件检查。边界与反例用两格缩进续行。

```qml
// FmInfoBar.qml —— 信息条。
//
// 什么时候用它：一段页面级的说明/结果提示 —— "未检测到 Java"、"下载完成"。
// 什么时候不要用：Toast（右下角、会自动消失的短通知）；表单字段级校验提示；
//   整页的加载/空/错误（用 FmLoadingState / FmEmptyState / FmErrorState）。
//
// 四档语义（level）：info / success / warning / error —— 图标与文字颜色跟着走。
```

其余常用段落名：`纪律`（写清 R1-R9 的落点）、`契约`、`数据形态`、`线程约定`。

### 5.3 注释写什么

- 写 why 和"实测踩过的坑"（写清触发条件），不抄实现步骤。
- 注释里**允许且鼓励**写中文；字符串字面量里**不行**（R3 只判字符串，注释不判）。这条最容易写反。
- 重构阶段号、缺陷号（`D-102`）可作背景引用，但不要写成约束；新文件不要再补任务号。

### 5.4 命名与落点

| 对象 | 约定 |
| --- | --- |
| 自研 QML 件 | `qml/components/FmXxx.qml`，文件名 = 组件名 = 白名单名字，根节点有稳定 `objectName` |
| 页面 | `qml/pages/<领域>/XxxPage.qml`，根节点是 `FmPage` |
| 桥 | `app/bridges/<领域>_bridge.py`，只做属性、信号、命令转换 |
| 服务 | `services/<领域>_service.py`，不 import Qt / `tkinter` / `ui.*` |

## 6. 最容易违反的硬约束（都能静态查）

| 编号 | 约束 |
| --- | --- |
| R1 | 禁渐变与亚克力/Mica 材质 |
| R2 | 禁 emoji（含 `\uXXXX` 转义写法，注释也算） |
| R3 | 禁字符串字面量里的中文，注释里的中文允许 |
| R4 | 属性绑定里写 `Tr.map["键"] ?? "键"`；`Tr.t(...)` 只许在命令式 JS 里 |
| R5 | 页面只用 `COMPONENTS.md` 白名单里的件 |
| R7 | 桥的 worker 只写普通属性 + `emit`，禁 `QMetaObject.invokeMethod` |
| R8 | 禁颜色字面量与 `Qt.rgba(...)`，颜色只来自 `Theme.*` |
| R9 | 不许声明 Qt 原生视觉控件，改用 `Fm*` |

判据以 `scripts/check_qml_rules.py` 的文件头为准；`--list` 打印规则与扫描范围，`--rule R8` 只跑一条，
`--list-known` 看已登记例外。判据要改就改脚本文件头，不要改这里。

## 7. i18n 与主题

- 界面文案一律走语言表 `ui/locales/{zh_CN,zh_TW,en_US,ja_JP}.json`，四语言键集合必须一致。
- QML 绑定写 `Tr.map["键"] ?? "键"`；命令式 JS（信号处理器、函数体）里才用 `Tr.t("键")`。
- Python 侧用 `_("键", **params)`，键必须写成**字面量**——拼成变量就掉出静态扫描。
- 颜色只来自 `Theme.*`；派生令牌由 Python 算（`app/bridges/theme_bridge.py`），QML 不调 `Qt.lighter`。
- 图标走 `FmIcon { name: "check" }`，名字取自 `qml/assets/icons/`，不要自己上色；每个上下文属性读取都要判空：`Theme?.x ?? 兜底`。

## 8. 分层

`qml/` -> `app/bridges/` -> `app/` -> `services/` -> `launcher/` 与根级核心模块。

- QML 不直接做业务判断、不读写 `config.json` / `.minecraft` / 网络，只通过上下文属性。
- `services/` 零界面依赖（`check_services_purity.py` 用 AST 固化；注释里的 `tkinter` 不算违规）。
- 桥不复制业务规则、不另建状态；长任务走 `TaskRunner`，结果经主线程调度器回 QML。同一交互只实现一次，发现重复就地合并。

## 9. 测试

- 行为改动补最小必要测试，优先扩展现有文件；纯样式、纯文案、getter/DTO 不写测试。
- 涉及真实装配的测试必须隔离：`tests/config_isolation.py`（配置写盘）、`tests/single_instance_isolation.py`（单实例守卫）。
- `poc/qml_rules_fixtures/{good,bad}/` 是闸门的正负例夹具：`bad/**` 里的 emoji、明文中文、原生控件、worker 碰引擎**全是故意写的**，不要去"修"它，也不要把 `poc/` 从 lint 排除清单里删掉。

## 10. 生成物与只读区

| 路径 | 怎么来 |
| --- | --- |
| `third_party/` 下 FluentUI 自编译模块 | `scripts/build_fluentui.ps1`（Windows）/ `scripts/build_fluentui_linux.sh`，本机未验证 |
| `dist/FMCL/` | `make build`（`pyinstaller build.spec --noconfirm`），需 FluentUI 模块先就位 |
| `minecraft_launcher_lib/` | BSD-2-Clause 上游源码，保留 SPDX 头，不改 |

## 11. 提交与交付

- 约定式提交 + 中文，标题不超过 100 字符、结尾不加句号，如 `feat: 添加多游戏目录`、
  `fix(ui): 修复版本列表刷新后丢失选中项`；一个提交一个目的，不写"用户原话：…"。
- 交付回复必须含：改了什么 / 为什么这么改 / 跑了哪条命令、退出码与结果 / 明确没做什么；文档随代码同一次提交。

## 12. 深文档路由

| 当你要… | 先读 |
| --- | --- |
| 改分层、启动链路、模块边界 | `docs/ARCHITECTURE.md` |
| 加页面、选控件、加组件 | `qml/components/COMPONENTS.md` |
| 碰构建、打包、Qt SDK | `docs/SETUP.md`、`docs/BUILD_FIXES.md` |
| 改配置项、数据目录、插件协议 | `docs/CONFIGURATION.md`、`docs/PLUGIN_DEV.md` |

## 13. 维护本文件

- 本文件与代码冲突时**跟代码走**，并在同一个 diff 里把本文件改对。
- 只写跨任务稳定的事实；一次性的可写范围、回滚方案、验收细则放 issue 或 PR。
- 不抄配置：版本号、依赖清单、规则条数一律指向源文件。上限 200 行，要加内容先想能不能变成闸门规则或脚本。
- 改规则时同步更新第 4 行的校验日期；出现 `CLAUDE.md` 就改成一行指针，不要复制内容。
- 子目录若出现自己的 `AGENTS.md`，以离被改文件最近的那份为准；本文件只留全仓成立的事实。