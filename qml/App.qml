// FMCL QML 根窗口。
//
// 结构（自上而下三层）：
//
//   FluWindow                     窗口本体 + **定制 appBar**（shell/AppBar.qml）
//     └ AppBar                    唯一一条顶栏：返回 / 面包屑 / 全局搜索 / 通知 / 账号
//     └ RowLayout                 窗口按钮由 FluAppBar 自带，占右侧 120px
//         ├ Navigation            12 个一级导航项（+ 插件页），切换即 Nav.push(routeId)
//         └ PageStack             页面栈（Nav 的镜像，见 PageStack.qml 的说明）
//     └ StatusBar                 状态文本 / 进度 / 后台任务数
//
// 为什么用 FluWindow：需要标题栏按钮与窗口路由的主窗口用 FluWindow，悬浮窗用原生
// Window。`effect: "normal"` 必须显式写（项目规则禁渐变与亚克力；闸门 R1 只认字面量）。
//
// 本文件里没有一处硬编码颜色（一律 Theme.*）、没有一个中文字面量（一律 Tr?.map[...]）、
// 没有一个 emoji（图标一律 FmIcon / Runtime.iconUrl → qml/assets/icons/*.svg）。
//
// 关于 `Theme?.x ?? 兜底` 的写法：上下文属性在引擎析构时会先被清成 null，而绑定仍排在
// 求值队列里。不判空的话退出阶段每个绑定都会刷一条 `TypeError: … of null`，日志中
// 的 QML 报错判据就永远为真。当前 Qt 版本支持可选链与 `??`，兜底值只在析构瞬间用到。
// 同样的判空写在 shell/ 与 pages/ 里。

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import FluentUI
import "shell"
import "components"
import "components/dialogs"
import "components/music"
import "overlays"

