"""负例（R7）：桥里的线程红线。

四种形态各一处：
1. worker 函数里直接写 QML 可见属性（``@Property`` 声明的 count）；
2. worker 函数里**原地改**QML 可见列表（items[0] = …）；
3. worker 函数里碰 QML 引擎（engine.rootObjects()）；
4. 全文件无条件禁止的 ``QMetaObject.invokeMethod``（契约第六节决策 10：一律发信号）。

本文件是 fixture 数据，不会被任何代码导入；它唯一的用途是证明闸门在 R7 上能变红。
"""

from __future__ import annotations

import threading

from PySide6.QtCore import Property, QMetaObject, QObject, Qt, Signal, Slot
from PySide6.QtQml import QQmlApplicationEngine


class BadTaskBridge(QObject):
    """故意违规的桥。"""

    countChanged = Signal()
    done = Signal(str)

    def __init__(self, engine: QQmlApplicationEngine) -> None:
        super().__init__()
        self._engine = engine
        self._count = 0
        self._items: list = []

    @Property(int, notify=countChanged)
    def count(self) -> int:
        return self._count

    @Property("QVariantList")
    def items(self) -> list:
        return self._items

    @Slot()
    def startAsync(self) -> None:
        threading.Thread(target=self._work, daemon=True).start()

    def _work(self) -> None:
        # 违规 1：worker 直接写 QML 可见属性
        self.count = 3
        # 违规 2：worker 原地改 QML 可见列表
        self.items[0] = 1
        # 正确写法：只发信号（Qt 跨线程自动 Queued 投递）
        self.done.emit("ok")
        # 违规 3：worker 碰 QML 引擎
        self._engine.rootObjects()

    def push(self) -> None:
        # 违规 4：桥里出现 QMetaObject.invokeMethod
        QMetaObject.invokeMethod(self, "startAsync", Qt.QueuedConnection)
