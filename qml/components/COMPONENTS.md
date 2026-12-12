# qml/components —— 通用组件库白名单

> 这份文件就是闸门 **R5** 的白名单数据源（`scripts/check_qml_rules.py` 的
> `load_component_whitelist()`）：`qml/pages/**` 里用了自研组件而名字不在本文件里，
> R5 就报违规。文件不存在或解析不出名字时 R5 会"跳过并说明"—— 所以本文件落地
> 之后 R5 才真的开始判定。

## 一、写这份文档时必须守的一条（闸门解析器很宽容，宽容是双向的）

R5 的解析器把文档里 **任何被单反引号包住的大驼峰词**都当成"已登记组件名"
（正则：反引号 + 字母开头的标识符 + 反引号，然后只保留首字母大写的那批）。

所以：

- **只用反引号包组件名**（例如反引号 + FmButton + 反引号）；表格第一列的大驼峰词
  也会被收进白名单，所以两处都要真实存在对应的 `.qml` 文件。
- **不要把缩写、桥名、QML 内置类型或普通词写成"单反引号 + 大驼峰"**——
  Theme、Tr、Nav、Shell、TextField、ListView 这类词一旦被包进单反引号，就会被
  悄悄登记成"组件"，白名单从此虚胖，R5 也就拦不住真的越界件了。
  需要行内代码样式时用**双反引号**（示例列就是这么写的）。
- 组件名一律 Fm 前缀 + 大驼峰，一个组件一个文件（文件名 = 组件名 = 白名单里的名字）。

## 二、页面能用的 26 个组件

