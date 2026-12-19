// TrashDialog.qml —— 应用内回收站弹窗。
//
// 什么时候用它：设置 →「存储」分区里查看 / 恢复 / 彻底删除被删掉的内容。
// 什么时候不要用：只是想提示"已移入回收站"（那是状态条，不是弹窗）。
//
// 数据全部来自 `Trash` 桥（`app/bridges/trash_bridge.py`）：
//   rows = [{id, kind, name, originPath, bytes, sizeText, deletedAt, expiresAt, daysLeft}]
// 本组件只做三件事：绑属性、发槽调用、按状态显示；文案与业务判断都不在这里。
//
// 三处二次确认都在本组件内部用一张小卡完成（改名/覆盖/取消、彻底删除、清空）：
// 它们都是"只在回收站里成立"的问答，没必要走桥的对话框队列（那需要请求 id）。
//
// 纪律：颜色只来自 `Theme.*`（R8）、图标走 `FmIcon`/`FmToolButton`（R2）、
// 文案走 `Tr.map` / 本组件的 `t()`（R3/R4）、只用 `qml/components` 里的 Fm*（R9）。

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import ".."

Item {
    id: dialog
    objectName: "trashDialog"

    //: 条目（桥的 `Trash.entries`）
    property var rows: []
    property bool busy: false
    property string error: ""
    property string sizeText: ""
    property int maxDays: 30

    //: 三处二次确认共用："" = 不显示；其他值是正在问的那件事。
    property string ask: ""
    //: `ask` 对象（恢复冲突 / 彻底删除 / 清空）
    property string askId: ""
    property string askName: ""

    signal closeRequested()
    signal restoreRequested(string id)
    signal overwriteRequested(string id)
    signal purgeRequested(string id)
    signal emptyRequested()
    signal openFolderRequested()

    focus: true
    Keys.onEscapePressed: {
        if (dialog.ask.length > 0)
            dialog.ask = ""
        else
            dialog.closeRequested()
    }

    function t(key) {
        return (typeof Tr !== "undefined" && Tr) ? (Tr.map[key] ?? key) : key
    }

    //: 类型标签的键（kind → i18n key）；未知类型原样显示 kind。
    function kindLabel(kind) {
        var value = String(kind || "")
        if (value === "version")
            return dialog.t("trash_kind_version")
        if (value === "resource")
            return dialog.t("trash_kind_resource")
        if (value === "server_resource")
            return dialog.t("trash_kind_server_resource")
        if (value === "bedrock")
            return dialog.t("trash_kind_bedrock")
        if (value === "world")
            return dialog.t("trash_kind_world")
        if (value === "bedrock_world")
            return dialog.t("trash_kind_bedrock_world")
        if (value === "bedrock_pack")
            return dialog.t("trash_kind_bedrock_pack")
        return value
    }

    //: 放在 bindings 之外：绑定里不能调函数（R4），所以行内文本在委托的属性里算。
    function askTitle() {
        if (dialog.ask === "restore-conflict")
            return dialog.t("trash_conflict_title")
        if (dialog.ask === "purge")
            return dialog.t("trash_confirm_purge_title")
        return dialog.t("trash_confirm_empty_title")
    }

    function askMessage() {
        if (dialog.ask === "restore-conflict")
            return dialog.t("trash_conflict_message")
        if (dialog.ask === "purge")
            return dialog.format("trash_confirm_purge_message", {"name": dialog.askName})
        return dialog.t("trash_confirm_empty_message")
    }

    function format(key, params) {
        var text = dialog.t(key)
        if (!params)
            return text
        for (var name in params)
            text = text.replace("{" + name + "}", String(params[name]))
        return text
    }

    Rectangle {
        objectName: "trashScrim"
        anchors.fill: parent
        color: Theme?.scrim ?? "transparent"
    }

    MouseArea {
        anchors.fill: parent
        acceptedButtons: Qt.AllButtons
    }

    Rectangle {
        id: card
        objectName: "trashCard"
        anchors.centerIn: parent
        width: Math.min(760, Math.max(420, parent.width - 2 * (Theme?.spacingXl ?? 24)))
        height: Math.min(600, Math.max(360, parent.height - 2 * (Theme?.spacingXl ?? 24)))
        radius: Theme?.radiusLg ?? 8
        color: Theme?.cardBg ?? "transparent"
        border.width: 1
        border.color: Theme?.cardBorder ?? "transparent"

        ColumnLayout {
            id: layout
            anchors.fill: parent
            anchors.margins: Theme?.spacingLg ?? 16
            spacing: Theme?.spacingSm ?? 8

            // ── 头部 ──
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingSm ?? 8

                FmIcon {
                    objectName: "trashTitleIcon"
                    name: "trash"
                    color: Theme?.accent ?? "transparent"
                    size: Theme?.fontSizeTitle ?? 18
                }

                Text {
                    objectName: "trashTitle"
                    Layout.fillWidth: true
                    text: Tr?.map["settings_storage_title"] ?? "settings_storage_title"
                    color: Theme?.textPrimary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeTitle ?? 18
                    font.bold: true
                    elide: Text.ElideRight
                }

                FmToolButton {
                    objectName: "trashCloseButton"
                    iconName: "close"
                    enabled: !dialog.busy
                    onClicked: dialog.closeRequested()
                }
            }

            // ── 概要 ──
            Text {
                objectName: "trashSummary"
                Layout.fillWidth: true
                text: dialog.format("trash_summary", {"count": dialog.rows.length, "size": dialog.sizeText})
                color: Theme?.textSecondary ?? "transparent"
                font.pixelSize: Theme?.fontSizeSmall ?? 11
                elide: Text.ElideRight
            }

            Text {
                objectName: "trashError"
                Layout.fillWidth: true
                visible: dialog.error.length > 0
                text: dialog.error
                color: Theme?.error ?? "transparent"
                font.pixelSize: Theme?.fontSizeSmall ?? 11
                wrapMode: Text.WordWrap
            }

            // ── 列表 ──
            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                ListView {
                    id: list
                    objectName: "trashList"
                    anchors.fill: parent
                    clip: true
                    model: dialog.rows
                    spacing: Theme?.spacingXs ?? 4

                    ScrollBar.vertical: FmScrollBar {}

                delegate: Rectangle {
                    objectName: "trashRow"
                    width: list.width
                    height: rowLayout.implicitHeight + 2 * (Theme?.spacingSm ?? 8)
                    radius: Theme?.radiusMd ?? 6
                    color: Theme?.bgLight ?? "transparent"

                    RowLayout {
                        id: rowLayout
                        anchors.left: parent.left
                        anchors.right: parent.right
                        anchors.verticalCenter: parent.verticalCenter
                        anchors.margins: Theme?.spacingSm ?? 8
                        spacing: Theme?.spacingSm ?? 8

                        ColumnLayout {
                            Layout.fillWidth: true
                            spacing: 2

                            Text {
                                objectName: "trashRowName"
                                Layout.fillWidth: true
                                text: String(modelData.name || "")
                                color: Theme?.textPrimary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeBase ?? 12
                                font.bold: true
                                elide: Text.ElideRight
                            }

                            Text {
                                objectName: "trashRowMeta"
                                Layout.fillWidth: true
                                text: dialog.kindLabel(modelData.kind) + " · " + String(modelData.sizeText || "")
                                      + " · " + dialog.format("trash_days_left", {"days": modelData.daysLeft})
                                color: Theme?.textSecondary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 11
                                elide: Text.ElideRight
                            }

                            Text {
                                objectName: "trashRowOrigin"
                                Layout.fillWidth: true
                                text: String(modelData.originPath || "")
                                color: Theme?.textTertiary ?? Theme?.textSecondary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 11
                                elide: Text.ElideMiddle
                            }
                        }

                        FmButton {
                            objectName: "trashRestoreButton"
                            text: Tr?.map["trash_restore"] ?? "trash_restore"
                            enabled: !dialog.busy
                            onClicked: {
                                var target = Trash ? Trash.targetOf(String(modelData.id)) : null
                                if (target && target.exists === true) {
                                    dialog.ask = "restore-conflict"
                                    dialog.askId = String(modelData.id)
                                    dialog.askName = String(modelData.name || "")
                                } else {
                                    dialog.restoreRequested(String(modelData.id))
                                }
                            }
                        }

                        FmButton {
                            objectName: "trashPurgeButton"
                            text: Tr?.map["trash_purge"] ?? "trash_purge"
                            danger: true
                            enabled: !dialog.busy
                            onClicked: {
                                dialog.ask = "purge"
                                dialog.askId = String(modelData.id)
                                dialog.askName = String(modelData.name || "")
                            }
                        }
                    }
                }

                }

                FmEmptyState {
                    objectName: "trashEmptyState"
                    anchors.fill: parent
                    visible: dialog.rows.length === 0
                    iconName: "trash"
                    title: Tr?.map["trash_empty"] ?? "trash_empty"
                    description: Tr?.map["trash_empty_hint"] ?? "trash_empty_hint"
                }
            }

            // ── 底部 ──
            RowLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingSm ?? 8

                FmButton {
                    objectName: "trashOpenFolderButton"
                    text: Tr?.map["trash_open_folder"] ?? "trash_open_folder"
                    iconName: "folder-open"
                    onClicked: dialog.openFolderRequested()
                }

                Item { Layout.fillWidth: true }

                FmButton {
                    objectName: "trashEmptyButton"
                    text: Tr?.map["trash_empty_action"] ?? "trash_empty_action"
                    danger: true
                    enabled: !dialog.busy && dialog.rows.length > 0
                    onClicked: {
                        dialog.ask = "empty"
                        dialog.askId = ""
                        dialog.askName = ""
                    }
                }

                FmButton {
                    objectName: "trashCloseFooterButton"
                    text: Tr?.map["close"] ?? "close"
                    primary: true
                    onClicked: dialog.closeRequested()
                }
            }
        }
    }

    // ── 二次确认（一张小卡，三种问答共用）──
    Rectangle {
        objectName: "trashAskScrim"
        anchors.fill: parent
        visible: dialog.ask.length > 0
        color: Theme?.scrim ?? "transparent"
    }

    MouseArea {
        anchors.fill: parent
        enabled: dialog.ask.length > 0
        acceptedButtons: Qt.AllButtons
    }

    Rectangle {
        id: askCard
        objectName: "trashAskCard"
        anchors.centerIn: parent
        visible: dialog.ask.length > 0
        width: Math.min(460, Math.max(300, parent.width - 2 * (Theme?.spacingXl ?? 24)))
        height: askLayout.implicitHeight + 2 * (Theme?.spacingLg ?? 16)
        radius: Theme?.radiusLg ?? 8
        color: Theme?.cardBg ?? "transparent"
        border.width: 1
        border.color: Theme?.cardBorder ?? "transparent"

        ColumnLayout {
            id: askLayout
            anchors.left: parent.left
            anchors.right: parent.right
            anchors.verticalCenter: parent.verticalCenter
            anchors.margins: Theme?.spacingLg ?? 16
            spacing: Theme?.spacingSm ?? 8

            Text {
                objectName: "trashAskTitle"
                Layout.fillWidth: true
                text: dialog.askTitle()
                color: Theme?.textPrimary ?? "transparent"
                font.pixelSize: Theme?.fontSizeTitle ?? 16
                font.bold: true
                wrapMode: Text.WordWrap
            }

            Text {
                objectName: "trashAskMessage"
                Layout.fillWidth: true
                text: dialog.askMessage()
                color: Theme?.textSecondary ?? "transparent"
                font.pixelSize: Theme?.fontSizeBase ?? 12
                wrapMode: Text.WordWrap
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingSm ?? 8

                Item { Layout.fillWidth: true }

                //: 恢复冲突时多一个"改个名恢复"（默认动作，最安全）
                FmButton {
                    objectName: "trashAskExtra"
                    visible: dialog.ask === "restore-conflict"
                    text: Tr?.map["trash_conflict_rename"] ?? "trash_conflict_rename"
                    primary: dialog.ask === "restore-conflict"
                    onClicked: {
                        var target = dialog.askId
                        dialog.ask = ""
                        dialog.restoreRequested(target)
                    }
                }

                FmButton {
                    objectName: "trashAskCancel"
                    text: Tr?.map["cancel"] ?? "cancel"
                    onClicked: dialog.ask = ""
                }

                FmButton {
                    objectName: "trashAskConfirm"
                    text: dialog.ask === "restore-conflict"
                          ? (Tr?.map["trash_conflict_overwrite"] ?? "trash_conflict_overwrite")
                          : (Tr?.map["trash_purge"] ?? "trash_purge")
                    danger: dialog.ask !== "restore-conflict"
                    primary: dialog.ask !== "restore-conflict"
                    onClicked: {
                        var target = dialog.askId
                        var kind = dialog.ask
                        dialog.ask = ""
                        if (kind === "restore-conflict")
                            dialog.overwriteRequested(target)
                        else if (kind === "purge")
                            dialog.purgeRequested(target)
                        else if (kind === "empty")
                            dialog.emptyRequested()
                    }
                }
            }
        }
    }
}