FluWindow {
    id: app
    objectName: "appWindow"

    width: 1280
    height: 800
    minimumWidth: 960
    minimumHeight: 640

    // 主窗口的可见性由**启动流程**决定。
    //
    // 判据要**两段都判**：
    //   * `typeof Startup !== "undefined"` —— 挡住"完全没声明"（抛 ReferenceError）；
    //   * `&& Startup` —— 挡住"已声明但为 null"（引擎析构时上下文属性先被清空，
    //     绑定还排在求值队列里，这时 `Startup.startupActive` 会抛 TypeError）。
    // 只写 `typeof` 的话，退出时的绑定错误守卫会失败。
    //
    // `startupActive` 的语义（含"启动流程没开跑就别藏窗口"这一档）写在
    // app/startup.py 的属主文档里 —— 测试、探针、只装配半个引擎的场景全都靠它
    // 拿到"看得见的主窗口"，而不是靠 FluWindow 自己的 show() 兜底。
    readonly property bool startupActive: (typeof Startup !== "undefined" && Startup) ? Startup.startupActive : false
    visible: !app.startupActive

    //: 游戏崩溃弹窗（GameCrashDialog）：由 Home.crashDialogRequested 打开，
    //: 分析中 / 结果 / 错误三份状态也放在壳层，页面切换不会丢掉这次崩溃。
    //: AI 处理中关闭窗口要先确认；确认后置 true 再 close()。
    property bool allowClose: false
    property bool closeConfirmVisible: false

    onClosing: function (close) {
        if (app.allowClose || typeof Agent === "undefined" || !Agent || !Agent.busy)
            return
        close.accepted = false
        app.closeConfirmVisible = true
    }

    ConfirmDialog {
        anchors.fill: parent
        objectName: "agentCloseConfirm"
        visible: app.closeConfirmVisible
        modalScrim: true
        z: 200
        request: ({"title": Tr?.map["agent_title"] ?? "agent_title",
                   "message": Tr?.map["agent_close_confirm"] ?? "agent_close_confirm",
                   "default": false})
        onAnswered: function (value) {
            app.closeConfirmVisible = false
            if (value) {
                if (typeof Agent !== "undefined" && Agent)
                    Agent.stop()
                app.allowClose = true
                app.close()
            }
        }
    }

    property bool crashDialogVisible: false
    property var crashInfo: ({})
    property bool crashAnalyzing: false
    property string crashResultText: ""
    //: AI 分析正文解析出的 Markdown 块（FmAgentMarkdown 的输入）。结果同时保留原文：
    //: 保存 TXT 写的是原文，界面渲染走块列表。
    property var crashResultBlocks: []
    property string crashErrorText: ""
    property bool crashExporting: false
    property bool crashSharing: false
    property string crashActionMessage: ""
    property string crashActionLevel: "info"
    property string crashShareUrl: ""

    //: 服务器退出质量确认（L-34；3.10 先在控制台页内，3.12 反馈改为壳层全局）。
    //: 服务器不挑页面退出：首页、版本页、模组页都要能看见。服务层只在**非主动
    //: 停止**时留下待确认退出码，这里取走并按到达顺序逐台询问；分析中 / 结果 /
    //: 失败也放在壳层，页面切换不会丢掉这次退出。
    property bool serverExitVisible: false
    property string serverExitVersion: ""
    property int serverExitCode: -1
    property string serverExitInfo: ""
    property bool serverExitAnalyzing: false
    property string serverExitResultText: ""
    property string serverExitErrorText: ""
    property string serverExitPromptError: ""
    property var serverExitQueue: []

    // `autoVisible: false` 是**必须**的：FluWindow 在自己的 `Component.onCompleted` 里
    // 会无条件 `show()`，那一步会把上面这条绑定覆盖掉，于是主窗口在启动画面期间
    // 就露出来了（用户截图里"两层窗口叠在一起"就是这么来的）。
    autoVisible: !app.startupActive

    // 启动画面收起后把主窗口激活一次：启动画面是 `WindowStaysOnTopHint` 的置顶窗，
    // 它自己藏掉之后焦点不一定回到主窗口。
    //
    // 只调 `requestActivate()`，**不调 `raise()`** —— offscreen 平台不支持 raise()，
    // 会打一条 `QtWarningMsg: This plugin does not support raise()`，而 [P0] 冒烟测试
    // 把"未登记的 Qt 警告"当作失败。
    // 置顶窗藏掉之后本来也不缺"提到前面"这一步。
    onVisibleChanged: {
        if (visible)
            app.requestActivate()
    }

    // 项目规则与闸门 R1：材质必须显式关掉（"normal" = 纯色）。
    effect: "normal"

    // 标题走 Runtime（只读运行时信息），与窗口内置 appBar 的同一份文案。
    // 判空是必须的：引擎析构时上下文属性会先被清掉，而求值还排在队列里。
    title: Runtime ? (Runtime.appName + " " + Runtime.appVersion) : ""

    // ── 唯一一条顶栏 ──────────────────────────────────────────────
    // `FluWindow.appBar` 是可替换属性；换掉的代价是必须自己保留
    // `buttonMinimize / buttonMaximize / buttonClose` 与 `layoutStandardbuttons` ——
    // `FluFrameless` 强依赖它们（见 shell/AppBar.qml 的文件头），
    // 所以这里给的是 `FluAppBar` 的**子类**，而不是随便一个 Item。
    appBar: AppBar {
        id: appBar
    }

    ColumnLayout {
        anchors.fill: parent
        spacing: 0

        RowLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            spacing: 0

            Navigation {
                Layout.fillHeight: true
                Layout.preferredWidth: Theme?.navWidth ?? 208
            }

            // 页面区：底色比壳层深一档（`Theme.windowBg` = bg_dark），把页面从导航栏里"沉"下去
            Rectangle {
                Layout.fillWidth: true
                Layout.fillHeight: true
                color: Theme?.windowBg ?? "transparent"

                PageStack {
                    id: pageStack
                    anchors.fill: parent
                }
            }
        }

        // A-12 / K-15：全局底栏只放「曲名 - 歌手 + 上一首/播放/下一首」。
        // 音乐路由内隐藏：页内 FmMusicPlayerBar 已经有完整控制，重复一条没有意义。
        FmMusicFooterBar {
            id: musicFooter
            Layout.fillWidth: true
            Layout.preferredHeight: visible ? 34 : 0
            player: (typeof Music !== "undefined" && Music && Music.ready) ? Music.player : null
            visible: musicFooter.active
                     && !(typeof Nav !== "undefined" && Nav
                          && String(Nav.currentRoute || "").indexOf("music") === 0)
        }

        StatusBar {
            Layout.fillWidth: true
            Layout.preferredHeight: Theme?.statusBarHeight ?? 28
        }
    }

    Component.onCompleted: {
        // 首页是栈底。入口（2.14）只负责建窗与启动流程，路由从这里开始 ——
        // 深链/命令行参数在入口调 Nav.openDeepLink() 即可，那时栈已经有底了。
        if (Nav && Nav.depth === 0)
            Nav.goHome()

        // 顶栏上的可交互项必须登记进 FluFrameless 的命中测试白名单，否则点击会被系统
        // 当成"拖窗口"吃掉 —— QML 侧一个事件都收不到，且**不报错**（见 AppBar 的文件头）。
        var items = (appBar && appBar.interactiveItems) ? appBar.interactiveItems : []
        for (var i = 0; i < items.length; ++i) {
            if (items[i])
                app.setHitTestVisible(items[i])
        }
    }

    //: 把 Markdown 正文解析成渲染块。解析器只有一份（Agent 桥 → services/agent_markdown），
    //: 这里只做"桥缺席时退化为空列表"，让弹窗回退纯文本显示。
    function markdownBlocks(text) {
        if (typeof Agent !== "undefined" && Agent && Agent.markdownBlocks)
            return Agent.markdownBlocks(String(text || ""))
        return []
    }

    // ── 服务器退出确认 ────────────────────────────────────────────
    // `takeExitPrompt` 是权威判据：主动停止不会留下待确认项，返回 null 时直接
    // 忽略这次退出（用户点了停止，不需要再被问“服务器是否正常运行”）。
    function enqueueServerExit(version, code) {
        if (typeof Servers === "undefined" || !Servers)
            return
        var pending = null
        try {
            pending = Servers.takeExitPrompt(String(version || ""))
        } catch (e) {
            pending = null
        }
        if (pending === null || pending === undefined)
            return
        var nextCode = Number(pending)
        if (isNaN(nextCode))
            nextCode = Number(code)
        var queue = app.serverExitQueue.slice()
        queue.push({"version": String(version || ""), "code": nextCode})
        app.serverExitQueue = queue
        if (!app.serverExitVisible)
            app.showNextServerExit()
    }

    function showNextServerExit() {
        if (app.serverExitQueue.length === 0) {
            app.serverExitVisible = false
            return
        }
        var next = app.serverExitQueue[0]
        app.serverExitQueue = app.serverExitQueue.slice(1)
        app.serverExitVersion = String(next.version || "")
        app.serverExitCode = Number(next.code)
        app.serverExitInfo = ""
        try {
            if (typeof Servers !== "undefined" && Servers)
                app.serverExitInfo = String(Servers.formatExitInfo(app.serverExitCode) || "")
        } catch (e) {
            app.serverExitInfo = ""
        }
        app.serverExitAnalyzing = false
        app.serverExitResultText = ""
        app.serverExitErrorText = ""
        app.serverExitPromptError = ""
        app.serverExitVisible = true
    }

    function closeServerExit() {
        if (app.serverExitAnalyzing)
            return
        app.serverExitVisible = false
        app.serverExitVersion = ""
        app.serverExitCode = -1
        app.serverExitInfo = ""
        app.serverExitResultText = ""
        app.serverExitErrorText = ""
        app.serverExitPromptError = ""
        Qt.callLater(app.showNextServerExit)
    }

    //: 关掉崩溃弹窗并清掉本次崩溃的临时状态。
    //: 抽成函数是因为「去装缺失前置」也要走同一条关闭路径（跳转前先收起全屏遮罩）。
    function closeCrashDialog() {
        app.crashDialogVisible = false
        app.crashAnalyzing = false
        app.crashResultText = ""
        app.crashResultBlocks = []
        app.crashErrorText = ""
        app.crashExporting = false
        app.crashSharing = false
        app.crashActionMessage = ""
        app.crashActionLevel = "info"
        app.crashShareUrl = ""
    }

    function analyzeServerExit() {
        if (!app.serverExitVisible || app.serverExitAnalyzing)
            return
        if (typeof Servers === "undefined" || !Servers)
            return
        var target = app.serverExitVersion
        var code = app.serverExitCode
        app.serverExitPromptError = ""
        if (Servers.analyzeCrash(target, code)) {
            app.serverExitAnalyzing = true
            app.serverExitResultText = ""
            app.serverExitErrorText = ""
        } else {
            app.serverExitPromptError = Tr?.map["ai_search_login_required"] ?? "ai_search_login_required"
        }
    }

    Connections {
        target: Nav

        // 导航失败必须**看得见**（"非法链接不许静默"）：状态条显示原因，
        // 10 秒后由 Shell 自动清空（A-09 的语义）。
        function onNavFailed(reason) {
            if (Shell)
                Shell.setStatus(reason, "error")
        }

        // ── 离开守卫 ──────────────────────────────────────────────────
        // 设置域里有未保存改动时跨域导航会被挡下（`app/bridges/nav_bridge.py`
        // 的 `setLeaveGuard`），这里弹**一次**确认框：
        //   * 「确定」= 丢弃草稿并离开 —— 先让设置桥还原预览，再 `confirmLeave(true)`；
        //   * 「取消」= 留下，`confirmLeave(false)` 取消那次导航。
        // 顺序不能反：先压栈再丢弃的话，用户会看到设置页一闪而过。
        function onLeaveBlocked(domain, routeId) {
            var source = (typeof Nav !== "undefined" && Nav)
                    ? String(Nav.pendingLeaveSource || "") : ""
            var isConfig = source === "servers/detail/config"
            var count = 0
            if (isConfig && typeof ServerConfig !== "undefined" && ServerConfig)
                count = ServerConfig.dirtyCount
            else if (typeof Settings !== "undefined" && Settings)
                count = Settings.changeCount
            var title = isConfig
                    ? (Tr?.map["server_config_close_confirm_title"] ?? "server_config_close_confirm_title")
                    : (Tr?.map["settings_title"] ?? "settings_title")
            var messageKey = isConfig ? "server_config_close_confirm_msg" : "settings_unsaved_confirm"
            var message = (typeof Tr !== "undefined" && Tr)
                    ? Tr.tf(messageKey, {"count": count})
                    : messageKey
            dialogHost.showPrompt({"title": title, "message": message, "default": false})
        }
    }

    //: 壳层提示的答案（上面那个确认框）：只有设置域的离开守卫会用到它。
    Connections {
        target: dialogHost

        function onPromptAnswered(ok) {
            var source = (typeof Nav !== "undefined" && Nav)
                    ? String(Nav.pendingLeaveSource || "") : ""
            if (!ok) {
                if (Nav)
                    Nav.confirmLeave(false)
                return
            }
            if (source === "servers/detail/config") {
                if (typeof ServerConfig !== "undefined" && ServerConfig)
                    ServerConfig.discardDraft()
            } else if (typeof Settings !== "undefined" && Settings) {
                Settings.discardDraft()
            }
            if (Nav)
                Nav.confirmLeave(true)
        }
    }

    // ── 启动流程 → 界面 ──────────────────────────────────────────
    // 这两个信号必须有人接：`Startup.statusChanged`
    // 只被 Splash 读（那是画面内的一条文案），`coreFailed` 压根没有消费者 ——
    // 于是"启动器初始化失败"这条路在 QML 界面上**完全看不见**（主窗口照常显示、
    // 状态条空空如也、也没有任何提示）。期望语义是"状态栏报错 + 弹错误框"，
    // 这里只是把弹窗改成 Toast：
    // 启动失败发生在主线程的轮询里，用模态对话框会自己等自己。
    Connections {
        target: (typeof Startup !== "undefined" && Startup) ? Startup : null

        function onStatusChanged(key, level) {
            if (!Shell)
                return
            // Python 侧给的是 **i18n 键名**（它不持有界面文案），翻译在 QML 侧做
            Shell.setStatus(Tr ? (Tr?.map[key] ?? key) : key, level)
        }

        function onCoreFailed(titleKey, message) {
            var title = Tr ? (Tr?.map[titleKey] ?? titleKey) : titleKey
            // 状态条显示**具体原因**（旧实现 `_show_init_error` 就是先 `set_status(错误文本)`），
            // 标题与原因一起进 Toast。这里**不做字符串拼接**：拼接就需要一个分隔符字面量，
            // 而闸门 R3 连全角冒号都算硬编码文本（第一版就是被它拦下的）—— 文案属于语言文件。
            if (Shell)
                Shell.setStatus(message, "error")
            if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.available)
                Dialogs.notify({"level": "error", "message": title, "subtitle": message, "icon": "error"})
        }
    }

    // ── 首页 ──────────────────────────────────────────────────────
    // 首页桥把"游戏进程那边发生的事"转成信号发过来，这里负责**落到壳层**：
    // 状态条文案、窗口最小化、崩溃提示、公告重看。
    //
    // 为什么不让 `Home` 直接调 `Shell` / 自己弹 Toast：桥里已经有一份"哪个键翻成哪句话"
    // 的表（`home_bridge._status_text`），但"这句话显示在状态条上还是弹成 Toast"是
    // **壳层的决定**（状态条 10 秒自动清空、Toast 要排队）。分开之后首页桥不用知道壳层长什么样。
    Connections {
        target: (typeof Home !== "undefined" && Home) ? Home : null

        function onStatusMessage(text, level) {
            if (Shell)
                Shell.setStatus(text, level)
        }

        function onMinimizeWindowRequested() {
            // B-03 的最小化开关：游戏窗口出现后才最小化（旧实现 `self.iconify()`）
            app.showMinimized()
        }

        function onCrashDetected(exitCode, message) {
            if (Shell)
                Shell.setStatus(message, "error")
        }

        function onCrashDialogRequested(exitCode, info) {
            app.crashInfo = info || ({})
            app.crashAnalyzing = false
            app.crashResultText = ""
            app.crashResultBlocks = []
            app.crashErrorText = ""
            app.crashExporting = false
            app.crashSharing = false
            app.crashActionMessage = ""
            app.crashActionLevel = "info"
            app.crashShareUrl = ""
            app.crashDialogVisible = true
        }

        function onCrashAnalysisStarted() {
            app.crashAnalyzing = true
            app.crashResultText = ""
            app.crashResultBlocks = []
            app.crashErrorText = ""
        }

        function onCrashAnalysisReady(text) {
            app.crashAnalyzing = false
            app.crashResultText = String(text)
            // 渲染与保存分开：界面用解析块，保存 TXT 仍写原文（markdown 源码）。
            app.crashResultBlocks = app.markdownBlocks(text)
            app.crashErrorText = ""
        }

        function onCrashAnalysisFailed(message) {
            app.crashAnalyzing = false
            app.crashResultBlocks = []
            app.crashErrorText = String(message)
        }

        //: 崩溃弹窗"下一步"动作的结果：只回一行提示，不额外弹窗。
        function onCrashActionFinished(action, ok, message) {
            app.crashActionLevel = ok ? "success" : "error"
            app.crashActionMessage = String(message || "")
        }

        function onCrashExportStarted() {
            app.crashExporting = true
            app.crashActionLevel = "info"
            app.crashActionMessage = Tr?.map["crash_export_started"] ?? "crash_export_started"
            app.crashShareUrl = ""
        }

        function onCrashExportFinished(path, message) {
            app.crashExporting = false
            app.crashActionLevel = "success"
            app.crashActionMessage = String(message)
            app.crashShareUrl = ""
        }

        function onCrashExportFailed(message) {
            app.crashExporting = false
            app.crashActionLevel = "error"
            app.crashActionMessage = String(message)
        }

        function onCrashShareStarted() {
            app.crashSharing = true
            app.crashActionLevel = "info"
            app.crashActionMessage = Tr?.map["crash_share_uploading"] ?? "crash_share_uploading"
            app.crashShareUrl = ""
        }

        function onCrashShareFinished(url, message) {
            app.crashSharing = false
            app.crashShareUrl = String(url)
            var copied = false
            try {
                if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.set_clipboard)
                    copied = Dialogs.set_clipboard(String(url))
            } catch (e) {
                copied = false
            }
            if (copied) {
                app.crashActionLevel = "success"
                app.crashActionMessage = String(message)
            } else {
                app.crashActionLevel = "warning"
                app.crashActionMessage = Tr?.map["crash_share_link_ready"] ?? "crash_share_link_ready"
            }
        }

        function onCrashShareFailed(message) {
            app.crashSharing = false
            app.crashActionLevel = "error"
            app.crashActionMessage = String(message)
        }

        function onCrashSaveFinished(path, message) {
            app.crashActionLevel = "success"
            app.crashActionMessage = String(message)
        }

        function onCrashSaveFailed(message) {
            app.crashActionLevel = "error"
            app.crashActionMessage = String(message)
        }

        function onNoticeRequested() {
            if (typeof Startup !== "undefined" && Startup)
                Startup.replayNotice()
        }
    }

    // ── 服务器退出 / AI 分析（3.10 L-34；3.12 反馈移到壳层）─────────────
    // 退出信号由 bridge 从 worker 队列投递到主线程；这里只排队和显示。分析结果
    // 也按 version 对齐，避免 A 服的分析结果串到 B 服的确认框。
    Connections {
        target: (typeof Servers !== "undefined" && Servers) ? Servers : null

        function onServerExited(version, code) {
            app.enqueueServerExit(String(version), Number(code))
        }

        function onCrashAnalysisReady(version, text) {
            if (!app.serverExitVisible || String(version) !== app.serverExitVersion)
                return
            app.serverExitAnalyzing = false
            var content = String(text || "")
            if (content.length === 0) {
                app.serverExitResultText = ""
                app.serverExitErrorText = (Tr?.map["crash_analyze_failed"] ?? "crash_analyze_failed")
                        .split("{error}").join("")
                return
            }
            app.serverExitResultText = content
            app.serverExitErrorText = ""
        }

        function onCrashAnalysisFailed(version, error) {
            if (!app.serverExitVisible || String(version) !== app.serverExitVersion)
                return
            app.serverExitAnalyzing = false
            app.serverExitResultText = ""
            app.serverExitErrorText = (Tr?.map["crash_analyze_failed"] ?? "crash_analyze_failed")
                    .split("{error}").join(String(error || ""))
        }
    }

    // 净读登录状态变化后让 AGENT 桥重读 Token（顶栏快速提问的可见性靠它）。
    Connections {
        target: (typeof Jingdu !== "undefined" && Jingdu) ? Jingdu : null

        function onChanged() {
            if (typeof Agent !== "undefined" && Agent)
                Agent.refresh();
        }
    }

    // AGENT（3.22）：错误、Token 过期与语音不可用都从桥发到壳层，页面切走也不会丢。
    Connections {
        target: (typeof Agent !== "undefined" && Agent) ? Agent : null

        function onNoticeRequested(message, level) {
            if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.available)
                Dialogs.notify({"level": String(level), "message": String(message), "icon": "agent"});
        }
    }

    // 成就（3.21）：解锁 Toast 与同步结果都只在壳层挂一次。
    // 页面会在分类 / 详情 / 云端三条路由上同时存在，各页自己接会重复弹。
    Connections {
        target: (typeof Achievements !== "undefined" && Achievements) ? Achievements : null

        function onUnlockNotice(payload) {
            if (!payload || typeof Dialogs === "undefined" || !Dialogs || !Dialogs.available)
                return;
            var title = String(payload.title || "");
            Dialogs.notify({
                "level": "success",
                "title": title,
                "message": title,
                "subtitle": String(payload.subtitle || ""),
                "icon": String(payload.icon || "trophy"),
                "duration_ms": 6000
            });
        }

        function onNoticeRequested(message, level) {
            if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.available)
                Dialogs.notify({"level": String(level), "message": String(message), "icon": "trophy"});
        }
    }

    // 存档备份（3.14）：Toast **只在这里挂一次**。备份页在主从 / 设置两条路由上
    // 会同时存在两个页面实例，若各页都接 `noticeRequested`，一次保存/备份会弹两条。
    Connections {
        target: (typeof Backups !== "undefined" && Backups) ? Backups : null

        function onNoticeRequested(message, level) {
            if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.available)
                Dialogs.notify({"level": String(level), "message": String(message), "icon": "backup"});
        }
    }

    // 基岩版（3.15）：同样只在壳层挂一次 Toast / 状态条 / 浏览器打开。
    // 页面不自己弹 Toast，避免主从、详情、下载三条路由复用同一个桥时重复提示。
    Connections {
        target: (typeof Bedrock !== "undefined" && Bedrock) ? Bedrock : null

        function onNoticeRequested(message, level) {
            if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.available)
                Dialogs.notify({"level": String(level), "message": String(message), "icon": "bedrock"});
        }

        function onStatusMessage(text, level) {
            if (typeof Shell !== "undefined" && Shell)
                Shell.setStatus(String(text), String(level));
        }

        function onMsaCodeReady(code, uri) {
            if (String(uri).length > 0)
                Qt.openUrlExternally(String(uri));
        }
    }

    // 音乐（3.16）：Toast / 状态条同样只在壳层挂一次；页面切本地/队列不重复。
    Connections {
        target: (typeof Music !== "undefined" && Music) ? Music : null

        function onNoticeRequested(message, level) {
            if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.available)
                Dialogs.notify({"level": String(level), "message": String(message), "icon": "music"});
        }

        function onStatusMessage(text, level) {
            if (typeof Shell !== "undefined" && Shell)
                Shell.setStatus(String(text), String(level));
        }
    }

    // 版本页桥（3.2）只发状态条文案：游戏状态、崩溃提示、最小化仍然由**首页桥**发
    // （它是常驻的那个，见 `app/bridges/version_bridge.py` 模块文档第 1 条）——
    // 这里再挂一次 `onCrashDetected` 就会出现两个 Toast。
    Connections {
        target: (typeof Versions !== "undefined" && Versions) ? Versions : null

        function onStatusMessage(text, level) {
            if (Shell)
                Shell.setStatus(text, level)
        }
    }

    // 壳层的"查看公告"请求（顶栏铃铛）→ 启动流程重看公告。
    // 没有公告时给一句话：按钮点下去什么都不发生是最难排查的那种"坏"。
    Connections {
        target: (typeof Shell !== "undefined" && Shell) ? Shell : null

        function onNoticeRequested() {
            if (typeof Startup !== "undefined" && Startup && Startup.hasNotice) {
                Startup.replayNotice()
                return
            }
            if (Shell)
                Shell.setStatus(Tr?.map["notice_none"] ?? "notice_none", "info")
        }
    }

    // ── 启动画面（任务 2.14）────────────────────────────────────────
    // 单独的顶层窗口，显示/隐藏在 Python 侧决定（app/startup.py 的 4 条竞争退出路径）。
    Splash {}

    // ── 启动链条：协议 → 公告 → 预下载（A-21 / A-22 / A-23）──────────
    // 这两个弹窗由**启动流程**驱动（不是 2.13 的对话框宿主）：它们必须在主窗口还没
    // 显示、宿主还没握手之前就能弹出来。视图在 StartupDialogs.qml。
    StartupDialogs {
        anchors.fill: parent
        z: 200
    }

    // ── 游戏崩溃 / AI 分析弹窗（3.10 补充）────────────────────────────
    // 必须盖住整窗（不只页面内容区）：游戏可能在用户停留在任意页面时崩溃。
    // 数据由 Home 桥整理（diagnose_crash 在 services/crash_service.py），这里只显示。
    GameCrashDialog {
        id: gameCrashDialog
        anchors.fill: parent
        z: 150
        visible: app.crashDialogVisible
        crashInfo: app.crashInfo
        analyzing: app.crashAnalyzing
        resultText: app.crashResultText
        resultBlocks: app.crashResultBlocks
        errorText: app.crashErrorText
        exporting: app.crashExporting
        sharing: app.crashSharing
        actionMessage: app.crashActionMessage
        actionLevel: app.crashActionLevel
        shareUrl: app.crashShareUrl
        onCloseRequested: app.closeCrashDialog()
        onAnalyzeRequested: {
            if (typeof Home !== "undefined" && Home)
                Home.requestCrashAnalysis()
        }
        onActionRequested: function (id) {
            if (typeof Home !== "undefined" && Home)
                Home.crashAction(String(id))
        }
        //: 缺失依赖的「安装」：收起弹窗，带着实例的版本去资源浏览里搜这个 mod id。
        //: 只带 version（版本 ID）—— 加载器由 ModBrowser.activate 从已装版本反推。
        onDependencyInstallRequested: function (modId) {
            var query = String(modId || "")
            if (query.length === 0)
                return
            var version = String((app.crashInfo && app.crashInfo.instanceId) || "")
            app.closeCrashDialog()
            if (typeof Nav !== "undefined" && Nav)
                Nav.push("resources/browse", {"version": version, "query": query})
        }
        onOpenFileRequested: function (kind) {
            if (typeof Home !== "undefined" && Home)
                Home.openCrashFile(String(kind))
        }
        onExportRequested: function (path) {
            if (typeof Home !== "undefined" && Home)
                Home.exportCrashReport(String(path))
        }
        onShareRequested: {
            if (typeof Home !== "undefined" && Home)
                Home.shareCrashLog()
        }
        onSaveResultRequested: function (path) {
            if (typeof Home !== "undefined" && Home)
                Home.saveCrashAnalysis(String(path))
        }
        onCopyRequested: function (text) {
            var copied = false
            try {
                if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.set_clipboard)
                    copied = Dialogs.set_clipboard(String(text || ""))
            } catch (e) {
                copied = false
            }
            app.crashActionLevel = copied ? "success" : "error"
            app.crashActionMessage = copied
                    ? (Tr?.map["agent_copied"] ?? "agent_copied")
                    : (Tr?.map["agent_copy_failed"] ?? "agent_copy_failed")
        }
    }

    // ── 启动前体检被拦下（批次 1）────────────────────────────────────
    // 由 `Preflight` 桥驱动：报告里有 block 项时 GameService 不会真的启动，
    // 弹窗给出"修复 / 仍然启动 / 关闭"三个出口。
    LaunchPreflightDialog {
        id: launchPreflightDialog
        anchors.fill: parent
        z: 148
        visible: (typeof Preflight !== "undefined" && Preflight && Preflight.blocked) ? true : false
        report: (typeof Preflight !== "undefined" && Preflight) ? Preflight.report : ({})
        onCloseRequested: {
            if (typeof Preflight !== "undefined" && Preflight)
                Preflight.dismiss()
        }
        onRepairRequested: {
            if (typeof Preflight !== "undefined" && Preflight)
                Preflight.repair()
        }
        onLaunchAnywayRequested: {
            if (typeof Preflight !== "undefined" && Preflight)
                Preflight.launchAnyway()
        }
    }

    //: 体检警告（不拦启动时）走状态条。
    Connections {
        target: (typeof Preflight !== "undefined" && Preflight) ? Preflight : null

        function onStatusMessage(text, level) {
            if (Shell)
                Shell.setStatus(text, level)
        }
    }

    // ── 服务器退出质量确认（3.10 L-34；3.12 反馈全局化）────────────────
    // 与游戏崩溃窗同层：游戏崩溃优先（z 150），服务器退出在它下面排队；两者都
    // 在任意页面可弹，不能塞进页面内容区。
    // 用 Loader 按需创建：没有退出事件时连对象都不存在，既不给启动期增加
    // 一批隐藏控件，也不会在不可见时继续吃键盘焦点（与 ModReviewDialog 同一纪律）。
    Loader {
        id: serverExitLoader
        anchors.fill: parent
        z: 145
        active: app.serverExitVisible

        sourceComponent: ServerExitDialog {
            anchors.fill: parent
            serverId: app.serverExitVersion
            exitInfo: app.serverExitInfo
            analyzing: app.serverExitAnalyzing
            resultText: app.serverExitResultText
            errorText: app.serverExitErrorText
            promptError: app.serverExitPromptError
            onCloseRequested: app.closeServerExit()
            onAnalyzeRequested: app.analyzeServerExit()
        }
    }

    // ── 音乐歌单详情覆盖层 ────────────────────────────────────────
    // 与展开播放页同一层：从发现页打开后盖住导航 + 页面，避免点穿。
    Loader {
        anchors.fill: parent
        z: 79
        active: (typeof Music !== "undefined" && Music && Music.ready && Music.discover
                 && String(Music.discover.detailId || "").length > 0) ? true : false
        source: "components/music/FmMusicPlaylistDetail.qml"
        onLoaded: {
            item.discover = Qt.binding(function () { return Music ? Music.discover : null; });
            item.player = Qt.binding(function () { return Music ? Music.player : null; });
            item.closeRequested.connect(function () {
                if (typeof Music !== "undefined" && Music && Music.discover)
                    Music.discover.closePlaylist();
            });
        }
    }

    // ── B站风控验证提示（3.28 K-30）────────────────────────────────
    // 播放器在任意页面都可能触发跨源兜底风控；浏览器里的滑块由服务层打开，
    // 这里只提示 + 提供取消。z 在播放覆盖层之上、对话框宿主之下。
    Loader {
        anchors.fill: parent
        z: 85
        active: (typeof Music !== "undefined" && Music && Music.biliRiskVisible) ? true : false
        source: "components/music/FmMusicRiskDialog.qml"
        onLoaded: {
            item.cancelRequested.connect(function () {
                if (typeof Music !== "undefined" && Music)
                    Music.cancelBiliRisk()
            })
        }
    }

    Connections {
        target: (typeof Music !== "undefined" && Music) ? Music : null
        function onBiliRiskFailed(message) {
            if (typeof Dialogs !== "undefined" && Dialogs)
                Dialogs.notify({"level": "warning", "message": String(message || "")})
        }
    }

    // 更新安装程序已启动：给安装器一点启动时间再走正常关闭链（退出清理照常跑）。
    Timer {
        id: updateQuitTimer
        interval: 800
        onTriggered: {
            app.allowClose = true
            app.close()
        }
    }

    Connections {
        target: (typeof Update !== "undefined" && Update) ? Update : null
        function onInstallerStarted() { updateQuitTimer.start() }
        function onUpdateAvailable(version, notes) {
            if (typeof Dialogs !== "undefined" && Dialogs && String(Update.statusText || "").length > 0)
                Dialogs.notify({"level": "info", "message": String(Update.statusText)})
        }
    }

    // ── 音乐展开播放页 ────────────────────────────────────────────
    // 放在壳层而不是音乐页里：FMP 的展开页盖住导航 + 页面，根节点必须有全屏
    // 遮罩，否则点空白处会穿到下面的导航/页面。播放栏自己的展开按钮只改
    // Music.expanded，这里统一实例化，样式与页面无关。
    Loader {
        anchors.fill: parent
        z: 80
        active: (typeof Music !== "undefined" && Music && Music.ready && Music.expanded) ? true : false
        source: "components/music/FmMusicNowPlaying.qml"
        onLoaded: {
            item.player = Qt.binding(function () { return Music ? Music.player : null; });
            item.collapseRequested.connect(function () {
                if (typeof Music !== "undefined" && Music)
                    Music.setExpanded(false);
            });
        }
    }

    // ── 对话框宿主与 Toast（任务 2.13）──────────────────────────────
    // 两者在 Component.onCompleted 里调 Dialogs.markReady() —— 这是 QtUIPort 从
    // "整体退化为 NullUIPort" 切到"真的把请求送到 QML"的那一步（见 dialogs/README.md）。
    DialogHost {
        id: dialogHost
        anchors.fill: parent
        z: 100
    }

    ToastHost {
        anchors.fill: parent
        z: 90
    }

    // ── 三悬浮窗（任务 2.15）──────────────────────────────────────
    // 它们自己就是顶层原生 Window（不是本窗口的子项），在这里实例化只是为了随根组件
    // 一起创建/销毁；可见性由 Overlay 桥的语义位控制。
    MonitorOverlay {}

    DesktopLyricOverlay {}
}
