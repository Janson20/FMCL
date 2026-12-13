// 负例（R5）：页面越界 —— 既 import 了 ui 包的 Python 模块，
// 又用了 components/ 白名单外的自研组件。
import QtQuick
import ui.theme_engine 1.0

SecretPanel {
    property string title: Tr.map["settings_title"] ?? "settings_title"
}
