// FmStorageSection.qml —— 设置 →「存储」分区（回收站概览 + 入口）。
//
// 什么时候用它：设置页需要让用户"看见并找回"被删掉的东西时（当前只有 settings/storage）。
// 什么时候不要用：页面只想提示"已移入回收站"（那是状态条，不是分区）。
//
// 职责边界：条目、体积、保留天数全部来自 `Trash` 桥（`app/bridges/trash_bridge.py`）；
// 本组件只把值摆出来，并把"打开 / 恢复 / 彻底删除 / 清空"这些意图转成桥的槽调用。
// 真正的文件操作在 `services/trash_service.py`，这里不碰路径、不做业务判断。
//
// 纪律：颜色只来自 `Theme.*`（R8）、图标走 `FmIcon`（R2）、文案走 `Tr.map` /
// 本组件的 `t()`（R3/R4）、只用 `qml/components` 里的 Fm*（R9）。

import QtQuick
import QtQuick.Layouts
import ".."
import "../dialogs"

Item {
    id: root
    objectName: "settingsStorageSection"

    //: 桥缺席（注册失败）时整块走"不可用"，而不是绑一堆 undefined 报错
    readonly property bool live: (typeof Trash !== "undefined" && Trash) ? true : false
    readonly property bool ready: root.live && Trash.available === true

    property int count: 0
    property string sizeText: ""
    property string rootPath: ""
    property int maxDays: 0
    property string retentionText: ""
    property bool busy: false
    property string error: ""
    property var rows: []
    property bool dialogOpen: false

    // ── 文案工具（只在函数里调；绑定直接用 Tr.map）────────────────

    function t(key) {
        return (typeof Tr !== "undefined" && Tr) ? (Tr.map[key] ?? key) : key
    }

    function format(key, params) {
        var text = root.t(key)
        if (!params)
            return text
        for (var name in params)
            text = text.replace("{" + name + "}", String(params[name]))
        return text
    }

    function status(text, level) {
        if (!text || String(text).length === 0)
            return
        if (typeof Shell !== "undefined" && Shell)
            Shell.setStatus(String(text), level || "info")
    }

    // ── 数据 ─────────────────────────────────────────────────

    function refresh() {
        if (!root.ready) {
            root.count = 0
            root.sizeText = ""
            root.rootPath = ""
            root.maxDays = 0
            root.retentionText = ""
            root.rows = []
            return
        }
        root.count = Number(Trash.count)
        root.sizeText = String(Trash.sizeText || "")
        root.rootPath = String(Trash.rootPath || "")
        root.maxDays = Number(Trash.maxDays || 0)
        root.retentionText = root.format("storage_retention_value", {"days": root.maxDays})
        root.rows = Trash.entries
        root.busy = Trash.busy === true
        root.error = String(Trash.error || "")
    }

    function openDialog() {
        if (!root.ready)
            return
        root.dialogOpen = true
        Trash.refresh()
        Trash.runAutoPurge()
    }

    function closeDialog() {
        root.dialogOpen = false
    }

    // ── 生命周期 ─────────────────────────────────────────────

    Component.onCompleted: {
        root.refresh()
        if (root.ready)
            Trash.runAutoPurge()
    }

    Connections {
        target: root.live ? Trash : null

        function onViewChanged() {
            if (root)
                root.refresh()
        }

        function onBusyChanged() {
            if (root)
                root.busy = Trash.busy === true
        }

        function onStatusMessage(text, level) {
            if (root)
                root.status(text, level)
        }

        function onRestored(path) {
            if (root)
                root.dialogOpen = false
            root.refresh()
        }
    }

    // ── 界面 ─────────────────────────────────────────────────

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme?.spacingMd ?? 12

        FmCard {
            Layout.fillWidth: true

            ColumnLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingSm ?? 8

                Text {
                    Layout.fillWidth: true
                    text: Tr?.map["settings_storage_title"] ?? "settings_storage_title"
                    color: Theme?.textPrimary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeTitle ?? 16
                    font.bold: true
                }

                Text {
                    objectName: "storageIntro"
                    Layout.fillWidth: true
                    text: root.ready
                          ? (Tr?.map["storage_intro"] ?? "storage_intro")
                          : (Tr?.map["storage_unavailable"] ?? "storage_unavailable")
                    color: Theme?.textSecondary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeSmall ?? 11
                    wrapMode: Text.WordWrap
                }

                // ── 三行概览：条目 / 占用 / 自动清理 ──
                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 8

                    Text {
                        text: Tr?.map["storage_count"] ?? "storage_count"
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        Layout.preferredWidth: 88
                    }

                    Text {
                        objectName: "storageCountValue"
                        Layout.fillWidth: true
                        text: String(root.count)
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeBase ?? 12
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 8

                    Text {
                        text: Tr?.map["storage_size"] ?? "storage_size"
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        Layout.preferredWidth: 88
                    }

                    Text {
                        objectName: "storageSizeValue"
                        Layout.fillWidth: true
                        text: root.sizeText.length > 0 ? root.sizeText : "-"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeBase ?? 12
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 8

                    Text {
                        text: Tr?.map["storage_retention"] ?? "storage_retention"
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        Layout.preferredWidth: 88
                    }

                    Text {
                        objectName: "storageRetentionValue"
                        Layout.fillWidth: true
                        text: root.retentionText.length > 0 ? root.retentionText : "-"
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeBase ?? 12
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 8

                    Text {
                        text: Tr?.map["storage_location"] ?? "storage_location"
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        Layout.preferredWidth: 88
                    }

                    Text {
                        objectName: "storageLocationValue"
                        Layout.fillWidth: true
                        text: root.rootPath.length > 0 ? root.rootPath : "-"
                        color: Theme?.textTertiary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 11
                        elide: Text.ElideMiddle
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 8

                    Item { Layout.fillWidth: true }

                    FmButton {
                        objectName: "storageOpenFolderButton"
                        text: Tr?.map["trash_open_folder"] ?? "trash_open_folder"
                        iconName: "folder-open"
                        enabled: root.ready
                        onClicked: {
                            if (root.ready && !Trash.openFolder())
                                root.status(root.t("trash_action_failed").replace("{error}", ""), "error")
                        }
                    }

                    FmButton {
                        objectName: "storageOpenTrashButton"
                        text: Tr?.map["storage_open"] ?? "storage_open"
                        iconName: "trash"
                        primary: true
                        enabled: root.ready
                        onClicked: root.openDialog()
                    }
                }
            }
        }

        Item { Layout.fillHeight: true }
    }

    TrashDialog {
        objectName: "settingsStorageTrashDialog"
        anchors.fill: parent
        visible: root.dialogOpen
        rows: root.rows
        sizeText: root.sizeText
        maxDays: root.maxDays
        busy: root.busy
        error: root.error

        onCloseRequested: root.closeDialog()
        onRestoreRequested: function (id) {
            if (root.live)
                Trash.restore(id)
        }
        onOverwriteRequested: function (id) {
            if (root.live)
                Trash.restoreOverwrite(id)
        }
        onPurgeRequested: function (id) {
            if (root.live)
                Trash.purge(id)
        }
        onEmptyRequested: {
            if (root.live)
                Trash.empty()
        }
        onOpenFolderRequested: {
            if (root.live)
                Trash.openFolder()
        }
    }
}
