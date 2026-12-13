"""正例：Tr 桥。

R7 关注的边界都在这一个文件里：
* worker 函数（被 ``Thread(target=…)`` 引用）里**只发信号**、只写普通 Python 属性；
* 没有任何 ``invokeMethod`` 调用，也没有碰 QML 引擎。
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QObject, Signal, Slot


class TrBridge(QObject):
    """语言表桥：绑定读 ``map``，命令式调 ``t()``。"""

    languageChanged = Signal()

    def __init__(self) -> None:
        super().__init__()
        self._map: dict = {}
        self._cache: dict = {}

    @Property("QVariantMap", notify=languageChanged)
    def map(self) -> dict:
        return self._map

    @Slot(str, result=str)
    def t(self, key: str) -> str:
        return self._map.get(key, key)

    @Slot()
    def reloadAsync(self) -> None:
        threading.Thread(target=self._reload, daemon=True).start()

    def _reload(self) -> None:
        # worker 允许：普通 Python 属性 + emit 信号（Qt 跨线程自动 Queued）
        self._cache = {"keys": len(self._map)}
        self.languageChanged.emit()
