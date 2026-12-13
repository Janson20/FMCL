# 贡献指南

感谢你考虑为 FMCL 贡献代码或文档。提交前请先确认没有重复的 Issue，较大改动建议先在
[Discussions](https://github.com/Janson20/FMCL/discussions) 或 Issue 中说明方案。

---

## 1. 本地准备

### 环境要求

- Python 3.10–3.11（`pyproject.toml` 锁定 `>=3.10,<3.12`）
- [uv](https://docs.astral.sh/uv/)：依赖与虚拟环境
- Node.js 18+：仅用于 Husky + Commitlint 提交钩子
- Git

### 克隆与安装

```bash
git clone https://github.com/Janson20/FMCL.git
cd FMCL

uv sync                 # dev 与 ui 都是默认组，含 PySide6 6.7.3
npm install
npm run prepare         # 安装 Git hooks

# 可选：pre-commit
uv tool install pre-commit
pre-commit install
```

不要用 `pip install` 直接改 `.venv`；新增依赖用 `uv add`（开发期用 `uv add --group dev`），
并提交更新后的 `uv.lock`。

### 运行

```bash
uv run python main.py
```

Linux 首次运行前需要 Qt 运行库，详见 [docs/SETUP.md](docs/SETUP.md)。

---

## 2. 开发工作流

### 2.1 创建分支

```bash
git checkout -b feat/my-feature
git checkout -b fix/my-bug-fix
```

### 2.2 代码规范

- 格式：`black`（行宽 120）与 `isort`（profile: black）；
- 检查：`flake8` 与 `mypy`（`--ignore-missing-imports`）；
- 类型注解：公共函数尽量补全；
- 界面文本必须走 i18n，并补齐 `zh_CN` / `zh_TW` / `en_US` / `ja_JP` 四语言键；
- 界面颜色只来自主题变量，不使用渐变，不在界面中使用 emoji；
- 业务逻辑放 `services/`：该层禁止导入 Qt、`tkinter`、`ui.*`；
- 复用优先：相同或相似功能先改造成通用实现，不要为同一种交互写第二套。

### 2.3 提交前检查

```bash
uv run make lint                           # flake8 + mypy
uv run python scripts/check_services_purity.py
uv run python scripts/check_callback_keys.py --fail-on-soft
uv run python scripts/check_i18n.py
uv run python scripts/check_qml_rules.py
```

### 2.4 测试

```bash
uv run pytest -q                  # 默认批（pytest-xdist 并行，已排除 slow）
uv run pytest -q -m "slow" -n0    # 慢批（真 Qt 全应用走查 / 视觉回归，必须串行）
uv run pytest -q -n0              # 串行排查偶发失败
```

- 新增或修改的行为请补最小必要测试，优先扩展现有测试文件，而不是新建一套；
- 涉及真实应用装配的测试要用 `tests/config_isolation.py` 隔离配置写盘、
  `tests/single_instance_isolation.py` 隔离单实例守卫；
- 不要为 getter/setter、DTO、纯配置等无分支代码写测试。

---

## 3. 提交规范

使用[约定式提交](https://www.conventionalcommits.org/)，提交内容用中文，标题不超过 100 字符，
结尾不加句号。

| 类型 | 说明 |
| --- | --- |
| `feat` | 新功能 |
| `fix` | 修复 Bug |
| `docs` | 文档更新 |
| `style` | 代码格式（不影响功能） |
| `refactor` | 重构 |
| `perf` | 性能优化 |
| `test` | 测试相关 |
| `build` | 构建系统 |
| `ci` | CI 配置 |
| `chore` | 其他变动 |
| `revert` | 回滚提交 |

格式：`<type>(<scope>): <subject>`，例如：

```text
feat: 添加多 .minecraft 目录支持
fix(ui): 修复版本列表刷新后丢失选中项
docs: 重写 README 与使用指南
```

---

## 4. 文档

- 功能更新必须同步修改 `README.md`；
- 交互与边界变化同步 `docs/FEATURES.md` 与 `docs/USAGE.md`；
- 配置项变化同步 `docs/CONFIGURATION.md`；
- 构建与依赖变化同步 `docs/SETUP.md`；
- 插件协议变化同步 `docs/PLUGIN_DEV.md`；
- 文档不使用 emoji，不使用 ASCII 字符画，结构图用 mermaid。

---

## 5. 项目结构

| 目录 | 职责 |
| --- | --- |
| `main.py` / `main_qml.py` | 入口与 QML 装配 |
| `qml/` | QML 界面：壳层、页面、组件、浮层 |
| `app/` | 服务定位、任务调度、UI 端口、事件总线、启动时序；`bridges/` 为 QML 适配 |
| `services/` | 业务服务（零界面依赖，由静态检查固化） |
| `launcher/` | 安装、启动、服务器、整合包与校验 |
| `fusion_music/` | 音乐播放、音源、歌单、歌词与凭据 |
| `plugin_manager/` | 插件清单、权限、钩子、加载与市场 |
| `scripts/` | 构建、发布、安装与静态检查 |
| `tests/` | 单元、接口、QML 冒烟与视觉回归 |
| `docs/` | 用户与开发者文档 |

完整分层与依赖规则见 [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)。

---

## 6. Pull Request

- 标题清晰描述改动，关联相关 Issue；
- 通过全部 CI 检查（格式、静态检查、测试）；
- 补上必要测试与文档；
- 一个 PR 只做一件事，避免混入无关格式化改动。

---

## 7. 获取帮助

- [README.md](README.md)：项目概览与安装
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：架构与分层
- [docs/SETUP.md](docs/SETUP.md)：开发环境与构建
- [Issues](https://github.com/Janson20/FMCL/issues) / [Discussions](https://github.com/Janson20/FMCL/discussions)
