// 负例 base 的白名单组件（自己不含违规，只是让 SecretPanel 有对照）。
import QtQuick
import FluentUI

FluFilledButton {
    id: control
    text: Tr.map["button_ok"] ?? "button_ok"
}
