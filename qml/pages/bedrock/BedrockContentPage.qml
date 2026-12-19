// BedrockContentPage.qml —— 基岩版实例内容工作台。
//
// 路由 bedrock/instance（参数 name 为实例名）：世界、资源包、行为包、皮肤与模板五个页签，
// 世界级附加包启停、导入、导出与删除都在这一页。
// 纪律：颜色只来自 Theme.*（R8）、图标走 FmIcon/FmButton（R2）、文案走 page.t / Tr.map（R3/R4）、
// 控件只用 qml/components 的自研件（R9）、所有上下文属性先判空，页面销毁期绑定用 page && page.live 短路。

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import QtQuick.Dialogs
import "../../components"
import "../../components/dialogs"

FmPage {
    id: page
    objectName: "bedrockContentPage"

    readonly property bool live: (typeof BedrockContent !== "undefined" && BedrockContent) ? true : false
    readonly property string routeName: String(page.routeId || "")
    property var tabItems: [
        {"key": "worlds", "labelKey": "bedrock_content_tab_worlds"},
        {"key": "resource", "labelKey": "bedrock_content_tab_resources"},
        {"key": "behavior", "labelKey": "bedrock_content_tab_behaviors"},
        {"key": "skin", "labelKey": "bedrock_content_tab_skins"},
        {"key": "template", "labelKey": "bedrock_content_tab_templates"},
        {"key": "servers", "labelKey": "bedrock_content_tab_servers"}
    ]
    property string pendingDeleteKind: ""
    property string pendingDeleteId: ""
    property string pendingDeleteName: ""
    property string exportWorldId: ""
    property string exportBackupId: ""
    property bool settingsOpen: false
    property bool settingsEditorMode: false
    property string settingsArgs: ""
    property bool backupSettingsOpen: false
    property bool backupDraftAutoLaunch: false
    property bool backupDraftAutoExit: false
    property int backupDraftMax: 5
    property bool serverFormOpen: false
    property bool serverFormEdit: false
    property string serverFormOrigName: ""
    property string serverFormOrigAddress: ""
    property string serverFormOrigPort: ""
    property string serverFormName: ""
    property string serverFormAddress: ""
    property string serverFormPort: ""
    property string serverDeleteName: ""
    property string serverDeleteAddress: ""
    property string serverDeletePort: ""
    property string backupRestoreId: ""
    property string backupDeleteId: ""

    title: page.t("bedrock_content_title")
    iconName: "world"
    contentState: !(page && page.live) ? "error" : "ready"
    loadingText: page.t("bedrock_content_scanning")
    emptyText: page.t("bedrock_content_title")
    errorText: page.t("bedrock_content_core_not_ready")
    retryText: page.t("refresh")

    onRetried: {
        if (page && page.live)
            BedrockContent.refresh();
    }

    // ─── 文案 / 路由 / 小工具 ───────────────────────────────

    function t(key, params) {
        var name = String(key || "");
        if (params !== undefined && params !== null)
            return (typeof Tr !== "undefined" && Tr) ? Tr.tf(name, params) : name;
        return (typeof Tr !== "undefined" && Tr) ? (Tr.map[name] ?? name) : name;
    }

    function tf(key, params) {
        return page.t(key, params);
    }

    function routeParam(name) {
        var raw = page.routeParams;
        if (raw === undefined || raw === null)
            return "";
        return String(raw[name] || "");
    }

    function activateRoute() {
        if (!(page && page.live))
            return;
        BedrockContent.activate(String(page.routeId || ""), page.routeParam("name"));
    }

    function openBrowse() {
        if (!(page && page.live) || typeof Nav === "undefined" || !Nav)
            return;
        Nav.push("bedrock/browse", {"name": String(BedrockContent.instanceName || "")});
    }

    function currentPacks() {
        if (!(page && page.live))
            return [];
        var tab = String(BedrockContent.tab || "");
        if (tab === "resource")
            return BedrockContent.resourcePacks;
        if (tab === "behavior")
            return BedrockContent.behaviorPacks;
        return BedrockContent.skinPacks;
    }

    function instanceErrorTitle() {
        if (!(page && page.live))
            return page.t("bedrock_content_err_operation_failed");
        var code = String(BedrockContent.instanceError || "");
        if (code === "no_instances")
            return page.t("bedrock_content_err_no_instances");
        if (code === "instance_missing")
            return page.t("bedrock_content_err_instance_missing");
        if (code === "load_failed")
            return page.t("bedrock_content_err_load_failed");
        return page.t("bedrock_content_err_operation_failed");
    }

    function duplicateItems() {
        if (!(page && page.live))
            return "";
        var rows = BedrockContent.duplicates || [];
        var out = [];
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i] || {};
            out.push(String(row.name || row.uuidLower || "") + "  " + String(row.versionText || "")
                     + " -> " + String(row.installedVersion || ""));
        }
        return out.join("\n");
    }

    function deleteMessage() {
        if (page.pendingDeleteKind === "world")
            return page.tf("bedrock_content_delete_world_msg", {"name": page.pendingDeleteName});
        return page.tf("bedrock_content_delete_pack_msg", {"name": page.pendingDeleteName});
    }

    function openDelete(kind, id, name) {
        if (!(page && page.live) || !id)
            return;
        page.pendingDeleteKind = String(kind || "");
        page.pendingDeleteId = String(id || "");
        page.pendingDeleteName = String(name || id || "");
    }

    function clearDelete() {
        page.pendingDeleteKind = "";
        page.pendingDeleteId = "";
        page.pendingDeleteName = "";
    }

    function confirmDelete() {
        var kind = page.pendingDeleteKind;
        var id = page.pendingDeleteId;
        page.clearDelete();
        if (!(page && page.live) || !id)
            return;
        if (kind === "world")
            BedrockContent.deleteWorld(id);
        else
            BedrockContent.deletePack(kind, id);
    }

    function togglePack(kind, uuid, checked, current) {
        if (!(page && page.live) || checked === current)
            return;
        BedrockContent.toggleWorldPack(String(BedrockContent.worldPacksWorldId), String(kind), String(uuid), checked);
    }

    function openSettings() {
        if (!(page && page.live))
            return;
        var data = BedrockContent.launchSettings || {};
        page.settingsEditorMode = !!data.editorMode;
        page.settingsArgs = String(data.args || "");
        page.settingsOpen = true;
    }

    function saveSettings() {
        if (!(page && page.live))
            return;
        if (BedrockContent.saveLaunchSettings(page.settingsEditorMode, page.settingsArgs))
            page.settingsOpen = false;
    }

    function openBackupSettings() {
        if (!(page && page.live))
            return;
        var data = BedrockContent.backupSettings || {};
        page.backupDraftAutoLaunch = !!data.autoLaunch;
        page.backupDraftAutoExit = !!data.autoExit;
        page.backupDraftMax = Math.max(1, Math.min(50, Number(data.maxPerWorld || 5)));
        page.backupSettingsOpen = true;
    }

    function saveBackupSettings() {
        if (!(page && page.live))
            return;
        if (BedrockContent.saveBackupSettings(page.backupDraftAutoLaunch, page.backupDraftAutoExit, String(page.backupDraftMax)))
            page.backupSettingsOpen = false;
    }

    function openServerAdd() {
        page.serverFormEdit = false;
        page.serverFormOrigName = "";
        page.serverFormOrigAddress = "";
        page.serverFormOrigPort = "";
        page.serverFormName = "";
        page.serverFormAddress = "";
        page.serverFormPort = "";
        page.serverFormOpen = true;
    }

    function openServerEdit(row) {
        if (!row)
            return;
        page.serverFormEdit = true;
        page.serverFormOrigName = String(row.name || "");
        page.serverFormOrigAddress = String(row.address || "");
        page.serverFormOrigPort = String(row.port || "");
        page.serverFormName = String(row.name || "");
        page.serverFormAddress = String(row.address || "");
        page.serverFormPort = String(row.port || "");
        page.serverFormOpen = true;
    }

    function saveServerForm() {
        if (!(page && page.live))
            return;
        var ok = false;
        if (page.serverFormEdit)
            ok = BedrockContent.updateServer(page.serverFormOrigName, page.serverFormOrigAddress, page.serverFormOrigPort, page.serverFormName, page.serverFormAddress, page.serverFormPort);
        else
            ok = BedrockContent.addServer(page.serverFormName, page.serverFormAddress, page.serverFormPort);
        if (ok)
            page.serverFormOpen = false;
    }

    function requestServerDelete(row) {
        if (!row)
            return;
        page.serverDeleteName = String(row.name || "");
        page.serverDeleteAddress = String(row.address || "");
        page.serverDeletePort = String(row.port || "");
    }

    function clearServerDelete() {
        page.serverDeleteName = "";
        page.serverDeleteAddress = "";
        page.serverDeletePort = "";
    }

    function confirmServerDelete() {
        var name = page.serverDeleteName;
        var address = page.serverDeleteAddress;
        var port = page.serverDeletePort;
        page.clearServerDelete();
        if (page && page.live && address.length > 0)
            BedrockContent.deleteServer(name, address, port);
    }

    function requestBackupRestore(entry) {
        if (entry)
            page.backupRestoreId = String(entry.id || "");
    }

    function confirmBackupRestore() {
        var id = page.backupRestoreId;
        page.backupRestoreId = "";
        if (page && page.live && id.length > 0)
            BedrockContent.restoreBackup(String(BedrockContent.backupWorldId), id);
    }

    function requestBackupDelete(entry) {
        if (entry)
            page.backupDeleteId = String(entry.id || "");
    }

    function confirmBackupDelete() {
        var id = page.backupDeleteId;
        page.backupDeleteId = "";
        if (page && page.live && id.length > 0)
            BedrockContent.deleteBackup(String(BedrockContent.backupWorldId), id);
    }

    function backupExport(entry) {
        if (!(page && page.live) || !entry)
            return;
        page.exportBackupId = String(entry.id || "");
        exportBackupDialog.open();
    }

    function backupRestoreMessage() {
        return page.tf("bedrock_content_backup_restore_msg", {"name": String(BedrockContent.backupWorldName || "")});
    }

    function backupDeleteMessage() {
        var name = String(BedrockContent.backupWorldName || "");
        return page.tf("bedrock_content_backup_delete_msg", {"name": name});
    }

    function updateMessage() {
        var data = (page && page.live) ? (BedrockContent.pendingUpdate || {}) : {};
        return page.tf("bedrock_content_update_dialog_msg", {
            "title": String(data.title || ""),
            "current": String(data.currentVersion || ""),
            "latest": String(data.newVersion || ""),
            "worlds": Number(data.worldCount || 0)
        });
    }

    Component.onCompleted: Qt.callLater(function () {
        if (page && page.live)
            page.activateRoute();
    })

    onRouteIdChanged: Qt.callLater(function () {
        if (page && page.live)
            page.activateRoute();
    })

    onRouteParamsChanged: Qt.callLater(function () {
        if (page && page.live)
            page.activateRoute();
    })

    onVisibleChanged: {
        if (page && page.live && page.visible)
            Qt.callLater(function () {
                if (page && page.live && page.visible)
                    page.activateRoute();
            });
    }

    Connections {
        target: (typeof BedrockContent !== "undefined" && BedrockContent) ? BedrockContent : null
        ignoreUnknownSignals: true

        function onStatusMessage(text, level) {
            if (typeof Shell !== "undefined" && Shell)
                Shell.setStatus(String(text), String(level));
        }

        function onNoticeRequested(message, level) {
            if (typeof Dialogs !== "undefined" && Dialogs && Dialogs.available)
                Dialogs.notify({"level": String(level), "message": String(message)});
        }
    }

    // ─── 内容 ───────────────────────────────────────────────

    ColumnLayout {
        anchors.fill: parent
        spacing: Theme?.spacingSm ?? 0

        FmInfoBar {
            objectName: "bedrockContentCoreBar"
            Layout.fillWidth: true
            visible: (page && page.live) && !BedrockContent.coreReady
            level: "warning"
            text: page.t("bedrock_content_core_not_ready")
            actionText: page.t("refresh")
            onActionTriggered: {
                if (page && page.live)
                    BedrockContent.refresh();
            }
        }

        Rectangle {
            objectName: "bedrockContentHeader"
            Layout.fillWidth: true
            visible: (page && page.live) && BedrockContent.coreReady
                     && String(BedrockContent.instance.name || "").length > 0
            implicitHeight: headerColumn.implicitHeight + 2 * (Theme?.spacingSm ?? 0)
            color: Theme?.cardBg ?? "transparent"
            radius: Theme?.radiusMd ?? 0
            border.width: 1
            border.color: Theme?.cardBorder ?? "transparent"

            ColumnLayout {
                id: headerColumn
                anchors.fill: parent
                anchors.margins: Theme?.spacingSm ?? 0
                spacing: Theme?.spacingXs ?? 0

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 0

                    Text {
                        text: String(BedrockContent.instance.name || "")
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeTitle ?? 18
                        font.bold: true
                        elide: Text.ElideRight
                        Layout.fillWidth: true
                    }

                    FmTag { text: String(BedrockContent.instance.buildType || ""); level: "neutral" }
                    FmTag { text: String(BedrockContent.instance.typeText || ""); level: "accent" }
                    Text {
                        text: String(BedrockContent.instance.version || "")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                    }

                    FmButton {
                        objectName: "bedrockContentBrowseButton"
                        primary: false
                        iconName: "download"
                        text: page.t("bedrock_browse_entry")
                        enabled: (page && page.live) && !BedrockContent.busy
                        onClicked: page.openBrowse()
                    }
                    FmButton {
                        primary: false
                        iconName: "refresh"
                        text: page.t("refresh")
                        enabled: !BedrockContent.busy
                        onClicked: { if (page && page.live) BedrockContent.refresh(); }
                    }
                    FmButton {
                        primary: false
                        iconName: "folder-open"
                        text: page.t("bedrock_content_action_open")
                        enabled: BedrockContent.rootAvailable
                        onClicked: {
                            if (page && page.live && BedrockContent.rootAvailable)
                                BedrockContent.openFolder(String(BedrockContent.rootPath || ""));
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 0

                    Text {
                        text: page.t("bedrock_content_root_label")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                    }
                    Text {
                        Layout.fillWidth: true
                        text: String(BedrockContent.rootPath || "")
                        color: Theme?.textPrimary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                        elide: Text.ElideMiddle
                    }
                    Text {
                        visible: BedrockContent.dataUsers.length > 1
                        text: page.t("bedrock_content_user_label")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                    }
                    FmComboBox {
                        visible: BedrockContent.dataUsers.length > 1
                        objectName: "bedrockContentUserCombo"
                        Layout.preferredWidth: 150
                        model: (page && page.live) ? BedrockContent.dataUsers : []
                        currentIndex: (page && page.live) ? BedrockContent.dataUserIndex : 0
                        onActivated: {
                            if (page && page.live && currentText.length > 0)
                                BedrockContent.selectDataUser(String(currentText));
                        }
                    }
                }

                RowLayout {
                    Layout.fillWidth: true
                    spacing: Theme?.spacingSm ?? 0

                    Text {
                        Layout.fillWidth: true
                        text: page.tf("bedrock_content_stats", {
                            "time": String(BedrockContent.playStats.totalText || "0:00"),
                            "sessions": Number(BedrockContent.playStats.sessions || 0)
                        })
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                        elide: Text.ElideRight
                    }
                    FmButton {
                        primary: false
                        iconName: "settings-gear"
                        text: page.t("bedrock_content_settings_button")
                        onClicked: page.openSettings()
                    }
                }

                FmInfoBar {
                    Layout.fillWidth: true
                    visible: BedrockContent.rootAvailable
                    level: "info"
                    text: page.t("bedrock_content_shared_notice")
                }
            }
        }

        FmEmptyState {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: (page && page.live) && BedrockContent.coreReady
                     && String(BedrockContent.instanceError || "") === "no_instances"
            iconName: "bedrock"
            title: page.t("bedrock_content_err_no_instances")
            description: page.t("bedrock_content_no_instances_desc")
            actionText: page.t("refresh")
            onActionTriggered: { if (page && page.live) BedrockContent.refresh(); }
        }

        FmErrorState {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: (page && page.live) && BedrockContent.coreReady
                     && String(BedrockContent.instanceError || "").length > 0
                     && String(BedrockContent.instanceError || "") !== "no_instances"
            title: page.instanceErrorTitle()
            retryText: page.t("refresh")
            onRetried: { if (page && page.live) BedrockContent.refresh(); }
        }

        FmEmptyState {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: (page && page.live) && BedrockContent.coreReady
                     && String(BedrockContent.instanceError || "").length === 0
                     && String(BedrockContent.instance.name || "").length > 0
                     && !BedrockContent.rootAvailable
            iconName: "folder-open"
            title: page.t("bedrock_content_root_missing_title")
            description: page.tf("bedrock_content_root_missing_desc", {"path": String(BedrockContent.rootPath || "")})
            actionText: page.t("refresh")
            onActionTriggered: { if (page && page.live) BedrockContent.refresh(); }
        }

        ColumnLayout {
            objectName: "bedrockContentBody"
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: (page && page.live) && BedrockContent.coreReady
                     && String(BedrockContent.instanceError || "").length === 0
                     && String(BedrockContent.instance.name || "").length > 0
                     && BedrockContent.rootAvailable
            spacing: Theme?.spacingSm ?? 0

            FmTabBar {
                objectName: "bedrockContentTabs"
                Layout.fillWidth: true
                items: (page && page.live) ? page.tabItems : []
                currentKey: (page && page.live) ? String(BedrockContent.tab || "") : ""
                onTabRequested: function (key) {
                    if (page && page.live)
                        BedrockContent.setTab(String(key));
                }
            }

            Rectangle {
                objectName: "bedrockContentBusyBar"
                Layout.fillWidth: true
                visible: (page && page.live) && BedrockContent.busy
                implicitHeight: busyRow.implicitHeight + 2 * (Theme?.spacingXs ?? 0)
                color: Theme?.bgLight ?? "transparent"
                radius: Theme?.radiusMd ?? 0
                border.width: 1
                border.color: Theme?.cardBorder ?? "transparent"

                RowLayout {
                    id: busyRow
                    anchors.fill: parent
                    anchors.margins: Theme?.spacingXs ?? 0
                    spacing: Theme?.spacingSm ?? 0

                    Text {
                        Layout.fillWidth: true
                        text: String(BedrockContent.progress.message || "")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                        elide: Text.ElideRight
                    }
                    FmProgressBar {
                        Layout.preferredWidth: 180
                        value: Number(BedrockContent.progress.fraction || 0)
                        indeterminate: !!BedrockContent.progress.indeterminate
                    }
                    FmButton {
                        primary: false
                        visible: String(BedrockContent.busyKind || "") === "import"
                                 || String(BedrockContent.busyKind || "") === "export"
                        text: page.t("bedrock_content_busy_cancel")
                        onClicked: { if (page && page.live) BedrockContent.cancelTask(); }
                    }
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                FmLoadingState {
                    anchors.fill: parent
                    visible: (page && page.live) && BedrockContent.busy === false
                             && (String(BedrockContent.scanState || "") === "idle"
                                 || String(BedrockContent.scanState || "") === "loading")
                    title: page.t("bedrock_content_scanning")
                }

                FmErrorState {
                    anchors.fill: parent
                    visible: (page && page.live) && String(BedrockContent.scanState || "") === "error"
                    title: page.t("bedrock_content_scan_failed")
                    detailText: String(BedrockContent.scanError || "")
                    retryText: page.t("refresh")
                    onRetried: { if (page && page.live) BedrockContent.refresh(); }
                }

                // ─── 世界页签 ───────────────────────────────
                ColumnLayout {
                    anchors.fill: parent
                    visible: (page && page.live) && String(BedrockContent.scanState || "") === "ready"
                             && String(BedrockContent.tab || "") === "worlds"
                    spacing: Theme?.spacingSm ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0

                        FmButton {
                            primary: true
                            iconName: "download"
                            text: page.t("bedrock_content_import_world")
                            enabled: !BedrockContent.busy
                            onClicked: worldImportDialog.open()
                        }
                        FmButton {
                            primary: false
                            iconName: "refresh"
                            text: page.t("refresh")
                            enabled: !BedrockContent.busy
                            onClicked: { if (page && page.live) BedrockContent.refresh(); }
                        }
                        FmButton {
                            primary: false
                            iconName: "backup"
                            text: page.t("bedrock_content_backup_settings_button")
                            onClicked: page.openBackupSettings()
                        }
                        Item { Layout.fillWidth: true }
                        FmTag {
                            text: page.tf("bedrock_content_world_count", {"count": BedrockContent.worlds.length})
                            level: "neutral"
                        }
                    }

                    FmInfoBar {
                        Layout.fillWidth: true
                        visible: BedrockContent.invalidCount > 0
                        level: "warning"
                        text: page.tf("bedrock_content_invalid_count", {"count": BedrockContent.invalidCount})
                    }

                    FmDropZone {
                        objectName: "bedrockContentWorldDrop"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 76
                        text: page.t("bedrock_content_drop_world")
                        iconName: "world"
                        onDropped: function (urls) {
                            if (page && page.live)
                                BedrockContent.importFiles(urls);
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        ListView {
                            id: worldsList
                            objectName: "bedrockContentWorldList"
                            anchors.fill: parent
                            clip: true
                            spacing: Theme?.spacingXs ?? 0
                            visible: (page && page.live) && BedrockContent.worlds.length > 0
                            model: (page && page.live) ? BedrockContent.worlds : []
                            ScrollBar.vertical: FmScrollBar {}

                            delegate: Rectangle {
                                id: worldCard
                                required property var modelData
                                width: ListView.view.width
                                height: worldColumn.implicitHeight + 2 * (Theme?.spacingSm ?? 0)
                                color: Theme?.bgLight ?? "transparent"
                                radius: Theme?.radiusMd ?? 0
                                border.width: 1
                                border.color: Theme?.cardBorder ?? "transparent"

                                ColumnLayout {
                                    id: worldColumn
                                    anchors.fill: parent
                                    anchors.margins: Theme?.spacingSm ?? 0
                                    spacing: Theme?.spacingXs ?? 0

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme?.spacingSm ?? 0

                                        Rectangle {
                                            visible: String(modelData.thumbnail || "").length > 0
                                            width: 56
                                            height: 56
                                            radius: Theme?.radiusSm ?? 0
                                            color: Theme?.bgMedium ?? "transparent"
                                            clip: true
                                            Image {
                                                anchors.fill: parent
                                                source: String(modelData.thumbnail || "")
                                                sourceSize.width: 112
                                                sourceSize.height: 112
                                                fillMode: Image.PreserveAspectCrop
                                                asynchronous: true
                                            }
                                        }
                                        FmIcon {
                                            visible: String(modelData.thumbnail || "").length === 0
                                            name: "world"
                                            size: 36
                                            color: Theme?.accent ?? "transparent"
                                        }

                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: Theme?.spacingXs ?? 0

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: Theme?.spacingXs ?? 0
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: String(modelData.name || "")
                                                    color: Theme?.textPrimary ?? "transparent"
                                                    font.pixelSize: Theme?.fontSizeBase ?? 12
                                                    font.bold: true
                                                    elide: Text.ElideRight
                                                }
                                                FmTag {
                                                    visible: String(modelData.gameModeText || "").length > 0
                                                    text: String(modelData.gameModeText || "")
                                                    level: "accent"
                                                }
                                                FmTag {
                                                    visible: String(modelData.difficultyText || "").length > 0
                                                    text: String(modelData.difficultyText || "")
                                                    level: "neutral"
                                                }
                                                FmTag {
                                                    visible: String(modelData.cheatsText || "").length > 0
                                                    text: String(modelData.cheatsText || "")
                                                    level: "neutral"
                                                }
                                                FmTag {
                                                    visible: !!modelData.metaError
                                                    text: page.t("bedrock_content_meta_warning")
                                                    level: "warning"
                                                }
                                            }

                                            Text {
                                                Layout.fillWidth: true
                                                text: String(modelData.sizeText || "").length > 0
                                                      ? page.tf("bedrock_content_world_meta", {
                                                          "id": String(modelData.id || ""),
                                                          "size": String(modelData.sizeText || "")
                                                      })
                                                      : String(modelData.id || "")
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                visible: String(modelData.lastPlayed || "").length > 0
                                                text: page.tf("bedrock_content_last_played", {"time": String(modelData.lastPlayed || "")})
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                            }
                                        }
                                    }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme?.spacingXs ?? 0

                                        FmButton {
                                            primary: false
                                            iconName: "package"
                                            text: page.t("bedrock_content_action_packs")
                                            enabled: !BedrockContent.busy
                                            onClicked: {
                                                if (page && page.live)
                                                    BedrockContent.requestWorldPacks(String(modelData.id || ""));
                                            }
                                        }
                                        FmButton {
                                            primary: false
                                            iconName: "backup"
                                            text: page.t("bedrock_content_action_backup")
                                            enabled: !BedrockContent.busy
                                            onClicked: {
                                                if (page && page.live)
                                                    BedrockContent.requestBackups(String(modelData.id || ""));
                                            }
                                        }
                                        FmButton {
                                            primary: false
                                            iconName: "upload"
                                            text: page.t("bedrock_content_action_export")
                                            enabled: !BedrockContent.busy
                                            onClicked: {
                                                if (!(page && page.live) || BedrockContent.busy)
                                                    return;
                                                page.exportWorldId = String(modelData.id || "");
                                                exportWorldDialog.open();
                                            }
                                        }
                                        FmButton {
                                            primary: false
                                            iconName: "folder-open"
                                            text: page.t("bedrock_content_action_open")
                                            onClicked: {
                                                if (page && page.live)
                                                    BedrockContent.openFolder(String(modelData.path || ""));
                                            }
                                        }
                                        Item { Layout.fillWidth: true }
                                        FmButton {
                                            primary: false
                                            danger: true
                                            iconName: "trash"
                                            text: page.t("bedrock_content_action_delete")
                                            enabled: !BedrockContent.busy
                                            onClicked: page.openDelete("world", String(modelData.id || ""), String(modelData.name || ""))
                                        }
                                    }
                                }
                            }
                        }

                        FmEmptyState {
                            anchors.fill: parent
                            visible: (page && page.live) && BedrockContent.worlds.length === 0
                            iconName: "world"
                            title: page.t("bedrock_content_worlds_empty")
                            description: page.t("bedrock_content_worlds_empty_desc")
                        }
                    }
                }

                // ─── 附加包页签（资源包 / 行为包 / 皮肤与模板）──
                ColumnLayout {
                    anchors.fill: parent
                    visible: (page && page.live) && String(BedrockContent.scanState || "") === "ready"
                             && String(BedrockContent.tab || "") !== "worlds"
                    spacing: Theme?.spacingSm ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0

                        FmButton {
                            primary: true
                            iconName: "download"
                            text: page.t("bedrock_content_import_addon")
                            enabled: !BedrockContent.busy
                            onClicked: packImportDialog.open()
                        }
                        FmButton {
                            primary: false
                            iconName: "refresh"
                            text: page.t("refresh")
                            enabled: !BedrockContent.busy
                            onClicked: { if (page && page.live) BedrockContent.refresh(); }
                        }
                        FmButton {
                            objectName: "bedrockContentCheckUpdatesButton"
                            primary: false
                            iconName: "history"
                            text: page.t("bedrock_content_check_updates")
                            enabled: !BedrockContent.busy
                            loading: BedrockContent.busy
                                     && String(BedrockContent.busyKind || "") === "update_check"
                            onClicked: { if (page && page.live) BedrockContent.checkUpdates(); }
                        }
                        FmTag {
                            visible: BedrockContent.updatableCount > 0
                            text: page.tf("bedrock_content_update_count", {"count": BedrockContent.updatableCount})
                            level: "warning"
                        }
                        Item { Layout.fillWidth: true }
                    }

                    FmInfoBar {
                        Layout.fillWidth: true
                        visible: BedrockContent.invalidCount > 0
                        level: "warning"
                        text: page.tf("bedrock_content_invalid_count", {"count": BedrockContent.invalidCount})
                    }

                    FmInfoBar {
                        Layout.fillWidth: true
                        visible: String(BedrockContent.updateError || "").length > 0
                        level: "error"
                        text: (page && page.live) ? String(BedrockContent.updateError || "") : ""
                    }

                    FmDropZone {
                        objectName: "bedrockContentAddonDrop"
                        Layout.fillWidth: true
                        Layout.preferredHeight: 76
                        text: page.t("bedrock_content_drop_addon")
                        iconName: "package"
                        onDropped: function (urls) {
                            if (page && page.live)
                                BedrockContent.importFiles(urls);
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        ListView {
                            id: packsList
                            objectName: "bedrockContentPackList"
                            anchors.fill: parent
                            clip: true
                            spacing: Theme?.spacingXs ?? 0
                            visible: (page && page.live) && page.currentPacks().length > 0
                            model: (page && page.live) ? page.currentPacks() : []
                            ScrollBar.vertical: FmScrollBar {}

                            delegate: Rectangle {
                                id: packCard
                                required property var modelData
                                width: ListView.view.width
                                height: packColumn.implicitHeight + 2 * (Theme?.spacingSm ?? 0)
                                color: Theme?.bgLight ?? "transparent"
                                radius: Theme?.radiusMd ?? 0
                                border.width: 1
                                border.color: Theme?.cardBorder ?? "transparent"

                                ColumnLayout {
                                    id: packColumn
                                    anchors.fill: parent
                                    anchors.margins: Theme?.spacingSm ?? 0
                                    spacing: Theme?.spacingXs ?? 0

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme?.spacingSm ?? 0

                                        Rectangle {
                                            visible: String(modelData.thumbnail || "").length > 0
                                            width: 48
                                            height: 48
                                            radius: Theme?.radiusSm ?? 0
                                            color: Theme?.bgMedium ?? "transparent"
                                            clip: true
                                            Image {
                                                anchors.fill: parent
                                                source: String(modelData.thumbnail || "")
                                                sourceSize.width: 96
                                                sourceSize.height: 96
                                                fillMode: Image.PreserveAspectFit
                                                asynchronous: true
                                            }
                                        }
                                        FmIcon {
                                            visible: String(modelData.thumbnail || "").length === 0
                                            name: "package"
                                            size: 32
                                            color: Theme?.accent ?? "transparent"
                                        }
                                        ColumnLayout {
                                            Layout.fillWidth: true
                                            spacing: Theme?.spacingXs ?? 0

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: Theme?.spacingXs ?? 0
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: String(modelData.name || "")
                                                    color: Theme?.textPrimary ?? "transparent"
                                                    font.pixelSize: Theme?.fontSizeBase ?? 12
                                                    font.bold: true
                                                    elide: Text.ElideRight
                                                }
                                                FmTag { text: String(modelData.kindText || ""); level: "accent" }
                                                FmTag { text: String(modelData.versionText || ""); level: "neutral" }
                                                FmTag {
                                                    text: String(modelData.sourceLabel || "")
                                                    level: String(modelData.sourceProvider || "manual") === "curseforge"
                                                           ? "accent" : "neutral"
                                                }
                                                FmTag {
                                                    visible: !!modelData.updatable
                                                    text: page.t("bedrock_content_update_available")
                                                    level: "warning"
                                                }
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                visible: String(modelData.description || "").length > 0
                                                text: String(modelData.description || "")
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                                wrapMode: Text.WordWrap
                                                maximumLineCount: 2
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                text: page.tf("bedrock_content_pack_meta", {
                                                    "uuid": String(modelData.uuid || ""),
                                                    "size": String(modelData.sizeText || "")
                                                })
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                visible: !!modelData.updatable
                                                text: page.tf("bedrock_content_update_to", {
                                                    "version": String(modelData.latestVersionLabel || "")
                                                })
                                                color: Theme?.accent ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                                elide: Text.ElideRight
                                            }
                                        }
                                    }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme?.spacingXs ?? 0
                                        FmButton {
                                            primary: false
                                            iconName: "folder-open"
                                            text: page.t("bedrock_content_action_open")
                                            onClicked: {
                                                if (page && page.live)
                                                    BedrockContent.openFolder(String(modelData.path || ""));
                                            }
                                        }
                                        FmButton {
                                            visible: !!modelData.updatable
                                                    && String(modelData.sourceInstallId || "").length > 0
                                            primary: false
                                            iconName: "refresh"
                                            text: page.t("bedrock_content_update_action")
                                            enabled: (page && page.live) && !BedrockContent.busy
                                            onClicked: {
                                                if (page && page.live)
                                                    BedrockContent.requestUpdate(
                                                        String(modelData.sourceInstallId || "")
                                                    );
                                            }
                                        }
                                        Item { Layout.fillWidth: true }
                                        FmButton {
                                            primary: false
                                            danger: true
                                            iconName: "trash"
                                            text: page.t("bedrock_content_action_delete")
                                            enabled: !BedrockContent.busy
                                            onClicked: page.openDelete(String(modelData.kind || ""), String(modelData.uuid || ""), String(modelData.name || ""))
                                        }
                                    }
                                }
                            }
                        }

                        FmEmptyState {
                            anchors.fill: parent
                            visible: (page && page.live) && page.currentPacks().length === 0
                            iconName: "package"
                            title: page.t("bedrock_content_addons_empty")
                            description: page.t("bedrock_content_addons_empty_desc")
                        }
                    }
                }

                // ─── 服务器页签 ─────────────────────────────
                ColumnLayout {
                    anchors.fill: parent
                    visible: (page && page.live) && String(BedrockContent.scanState || "") === "ready"
                             && String(BedrockContent.tab || "") === "servers"
                    spacing: Theme?.spacingSm ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0

                        FmButton {
                            primary: true
                            iconName: "add"
                            text: page.t("bedrock_content_server_add")
                            onClicked: page.openServerAdd()
                        }
                        FmButton {
                            primary: false
                            iconName: "refresh"
                            text: page.t("refresh")
                            onClicked: { if (page && page.live) BedrockContent.refreshServers(); }
                        }
                        FmButton {
                            primary: false
                            iconName: "play"
                            text: page.t("bedrock_content_server_test_all")
                            enabled: BedrockContent.servers.length > 0
                            onClicked: { if (page && page.live) BedrockContent.pingAllServers(); }
                        }
                        Item { Layout.fillWidth: true }
                    }

                    FmInfoBar {
                        Layout.fillWidth: true
                        visible: BedrockContent.serversMalformedCount > 0
                        level: "warning"
                        text: page.tf("bedrock_content_server_malformed", {"count": BedrockContent.serversMalformedCount})
                    }

                    FmInfoBar {
                        Layout.fillWidth: true
                        visible: String(BedrockContent.serversError || "").length > 0
                        level: "error"
                        text: String(BedrockContent.serversError || "")
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        ListView {
                            id: serversList
                            objectName: "bedrockContentServerList"
                            anchors.fill: parent
                            clip: true
                            spacing: Theme?.spacingXs ?? 0
                            visible: (page && page.live) && BedrockContent.servers.length > 0
                            model: (page && page.live) ? BedrockContent.servers : []
                            ScrollBar.vertical: FmScrollBar {}

                            delegate: Rectangle {
                                id: serverCard
                                required property var modelData
                                width: ListView.view.width
                                height: serverColumn.implicitHeight + 2 * (Theme?.spacingSm ?? 0)
                                color: Theme?.bgLight ?? "transparent"
                                radius: Theme?.radiusMd ?? 0
                                border.width: 1
                                border.color: Theme?.cardBorder ?? "transparent"

                                ColumnLayout {
                                    id: serverColumn
                                    anchors.fill: parent
                                    anchors.margins: Theme?.spacingSm ?? 0
                                    spacing: Theme?.spacingXs ?? 0

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme?.spacingXs ?? 0
                                        Text {
                                            Layout.fillWidth: true
                                            text: String(modelData.name || "")
                                            color: Theme?.textPrimary ?? "transparent"
                                            font.pixelSize: Theme?.fontSizeBase ?? 12
                                            font.bold: true
                                            elide: Text.ElideRight
                                        }
                                        FmTag {
                                            text: String(modelData.statusText || "")
                                            level: String(modelData.level || "neutral")
                                        }
                                    }

                                    RowLayout {
                                        Layout.fillWidth: true
                                        spacing: Theme?.spacingXs ?? 0
                                        Text {
                                            Layout.fillWidth: true
                                            text: String(modelData.addressPort || "")
                                            color: Theme?.textSecondary ?? "transparent"
                                            font.pixelSize: Theme?.fontSizeSmall ?? 10
                                            elide: Text.ElideMiddle
                                        }
                                        FmButton {
                                            primary: false
                                            text: page.t("bedrock_content_server_test")
                                            enabled: String(modelData.state || "") !== "testing"
                                            onClicked: {
                                                if (page && page.live)
                                                    BedrockContent.pingServer(String(modelData.address || ""), String(modelData.port || ""));
                                            }
                                        }
                                        FmButton {
                                            primary: false
                                            iconName: "copy"
                                            text: page.t("bedrock_content_server_copy")
                                            onClicked: {
                                                if (typeof Dialogs !== "undefined" && Dialogs)
                                                    Dialogs.set_clipboard(String(modelData.addressPort || ""));
                                            }
                                        }
                                        FmButton {
                                            primary: false
                                            iconName: "edit"
                                            text: page.t("bedrock_content_server_edit")
                                            onClicked: page.openServerEdit(modelData)
                                        }
                                        FmButton {
                                            primary: false
                                            danger: true
                                            iconName: "trash"
                                            text: page.t("bedrock_content_action_delete")
                                            onClicked: page.requestServerDelete(modelData)
                                        }
                                    }
                                }
                            }
                        }

                        FmEmptyState {
                            anchors.fill: parent
                            visible: (page && page.live) && BedrockContent.servers.length === 0
                            iconName: "server"
                            title: page.t("bedrock_content_server_empty")
                            description: page.t("bedrock_content_server_empty_desc")
                            actionText: page.t("bedrock_content_server_add")
                            onActionTriggered: page.openServerAdd()
                        }
                    }
                }
            }
        }
    }

    // ─── 文件选择 ──────────────────────────────────────────

    FileDialog {
        id: worldImportDialog
        objectName: "bedrockContentWorldImportDialog"
        title: page.t("bedrock_content_import_world")
        fileMode: FileDialog.OpenFiles
        nameFilters: (page && page.live) ? [page.t("bedrock_content_world_filter"), "*"] : ["*"]
        onAccepted: {
            if (page && page.live)
                BedrockContent.importFiles(selectedFiles);
        }
    }

    FileDialog {
        id: packImportDialog
        objectName: "bedrockContentPackImportDialog"
        title: page.t("bedrock_content_import_addon")
        fileMode: FileDialog.OpenFiles
        nameFilters: (page && page.live) ? [page.t("bedrock_content_addon_filter"), "*"] : ["*"]
        onAccepted: {
            if (page && page.live)
                BedrockContent.importFiles(selectedFiles);
        }
    }

    FileDialog {
        id: exportWorldDialog
        objectName: "bedrockContentExportDialog"
        title: page.t("bedrock_content_export_title")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "mcworld"
        nameFilters: (page && page.live) ? [page.t("bedrock_content_world_filter"), "*"] : ["*"]
        onAccepted: {
            var id = page.exportWorldId;
            page.exportWorldId = "";
            if (page && page.live && id.length > 0)
                BedrockContent.exportWorld(id, String(selectedFile));
        }
        onRejected: page.exportWorldId = ""
    }

    // ─── 删除确认 / 重复确认 ───────────────────────────────

    Loader {
        anchors.fill: parent
        z: 90
        active: (page && page.live) && page.pendingDeleteId.length > 0
        sourceComponent: deleteComponent
    }

    Component {
        id: deleteComponent

        ConfirmDialog {
            objectName: "bedrockContentDeleteDialog"
            modalScrim: true
            request: ({
                "title": page.t("bedrock_content_delete_title"),
                "message": page.deleteMessage(),
                "default": false
            })
            onAnswered: function (value) {
                if (value)
                    page.confirmDelete();
                else
                    page.clearDelete();
            }
        }
    }

    Loader {
        anchors.fill: parent
        z: 90
        active: (page && page.live) && BedrockContent.duplicates.length > 0
        sourceComponent: duplicateComponent
    }

    Component {
        id: duplicateComponent

        ConfirmDialog {
            objectName: "bedrockContentDuplicateDialog"
            modalScrim: true
            request: ({
                "title": page.t("bedrock_content_duplicate_title"),
                "message": page.tf("bedrock_content_replace_msg", {"items": page.duplicateItems()}),
                "default": true
            })
            confirmText: page.t("bedrock_content_replace")
            cancelText: page.t("bedrock_content_skip")
            onAnswered: function (value) {
                if (!(page && page.live))
                    return;
                if (value)
                    BedrockContent.confirmReplace();
                else
                    BedrockContent.skipDuplicates();
            }
        }
    }

    // ─── 世界附加包对话框 ──────────────────────────────────

    Loader {
        anchors.fill: parent
        z: 85
        active: (page && page.live) && String(BedrockContent.worldPacksWorldId || "").length > 0
        sourceComponent: worldPacksComponent
    }

    Component {
        id: worldPacksComponent

        Item {
            anchors.fill: parent

            Rectangle {
                anchors.fill: parent
                color: Theme?.scrim ?? "transparent"
                MouseArea {
                    anchors.fill: parent
                    onClicked: { if (page && page.live) BedrockContent.closeWorldPacks(); }
                }
            }

            Rectangle {
                objectName: "bedrockContentWorldPacksDialog"
                anchors.centerIn: parent
                width: Math.min(640, Math.max(360, parent.width - 64))
                height: Math.min(540, Math.max(280, parent.height - 64))
                color: Theme?.cardBg ?? "transparent"
                radius: Theme?.radiusMd ?? 0
                border.width: 1
                border.color: Theme?.cardBorder ?? "transparent"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme?.spacingSm ?? 0
                    spacing: Theme?.spacingXs ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Text {
                            Layout.fillWidth: true
                            text: page.t("bedrock_content_world_packs_title")
                            color: Theme?.textPrimary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeTitle ?? 18
                            font.bold: true
                        }
                        FmButton {
                            primary: false
                            iconName: "close"
                            text: page.t("bedrock_content_close")
                            onClicked: { if (page && page.live) BedrockContent.closeWorldPacks(); }
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: page.t("bedrock_content_world_packs_hint")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                        wrapMode: Text.WordWrap
                    }

                    FmInfoBar {
                        Layout.fillWidth: true
                        visible: String(BedrockContent.worldPacksError || "").length > 0
                        level: "error"
                        text: String(BedrockContent.worldPacksError || "")
                    }

                    FmLoadingState {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 60
                        visible: BedrockContent.worldPacksLoading
                        title: page.t("bedrock_content_world_packs_loading")
                    }

                    Flickable {
                        id: packsFlick
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: packsInner.width
                        contentHeight: packsInner.implicitHeight
                        clip: true
                        visible: !BedrockContent.worldPacksLoading
                        ScrollBar.vertical: FmScrollBar {}

                        ColumnLayout {
                            id: packsInner
                            width: packsFlick.width
                            spacing: Theme?.spacingXs ?? 0

                            Text {
                                text: page.t("bedrock_content_world_packs_resource")
                                color: Theme?.textPrimary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                font.bold: true
                            }
                            Text {
                                visible: BedrockContent.worldPacksResource.length === 0
                                text: page.t("bedrock_content_world_packs_empty")
                                color: Theme?.textSecondary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                            }
                            Repeater {
                                model: (page && page.live) ? BedrockContent.worldPacksResource : []
                                delegate: RowLayout {
                                    required property var modelData
                                    width: packsInner.width
                                    spacing: Theme?.spacingXs ?? 0
                                    Text {
                                        Layout.fillWidth: true
                                        text: String(modelData.name || "") + "  " + String(modelData.versionText || "")
                                        color: Theme?.textPrimary ?? "transparent"
                                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                                        elide: Text.ElideRight
                                    }
                                    FmSwitch {
                                        checked: !!modelData.enabled
                                        enabled: !BedrockContent.busy
                                        onToggled: page.togglePack("resource", String(modelData.uuid || ""), checked, !!modelData.enabled)
                                    }
                                }
                            }

                            Rectangle {
                                Layout.fillWidth: true
                                Layout.topMargin: Theme?.spacingSm ?? 0
                                implicitHeight: 1
                                color: Theme?.cardBorder ?? "transparent"
                            }

                            Text {
                                text: page.t("bedrock_content_world_packs_behavior")
                                color: Theme?.textPrimary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                font.bold: true
                            }
                            Text {
                                visible: BedrockContent.worldPacksBehavior.length === 0
                                text: page.t("bedrock_content_world_packs_empty")
                                color: Theme?.textSecondary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                            }
                            Repeater {
                                model: (page && page.live) ? BedrockContent.worldPacksBehavior : []
                                delegate: RowLayout {
                                    required property var modelData
                                    width: packsInner.width
                                    spacing: Theme?.spacingXs ?? 0
                                    Text {
                                        Layout.fillWidth: true
                                        text: String(modelData.name || "") + "  " + String(modelData.versionText || "")
                                        color: Theme?.textPrimary ?? "transparent"
                                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                                        elide: Text.ElideRight
                                    }
                                    FmSwitch {
                                        checked: !!modelData.enabled
                                        enabled: !BedrockContent.busy
                                        onToggled: page.togglePack("behavior", String(modelData.uuid || ""), checked, !!modelData.enabled)
                                    }
                                }
                            }
                        }
                    }
                }
            }
        }
    }
    FileDialog {
        id: exportBackupDialog
        objectName: "bedrockContentExportBackupDialog"
        title: page.t("bedrock_content_backup_export_title")
        fileMode: FileDialog.SaveFile
        defaultSuffix: "mcworld"
        nameFilters: (page && page.live) ? [page.t("bedrock_content_world_filter"), "*"] : ["*"]
        onAccepted: {
            var id = page.exportBackupId;
            page.exportBackupId = "";
            if (page && page.live && id.length > 0)
                BedrockContent.exportBackup(String(BedrockContent.backupWorldId || ""), id, String(selectedFile));
        }
        onRejected: page.exportBackupId = ""
    }

    // ─── 实例设置 ──────────────────────────────────────────

    Loader {
        anchors.fill: parent
        z: 95
        active: (page && page.live) && page.settingsOpen
        sourceComponent: settingsComponent
    }

    Component {
        id: settingsComponent

        Item {
            anchors.fill: parent

            Rectangle {
                anchors.fill: parent
                color: Theme?.scrim ?? "transparent"
                MouseArea { anchors.fill: parent; onClicked: page.settingsOpen = false }
            }

            Rectangle {
                objectName: "bedrockContentSettingsDialog"
                anchors.centerIn: parent
                width: Math.min(560, Math.max(320, parent.width - 64))
                height: Math.min(480, Math.max(260, parent.height - 64))
                color: Theme?.cardBg ?? "transparent"
                radius: Theme?.radiusMd ?? 0
                border.width: 1
                border.color: Theme?.cardBorder ?? "transparent"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme?.spacingSm ?? 0
                    spacing: Theme?.spacingXs ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Text {
                            Layout.fillWidth: true
                            text: page.t("bedrock_content_settings_title")
                            color: Theme?.textPrimary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeTitle ?? 18
                            font.bold: true
                        }
                        FmButton {
                            primary: false
                            iconName: "close"
                            text: page.t("bedrock_content_close")
                            onClicked: page.settingsOpen = false
                        }
                    }

                    FmSwitch {
                        Layout.fillWidth: true
                        text: page.t("bedrock_content_settings_editor_mode")
                        checked: page.settingsEditorMode
                        onToggled: page.settingsEditorMode = checked
                    }
                    Text {
                        Layout.fillWidth: true
                        text: page.t("bedrock_content_settings_editor_mode_hint")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                        wrapMode: Text.WordWrap
                    }
                    FmTextArea {
                        id: settingsArgsArea
                        Layout.fillWidth: true
                        Layout.preferredHeight: 120
                        lines: 4
                        label: page.t("bedrock_content_settings_args_label")
                        placeholder: page.t("bedrock_content_settings_args_placeholder")
                        Component.onCompleted: text = String(page.settingsArgs || "")
                        onTextChanged: { if (page && page.live) page.settingsArgs = text }
                    }
                    Text {
                        Layout.fillWidth: true
                        text: page.t("bedrock_content_settings_hint")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                        wrapMode: Text.WordWrap
                    }
                    Item { Layout.fillHeight: true }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Item { Layout.fillWidth: true }
                        FmButton {
                            primary: false
                            text: page.t("bedrock_content_cancel")
                            onClicked: page.settingsOpen = false
                        }
                        FmButton {
                            primary: true
                            text: page.t("bedrock_content_save")
                            onClicked: page.saveSettings()
                        }
                    }
                }
            }
        }
    }

    // ─── 备份设置 ──────────────────────────────────────────

    Loader {
        anchors.fill: parent
        z: 95
        active: (page && page.live) && page.backupSettingsOpen
        sourceComponent: backupSettingsComponent
    }

    Component {
        id: backupSettingsComponent

        Item {
            anchors.fill: parent

            Rectangle {
                anchors.fill: parent
                color: Theme?.scrim ?? "transparent"
                MouseArea { anchors.fill: parent; onClicked: page.backupSettingsOpen = false }
            }

            Rectangle {
                objectName: "bedrockContentBackupSettingsDialog"
                anchors.centerIn: parent
                width: Math.min(560, Math.max(320, parent.width - 64))
                height: Math.min(420, Math.max(240, parent.height - 64))
                color: Theme?.cardBg ?? "transparent"
                radius: Theme?.radiusMd ?? 0
                border.width: 1
                border.color: Theme?.cardBorder ?? "transparent"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme?.spacingSm ?? 0
                    spacing: Theme?.spacingXs ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Text {
                            Layout.fillWidth: true
                            text: page.t("bedrock_content_backup_settings_title")
                            color: Theme?.textPrimary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeTitle ?? 18
                            font.bold: true
                        }
                        FmButton {
                            primary: false
                            iconName: "close"
                            text: page.t("bedrock_content_close")
                            onClicked: page.backupSettingsOpen = false
                        }
                    }

                    FmSwitch {
                        Layout.fillWidth: true
                        text: page.t("bedrock_content_backup_auto_launch_label")
                        checked: page.backupDraftAutoLaunch
                        onToggled: page.backupDraftAutoLaunch = checked
                    }
                    FmSwitch {
                        Layout.fillWidth: true
                        text: page.t("bedrock_content_backup_auto_exit_label")
                        checked: page.backupDraftAutoExit
                        onToggled: page.backupDraftAutoExit = checked
                    }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Text {
                            Layout.fillWidth: true
                            text: page.t("bedrock_content_backup_max_label")
                            color: Theme?.textPrimary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeBase ?? 12
                            wrapMode: Text.WordWrap
                        }
                        FmSpinBox {
                            objectName: "bedrockContentBackupMaxSpin"
                            from: 1
                            to: 50
                            stepSize: 1
                            editable: true
                            value: page.backupDraftMax
                            onValueModified: page.backupDraftMax = value
                        }
                    }
                    Item { Layout.fillHeight: true }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Item { Layout.fillWidth: true }
                        FmButton {
                            primary: false
                            text: page.t("bedrock_content_cancel")
                            onClicked: page.backupSettingsOpen = false
                        }
                        FmButton {
                            primary: true
                            text: page.t("bedrock_content_save")
                            onClicked: page.saveBackupSettings()
                        }
                    }
                }
            }
        }
    }

    // ─── 服务器表单 / 删除确认 ─────────────────────────────

    Loader {
        anchors.fill: parent
        z: 95
        active: (page && page.live) && page.serverFormOpen
        sourceComponent: serverFormComponent
    }

    Component {
        id: serverFormComponent

        Item {
            anchors.fill: parent

            Rectangle {
                anchors.fill: parent
                color: Theme?.scrim ?? "transparent"
                MouseArea { anchors.fill: parent; onClicked: page.serverFormOpen = false }
            }

            Rectangle {
                objectName: "bedrockContentServerFormDialog"
                anchors.centerIn: parent
                width: Math.min(460, Math.max(300, parent.width - 64))
                height: Math.min(430, Math.max(300, parent.height - 64))
                color: Theme?.cardBg ?? "transparent"
                radius: Theme?.radiusMd ?? 0
                border.width: 1
                border.color: Theme?.cardBorder ?? "transparent"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme?.spacingSm ?? 0
                    spacing: Theme?.spacingSm ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Text {
                            Layout.fillWidth: true
                            text: page.serverFormEdit ? page.t("bedrock_content_server_edit_title") : page.t("bedrock_content_server_add_title")
                            color: Theme?.textPrimary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeTitle ?? 18
                            font.bold: true
                        }
                        FmButton {
                            primary: false
                            iconName: "close"
                            text: page.t("bedrock_content_close")
                            onClicked: page.serverFormOpen = false
                        }
                    }
                    FmTextField {
                        Layout.fillWidth: true
                        label: page.t("bedrock_content_server_name_label")
                        text: page.serverFormName
                        onTextChanged: { if (page && page.live) page.serverFormName = text }
                    }
                    FmTextField {
                        Layout.fillWidth: true
                        label: page.t("bedrock_content_server_address_label")
                        text: page.serverFormAddress
                        onTextChanged: { if (page && page.live) page.serverFormAddress = text }
                    }
                    FmTextField {
                        Layout.fillWidth: true
                        label: page.t("bedrock_content_server_port_label")
                        text: page.serverFormPort
                        onTextChanged: { if (page && page.live) page.serverFormPort = text }
                    }
                    Item { Layout.fillHeight: true }
                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Item { Layout.fillWidth: true }
                        FmButton {
                            primary: false
                            text: page.t("bedrock_content_cancel")
                            onClicked: page.serverFormOpen = false
                        }
                        FmButton {
                            primary: true
                            text: page.t("bedrock_content_server_save")
                            onClicked: page.saveServerForm()
                        }
                    }
                }
            }
        }
    }

    Loader {
        anchors.fill: parent
        z: 96
        active: (page && page.live) && page.serverDeleteAddress.length > 0
        sourceComponent: serverDeleteComponent
    }

    Component {
        id: serverDeleteComponent

        ConfirmDialog {
            objectName: "bedrockContentServerDeleteDialog"
            modalScrim: true
            request: ({
                "title": page.t("bedrock_content_server_delete_title"),
                "message": page.tf("bedrock_content_server_delete_msg", {"name": page.serverDeleteName}),
                "default": false
            })
            onAnswered: function (value) {
                if (value)
                    page.confirmServerDelete();
                else
                    page.clearServerDelete();
            }
        }
    }


    // ─── 世界备份对话框 ────────────────────────────────────

    Loader {
        anchors.fill: parent
        z: 85
        active: (page && page.live) && String(BedrockContent.backupWorldId || "").length > 0
        sourceComponent: backupDialogComponent
    }

    Component {
        id: backupDialogComponent

        Item {
            anchors.fill: parent

            Rectangle {
                anchors.fill: parent
                color: Theme?.scrim ?? "transparent"
                MouseArea { anchors.fill: parent; onClicked: { if (page && page.live) BedrockContent.closeBackups(); } }
            }

            Rectangle {
                objectName: "bedrockContentBackupDialog"
                anchors.centerIn: parent
                width: Math.min(760, Math.max(360, parent.width - 64))
                height: Math.min(620, Math.max(320, parent.height - 64))
                color: Theme?.cardBg ?? "transparent"
                radius: Theme?.radiusMd ?? 0
                border.width: 1
                border.color: Theme?.cardBorder ?? "transparent"

                ColumnLayout {
                    anchors.fill: parent
                    anchors.margins: Theme?.spacingSm ?? 0
                    spacing: Theme?.spacingXs ?? 0

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        Text {
                            Layout.fillWidth: true
                            text: page.t("bedrock_content_backup_title") + " · " + String(BedrockContent.backupWorldName || "")
                            color: Theme?.textPrimary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeTitle ?? 18
                            font.bold: true
                            elide: Text.ElideRight
                        }
                        FmButton {
                            primary: false
                            iconName: "close"
                            text: page.t("bedrock_content_close")
                            onClicked: { if (page && page.live) BedrockContent.closeBackups(); }
                        }
                    }

                    Text {
                        Layout.fillWidth: true
                        text: page.t("bedrock_content_backup_running_hint")
                        color: Theme?.textSecondary ?? "transparent"
                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                        wrapMode: Text.WordWrap
                    }

                    FmInfoBar {
                        Layout.fillWidth: true
                        visible: String(BedrockContent.backupError || "").length > 0
                        level: "error"
                        text: String(BedrockContent.backupError || "")
                    }

                    RowLayout {
                        Layout.fillWidth: true
                        spacing: Theme?.spacingSm ?? 0
                        FmTextField {
                            id: backupNoteField
                            objectName: "bedrockContentBackupNoteField"
                            Layout.fillWidth: true
                            placeholder: page.t("bedrock_content_backup_note_placeholder")
                        }
                        FmButton {
                            primary: true
                            iconName: "backup"
                            text: page.t("bedrock_content_backup_create")
                            enabled: !BedrockContent.busy
                            onClicked: {
                                if (page && page.live) {
                                    BedrockContent.createBackup(String(BedrockContent.backupWorldId || ""), backupNoteField.text);
                                    backupNoteField.text = "";
                                }
                            }
                        }
                    }

                    FmLoadingState {
                        Layout.fillWidth: true
                        Layout.preferredHeight: 64
                        visible: String(BedrockContent.backupState || "") === "idle"
                                || String(BedrockContent.backupState || "") === "loading"
                        title: page.t("bedrock_content_backup_loading")
                    }

                    Flickable {
                        id: backupsFlick
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        contentWidth: backupsInner.width
                        contentHeight: backupsInner.implicitHeight
                        clip: true
                        visible: String(BedrockContent.backupState || "") === "ready" && BedrockContent.backups.length > 0
                        ScrollBar.vertical: FmScrollBar {}

                        ColumnLayout {
                            id: backupsInner
                            width: backupsFlick.width
                            spacing: Theme?.spacingXs ?? 0

                            Repeater {
                                model: (page && page.live) ? BedrockContent.backups : []

                                delegate: Rectangle {
                                    id: backupCard
                                    required property var modelData
                                    width: backupsInner.width
                                    height: backupColumn.implicitHeight + 2 * (Theme?.spacingSm ?? 0)
                                    color: Theme?.bgLight ?? "transparent"
                                    radius: Theme?.radiusMd ?? 0
                                    border.width: 1
                                    border.color: Theme?.cardBorder ?? "transparent"

                                    ColumnLayout {
                                        id: backupColumn
                                        anchors.fill: parent
                                        anchors.margins: Theme?.spacingSm ?? 0
                                        spacing: Theme?.spacingXs ?? 0

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: Theme?.spacingXs ?? 0
                                            Text {
                                                text: String(modelData.kindLabel || "")
                                                color: Theme?.textPrimary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeBase ?? 12
                                                font.bold: true
                                            }
                                            Text {
                                                Layout.fillWidth: true
                                                text: String(modelData.timestamp || "")
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                                elide: Text.ElideRight
                                            }
                                            Text {
                                                text: String(modelData.sizeText || "")
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                            }
                                        }

                                        Text {
                                            Layout.fillWidth: true
                                            visible: String(modelData.note || "").length > 0
                                            text: String(modelData.note || "")
                                            color: Theme?.textSecondary ?? "transparent"
                                            font.pixelSize: Theme?.fontSizeSmall ?? 10
                                            wrapMode: Text.WordWrap
                                        }

                                        RowLayout {
                                            Layout.fillWidth: true
                                            spacing: Theme?.spacingXs ?? 0
                                            Item { Layout.fillWidth: true }
                                            FmButton {
                                                primary: false
                                                iconName: "history"
                                                text: page.t("bedrock_content_backup_restore")
                                                enabled: !BedrockContent.busy
                                                onClicked: page.requestBackupRestore(modelData)
                                            }
                                            FmButton {
                                                primary: false
                                                iconName: "check"
                                                text: page.t("bedrock_content_backup_verify")
                                                enabled: !BedrockContent.busy
                                                onClicked: {
                                                    if (page && page.live)
                                                        BedrockContent.verifyBackup(String(BedrockContent.backupWorldId || ""), String(modelData.id || ""));
                                                }
                                            }
                                            FmButton {
                                                primary: false
                                                iconName: "upload"
                                                text: page.t("bedrock_content_backup_export")
                                                enabled: !BedrockContent.busy
                                                onClicked: page.backupExport(modelData)
                                            }
                                            FmButton {
                                                primary: false
                                                danger: true
                                                iconName: "trash"
                                                text: page.t("bedrock_content_backup_delete")
                                                enabled: !BedrockContent.busy
                                                onClicked: page.requestBackupDelete(modelData)
                                            }
                                        }
                                    }
                                }
                            }
                        }
                    }

                    FmEmptyState {
                        Layout.fillWidth: true
                        Layout.fillHeight: true
                        visible: String(BedrockContent.backupState || "") === "ready" && BedrockContent.backups.length === 0
                        iconName: "backup"
                        title: page.t("bedrock_content_backup_empty")
                        description: page.t("bedrock_content_backup_empty_desc")
                    }
                }
            }
        }
    }

    // ─── 备份还原 / 删除确认 ───────────────────────────────

    Loader {
        anchors.fill: parent
        z: 96
        active: (page && page.live) && page.backupRestoreId.length > 0
        sourceComponent: backupRestoreComponent
    }

    Component {
        id: backupRestoreComponent

        ConfirmDialog {
            objectName: "bedrockContentBackupRestoreDialog"
            modalScrim: true
            request: ({
                "title": page.t("bedrock_content_backup_restore_title"),
                "message": page.backupRestoreMessage(),
                "default": false
            })
            onAnswered: function (value) {
                if (value)
                    page.confirmBackupRestore();
                else
                    page.backupRestoreId = "";
            }
        }
    }

    Loader {
        anchors.fill: parent
        z: 96
        active: (page && page.live) && page.backupDeleteId.length > 0
        sourceComponent: backupDeleteComponent
    }

    Component {
        id: backupDeleteComponent

        ConfirmDialog {
            objectName: "bedrockContentBackupDeleteDialog"
            modalScrim: true
            request: ({
                "title": page.t("bedrock_content_backup_delete_title"),
                "message": page.backupDeleteMessage(),
                "default": false
            })
            onAnswered: function (value) {
                if (value)
                    page.confirmBackupDelete();
                else
                    page.backupDeleteId = "";
            }
        }
    }

    Loader {
        objectName: "bedrockContentUpdateLoader"
        anchors.fill: parent
        z: 96
        active: (page && page.live)
                && String(BedrockContent.pendingUpdate.installId || "").length > 0
        sourceComponent: updateComponent
    }

    Component {
        id: updateComponent

        ConfirmDialog {
            objectName: "bedrockContentUpdateDialog"
            modalScrim: true
            confirmText: page.t("bedrock_content_update_confirm")
            request: ({
                "title": page.t("bedrock_content_update_dialog_title"),
                "message": page.updateMessage(),
                "default": false
            })
            onAnswered: function (value) {
                if (value)
                    BedrockContent.confirmUpdate();
                else
                    BedrockContent.cancelUpdate();
            }
        }
    }

}
