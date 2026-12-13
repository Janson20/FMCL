// 正例：根窗口。
// 这里的中文注释是**允许且鼓励**的 —— R3 只判字符串字面量，注释一律放行。
import QtQuick
import FluentUI
import "pages/Home"

FluWindow {
    id: appWindow
    width: 1280
    height: 800

    // 显式关闭亚克力/Mica 材质：纯色外观才满足"永不使用渐变"的规范
    effect: "normal"

    // 绑定里读的是带 NOTIFY 的属性 Tr.map，语言切换时会自然重算
    title: Tr.map["app_title"] ?? "app_title"

    Component.onCompleted: {
        // 命令式 JS 里调 Tr.t() 是允许的：这不是绑定表达式
        console.log(Tr.t("app_booted"))

        // JS 对象字面量里的 键: Tr.t(...) 同样不是 QML 绑定，不许误报
        var options = { label: Tr.t("menu_label"), value: 1 }
        console.log(options.label)
    }

    FmButton {
        id: startButton
        text: Tr.map["start_game"] ?? "start_game"

        onClicked: {
            // 信号处理器体里也是命令式
            statusText.text = Tr.t("starting")
        }
    }

    FmButton {
        id: helpButton
        text: Tr.map["help"] ?? "help"

        // 处理器绑在**表达式**上同样是命令式（宿主键是 onXxx，不是属性绑定）
        onClicked: console.log(Tr.t("help_clicked"))
    }

    Text {
        id: statusText
        text: Tr.map["status_idle"] ?? "status_idle"
    }
}
