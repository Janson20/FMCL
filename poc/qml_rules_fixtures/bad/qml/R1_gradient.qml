// 负例（R1）：出现渐变 —— 项目 UI 规范：永不使用渐变，尤其禁蓝紫渐变。
import QtQuick

Rectangle {
    width: 200
    height: 100

    gradient: Gradient {
        GradientStop { position: 0.0; color: "#1a1a2e" }
        GradientStop { position: 1.0; color: "#6a0dad" }
    }
}
