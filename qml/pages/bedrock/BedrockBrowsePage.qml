// BedrockBrowsePage.qml —— 基岩版在线资源浏览。
//
// 路由 bedrock/browse（参数 name 为目标实例）：搜索 CurseForge 基岩版内容、分类/排序/分页、
// 详情与文件列表、带进度和取消的下载安装，以及重复 UUID 的替换/跳过确认。
// 纪律：颜色只来自 Theme.*（R8）、图标走 FmIcon/FmButton（R2）、文案走 page.t（R3/R4）、
// 控件只用 qml/components 的自研件（R9）、所有上下文属性读取先判空。

import QtQuick
import QtQuick.Controls
import QtQuick.Layouts
import "../../components"
import "../../components/dialogs"

FmPage {
    id: page
    objectName: "bedrockBrowsePage"

    readonly property bool live: (typeof BedrockBrowse !== "undefined" && BedrockBrowse) ? true : false
    readonly property string routeName: String(page.routeId || "")

    title: page.t("bedrock_browse_title")
    iconName: "download"
    contentState: !(page && page.live) ? "error" : "ready"
    loadingText: page.t("bedrock_browse_loading")
    emptyText: page.t("bedrock_browse_empty")
    errorText: page.t("bedrock_browse_error_title")
    retryText: page.t("refresh")

    onRetried: {
        if (page && page.live)
            BedrockBrowse.submitSearch();
    }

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

    function categoryIndex() {
        if (!(page && page.live))
            return 0;
        var rows = BedrockBrowse.categories || [];
        var wanted = Number(BedrockBrowse.categoryId || 0);
        for (var i = 0; i < rows.length; i++) {
            if (Number(rows[i].id || 0) === wanted)
                return i;
        }
        return 0;
    }

    function sortIndex() {
        if (!(page && page.live))
            return 0;
        var rows = BedrockBrowse.sortOptions || [];
        var wanted = String(BedrockBrowse.sortKey || "popularity");
        for (var i = 0; i < rows.length; i++) {
            if (String(rows[i].key || "") === wanted)
                return i;
        }
        return 0;
    }

    function instanceIndex() {
        if (!(page && page.live))
            return -1;
        var rows = BedrockBrowse.instanceOptions || [];
        var wanted = String(BedrockBrowse.instanceName || "");
        for (var i = 0; i < rows.length; i++) {
            if (String(rows[i].name || "") === wanted)
                return i;
        }
        return -1;
    }

    function activateRoute() {
        if (!(page && page.live))
            return;
        BedrockBrowse.activate(String(page.routeId || ""), page.routeParam("name"));
    }

    function syncControls() {
        if (!(page && page.live))
            return;
        if (searchField && !searchField.activeFocus && searchField.text !== BedrockBrowse.query)
            searchField.text = String(BedrockBrowse.query || "");
    }

    function submitSearch() {
        if (!(page && page.live))
            return;
        BedrockBrowse.setQuery(String(searchField.text || ""));
        BedrockBrowse.submitSearch();
    }

    function duplicateText() {
        if (!(page && page.live))
            return "";
        var rows = BedrockBrowse.duplicates || [];
        var lines = [];
        for (var i = 0; i < rows.length; i++) {
            var row = rows[i] || {};
            lines.push(String(row.name || row.uuidLower || "") + "  " + String(row.versionText || ""));
        }
        return lines.join("\n");
    }

    function duplicateMessage() {
        return page.tf("bedrock_browse_duplicate_msg", {"items": page.duplicateText()});
    }

    function viewInstalled() {
        if (!(page && page.live))
            return;
        var result = BedrockBrowse.installResult || {};
        var tab = String(result.tab || "resource");
        if (typeof BedrockContent !== "undefined" && BedrockContent)
            BedrockContent.setTab(tab);
        var target = String(result.instance || BedrockBrowse.instanceName || "");
        if (typeof Nav !== "undefined" && Nav)
            Nav.push("bedrock/instance", {"name": target});
    }

    function openDetail(projectId) {
        if (page && page.live)
            BedrockBrowse.openProject(Number(projectId || 0));
    }

    Component.onCompleted: Qt.callLater(function () {
        if (page)
            page.activateRoute();
    })

    onRouteIdChanged: Qt.callLater(function () {
        if (page)
            page.activateRoute();
    })

    onRouteParamsChanged: Qt.callLater(function () {
        if (page)
            page.activateRoute();
    })

    onVisibleChanged: {
        if (page && page.visible)
            Qt.callLater(function () {
                if (page)
                    page.activateRoute();
            });
    }

    Connections {
        target: (typeof BedrockBrowse !== "undefined" && BedrockBrowse) ? BedrockBrowse : null
        ignoreUnknownSignals: true

        function onViewChanged() {
            Qt.callLater(function () {
                if (page && page.live)
                    page.syncControls();
            });
        }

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
            Layout.fillWidth: true
            visible: (page && page.live) && !BedrockBrowse.coreReady
            level: "warning"
            text: page.t("bedrock_content_core_not_ready")
            actionText: page.t("refresh")
            onActionTriggered: { if (page && page.live) BedrockBrowse.refresh(); }
        }

        FmInfoBar {
            objectName: "bedrockBrowseInstallBar"
            Layout.fillWidth: true
            visible: (page && page.live)
                     && String(BedrockBrowse.installResult.message || "").length > 0
            level: "success"
            closable: true
            text: (page && page.live) ? String(BedrockBrowse.installResult.message || "") : ""
            actionText: page.t("bedrock_browse_view_installed")
            onActionTriggered: page.viewInstalled()
            onClosed: { if (page && page.live) BedrockBrowse.dismissInstallResult(); }
        }

        FmInfoBar {
            objectName: "bedrockBrowseNotConfiguredBar"
            Layout.fillWidth: true
            visible: (page && page.live) && BedrockBrowse.coreReady && !BedrockBrowse.configured
            level: "warning"
            text: page.t("bedrock_browse_not_configured")
        }

        Rectangle {
            objectName: "bedrockBrowseHeader"
            Layout.fillWidth: true
            visible: (page && page.live) && BedrockBrowse.coreReady
            implicitHeight: headerRow.implicitHeight + 2 * (Theme?.spacingSm ?? 0)
            color: Theme?.cardBg ?? "transparent"
            radius: Theme?.radiusMd ?? 0
            border.width: 1
            border.color: Theme?.cardBorder ?? "transparent"

            RowLayout {
                id: headerRow
                anchors.fill: parent
                anchors.margins: Theme?.spacingSm ?? 0
                spacing: Theme?.spacingSm ?? 0

                Text {
                    text: page.t("bedrock_browse_instance")
                    color: Theme?.textSecondary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeSmall ?? 10
                }
                FmComboBox {
                    id: instanceCombo
                    objectName: "bedrockBrowseInstanceCombo"
                    Layout.preferredWidth: 220
                    model: (page && page.live) ? BedrockBrowse.instanceOptions : []
                    textRole: "label"
                    valueRole: "name"
                    currentIndex: page.instanceIndex()
                    onActivated: {
                        if (page && page.live)
                            BedrockBrowse.selectInstance(String(currentValue));
                    }
                }
                Text {
                    visible: (page && page.live) && String(BedrockBrowse.gameVersion || "").length > 0
                    text: (page && page.live)
                          ? page.tf("bedrock_browse_game_version", {"version": String(BedrockBrowse.gameVersion || "")})
                          : ""
                    color: Theme?.textSecondary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeSmall ?? 10
                }
                Text {
                    Layout.fillWidth: true
                    text: (page && page.live)
                          ? page.tf("bedrock_browse_target_root", {"path": String(BedrockBrowse.rootPath || "")})
                          : ""
                    color: Theme?.textSecondary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeSmall ?? 10
                    elide: Text.ElideMiddle
                }
                FmToolButton {
                    iconName: "refresh"
                    side: 28
                    enabled: (page && page.live) && !BedrockBrowse.busy
                    onClicked: { if (page && page.live) BedrockBrowse.refresh(); }
                }
            }
        }

        FmErrorState {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: (page && page.live) && BedrockBrowse.coreReady
                     && BedrockBrowse.configured
                     && String(BedrockBrowse.instanceError || "").length > 0
            title: page.t("bedrock_browse_error_title")
            description: (page && page.live) ? String(BedrockBrowse.instanceError || "") : ""
            retryText: page.t("refresh")
            onRetried: { if (page && page.live) BedrockBrowse.refresh(); }
        }

        ColumnLayout {
            Layout.fillWidth: true
            Layout.fillHeight: true
            visible: (page && page.live) && BedrockBrowse.coreReady
                     && BedrockBrowse.configured
                     && String(BedrockBrowse.instanceError || "").length === 0
            spacing: Theme?.spacingSm ?? 0

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingXs ?? 0

                FmSearchField {
                    id: searchField
                    objectName: "bedrockBrowseSearchField"
                    Layout.fillWidth: true
                    placeholderText: page.t("bedrock_browse_search_placeholder")
                    text: (page && page.live) ? String(BedrockBrowse.query || "") : ""
                    onTextChanged: {
                        if (page && page.live && text !== BedrockBrowse.query)
                            BedrockBrowse.setQuery(text);
                    }
                    onAccepted: page.submitSearch()
                    onCleared: {
                        if (page && page.live) {
                            BedrockBrowse.setQuery("");
                            BedrockBrowse.submitSearch();
                        }
                    }
                }
                FmComboBox {
                    id: categoryCombo
                    objectName: "bedrockBrowseCategoryCombo"
                    Layout.preferredWidth: 170
                    model: (page && page.live) ? BedrockBrowse.categories : []
                    textRole: "name"
                    valueRole: "id"
                    currentIndex: page.categoryIndex()
                    onActivated: {
                        if (page && page.live)
                            BedrockBrowse.setCategory(Number(currentValue || 0));
                    }
                }
                FmComboBox {
                    id: sortCombo
                    objectName: "bedrockBrowseSortCombo"
                    Layout.preferredWidth: 130
                    model: (page && page.live) ? BedrockBrowse.sortOptions : []
                    textRole: "label"
                    valueRole: "key"
                    currentIndex: page.sortIndex()
                    onActivated: {
                        if (page && page.live)
                            BedrockBrowse.setSort(String(currentValue || "popularity"));
                    }
                }
                FmButton {
                    objectName: "bedrockBrowseSearchButton"
                    primary: true
                    iconName: "search"
                    text: page.t("bedrock_browse_search")
                    enabled: (page && page.live) && !BedrockBrowse.busy
                    onClicked: page.submitSearch()
                }
            }

            RowLayout {
                Layout.fillWidth: true
                spacing: Theme?.spacingSm ?? 0
                Text {
                    visible: (page && page.live) && BedrockBrowse.searchState === "ready"
                    text: (page && page.live)
                          ? page.tf("bedrock_browse_count", {"count": BedrockBrowse.totalCount})
                          : ""
                    color: Theme?.textSecondary ?? "transparent"
                    font.pixelSize: Theme?.fontSizeSmall ?? 10
                }
                Item { Layout.fillWidth: true }
                FmPagination {
                    objectName: "bedrockBrowsePagination"
                    visible: (page && page.live) && BedrockBrowse.searchState === "ready"
                             && BedrockBrowse.totalCount > 0 && BedrockBrowse.pageCount > 1
                    enabled: (page && page.live) && !BedrockBrowse.busy
                    page: (page && page.live) ? BedrockBrowse.page : 1
                    pageCount: (page && page.live) ? BedrockBrowse.pageCount : 1
                    onPageRequested: function (target) {
                        if (page && page.live)
                            BedrockBrowse.goToPage(target);
                    }
                }
            }

            Item {
                Layout.fillWidth: true
                Layout.fillHeight: true

                ListView {
                    id: resultsList
                    objectName: "bedrockBrowseResults"
                    anchors.fill: parent
                    clip: true
                    spacing: Theme?.spacingSm ?? 0
                    visible: (page && page.live) && BedrockBrowse.searchState === "ready"
                             && BedrockBrowse.items.length > 0
                    model: (page && page.live) ? BedrockBrowse.items : []
                    ScrollBar.vertical: FmScrollBar {}

                    delegate: FmCard {
                        id: resultCard
                        required property var modelData
                        width: ListView.view.width
                        title: String(modelData.title || modelData.name || "")
                        subtitle: (page && page.live)
                                  ? page.tf("bedrock_browse_authors", {"authors": String(modelData.authorsText || "")})
                                  : ""

                        Text {
                            Layout.fillWidth: true
                            visible: String(modelData.summary || "").length > 0
                            text: String(modelData.summary || "")
                            color: Theme?.textSecondary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeSmall ?? 10
                            wrapMode: Text.WordWrap
                            maximumLineCount: 2
                            elide: Text.ElideRight
                        }

                        RowLayout {
                            Layout.fillWidth: true
                            spacing: Theme?.spacingXs ?? 0
                            FmTag {
                                visible: String(modelData.categoriesText || "").length > 0
                                text: String(modelData.categoriesText || "")
                                level: "accent"
                            }
                            Text {
                                Layout.fillWidth: true
                                text: (page && page.live)
                                      ? page.tf("bedrock_browse_downloads", {
                                            "count": String(modelData.downloadCountText || "0")
                                        })
                                      : ""
                                color: Theme?.textSecondary ?? "transparent"
                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                elide: Text.ElideRight
                            }
                            FmButton {
                                primary: false
                                iconName: "package"
                                text: page.t("bedrock_browse_detail_button")
                                onClicked: page.openDetail(modelData.id)
                            }
                        }
                    }
                }

                FmLoadingState {
                    anchors.fill: parent
                    visible: (page && page.live)
                             && (BedrockBrowse.searchState === "idle"
                                 || BedrockBrowse.searchState === "loading")
                    title: page.t("bedrock_browse_loading")
                }

                FmErrorState {
                    anchors.fill: parent
                    visible: (page && page.live) && BedrockBrowse.searchState === "error"
                    title: page.t("bedrock_browse_error_title")
                    description: (page && page.live) ? String(BedrockBrowse.searchError || "") : ""
                    retryText: page.t("refresh")
                    onRetried: { if (page && page.live) BedrockBrowse.submitSearch(); }
                }

                FmEmptyState {
                    anchors.fill: parent
                    visible: (page && page.live) && BedrockBrowse.searchState === "ready"
                             && BedrockBrowse.items.length === 0
                    iconName: "search"
                    title: page.t("bedrock_browse_empty")
                    description: page.t("bedrock_browse_empty_desc")
                }
            }
        }
    }

    // ─── 详情浮层 ───────────────────────────────────────────

    Loader {
        objectName: "bedrockBrowseDetailLoader"
        anchors.fill: parent
        z: 80
        active: (page && page.live) && Number(BedrockBrowse.detailProjectId || 0) > 0
        sourceComponent: detailComponent
    }

    Component {
        id: detailComponent

        Item {
            anchors.fill: parent

            Rectangle {
                anchors.fill: parent
                color: Theme?.scrim ?? "transparent"
                MouseArea {
                    anchors.fill: parent
                    onClicked: {
                        if (page && page.live && !BedrockBrowse.busy)
                            BedrockBrowse.closeProject();
                    }
                }
            }

            Rectangle {
                objectName: "bedrockBrowseDetailDialog"
                anchors.centerIn: parent
                width: Math.min(780, Math.max(360, page.width - 64))
                height: Math.min(680, Math.max(360, page.height - 64))
                color: Theme?.overlayBg ?? Theme?.cardBg ?? "transparent"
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
                            text: page.t("bedrock_browse_detail_title")
                            color: Theme?.textPrimary ?? "transparent"
                            font.pixelSize: Theme?.fontSizeTitle ?? 18
                            font.bold: true
                            elide: Text.ElideRight
                        }
                        FmButton {
                            primary: false
                            iconName: "close"
                            text: page.t("bedrock_browse_close")
                            enabled: (page && page.live) && !BedrockBrowse.busy
                            onClicked: { if (page && page.live) BedrockBrowse.closeProject(); }
                        }
                    }

                    Item {
                        Layout.fillWidth: true
                        Layout.fillHeight: true

                        FmLoadingState {
                            anchors.fill: parent
                            visible: (page && page.live)
                                     && (BedrockBrowse.detailState === "idle"
                                         || BedrockBrowse.detailState === "loading")
                            title: page.t("bedrock_browse_detail_loading")
                        }

                        FmErrorState {
                            anchors.fill: parent
                            visible: (page && page.live) && BedrockBrowse.detailState === "error"
                            title: page.t("bedrock_browse_error_title")
                            description: (page && page.live) ? String(BedrockBrowse.detailError || "") : ""
                            retryText: page.t("refresh")
                            onRetried: {
                                if (page && page.live)
                                    BedrockBrowse.openProject(Number(BedrockBrowse.detailProjectId || 0));
                            }
                        }

                        Flickable {
                            id: detailFlick
                            anchors.fill: parent
                            clip: true
                            visible: (page && page.live) && BedrockBrowse.detailState === "ready"
                            contentWidth: detailInner.width
                            contentHeight: detailInner.implicitHeight
                            ScrollBar.vertical: FmScrollBar {}

                            ColumnLayout {
                                id: detailInner
                                width: detailFlick.width
                                spacing: Theme?.spacingSm ?? 0

                                Text {
                                    Layout.fillWidth: true
                                    text: (page && page.live)
                                          ? String(BedrockBrowse.detail.title || "")
                                          : ""
                                    color: Theme?.textPrimary ?? "transparent"
                                    font.pixelSize: Theme?.fontSizeLarge ?? 14
                                    font.bold: true
                                    wrapMode: Text.WordWrap
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: (page && page.live)
                                          ? page.tf("bedrock_browse_detail_meta", {
                                                "authors": String(BedrockBrowse.detail.authorsText || ""),
                                                "downloads": String(BedrockBrowse.detail.downloadCountText || "0")
                                            })
                                          : ""
                                    color: Theme?.textSecondary ?? "transparent"
                                    font.pixelSize: Theme?.fontSizeSmall ?? 10
                                    wrapMode: Text.WordWrap
                                }

                                FmTag {
                                    visible: String(BedrockBrowse.detail.categoriesText || "").length > 0
                                    text: (page && page.live) ? String(BedrockBrowse.detail.categoriesText || "") : ""
                                    level: "accent"
                                }

                                Text {
                                    Layout.fillWidth: true
                                    text: (page && page.live)
                                          ? String(BedrockBrowse.detail.description
                                                   || BedrockBrowse.detail.summary || "")
                                          : ""
                                    color: Theme?.textSecondary ?? "transparent"
                                    font.pixelSize: Theme?.fontSizeBase ?? 12
                                    wrapMode: Text.WordWrap
                                }

                                Rectangle {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 1
                                    color: Theme?.cardBorder ?? "transparent"
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    spacing: Theme?.spacingSm ?? 0
                                    Text {
                                        Layout.fillWidth: true
                                        text: page.t("bedrock_browse_detail_files")
                                        color: Theme?.textPrimary ?? "transparent"
                                        font.pixelSize: Theme?.fontSizeBase ?? 12
                                        font.bold: true
                                    }
                                    Text {
                                        visible: (page && page.live) && BedrockBrowse.detailState === "ready"
                                        text: (page && page.live)
                                              ? page.tf("bedrock_browse_files_summary", {
                                                    "compatible": BedrockBrowse.detailCompatibleCount,
                                                    "total": BedrockBrowse.detailAllCount
                                                })
                                              : ""
                                        color: Theme?.textSecondary ?? "transparent"
                                        font.pixelSize: Theme?.fontSizeSmall ?? 10
                                    }
                                }

                                FmInfoBar {
                                    Layout.fillWidth: true
                                    visible: (page && page.live)
                                             && String(BedrockBrowse.filesError || "").length > 0
                                    level: "error"
                                    text: (page && page.live) ? String(BedrockBrowse.filesError || "") : ""
                                }

                                FmProgressBar {
                                    Layout.fillWidth: true
                                    visible: (page && page.live) && BedrockBrowse.busy
                                             && BedrockBrowse.busyKind === "download"
                                    label: (page && page.live)
                                           ? String(BedrockBrowse.progress.message || "")
                                           : ""
                                    value: (page && page.live)
                                           ? Number(BedrockBrowse.progress.fraction || 0)
                                           : 0
                                    indeterminate: (page && page.live)
                                                   ? !!BedrockBrowse.progress.indeterminate
                                                   : true
                                }

                                RowLayout {
                                    Layout.fillWidth: true
                                    visible: (page && page.live) && BedrockBrowse.busy
                                             && BedrockBrowse.busyKind === "download"
                                    spacing: Theme?.spacingSm ?? 0
                                    Item { Layout.fillWidth: true }
                                    FmButton {
                                        primary: false
                                        iconName: "close"
                                        text: page.t("bedrock_browse_cancel")
                                        onClicked: { if (page && page.live) BedrockBrowse.cancelDownload(); }
                                    }
                                }

                                Repeater {
                                    model: (page && page.live) ? BedrockBrowse.detailFiles : []

                                    delegate: Rectangle {
                                        required property var modelData
                                        Layout.fillWidth: true
                                        implicitHeight: fileColumn.implicitHeight
                                                     + 2 * (Theme?.spacingSm ?? 0)
                                        color: Theme?.bgLight ?? "transparent"
                                        radius: Theme?.radiusMd ?? 0
                                        border.width: 1
                                        border.color: Theme?.cardBorder ?? "transparent"

                                        ColumnLayout {
                                            id: fileColumn
                                            anchors.fill: parent
                                            anchors.margins: Theme?.spacingSm ?? 0
                                            spacing: Theme?.spacingXs ?? 0

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: Theme?.spacingXs ?? 0
                                                Text {
                                                    Layout.fillWidth: true
                                                    text: String(modelData.displayName
                                                                 || modelData.fileName || "")
                                                    color: Theme?.textPrimary ?? "transparent"
                                                    font.pixelSize: Theme?.fontSizeBase ?? 12
                                                    font.bold: true
                                                    elide: Text.ElideRight
                                                }
                                                FmTag {
                                                    text: String(modelData.compatibleText || "")
                                                    level: String(modelData.compatibleLevel || "neutral")
                                                }
                                            }

                                            Text {
                                                Layout.fillWidth: true
                                                text: String(modelData.fileName || "")
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                                elide: Text.ElideRight
                                            }

                                            Text {
                                                Layout.fillWidth: true
                                                text: String(modelData.dateText || "") + " · "
                                                      + String(modelData.sizeText || "") + " · "
                                                      + String(modelData.gameVersionsText || "")
                                                color: Theme?.textSecondary ?? "transparent"
                                                font.pixelSize: Theme?.fontSizeSmall ?? 10
                                                elide: Text.ElideRight
                                            }

                                            RowLayout {
                                                Layout.fillWidth: true
                                                spacing: Theme?.spacingXs ?? 0
                                                Item { Layout.fillWidth: true }
                                                FmButton {
                                                    primary: true
                                                    iconName: "download"
                                                    text: page.t("bedrock_browse_install")
                                                    enabled: (page && page.live) && !BedrockBrowse.busy
                                                    loading: (page && page.live) && BedrockBrowse.busy
                                                             && BedrockBrowse.busyKind === "download"
                                                    onClicked: {
                                                        if (page && page.live)
                                                            BedrockBrowse.installFile(
                                                                Number(BedrockBrowse.detailProjectId || 0),
                                                                Number(modelData.fileId || modelData.id || 0)
                                                            );
                                                    }
                                                }
                                            }
                                        }
                                    }
                                }

                                FmEmptyState {
                                    Layout.fillWidth: true
                                    Layout.preferredHeight: 120
                                    visible: (page && page.live) && BedrockBrowse.detailState === "ready"
                                             && BedrockBrowse.detailFiles.length === 0
                                    iconName: "package"
                                    title: page.t("bedrock_browse_files_empty")
                                }
                            }
                        }
                    }
                }
            }
        }
    }

    // ─── 重复 UUID 确认 ─────────────────────────────────────

    Loader {
        objectName: "bedrockBrowseDuplicateLoader"
        anchors.fill: parent
        z: 90
        active: (page && page.live) && BedrockBrowse.duplicates.length > 0
        sourceComponent: duplicateComponent
    }

    Component {
        id: duplicateComponent

        ConfirmDialog {
            objectName: "bedrockBrowseDuplicateDialog"
            modalScrim: true
            confirmText: page.t("bedrock_browse_replace")
            cancelText: page.t("bedrock_browse_skip")
            request: ({
                "title": page.t("bedrock_browse_duplicate_title"),
                "message": page.duplicateMessage(),
                "default": false
            })
            onAnswered: function (value) {
                if (value)
                    BedrockBrowse.confirmReplace();
                else
                    BedrockBrowse.skipDuplicates();
            }
        }
    }
}
