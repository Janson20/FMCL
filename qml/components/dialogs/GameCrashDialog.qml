// GameCrashDialog.qml —— 游戏客户端崩溃提示 + AI 分析弹窗。
//
// 与 2.13 的 DialogHost 不同：这个弹窗由**壳层**直接驱动（App.qml 接
// Home.crashDialogRequested），因为它必须覆盖整个窗口，而不是某个页面的内容区。
//
// 数据全部来自 Home 桥的崩溃快照：
//   { exitCode, message, hasCrashReport, hasGameLog, hasDebugLog,
//     hasJvmCrashLog, diagnoses: [{name, cause, advice}], canAnalyze }
// 诊断文本由 services/crash_service.py 的 CRASH_TYPES 提供（服务层的中文数据，
// 旧界面同样原样展示）；本组件不自己判崩溃类型。
//
// 导出/分享也是"桥做事、这里只发意图"：FileDialog 选完路径后发
// exportRequested(path)，分享按钮发 shareRequested()；ZIP 打包与上传分别在
// services/crash_service.py / api/logshare.py，异步由 HomeBridge 调度，
// 进度/结果/错误通过 App.qml 的属性回灌。
//
// 纪律：颜色只来自 Theme.*（R8）、图标走 FmIcon/FmToolButton（R2）、文案走
// Tr.map/桥翻译（R3/R4）、只用 qml/components 里的 Fm*（R9）。

import QtQuick
import QtQuick.Layouts
import QtQuick.Dialogs
import ".."
import "../agent"

