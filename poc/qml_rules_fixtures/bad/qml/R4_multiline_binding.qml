// 负例（R4）：跨行绑定与块体绑定里的 Tr.t()。
// 这两种写法看着"像命令式"，其实都是绑定表达式：
// 跨行三元表达式的宿主键在上一行；`键: {` 是**块体绑定**（不是信号处理器）。
import QtQuick

Text {
    text: cond
        ? Tr.t("label_a")
        : Tr.t("label_b")

    property string detail: {
        var key = Tr.t("detail_key")
        return key
    }
}
