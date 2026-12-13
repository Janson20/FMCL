// 正例：页面私有的 JS 工具（.js 里没有属性绑定，R4 不判；Tr.t() 在这里是命令式用法）。
function formatCount(value) {
    return Tr.t("count_suffix") + " " + value
}

function buildOptions() {
    return { label: Tr.t("menu_label"), value: 1 }
}