Item {
    id: root
    objectName: "gameCrashDialog"

    property var crashInfo: ({})
    property bool analyzing: false
    property string resultText: ""
    //: AI 分析正文的 Markdown 块（App.qml 用 Agent.markdownBlocks 解析后传进来）。
    //: 为空时回退纯文本显示 —— 解析失败不能让结果凭空消失。
    property var resultBlocks: []
    property string errorText: ""
    property bool exporting: false
    property bool sharing: false
    property string actionMessage: ""
    property string actionLevel: "info"
    property string shareUrl: ""
    property string exportFileName: ""
    property string saveFileName: ""

    readonly property bool busy: exporting || sharing

    signal closeRequested()
    signal analyzeRequested()
    signal openFileRequested(string kind)
    signal exportRequested(string path)
    signal shareRequested()
    signal saveResultRequested(string path)
    //: Markdown 代码块的复制按钮（转给壳层写剪贴板并显示提示）。
    signal copyRequested(string text)
    //: 崩溃弹窗里的"下一步"动作（禁用最近模组 / 重试启动 / 打开实例目录 / 换 Java / 校验文件）。
    signal actionRequested(string id)

    readonly property var diagnoses: (crashInfo && crashInfo.diagnoses) ? crashInfo.diagnoses : []
    //: 由桥补好 labelKey 的动作列表：`[{id, labelKey}]`。
    readonly property var actions: (crashInfo && crashInfo.actions) ? crashInfo.actions : []

    //: 「哪个模组 / 缺了什么」的结论（services/crash_mods.py）。
    readonly property var modInfo: (crashInfo && crashInfo.modAnalysis) ? crashInfo.modAnalysis : ({})
    readonly property var crashMods: modInfo.mods ? modInfo.mods : []
    readonly property var crashMissing: modInfo.missingDependencies ? modInfo.missingDependencies : []
    readonly property var crashIncompatible: modInfo.incompatible ? modInfo.incompatible : []
    readonly property var crashDuplicates: modInfo.duplicates ? modInfo.duplicates : []
    readonly property var crashKeywords: modInfo.keywords ? modInfo.keywords : []
    readonly property bool hasModAnalysis: (crashMods.length + crashMissing.length
                                            + crashIncompatible.length + crashDuplicates.length
                                            + crashKeywords.length) > 0
    readonly property bool hasResult: resultText.length > 0
    readonly property bool canAnalyze: !!(crashInfo && crashInfo.canAnalyze)
    readonly property bool hasCrashReport: !!(crashInfo && crashInfo.hasCrashReport)
    readonly property bool hasGameLog: !!(crashInfo && crashInfo.hasGameLog)
    readonly property bool hasJvmCrashLog: !!(crashInfo && crashInfo.hasJvmCrashLog)
    //: 三种“能打开的现场文件”都没有时，给一句旧实现同义的说明。
    readonly property bool hasAnyArtifact: hasCrashReport || hasGameLog || hasJvmCrashLog
    readonly property string messageText: (crashInfo && crashInfo.message)
                                          ? String(crashInfo.message) : ""

    Rectangle {
        objectName: "gameCrashScrim"
        anchors.fill: parent
        color: Theme?.bgDark ?? "transparent"
        opacity: 0.55
    }

    MouseArea { anchors.fill: parent }

    //: 结论类型 → 一句说明（每个键都写字面量：静态扫描与语言切换都能覆盖）。
    function modReasonText(reason) {
        var value = String(reason || "")
        if (value === "confirmed")
            return Tr?.map["crash_mod_reason_confirmed"] ?? "crash_mod_reason_confirmed"
        if (value === "mixin")
            return Tr?.map["crash_mod_reason_mixin"] ?? "crash_mod_reason_mixin"
        if (value === "suspected")
            return Tr?.map["crash_mod_reason_suspected"] ?? "crash_mod_reason_suspected"
        if (value === "stack")
            return Tr?.map["crash_mod_reason_stack"] ?? "crash_mod_reason_stack"
        if (value === "dependency")
            return Tr?.map["crash_mod_reason_dependency"] ?? "crash_mod_reason_dependency"
        return value
    }

    //: 「名称 (版本/文件) · 结论类型」
    function modRowText(row) {
        if (!row)
            return ""
        var label = String(row.label || "")
        var version = String(row.version || "")
        var file = String(row.fileName || "")
        var suffix = ""
        if (version.length > 0)
            suffix = " (" + version + ")"
        else if (file.length > 0)
            suffix = " (" + file + ")"
        return label + suffix + " · " + modReasonText(row.reason)
    }

    FmCard {
        objectName: "gameCrashCard"
        anchors.centerIn: parent
        width: Math.min(680, Math.max(420, parent.width - 2 * (Theme?.spacingXl ?? 24)))
        height: Math.min(640, Math.max(420, parent.height - 2 * (Theme?.spacingXl ?? 24)))
        padding: Theme?.spacingLg ?? 16

        RowLayout {
            objectName: "gameCrashHeader"
            Layout.fillWidth: true
            spacing: Theme?.spacingSm ?? 8

            FmIcon {
                name: "crash"
                color: Theme?.error ?? "transparent"
                size: Theme?.fontSizeTitle ?? 18
                Layout.alignment: Qt.AlignVCenter
            }

            Text {
                objectName: "gameCrashTitle"
                Layout.fillWidth: true
                text: Tr?.map["crash_title"] ?? "crash_title"
                color: Theme?.textPrimary ?? "transparent"
                font.pixelSize: Theme?.fontSizeTitle ?? 18
                font.bold: true
                elide: Text.ElideRight
            }

            FmToolButton {
                objectName: "gameCrashCloseTop"
                iconName: "close"
                onClicked: root.closeRequested()
            }
        }

        Text {
            objectName: "gameCrashMessage"
            Layout.fillWidth: true
            text: root.messageText
            color: Theme?.textPrimary ?? "transparent"
            font.pixelSize: Theme?.fontSizeBase ?? 12
            wrapMode: Text.WordWrap
        }

        RowLayout {
            objectName: "gameCrashFileTags"
            Layout.fillWidth: true
            spacing: Theme?.spacingXs ?? 4

            FmTag {
                objectName: "gameCrashReportTag"
                visible: root.hasCrashReport
                text: Tr?.map["crash_report"] ?? "crash_report"
                level: "error"
            }

            FmTag {
                objectName: "gameCrashLogTag"
                visible: root.hasGameLog
                text: Tr?.map["crash_game_log"] ?? "crash_game_log"
                level: "warning"
            }

            FmTag {
                objectName: "gameCrashJvmTag"
                visible: root.hasJvmCrashLog
                text: Tr?.map["crash_jvm_log"] ?? "crash_jvm_log"
                level: "warning"
            }

            Item { Layout.fillWidth: true }
        }

        Text {
            objectName: "gameCrashNoReportHint"
            Layout.fillWidth: true
            visible: !root.hasAnyArtifact && !root.analyzing
            text: Tr?.map["crash_no_report_hint"] ?? "crash_no_report_hint"
            color: Theme?.textSecondary ?? "transparent"
            font.pixelSize: Theme?.fontSizeSmall ?? 11
            wrapMode: Text.WordWrap
        }

        FmLoadingState {
            objectName: "gameCrashLoading"
            visible: root.analyzing
            Layout.fillWidth: true
            Layout.fillHeight: true
            title: Tr?.map["crash_analyzing"] ?? "crash_analyzing"
        }

        FmScrollView {
            id: crashScroll
            objectName: "gameCrashScroll"
            visible: !root.analyzing
            Layout.fillWidth: true
            Layout.fillHeight: true

            Column {
                width: Math.max(0, crashScroll.availableWidth)
                spacing: Theme?.spacingSm ?? 8

                Repeater {
                    objectName: "gameCrashDiagnoses"
                    model: root.diagnoses

                    delegate: Rectangle {
                        objectName: "gameCrashDiagnosis"
                        required property var modelData
                        required property int index

                        width: parent.width
                        height: diagnosisColumn.implicitHeight + 2 * (Theme?.spacingSm ?? 8)
                        radius: Theme?.radiusMd ?? 6
                        color: Theme?.bgMedium ?? "transparent"
                        border.width: 1
                        border.color: Theme?.cardBorder ?? "transparent"

                        Column {
                            id: diagnosisColumn
                            anchors.left: parent.left
                            anchors.right: parent.right
                            anchors.top: parent.top
                            anchors.margins: Theme?.spacingSm ?? 8
                            spacing: Theme?.spacingXs ?? 2

                            Text {
                                objectName: "gameCrashDiagnosisName"
                                width: parent.width
                                text: String(modelData.name || "")
                                color: Theme?.error ?? "transparent"
                                font.pixelSize: Theme?.fontSizeBase ?? 12
                                font.bold: true
                                wrapMode: Text.WordWrap
                            }

                            Text {
                                objectName: "gameCrashDiagnosisCause"
                                width: parent.width
                                visible: text.length > 0
                                text: String(modelData.cause || "")
                                color: Theme?.textSecondary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 11
                                wrapMode: Text.WordWrap
                            }

                            Text {
                                objectName: "gameCrashDiagnosisAdvice"
                                width: parent.width
                                visible: text.length > 0
                                text: String(modelData.advice || "")
                                color: Theme?.textPrimary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 11
                                wrapMode: Text.WordWrap
                            }
                        }
                    }
                }

                // ── 哪个模组 / 缺了什么（services/crash_mods.py 的结论）──
                Column {
                    objectName: "gameCrashModAnalysis"
                    width: parent.width
                    visible: root.hasModAnalysis
                    spacing: Theme?.spacingXs ?? 2

                    Text {
                        objectName: "gameCrashModsTitle"
                        width: parent.width
                        visible: root.crashMods.length > 0
                        text: Tr?.map["crash_mods_title"] ?? "crash_mods_title"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        font.bold: true
                    }

                    Repeater {
                        objectName: "gameCrashMods"
                        model: root.crashMods

                        delegate: Text {
                            objectName: "gameCrashModRow"
                            width: parent.width
                            text: root.modRowText(modelData)
                            color: Theme?.error ?? "transparent"
                            font.pixelSize: Theme?.fontSizeSmall ?? 11
                            wrapMode: Text.WordWrap
                        }
                    }

                    Text {
                        objectName: "gameCrashMissingTitle"
                        width: parent.width
                        visible: root.crashMissing.length > 0
                        text: Tr?.map["crash_missing_deps_title"] ?? "crash_missing_deps_title"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        font.bold: true
                    }

                    Repeater {
                        objectName: "gameCrashMissingRows"
                        model: root.crashMissing

                        delegate: Text {
                            objectName: "gameCrashMissingRow"
                            width: parent.width
                            text: String(modelData)
                            color: Theme?.warning ?? "transparent"
                            font.pixelSize: Theme?.fontSizeSmall ?? 11
                            wrapMode: Text.WordWrap
                        }
                    }

                    Text {
                        objectName: "gameCrashIncompatibleTitle"
                        width: parent.width
                        visible: root.crashIncompatible.length > 0
                        text: Tr?.map["crash_incompatible_title"] ?? "crash_incompatible_title"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        font.bold: true
                    }

                    Repeater {
                        objectName: "gameCrashIncompatibleRows"
                        model: root.crashIncompatible

                        delegate: Text {
                            objectName: "gameCrashIncompatibleRow"
                            width: parent.width
                            text: String(modelData)
                            color: Theme?.warning ?? "transparent"
                            font.pixelSize: Theme?.fontSizeSmall ?? 11
                            wrapMode: Text.WordWrap
                        }
                    }

                    Text {
                        objectName: "gameCrashDuplicateTitle"
                        width: parent.width
                        visible: root.crashDuplicates.length > 0
                        text: Tr?.map["crash_duplicates_title"] ?? "crash_duplicates_title"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        font.bold: true
                    }

                    Repeater {
                        objectName: "gameCrashDuplicateRows"
                        model: root.crashDuplicates

                        delegate: Text {
                            objectName: "gameCrashDuplicateRow"
                            width: parent.width
                            text: String(modelData)
                            color: Theme?.warning ?? "transparent"
                            font.pixelSize: Theme?.fontSizeSmall ?? 11
                            wrapMode: Text.WordWrap
                        }
                    }

                    Text {
                        objectName: "gameCrashKeywordTitle"
                        width: parent.width
                        visible: root.crashKeywords.length > 0
                        text: Tr?.map["crash_keywords_title"] ?? "crash_keywords_title"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        font.bold: true
                    }

                    Repeater {
                        objectName: "gameCrashKeywordRows"
                        model: root.crashKeywords

                        delegate: Text {
                            objectName: "gameCrashKeywordRow"
                            width: parent.width
                            text: String(modelData)
                            color: Theme?.textSecondary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeSmall ?? 11
                            wrapMode: Text.WordWrap
                        }
                    }
                }

                Column {
                    objectName: "gameCrashResultBlock"
                    width: parent.width
                    visible: root.hasResult
                    spacing: Theme?.spacingSm ?? 8

                    Text {
                        objectName: "gameCrashResultTitle"
                        width: parent.width
                        text: Tr?.map["crash_analyze_success"] ?? "crash_analyze_success"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeLarge ?? 14
                        font.bold: true
                    }

                    //: 复用 AGENT 的 Markdown 渲染件（标题/段落/列表/表格/代码）：
                    //: AI 分析正文本来就是 Markdown，按块渲染比整段纯文本可读。
                    FmAgentMarkdown {
                        objectName: "gameCrashResultMarkdown"
                        width: parent.width
                        visible: root.hasResult && root.resultBlocks.length > 0
                        blocks: root.resultBlocks
                        onLinkActivated: function (link) { root.openLink(String(link)) }
                        onCopyRequested: function (text) { root.copyRequested(String(text)) }
                    }

                    //: 解析失败/空文本时的兜底：结果原文照旧可读（保存 TXT 不受影响）。
                    Text {
                        objectName: "gameCrashResultText"
                        width: parent.width
                        visible: root.hasResult && root.resultBlocks.length === 0
                        text: root.resultText
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeBase ?? 12
                        wrapMode: Text.WordWrap
                    }
                }

                FmInfoBar {
                    objectName: "gameCrashErrorBar"
                    width: parent.width
                    visible: root.errorText.length > 0
                    level: "error"
                    text: root.errorText
                }

                Text {
                    objectName: "gameCrashLoginHint"
                    width: parent.width
                    visible: !root.analyzing && !root.hasResult && !root.canAnalyze
                    text: Tr?.map["ai_search_login_required"] ?? "ai_search_login_required"
                    color: Theme?.textSecondary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeSmall ?? 11
                    wrapMode: Text.WordWrap
                }
            }
        }

        FmInfoBar {
            objectName: "gameCrashActionInfo"
            Layout.fillWidth: true
            visible: root.actionMessage.length > 0
            level: root.actionLevel
            text: root.actionMessage
        }

        TextEdit {
            objectName: "gameCrashShareUrl"
            Layout.fillWidth: true
            Layout.preferredHeight: Math.max(18, contentHeight)
            visible: root.shareUrl.length > 0
            text: root.shareUrl
            color: Theme?.accent ?? "transparent"
            font.pixelSize: Theme?.fontSizeSmall ?? 11
            wrapMode: TextEdit.WrapAnywhere
            readOnly: true
            selectByMouse: true
        }

        // ── 下一步：把高频修复动作变成能点的按钮 ──
        RowLayout {
            objectName: "gameCrashNextActions"
            Layout.fillWidth: true
            spacing: Theme?.spacingSm ?? 8
            visible: root.actions.length > 0

            Text {
                objectName: "gameCrashNextTitle"
                text: Tr?.map["crash_actions_title"] ?? "crash_actions_title"
                color: Theme?.textSecondary ?? "transparent"
                font.pixelSize: Theme?.fontSizeSmall ?? 11
            }

            Repeater {
                model: root.actions

                delegate: FmButton {
                    objectName: "gameCrashNextAction-" + String(modelData.id)
                    primary: index === 0
                    text: Tr ? (Tr.map[String(modelData.labelKey)] ?? String(modelData.labelKey))
                             : String(modelData.labelKey)
                    enabled: !root.busy
                    onClicked: root.actionRequested(String(modelData.id))
                }
            }

            Item { Layout.fillWidth: true }
        }

        RowLayout {
            objectName: "gameCrashFileActions"
            Layout.fillWidth: true
            spacing: Theme?.spacingSm ?? 8

            FmButton {
                objectName: "gameCrashExportButton"
                primary: false
                text: Tr?.map["crash_export"] ?? "crash_export"
                iconName: "download"
                loading: root.exporting
                enabled: !root.busy
                onClicked: root.suggestExport()
            }

            FmButton {
                objectName: "gameCrashShareButton"
                primary: false
                text: root.sharing
                      ? (Tr?.map["crash_share_uploading"] ?? "crash_share_uploading")
                      : (Tr?.map["crash_share_log"] ?? "crash_share_log")
                iconName: "upload"
                loading: root.sharing
                enabled: root.hasGameLog && !root.busy
                onClicked: root.shareRequested()
            }

            Item { Layout.fillWidth: true }
        }

        RowLayout {
            objectName: "gameCrashActions"
            Layout.fillWidth: true
            spacing: Theme?.spacingSm ?? 8

            FmButton {
                objectName: "gameCrashOpenReportButton"
                visible: root.hasCrashReport
                primary: false
                text: Tr?.map["crash_report"] ?? "crash_report"
                iconName: "file"
                onClicked: root.openFileRequested("crash_report")
            }

            FmButton {
                objectName: "gameCrashOpenLogButton"
                visible: root.hasGameLog
                primary: false
                text: Tr?.map["crash_game_log"] ?? "crash_game_log"
                iconName: "note"
                onClicked: root.openFileRequested("game_log")
            }

            Item { Layout.fillWidth: true }
        }

        RowLayout {
            objectName: "gameCrashBottomActions"
            Layout.fillWidth: true
            spacing: Theme?.spacingSm ?? 8

            Item { Layout.fillWidth: true }

            FmButton {
                objectName: "gameCrashSaveResultButton"
                visible: root.hasResult
                primary: false
                text: Tr?.map["crash_save_result"] ?? "crash_save_result"
                iconName: "save"
                enabled: !root.busy
                onClicked: root.suggestSave()
            }

            FmButton {
                objectName: "gameCrashCloseButton"
                primary: false
                text: Tr?.map["close"] ?? "close"
                onClicked: root.closeRequested()
            }

            FmButton {
                objectName: "gameCrashAnalyzeButton"
                visible: !root.analyzing && !root.hasResult
                primary: true
                text: Tr?.map["crash_ai_analyze"] ?? "crash_ai_analyze"
                enabled: root.canAnalyze
                onClicked: root.analyzeRequested()
            }
        }
    }

    FileDialog {
        id: crashExportDialog
        objectName: "gameCrashExportDialog"
        title: Tr?.map["crash_export"] ?? "crash_export"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "zip"
        nameFilters: ["*.zip"]
        onAccepted: {
            var target = root.localPath(selectedFile)
            if (target.length > 0)
                root.exportRequested(target)
        }
    }

    FileDialog {
        id: crashSaveDialog
        objectName: "gameCrashSaveDialog"
        title: Tr?.map["crash_save_result"] ?? "crash_save_result"
        fileMode: FileDialog.SaveFile
        defaultSuffix: "txt"
        nameFilters: ["*.txt"]
        onAccepted: root.acceptSavePath(selectedFile)
    }

    function suggestExport() {
        root.exportFileName = "FMCL-crash-" + Qt.formatDateTime(new Date(), "yyyyMMdd_HHmmss") + ".zip"
        var folder = String(crashExportDialog.currentFolder)
        if (folder.length > 0) {
            if (folder.charAt(folder.length - 1) !== "/")
                folder += "/"
            crashExportDialog.currentFile = folder + root.exportFileName
        }
        crashExportDialog.open()
    }

    function suggestSave() {
        root.saveFileName = "FMCL-AI-analysis-" + Qt.formatDateTime(new Date(), "yyyyMMdd_HHmmss") + ".txt"
        var folder = String(crashSaveDialog.currentFolder)
        if (folder.length > 0) {
            if (folder.charAt(folder.length - 1) !== "/")
                folder += "/"
            crashSaveDialog.currentFile = folder + root.saveFileName
        }
        crashSaveDialog.open()
    }

    //: 保存对话框选中路径后的落地（独立成函数：FileDialog 的 onAccepted 只转一次手，
    //: 探针也能走同一条路径验证"选路径 → 发信号 → 桥写盘"）。
    function acceptSavePath(url) {
        var target = root.localPath(url)
        if (target.length > 0)
            root.saveResultRequested(target)
    }

    //: 只放行 http(s)/mailto（与 AGENT 页面同一条白名单），AI 文本里的其它协议不执行。
    function openLink(link) {
        var value = String(link || "")
        if (/^https?:\/\//i.test(value) || /^mailto:/i.test(value))
            Qt.openUrlExternally(value)
    }

    function localPath(url) {
        var text = String(url)
        text = text.replace(/^file:\/{2,3}/, "")
        try {
            return decodeURIComponent(text)
        } catch (e) {
            return text
        }
    }
}