| 组件 | 用途（什么时候用 / 什么时候不要用） | 关键属性 | 最小示例 |
|------|--------------------------------------|----------|----------|
| `FmPage` | **每个页面的根节点**：路由帧五件套、页头（图标 + 标题 + 描述）、内容区三态（ready / loading / empty / error）。顶层页面一律用它；对话框与浮层不要用（那是第三节的件） | `routeId` `routeTitleKey` `routeDescriptionKey` `routeIcon` `routeParams` `title` `description` `iconName` `contentState` `loadingText` `emptyText` `errorText` `emptyActionText` `emptyActionPrimary` `retryText` `demoControlsVisible` `retried()` `emptyActionTriggered()` | ``FmPage { objectName: "versionsPage"; contentState: page.loadState; FmTable { anchors.fill: parent } }`` |
| `FmButton` | 任何"点一下发生一件事"的动作；一个界面最多一个主按钮。不要用于导航项、纯图标命中区、整行点击 | `text` `primary` `danger` `loading` `iconName` `iconOnly` `enabled` `clicked()` | ``FmButton { text: Tr?.map["confirm"] ?? "confirm"; onClicked: save() }`` |
| `FmTextField` | 表单里的单行输入（版本名、玩家名、路径）。不要用于搜索、多行、只读展示 | `text` `label` `placeholder` `errorText` `password` `readOnly` `accepted()` `edited(v)` | ``FmTextField { label: "ID"; errorText: page.idError; text: page.versionId }`` |
| `FmTextArea` | 需要换行的输入（公告、备注、启动参数、提示词）。不要用于单行、只读长文、日志 | `text` `label` `placeholder` `errorText` `lines` `readOnly` `edited(v)` | ``FmTextArea { lines: 6; text: page.jvmArgs }`` |
| `FmSearchField` | 关键词搜索/过滤的那一个输入框。不要用于普通表单（会让人以为立即过滤） | `text` `placeholderText` `accepted()` `cleared()` | ``FmSearchField { placeholderText: Tr?.map["search"] ?? "search"; onAccepted: page.search(text) }`` |
| `FmSwitch` | 立即生效的二值设置。不要用于需要"保存"才生效的表单、三态、互斥组 | `checked` `text` `toggled()` `enabled` | ``FmSwitch { text: Tr?.map["settings_minimize"] ?? "minimize"; checked: page.minimize }`` |
| `FmCheckBox` | 要**跟"确定"一起生效**的勾选项（启动期的"以后不再询问"、风险确认、多选组、"全选/半选"父节点）。不要用于立即生效的二值设置（用 `FmSwitch`，长相本来就是开关）、互斥选项（用 `FmRadio` / `FmComboBox`） | `checked` `checkState` `tristate` `text` `toggled()` `enabled` | ``FmCheckBox { text: Tr?.map["terms_agree"] ?? "terms_agree"; checked: page.agreed }`` |
| `FmRadio` | 2~5 个短文案的互斥选项（同一父项内自动互斥）。不要用于可保存的设置、长列表 | `checked` `text` `autoExclusive` `toggled()` | ``FmRadio { text: "4"; checked: page.threads === 4; onToggled: page.threads = 4 }`` |
| `FmComboBox` | 选项多或文案长的互斥选择（镜像源、Java、语言、加载器）。不要用于 2~3 个短选项、开关、可输入值 | `currentIndex` `currentText` `model` `textRole` `valueRole` `currentValue` `activated(i)` | ``FmComboBox { model: page.mirrors; textRole: "name"; valueRole: "url" }`` |
| `FmSlider` | 区间内取值且"看得到当前值"有意义（音量、缩放、线程数）。不要用于精确输入、二值 | `value` `from` `to` `stepSize` `showValue` `valueText` `moved()` | ``FmSlider { from: 1; to: 32; stepSize: 1; value: page.threads }`` |
| `FmSpinBox` | 精确数值 + 按钮微调（线程数、最大内存、重试次数、超时秒数、端口、日志保留行数）。不要用于连续区间取值（用 `FmSlider`）、2~5 个短选项（用 `FmRadio`）、非数字输入（用 `FmTextField`） | `value` `from` `to` `stepSize` `editable` `wrap` `textAlignment` `valueModified(i)` | ``FmSpinBox { from: 10; to: 20000; stepSize: 100; value: page.maxLines; editable: true }`` |
| `FmListItem` | 列表委托：标题 + 副标题 + 右侧次要信息。不要用于卡片、导航项、整块可点区域 | `title` `subtitle` `iconName` `trailingText` `selected` `clickable` `clicked()` | ``FmListItem { title: modelData.name; subtitle: modelData.loader; onClicked: page.open(modelData.id) }`` |
| `FmCard` | 把一组内容框成视觉单元、Page 分区。不要卡片套卡片、不要给卡片加点击语义 | `title` `subtitle` `padding` `content`（默认属性） `footer` | ``FmCard { title: "Java"; FmListItem { title: page.javaPath } }`` |
| `FmPagination` | 服务端分页 / 大列表翻页。不要用于本地已全量取到的数据、只有一两页 | `page` `pageCount` `compact` `pageRequested(page)` | ``FmPagination { page: page.currentPage; pageCount: page.totalPages; onPageRequested: page.goto(p) }`` |
| `FmTag` | 短语义标记（已安装 / 快照 / Forge / 需更新）。不要用于可点击筛选、说明文字 | `text` `level` `iconName` `closable` `closed()` | ``FmTag { text: modelData.loaderName; level: "accent" }`` |
| `FmProgressBar` | 能算出百分比的长任务（下载、安装、校验）。不要用于算不出总量的等待、区域级占位 | `value`（0~1） `indeterminate` `label` `showPercent` `barHeight` | ``FmProgressBar { label: report.message; value: report.fraction }`` |
| `FmProgressRing` | 紧凑位置的进度或忙碌指示（卡片角、行尾）。不要用于整页加载态、有文案的下载 | `value` `indeterminate` `lineWidth` `showPercent` `ringColor` | ``FmProgressRing { indeterminate: true; lineWidth: 3 }`` |
| `FmInfoBar` | 页面级说明/结果提示，可带一个动作与关闭。不要用于 Toast、字段校验、整页三态 | `text` `level` `actionText` `closable` `actionTriggered()` `closed()` | ``FmInfoBar { level: "warning"; text: page.javaWarning; actionText: Tr?.map["retry"] ?? "retry" }`` |
| `FmEmptyState` | 取到数据但一条都没有（没装版本、搜索无结果）。不要用于加载中、出错、单个字段为空 | `title` `description` `iconName` `actionText` `actionPrimary` `actionTriggered()` | ``FmEmptyState { iconName: "folder-open"; title: Tr?.map["mod_browser_no_results"] ?? "empty" }`` |
| `FmLoadingState` | 整块内容区正在等数据。不要用于可量化进度、局部小块、空、错 | `title` `description` `iconName` `spinning` | ``FmLoadingState { title: Tr?.map["plugin_state_loading"] ?? "loading" }`` |
| `FmErrorState` | 取数据失败（网络、磁盘、服务异常）。不要用于字段校验、一次性提示、加载中 | `title` `description` `detailText` `retryText` `iconName` `retried()` | ``FmErrorState { description: page.errorText; detailText: page.errorDetail; retryText: "retry"; onRetried: page.reload() }`` |
| `FmTable` | 多列、需要对照阅读的结构化数据。不要用于一两列的行、卡片内容、行内编辑 | `columns`（`[{key,title,width,align}]`） `rows` `emptyText` `clickable` `rowActivated(i,row)` | ``FmTable { columns: page.cols; rows: page.rows; emptyText: "no rows" }`` |
| `FmScrollView` | **整块内容比可视区高**时的滚动容器（组件画廊、启动期的协议/公告长文、长表单与详情面板）。不要用于列表数据（原生列表视图自己滚，外面再套一层会两条滚动条打架）、多行输入（`FmTextArea` 自己滚）、本来就装得下的内容 | `verticalBarEnabled` `horizontalBarEnabled` `verticalBarAlwaysVisible` `horizontalBarAlwaysVisible` `barThickness` | ``FmScrollView { anchors.fill: parent; ColumnLayout { … } }`` |
| `FmScrollBar` | 给**自己就会滚**的容器贴一条跟随主题的滚动条（List View / Grid View / Flickable 的 `ScrollBar.vertical`）。`FmScrollView` 内部用的就是它。不要给不滚动的容器贴条（永远不出现的滚动条只会让人以为能滚） | `thickness` `alwaysVisible` `policy`（原生） `engaged` | ``ListView { ScrollBar.vertical: FmScrollBar {} }`` |
| `FmIcon` | 界面上的一切图标（唯一的上色入口）。不要用于 FluentUI 控件内部图标、多色插画 | `name` `color` `size` `fallbackUsed` | ``FmIcon { name: "check"; color: Theme?.success ?? "transparent"; size: Theme?.iconSize ?? 0 }`` |
| `FmTabBar` | **同一屏内切换"看哪一组数据"**且各组数量不多（4±2 个）——资源管理页的「模组 / 资源包 / 地图 / 光影」就是它的场景。不要用于：只有一个选项（写个标题就行）、条目多到要滚动（那是 `shell/Navigation.qml`）、表单里的互斥选项（`FmRadio` / `FmComboBox`）、可关闭的多文档页签（本件没有关闭语义） | `items`（`[{key,labelKey,label}]`） `currentKey` `tabRequested(key)` | ``FmTabBar { items: page.tabs; currentKey: page.tab; onTabRequested: page.go(key) }`` |
| `FmDropZone` | **接受从文件管理器拖进来的文件**、且"拖进来"是这一块的主要交互——资源管理页的「把 .jar / .zip 拖到这里」，它同时也是空态。不要用于：只是想让某个列表"顺便"支持拖放（用裸 DropArea 铺在列表上）、界面**内部**的拖拽（列表项排序之类，那不是文件拖放） | `text` `iconName` `active` `dropped(urls)` | ``FmDropZone { text: page.hint; onDropped: page.take(urls) }`` |
| `FmToolButton` | **纯图标**的方形命中区（顶栏的返回/通知/账号、行尾的复制/删除）。不要用于有文字的按钮（`FmButton`）、导航项、整行点击（`FmListItem`） | `iconName` `iconColor` `hoverIconColor` `iconSize` `selected` `side` `badgeText` `enabled` `clicked()` | ``FmToolButton { iconName: "notify"; selected: page.unread > 0; badgeText: page.unread > 0 ? String(page.unread) : "" }`` |

