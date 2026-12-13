// 负例（R1）：亚克力材质被开启。阶段 0 第 2.4 节实测：必须显式 effect: "normal"，
// 否则 FluWindow 会走带渐变与噪声纹理的材质背景。
import QtQuick
import FluentUI

FluWindow {
    effect: "acrylic"

    FluAcrylic {
        width: 100
        height: 100
    }
}
