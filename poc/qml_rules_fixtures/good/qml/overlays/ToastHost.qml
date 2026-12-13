// 正例：悬浮窗骨架。
// 整窗透明必须用 Window.opacity（阶段 0 第 12.5 节：无合成器的 X11 下
// color: "transparent" 会黑屏），底色一律实色。
import QtQuick
import QtQuick.Window

Window {
    id: toastHost
    flags: Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint
    color: Theme.bgDark
    opacity: 0.94

    Rectangle {
        anchors.fill: parent
        color: Theme.cardBg
        border.color: Theme.cardBorder
    }
}