## 三、宿主与对话框组件（页面一般不直接用，但一样登记）

它们在 `qml/components/` 下、也确实是自研件；登记是为了让页面
（例如"设置 → 日志/关于"里放一个对话框宿主预览）不会撞上 R5 的误报。

| 组件 | 用途 | 关键属性 |
|------|------|----------|
| `DialogHost` | 对话框宿主：接 Dialogs 桥的请求、排队、按 kind 选组件、回填答案（`App.qml` 里挂一层） | `queue` `current` `markReady()` `markClosing()` |
| `ToastHost` | 右下角 Toast 队列（`App.qml` 里挂一层；业务侧用 Dialogs.notify() 触发） | `itemHeight` `itemWidth` `itemGap` `itemMargin` `fadeInDuration` |
| `MessageDialog` | info / warning / error 三合一提示框 | `request` `level` `accept()` `cancel()` |
| `ConfirmDialog` | 确认框（确定 -> true，取消 -> false）；页面内使用时可选遮罩与单按钮 | `request` `defaultIsConfirm` `cancelVisible` `modalScrim` `accept()` `cancel()` `activateDefault()` |
| `ModReviewDialog` | 待确认模组的逐项选择框：每项一个 `FmCheckBox`，「禁用 (N) / 模组管理 / 关闭」；`disableRequested(names)` 交给 `ServerMods.disableMods`。页面内浮层用 `Loader.active` 控制存在性 | `rows` `checked` `revision` `titleText` `hintText` `disableText` `manageText` `closeText` `disableRequested(names)` `manageRequested()` `cancelled()` |
| `ServerExitDialog` | 服务器退出质量确认 + AI 分析（从控制台页移到壳层）：任意页面都能弹，`是` / `否（AI 分析日志）`、分析中 / 结果 / 失败同卡切换；由 `App.qml` 直接驱动，不走 DialogHost 队列 | `serverId` `exitInfo` `analyzing` `resultText` `errorText` `promptError` `closeRequested()` `analyzeRequested()` |
| `TextInputDialog` | 单行文本输入框（`ask_text`；页面内直接实例化时打开 `modalScrim`） | `request` `fieldText` `modalScrim` `accept()` `cancel()` `submitted(value)` `cancelled()` |
| `ChoiceDialog` | 选项框（选项即按钮，点了立即作答） | `request` `options` `primaryIndex` `select(value)` |
| `LaunchPreflightDialog` | 启动前体检被拦下时的检查表：逐项结论 + 修复 / 仍然启动 / 关闭 | `report` `busy`；信号 `closeRequested()` `repairRequested()` `launchAnywayRequested()` |
| `TrashDialog` | 回收站弹窗：条目列表、恢复（同名时改名/覆盖/取消三选）、彻底删除、清空 | `rows` `sizeText` `maxDays` `busy` `error`；信号 `closeRequested()` `restoreRequested(id)` `overwriteRequested(id)` `purgeRequested(id)` `emptyRequested()` `openFolderRequested()` |
| `ProgressDialog` | 进度面板（确定进度 / 不确定转圈 / 可取消） | `request` `report` `cancellable` `requestCancel()` |
| `LogView` | 通用日志面板 / 控制台（`qml/pages/dev/LogDemo.qml` 是它的自查页）：ListModel + 列表视图虚拟化、按块裁剪（内存硬上限 `maxLines + trimChunk`）、用户上滚后不再抢滚动位置；日志内容由调用方喂进来，组件不读文件、不碰服务 | `maxLines` `trimChunk` `lineCount` `autoScroll` `searchText` `title` `emptyText` `showToolbar` `append(line,level)` `appendLines(list)` `clear()` `copyAll()` `cleared()` `copied(n)` |

