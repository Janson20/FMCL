// 负例（R4）：绑定表达式里调用 Tr.t()。
// QML 只跟踪属性读取、不跟踪函数返回值，所以下面两处在语言切换时都不会重算。
import QtQuick

Text {
    text: Tr.t("app_title")
    property string info: Tr.t("status_idle")
}
