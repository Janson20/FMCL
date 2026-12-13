// 正例：白名单里的卡片容器。
import QtQuick
import FluentUI

FluFrame {
    id: card

    property int innerPadding: 12
    color: Theme.cardBg
    border.color: Theme.cardBorder
}