### 3.2 页面内联的表单对话框（三个件）

`DialogHost.qml` 那套是**桥的对话框队列**的视图：请求来自对话框桥，答案按请求 id
回填。有些场景是页面**自己发起**的问答（账号页的"填密码 → 选文件 → 导出"就是一条三步链），
没有桥那边的 id —— 这类用下面三个件，答案走各自的信号就地回到调用方（同 `ConfirmDialog`
为"QML 自己发起的确认"加的 `answered(bool)` 口子）。

| 组件 | 用途 | 关键属性 |
|------|------|----------|
| `AddAccountDialog` | 添加账号表单（微软说明+按钮 / 离线角色名 / 外置三格）；校验只做"空则报错"，业务校验在服务层 | `kind` `errorText` `hintText` `reset()` `submitted(payload)` `cancelled()` |
| `PasswordDialog` | 密码输入（可选"再输一次"核对）；`password: true` 走掩码 | `title` `prompt` `confirmPrompt` `needConfirm` `value` `reset()` `submitted(value)` `cancelled()` |
| `ExportResultDialog` | 导出结果（成功文案 + 文件路径 + 「打开目录」） | `exportPath` `closed()` `openFolderRequested()` |
| `ResourceUpdateDialog` | 模组更新选择：一行一个模组（复选框 + 名字 + `v旧 -> v新`）+ 底部「取消 / 全部更新 / 更新选中」。**不分页**（分页是历史性能妥协，QML 的列表视图会虚拟化）。只做显示与勾选，勾选状态留在自己这儿；点按钮只发信号，不碰服务 | `rows` `checked` `titleText` `headerText` `hintText` `cancelText` `allText` `selectedText` `syncChecked()` `checkedIds()` `allIds()` `cancelled()` `selected(modids)` `allRequested()` |

