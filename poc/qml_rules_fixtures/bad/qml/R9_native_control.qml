// R9 负例：界面里**声明**了 QtQuick.Controls 的原生控件。
//
// 只该让 R9 变红：没有颜色字面量（R8）、没有字符串字面量里的中文（R3）、没有渐变（R1）、
// 绑定里也没有 `Tr.t(`（R4）；本文件在 `qml/` 根下，不在 `qml/pages/**`，所以 R5 不扫它。
//
// 三种形状都在这里（判据是"类型名后面跟一个对象体"，不是"行首出现类型名"）：
//   * 顶层声明（`Button { }`）；
//   * 输入类声明（`TextField { }`）；
//   * **附着属性里的行内声明**（`ScrollBar.vertical: ScrollBar {}`）—— 返工 C 组实测过的形状：
//     `LogView.qml` 与 `Gallery.qml` 原来就是这么写滚动条的，把它漏掉等于漏掉最常见的回退路径。
import QtQuick
import QtQuick.Controls

Item {
    Button {
        text: "ok"
    }

    TextField {
        placeholderText: "keyword"
    }

    ListView {
        ScrollBar.vertical: ScrollBar {}
    }
}
