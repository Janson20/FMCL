// LaunchPreflightDialog.qml —— 启动前体检被拦下时弹出的检查表。
//
// 什么时候弹：`GameService.launch()` 的体检结论是 `block`（实例 JSON 坏了、主类缺失、
//   库文件缺太多、没有可用 Java、游戏正在运行）。`warn` 不弹这里，只在状态条提示。
// 什么时候不要用：启动失败后的诊断（那是 GameCrashDialog 的活）。
//
// 数据全部来自 `Preflight` 桥（`app/bridges/preflight_bridge.py`）：
//   report = {versionId, level, counts, truncated, elapsedMs,
//             checks: [{id, level, action, params}]}
// 弹窗的三个出口都由桥执行：修复（版本服务 repair）/ 仍然启动（launch force）/ 关闭。
//
// 纪律：颜色只来自 `Theme.*`（R8）、图标走 `FmIcon`/`FmToolButton`（R2）、
// 文案走 `Tr.map` / 本组件 `t()`（R3/R4）、只用 `qml/components` 里的 Fm*（R9）。

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."

Item {
    id: dialog
    objectName: "launchPreflightDialog"

    property var report: ({})
    property bool busy: false

    readonly property var checks: (report && report.checks) ? report.checks : []
    readonly property string versionId: (report && report.versionId) ? String(report.versionId) : ""
    readonly property bool truncated: !!(report && report.truncated)
    readonly property int levelValue: dialog.levelRank()

    signal closeRequested()
    signal repairRequested()
    signal launchAnywayRequested()

    function t(key) {
        return (typeof Tr !== "undefined" && Tr) ? (Tr.map[key] ?? key) : key
    }

    function format(key, params) {
        var text = dialog.t(key)
        if (!params)
            return text
        for (var name in params)
            text = text.replace("{" + name + "}", String(params[name]))
        return text
    }

    function levelRank() {
        if (!dialog.checks.length)
            return 0
        var rank = 0
        for (var i = 0; i < dialog.checks.length; i++) {
            var value = String(dialog.checks[i].level || "ok")
            rank = Math.max(rank, value === "block" ? 2 : (value === "warn" ? 1 : 0))
        }
        return rank
    }

    function levelColor(level) {
        var value = String(level || "ok")
        if (value === "block")
            return Theme?.error ?? "transparent"
        if (value === "warn")
            return Theme?.warning ?? "transparent"
        return Theme?.success ?? "transparent"
    }

    function levelIcon(level) {
        var value = String(level || "ok")
        if (value === "block")
            return "error"
        if (value === "warn")
            return "warning"
        return "success"
    }

    function checkText(check) {
        var key = "preflight_check_" + String((check && check.id) || "")
        var params = (check && check.params) ? check.params : ({})
        if (String((check && check.id) || "") === "java") {
            //: Java 路径很长，行内只显示尾部；空值显示成"—"，避免出现"Java 运行时（）"。
            var found = String(params.found || "")
            var trimmed = found.length === 0 ? "—" : (found.length > 48 ? "…" + found.slice(-46) : found)
            var copy = ({})
            for (var name in params)
                copy[name] = params[name]
            copy.found = trimmed
            params = copy
        }
        return dialog.format(key, params)
    }

    //: 只有"修复文件"这一类动作才显示修复按钮（其余项修不了，别给假按钮）。
    function hasRepairAction() {
        for (var i = 0; i < dialog.checks.length; i++) {
            if (String(dialog.checks[i].action || "") === "repair")
                return true
        }
        return false
    }

    function summaryText() {
        if (!dialog.report || !dialog.report.level)
            return ""
        var text = dialog.format("preflight_blocked", {"version": dialog.versionId})
        if (dialog.truncated)
            text += " " + dialog.t("preflight_truncated")
        return text
    }

    focus: true
    Keys.onEscapePressed: dialog.closeRequested()

    Rectangle {
        objectName: "preflightScrim"
        anchors.fill: parent
        color: Theme?.scrim ?? "transparent"
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
    }

    Rectangle {
        id: card
        objectName: "preflightCard"
        anchors.centerIn: parent
        width: Math.min(640, Math.max(380, parent.width - 2 * (Theme?.spacingXl ?? 24)))
        height: Math.min(560, Math.max(320, parent.height - 2 * (Theme?.spacingXl ?? 24)))
        radius: Theme?.radiusLg ?? 8
        color: Theme?.cardBg ?? "transparent"
        border.width: 1
        border.color: Theme?.cardBorder ?? "transparent"

        ColumnLayout {
            anchors.fill: parent
            anchors.margins: Theme?.spacingLg ?? 16
            spacing: Theme?.spacingSm ?? 8

            // ── 标题 ──
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingSm ?? 8

                FmIcon {
                    objectName: "preflightTitleIcon"
                    name: "warning"
                    color: Theme?.warning ?? "transparent"
                    size: Theme?.fontSizeTitle ?? 18
                }

                Text {
                    objectName: "preflightTitle"
                    Layout.fillWidth: true
                    text: Tr?.map["preflight_title"] ?? "preflight_title"
                    color: Theme?.textPrimary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeTitle ?? 18
                    font.bold: true
                    elide: Text.ElideRight
                }

                FmToolButton {
                    objectName: "preflightCloseButton"
                    iconName: "close"
                    enabled: !dialog.busy
                    onClicked: dialog.closeRequested()
                }
            }

            Text {
                objectName: "preflightSummary"
                Layout.fillWidth: true
                text: dialog.summaryText()
                color: Theme?.textSecondary ?? "transparent"
                font.pixelSize: Theme?.fontSizeBase ?? 12
                wrapMode: Text.WordWrap
            }

            // ── 检查项 ──
            ListView {
                id: checkList
                objectName: "preflightCheckList"
                Layout.fillWidth: true
                Layout.fillHeight: true
                clip: true
                model: dialog.checks
                spacing: Theme?.spacingXs ?? 4

                ScrollBar.vertical: FmScrollBar {}

                delegate: RowLayout {
                    objectName: "preflightCheckRow"
                    width: checkList.width
                    spacing: Theme?.spacingSm ?? 8

                    FmIcon {
                        objectName: "preflightCheckIcon"
                        name: dialog.levelIcon(modelData.level)
                        color: dialog.levelColor(modelData.level)
                        size: Theme?.fontSizeBase ?? 14
                    }

                    Text {
                        objectName: "preflightCheckText"
                        Layout.fillWidth: true
                        text: dialog.checkText(modelData)
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeBase ?? 12
                        wrapMode: Text.WordWrap
                    }
                }
            }

            // ── 底部动作 ──
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingSm ?? 8

                Item { Layout.fillWidth: true }

                FmButton {
                    objectName: "preflightRepairButton"
                    visible: dialog.hasRepairAction()
                    primary: false
                    text: Tr?.map["preflight_fix"] ?? "preflight_fix"
                    iconName: "tool"
                    enabled: !dialog.busy
                    onClicked: dialog.repairRequested()
                }

                FmButton {
                    objectName: "preflightCloseFooterButton"
                    primary: false
                    text: Tr?.map["close"] ?? "close"
                    onClicked: dialog.closeRequested()
                }

                //: 永远保留的逃生口：误判也不能挡住能玩的实例。
                FmButton {
                    objectName: "preflightLaunchAnywayButton"
                    primary: true
                    text: Tr?.map["preflight_launch_anyway"] ?? "preflight_launch_anyway"
                    enabled: !dialog.busy
                    onClicked: dialog.launchAnywayRequested()
                }
            }
        }
    }
}
