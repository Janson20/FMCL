// 负例（R6）：悬浮窗里用 color: "transparent"。
// 阶段 0 第 12.5 节：无合成器的 X11 下整窗透明会黑屏，必须用 Window.opacity + 实色。
import QtQuick
import QtQuick.Window

Window {
    color: "transparent"

    Rectangle {
        color: "#00000000"
    }
}
