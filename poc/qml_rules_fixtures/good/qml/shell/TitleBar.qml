// 正例：R3 扫描器的三个高危边界 —— R3 的全部难度都在"分清字面量与注释"。
// ① 注释里可以写引号与中文："设置" 这种字样出现在注释里不算违规
// ② 注释里出现不配对的引号 " 也不能让后面的行被当成字符串
import QtQuick
import FluentUI

FluAppBar {
    id: titleBar

    // ③ 字符串里的 // 不是注释：下面的 qrc 路径不受影响
    property string playIcon: "qrc:///icons/play.svg"
    title: Tr.map["app_title"] ?? "app_title"
}