> 三个件都是"页内浮层"（普通 Item + 遮罩，没有独立窗口），所以**必须用 `Loader.active`
> 控制存在性**而不是 `visible` —— 留着的不可见实例会继续吃键盘焦点。
> 它们的文案键由调用方给（件里不写业务键），当前唯一调用点是
> `qml/pages/settings/AccountSection.qml`。

## 四、新增一个组件要走完的四步

1. **加文件**：`qml/components/FmXxx.qml`。文件头必须写两段注释：**什么时候用它**、
   **什么时候不要用**（靠这个决定用哪个件）；根节点必须有稳定的 `objectName`
   （Gallery 与冒烟测试按它找件，例如 `fmXxx`）。
2. **守纪律**：颜色只来自 `Theme.*`（闸门 R8 拦十六进制字面量）、文案由调用方给或
   来自 `Tr.map[...]`（闸门 R3/R4）、图标走 `FmIcon`（闸门 R2 禁 emoji）、
   不许渐变（闸门 R1）、每一个上下文属性读取都要判空（`Theme?.x ?? 兜底`）。
3. **进白名单**：在本文件的第二节表里加一行（名字 / 用途 / 关键属性 / 最小示例）。
4. **跑闸门**：`python scripts/check_qml_rules.py` 退出码 0（**R9** 会拦住"原生控件漏进界面"，
   见第五.4 节；新件的实现如果用了原生控件，必须同时在闸门的 NATIVE_CONTROL_WRAPPERS 里
   加一行说明它包了什么）；再跑
   `python -m pytest tests/test_components_qml.py -q`（它会实例化**每一个** `Fm*.qml`
   并断言 Gallery 里也有对应实例）。

> 纪律：页面上出现"一次性控件"时**不是**往页面里
> 就地写，而是回到本文件按上面四步补一个通用件 —— 组件清单是锁定的，越用越少而不是越多。

## 五、四条纪律（页面作者最常踩的）

1. **颜色**：`Theme.*` 的 12 个语义色键 ＋ **15 个派生令牌**（`windowBg / windowBgInactive /
   navBg / barBg / cardHover / divider / overlayBg / scrim / textTertiary / accentSoft /
   accentPressed / accentText / itemHover / itemPress / itemCheck`）＋ 字号/间距/圆角/图标尺寸
   十四个设计令牌 ＋ 动效（`durationFast/Normal/Slow`）与布局（`navWidth/titleBarHeight/
   statusBarHeight`）令牌，除此之外没有合法颜色来源（缺陷 D-102 与风险 R-15 就是这么来的）。
   派生令牌由 **Python 侧**从 12 键算出来（`app/bridges/theme_bridge.py: derive_tokens()`）——
   QML 里**不许**自己调 `Qt.rgba` / `Qt.lighter`（闸门 R8 连 `Qt.rgba` 一起拦）。
   界面**锁深色**（5 个预设主题全是深色）：`FluTheme.darkMode` 显式设成它自己的枚举里的
   暗色档（`FluThemeType::DarkMode::Dark`，值 **2**；写成 1 是浅色，那条坑记在 D-139）。
2. **文案**：一律 `Tr.map["键"] ?? "键"`，**不要**在绑定里写 `Tr.t(...)`
   （QML 只跟踪属性读取，语言切换时不会重算 —— 契约第六节决策 1，闸门 R4 静态拦）。
3. **图标**：`FmIcon { name: "check" }`，名字来自 `qml/assets/icons/*.svg`
   （小写 + 连字符，语义命名）。图标上色由 Python 侧的 `image://fmcl-icon` 提供者完成
   （`app/bridges/icon_provider.py`），QML 侧不要自己拼颜色、也不要用 shader 效果上色。
