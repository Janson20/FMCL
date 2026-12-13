// 负例（R2）：QML 里出现 emoji。
// 图标一律用 qml/assets/icons 下的 SVG；这条规则无差别扫描，注释里写 emoji 同样违规。
import QtQuick

Text {
    text: "boot finished 🎉"
}
