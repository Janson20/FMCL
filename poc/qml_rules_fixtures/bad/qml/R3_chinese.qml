// 负例（R3）：字符串字面量里写死中文。
// 注意：本行注释里的中文与下面那行行尾注释里的中文都**不算**违规 ——
// 只有引号里面的才算，这正是 R3 最容易判错的地方。
import QtQuick

Text {
    text: "下载完成" // 行尾注释里的中文不算违规
    objectName: '设置'
    property string escaped: "\u4e2d\u6587"
}