4. **控件**：界面上的一切控件都从**本文件第二节**里挑，**不许直接用 Qt 原生控件**
   （闸门 **R9** 静态拦）。这条的由来不是洁癖：本项目跑的是 QtQuick Controls 的 **Basic**
   样式（main_qml.py 的 create_application() 设的 QT_QUICK_CONTROLS_STYLE），原生控件的
   底色/文字色来自**系统调色板** —— 锁深色的界面里必然是浅色的外来件，而且不跟随
   Theme.*（StartupDialogs / LogDemo /
   TextInputDialog / ProgressDialog 里就有这样的件）。

   **这句话是量过的，不是论述**（像素级证据）：同一块深色底上，
   原生 Button 刷出 **1 片浅色成片**（`#e0e0e0`，270 个 4x4 块，填充率 0.87，
   浅色像素占 5.143%），自研 `FmButton` 是 **0 片 / 0.000%**；
   12 个一级页 + 5 个预设主题 + 画廊两帧的**成片数全是 0**。
   判据见 `tests/visual_metrics.py`（"浅色且不属于任何主题令牌、并聚成近似矩形"），
   断言见 `tests/test_visual_regression.py`，变异证据见 `poc/_verify_rework_d.py --only R9`。

   （写这条时踩过一次坑：把原生类型名加单反引号写进来，`tests/test_components_qml.py`
   的"白名单里不许有不存在的组件"立刻判红 —— 本节里提到 Qt 原生类型名时**一律不加反引号**。）

   R9 的三条边界（写在 `scripts/check_qml_rules.py` 文件头的 R9 那一段，这里给出结论）：

   - **同名包装器**放行：自研件本来就得用原生控件实现（`FmSwitch.qml` 的根节点就是
     Switch）。闸门里有一张显式的 NATIVE_CONTROL_WRAPPERS 表，写清每个包装器允许
     出现哪些原生类型 —— 新增包装器要同时加一行。
   - **附着属性的名字**不算：`ScrollBar.vertical: FmScrollBar {}` 里的 ScrollBar.vertical
     来自 Qt，改不了；判据只认控件的**声明**（类型名后面跟一个对象体）。
   - **零依赖兜底窗**豁免：`qml/FatalError.qml` 在"任何桥都可能坏掉"的前提下必须不读
     Theme / Tr（它由 `main_qml.py: show_fatal_error()` 用**另一个引擎**加载），
     所以只能用原生控件。豁免由 `tests/test_qml_rules_gate.py` 钉住 —— 它一旦真去读
     上下文属性，那条测试先红。
   - **还没拦的**：FluentUI 自己的控件（FluFilledButton / FluTextBox 这类）。
     它们的颜色来自 FluTheme 的 17 个键，与我们的 12 键 + 15 个派生令牌是两套来源，
     混用会出现"同一个界面两种灰"（`FmToolButton.qml` 头部记的顾虑就是这个）；要拦下来
     得先与壳层必需的 FluWindow / FluAppBar / FluTheme 划清界限，已登记为
     候选 **R10**。

> `FmTabBar` / `FmDropZone` 是两个通用件（登记见上表）；
> `ResourceUpdateDialog` 是第三个页内浮层（登记见 3.2 节）。

## 六、音乐播放器组件

这些件放在 `qml/components/music/`，只被音乐页组合使用；仍按通用件登记，
页面才能通过 R5。它们不读服务、不解析歌词，数据一律由 ``Music.player`` /
``Music.library`` / ``Music.search`` 传入。

