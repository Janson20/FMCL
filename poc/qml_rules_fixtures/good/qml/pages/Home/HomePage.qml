// 正例：一级页面。中文注释允许，界面文案一律走 i18n。
import QtQuick
import "../../components"

FluPage {
    id: homePage

    // 绑定读 Tr.map（属性读取才会被 QML 跟踪）
    title: Tr.map["nav_home"] ?? "nav_home"
    property string greeting: Tr.map["home_greeting"] ?? "home_greeting"

    // 跨行绑定的续行也按绑定判：这一行仍是 Tr.map，没问题
    property string subtitle: Tr.map["home_subtitle"]
        ?? "home_subtitle"

    FmCard {
        FmButton {
            text: Tr.map["home_refresh"] ?? "home_refresh"

            onClicked: {
                // 命令式 JS：Tr.t() 允许
                homePage.greeting = Tr.t("home_refreshing")
            }
        }
    }

    function describe() {
        // 函数体里同样是命令式
        return Tr.t("home_described")
    }

    function buildOptions() {
        // 多行 JS 对象字面量：`return {` 之后是命令式，里面的 `label:` 不是 QML 绑定
        return {
            label: Tr.t("menu_label"),
            value: 1
        }
    }
}
