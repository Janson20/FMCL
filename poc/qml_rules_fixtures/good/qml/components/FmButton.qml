// 正例：白名单里的通用组件（阶段 3 的页面只能用这类件）。
import QtQuick
import FluentUI

FluFilledButton {
    id: control

    // 绑定用 Tr.map；缺键回退到键名，与旧 _() 行为一致
    text: Tr.map["button_ok"] ?? "button_ok"
}
