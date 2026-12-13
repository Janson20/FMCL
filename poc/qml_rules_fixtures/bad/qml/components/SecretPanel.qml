// 负例 base 的"白名单外的自研组件"。
// 它自己不含违规，违规发生在使用它的页面里（R5 判的就是"页面用了表外的件"）。
import QtQuick
import FluentUI

FluFrame {
    id: secretPanel
    color: Theme.cardBg
}