| 组件 | 用途 | 关键属性 |
|------|------|----------|
| `FmMusicTrackRow` | 所有曲目列表共用的行：本地/歌单/队列/在线/发现 | `index` `uid` `name` `singer` `album` `durationText` `cover` `source` `bestQuality` `isOriginal` `originalName` `playCount` `current` `showSequence` `showAdd` `showRemove` `showMove` `showCopy` `showQuality` `showOriginal` `showPlayCount` `activated(index)` `addRequested(index)` `removeRequested(index)` `moveUpRequested(index)` `moveDownRequested(index)` `contextRequested(index, sceneX, sceneY)` |
| `FmMusicTrackList` | 所有曲目列表共用的 ListView + 空/加载/错误状态 | `model` `player` `variant` `showSequence` `showAdd` `showRemove` `showMove` `showStates` `showEmpty` `emptyTitle` `loading` `error` `retryText` `activated(index)` `addRequested(index)` `removeRequested(index)` `moveUpRequested(index)` `moveDownRequested(index)` `retryRequested()` |
| `FmMusicAddToPlaylist` | 全局“加入歌单”宿主：浮层 + 新建并加入，页面只放一份 | `openFor(track)` `opened` `closed()` |
| `FmMusicLocalView` | 本地音乐：文件夹、扫描进度、曲库列表 | `lib` `player` `addHost` |
| `FmMusicPlaylistSidebar` | 歌单管理左侧栏：系统/自建/网易云歌单、登录与同步入口 | `lib` `account` `playlistActivated()` `playlistContextRequested()` `createRequested()` `loginRequested()` `syncRequested()` |
| `FmMusicLibraryView` | 歌单管理整页：侧边栏 + 曲目 + 排序 + 新建/重命名/删除 + 加入歌单 | `lib` `player` `account` `addHost` |
| `FmMusicMenu` | 音乐页内右键浮动菜单（点空白/Escape/5 秒关闭） | `opened` `items` `openAtScene(x,y)` `close()` `selected(key)` `closed()` |
| `FmMusicAccountDialog` | 网易云扫码登录浮层（歌单侧边栏/设置入口；3.19 增加二维码状态与 VIP/音质详情） | `opened` `account` `closed()` |
| `FmMusicQueueView` | 播放队列：单击跳转、上移、下移、移除、加入歌单 | `player` `addHost` |
| `FmMusicPlayerBar` | 页面底部播放栏：封面、传输、进度、音量、桌面歌词开关、展开 | `player` `expanded` |
| `FmMusicNowPlaying` | 展开播放页：大封面、歌词滚动、完整控制 | `player` `collapseRequested()` |
| `FmMusicOnlineView` | 在线搜索：输入、音源标签、结果、分页、加入歌单、联想词、原唱兜底开关与反馈外链 | `search` `player` `lib` `addHost` |
| `FmMusicPager` | 在线搜索分页：全量页码横向滚动、上下页 | `page` `pageCount` `loading` `pageRequested(page)` |
| `FmMusicPlaylistPicker` | 「加入歌单」页内浮层；勾选已在歌单中的曲目，无歌单时就地新建 | `opened` `playlists` `containedIds` `track` `creating` `closed()` `selected(playlistId, track)` `createRequested(name, track)` |
| `FmMusicDiscoverView` | 发现首页：推荐歌单/排行榜/每日推荐/最新音乐 | `discover` `player` `addHost` |
| `FmMusicPlaylistCard` | 发现页歌单卡片：封面、标题、副标题、播放入口 | `title` `subtitle` `cover` `trackCount` `activated()` `playRequested()` |
| `FmMusicPlaylistDetail` | 歌单详情覆盖层：返回、元信息、播放全部/加入队列、曲目/加入歌单 | `discover` `player` `closeRequested()` |
| `FmMusicOverlayBackdrop` | 覆盖层垫底：背景 + 全屏事件遮罩 | `blockerObjectName` |
| `FmMusicFooterBar` | 主窗口底部音乐控制条：歌名-歌手（40 字截断）、上一首/播放/下一首 | `player` |
| `FmMusicRiskDialog` | B站风控验证提示：浏览器滑块期间的说明与取消 | `cancelRequested()` |

## 七、成就页组件

这些件放在 `qml/components/achievements/`，只被成就四条路由组合使用；仍按通用件
登记，页面才能通过 R5。它们不读服务，数据一律由 Achievements 桥传入。

| 组件 | 用途 | 关键属性 |
|------|------|----------|
| `FmAchievementSummary` | 成就总览卡：总进度、上次同步、登录提示、同步/云端入口 | `summary` `lastSyncAt` `loggedIn` `syncState` `statusText` `statusLevel` `showActions` `syncRequested()` `cloudRequested()` `loginRequested()` |
| `FmAchievementRow` | 成就分类列表行：图标、名称、描述、阶段进度、解锁/满级徽章 | `achievement` `activated()` |
| `FmAchievementResetDialog` | 重置云存档/本地成就的两步确认：危险确认 → 输入短语；不匹配不关窗 | `step1Title` `step1Message` `step2Title` `step2Message` `phrase` `continueText` `confirmText` `cancelText` `mismatchText` `open()` `close()` `confirmed()` `cancelled()` |

> 阶段名由"成就名 + 罗马数字"生成，不显示定义表里的中文 `stage_names`：那会让
> en_US / ja_JP 出现硬编码中文。解锁 Toast 的图标同样由桥按成就 id 换成单色 SVG。

## 八、设置页组件

