// 负例（R8）：QML 里出现颜色字面量。
//
// 这个文件**故意**让 R8 变红，同时把两条放行边界钉在这里（免得以后有人把规则收紧成误报）：
//   * `Theme.*` 绑定放行 —— 颜色只能这么来（正例见 good/qml/components/FmCard.qml）；
//   * alpha 为 0 的写法放行 —— 全透明不是"选了一个颜色"，那是 R6 的领地；
//   * 注释里写 #1a1a2e 也不算 —— R8 的判据跑在 no_comments 视图上，
//     注释正是该写清"这个色原来是 #1a1a2e"的地方。
import QtQuick

Rectangle {
    id: panel

    // ① 六位：#rrggbb
    color: "#1a1a2e"
    // ② 三位：#rgb
    border.color: "#fff"
    // ③ 八位带 alpha：#aarrggbb
    property string customAccentColor: "#aabbccdd"
    // ④ Qt.rgba 字面量
    property color hoverColor: Qt.rgba(0.2, 0.4, 0.6, 1.0)

    // 放行 ①：绑定到 Theme（阶段 2.8 的桥）
    property color themedText: Theme.textPrimary
    // 放行 ②：全透明（alpha 为 0）交给 R6 与布局，R8 不重复报
    property color clearOverlay: "#00000000"
}