| 组件 | 用途 | 关键属性 |
|------|------|----------|
| `FmJingduAccountSection` | 设置 AI 分区的净读账号：未登录表单、登录中/失败提示、登录后的用户名/UUID/等级/签名/AI 积分、刷新与退出 | 无外部属性；读 Jingdu 桥的 `available` `loggedIn` `username` `busy` `errorText` `userInfo`，动作走 `Jingdu.login/logout/refreshInfo` |
| `FmGameDirSection` | 设置 → 游戏目录：内置与自定义 .minecraft 目录列表、添加/重命名/移除、切换与打开目录 | 无（读 GameDirs 桥的 `available` `dirs` `activeId`；动作走 `GameDirs.add/rename/remove/activate`） |
| `FmStorageSection` | 设置 → 存储：回收站条目数 / 占用 / 保留天数 / 位置，打开回收站与打开目录 | 无（读 Trash 桥的 `available` `count` `sizeText` `rootPath` `maxDays` `entries`；动作走 `Trash.refresh/restore/restoreOverwrite/purge/empty/openFolder`） |

> 登录是**即时动作**，不属于设置草稿；因此本区块不受底部「保存/取消」影响。


## 九、AGENT 对话组件

这些件放在 `qml/components/agent/`，只被 Agent 页组合使用。它们不直接读服务：
消息、工具卡、待办全部由 Agent 桥传入，确认对话框只发 `answered`。

| 组件 | 用途 | 关键属性 |
|------|------|----------|
| `FmAgentMarkdown` | Markdown 块渲染：标题/段落/引用/列表/表格/代码/水平线 | `blocks` `linkActivated(link)` `copyRequested(text)` |
| `FmAgentMessage` | 用户气泡与助手消息：Markdown、思考折叠、复制/重发 | `message` `isLast` `canRetry` `copyRequested(messageId)` `copyTextRequested(text)` `retryRequested()` `linkActivated(link)` |
| `FmAgentToolCard` | 工具调用卡：名称、参数、状态、结果展开与复制 | `message` `expanded` `copyRequested(text)` |
| `FmAgentSessionList` | 会话列表：新建、选择、重命名、删除入口 | `sessions` `currentSessionId` `busy` `newRequested()` `selectRequested(id)` `renameRequested(id,title)` `deleteRequested(id,title)` |
| `FmAgentTodoPanel` | 待办面板：完成数、状态图标、内容 | `todos` |
| `FmAgentComposer` | 输入区：多行输入、发送/停止、语音按钮、免责声明 | `text` `busy` `loggedIn` `voiceState` `sendRequested(text)` `stopRequested()` `voiceRequested()` `focusInput()` |
| `FmAgentApprovalDialog` | 高危命令/文件修改确认；关闭即拒绝 | `request` `answered(bool)` |
| `FmAgentAskDialog` | ask_user 多问题：单选/多选/自定义/上一题/下一题 | `request` `answered(bool, answers)` |
| `FmAgentSettingsSection` | 设置 AI 分区：模型 / 工具权限 / Skills / 语音 / 净读账号五个页签 | `tab` |
| `FmAgentProviderSettings` | 提供商、API Key/端点、模型、思考开关与强度 | 无（读 Agent 桥） |
| `FmAgentToolSettings` | 33 个工具的三级权限（allow/ask/deny） | 无（读 Agent.tools） |
| `FmAgentSkillSettings` | Skills 列表、新建、打开目录/单项 | 无（读 Agent.skills） |
| `FmAgentVoiceSettings` | 语音模型状态、下载进度、ZIP 导入、打开目录 | 无（读 Agent.voice*） |

> 思考块默认收起，避免长推理占满首屏；工具参数与结果也默认收起。所有颜色只来自
> `Theme.*`，代码/参数的等宽字体是本件唯一的字体族声明。


## 十、插件页组件

设置 → 插件分区、插件管理器、插件市场三处共用的件；数据全部来自 Plugins 桥，
组件自己不碰服务、不弹窗（权限确认与卸载确认由页面编排）。

| 组件 | 用途 | 关键属性 |
|------|------|----------|
| `FmPluginSection` | 设置 → 插件分区概况：说明、打开管理器、已启用/总数、三条使用提示、打开市场 | 无（读 Plugins.initialized / summary） |
| `FmPluginCard` | 管理器单卡：名称/状态、版本/作者、描述、权限标签 3+N、UI 页面数、旧 UI API 标记、错误、权限管理/启停/卸载按钮 | `item`；信号 `managePermissions()` `toggleRequested()` `uninstallRequested()` |
| `FmPluginPermissionDialog` | 安装/启用/管理共用的权限确认：按高/中/低风险分组、已授权标记、授权/拒绝 | `visible` `pluginName` `groups` `busy`；信号 `approved()` `denied()` |
| `FmUpdateSection` | 设置 → 关于的启动器更新：当前版本、检查、状态、下载进度、立即更新 | 无（读 Update 桥） |
