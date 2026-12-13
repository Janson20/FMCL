"""回收站桥 —— QML 侧的 `Trash` 上下文属性。

## 它是什么

设置 →「存储」分区与回收站弹窗要三样东西：当前条目（名称 / 类型 / 体积 / 删除时间 /
剩余天数）、恢复与彻底删除两个动作、以及"清空"这种一次删一批的动作。

数据与文件操作都在 `services/trash_service.py`；本桥只做转发、线程切换与文案。

## 线程约定

`entries` / `stats` 是廉价的索引读取，直接在调用线程跑；恢复、彻底删除、清空、
配额清理都可能搬动几十 GB，一律丢给 `TaskRunner`，结果用 `posted` 排队信号切回
主线程再改状态（与 `backup_bridge` 同一条纪律：worker 不碰 QML）。

`refresh` 只在主线程被调用（QML 槽），桥内不自己起线程。
"""

from __future__ import annotations

import logging
import threading
import time
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Property, QObject, Qt, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from services.i18n_service import _

logger = logging.getLogger("app.bridges.trash_bridge")

QML_NAME = "Trash"


class TrashBridge(QObject):
    """上下文属性 `Trash`。"""

    viewChanged = Signal()
    busyChanged = Signal()
    #: 状态条文案（已翻译；页面转给 `Shell.setStatus`）。
    statusMessage = Signal(str, str)
    #: 恢复成功后通知页面（弹窗据此关掉自己并刷新列表）。
    restored = Signal(str)
    posted = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._context: Any = None
        self._service: Any = None
        self._tasks: Any = None

        self._rows: List[Dict[str, Any]] = []
        self._stats: Dict[str, Any] = {}
        self._busy = False
        self._error = ""
        self._gc_ran = False
        self._closing = False
        self._progress_percent = -1
        self._progress_at = 0.0

        self._pending: List[Dict[str, Any]] = []
        self._pending_lock = threading.Lock()
        self.posted.connect(self._deliver, Qt.QueuedConnection)

    # ─── 装配 ───────────────────────────────────────────────

    def bind(self, context: Any = None) -> None:
        self._context = context
        self._tasks = getattr(context, "tasks", None) if context is not None else None
        self._service = self._service_of("trash")
        self.refresh()

    def detach(self) -> None:
        self._closing = True
        with self._pending_lock:
            self._pending.clear()

    def _service_of(self, name: str) -> Any:
        if self._context is None:
            return None
        try:
            return self._context.try_get(name)
        except Exception as e:  # noqa: BLE001 - 取不到服务不该让页面打不开
            logger.warning("回收站桥取服务 %s 失败: %s", name, e)
            return None

    # ─── 属性 ───────────────────────────────────────────────

    @Property(bool, constant=True)
    def available(self) -> bool:
        return self._service is not None and bool(getattr(self._service, "available", False))

    @Property("QVariantList", notify=viewChanged)
    def entries(self) -> List[Dict[str, Any]]:
        return self._rows

    @Property(int, notify=viewChanged)
    def count(self) -> int:
        return len(self._rows)

    @Property(str, notify=viewChanged)
    def sizeText(self) -> str:  # noqa: N802
        return str(self._stats.get("sizeText", ""))

    @Property(str, notify=viewChanged)
    def rootPath(self) -> str:  # noqa: N802
        return str(self._stats.get("rootPath", ""))

    @Property(int, notify=viewChanged)
    def maxDays(self) -> int:  # noqa: N802
        return int(self._stats.get("maxDays", 0) or 0)

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return self._busy

    @Property(str, notify=viewChanged)
    def error(self) -> str:
        return self._error

    # ─── 读取 ───────────────────────────────────────────────

    @Slot()
    def refresh(self) -> None:
        """重读条目与统计（主线程；只读索引）。"""
        if self._service is None or not getattr(self._service, "available", False):
            self._rows = []
            self._stats = {}
            self._error = ""
            self.viewChanged.emit()
            return
        try:
            self._rows = list(self._service.entries())
            self._stats = dict(self._service.stats())
            self._error = ""
        except Exception as e:  # noqa: BLE001 - 读取失败走错误态，不抛给 QML
            logger.warning("读取回收站失败: %s", e)
            self._rows = []
            self._stats = {}
            self._error = str(e)
        self.viewChanged.emit()

    @Slot(str, result="QVariantMap")
    def targetOf(self, entryId: str) -> Dict[str, Any]:  # noqa: N802
        """恢复前查目标位置（同名时界面要弹"改名 / 覆盖 / 取消"）。"""
        if self._service is None:
            return {"id": entryId, "target": "", "exists": False}
        try:
            return dict(self._service.target_of(str(entryId or "")))
        except Exception as e:  # noqa: BLE001 - 查不到就按"不存在"处理，让恢复自己报错
            logger.warning("查询恢复目标失败: %s", e)
            return {"id": entryId, "target": "", "exists": False, "error": str(e)}

    # ─── 动作 ───────────────────────────────────────────────

    @Slot(str)
    def restore(self, entryId: str) -> None:
        """恢复（默认改名模式：目标同名时自动加后缀）。"""
        self._restore(entryId, "rename")

    @Slot(str)
    def restoreOverwrite(self, entryId: str) -> None:  # noqa: N802
        self._restore(entryId, "overwrite")

    @Slot(str)
    def purge(self, entryId: str) -> None:
        """彻底删除一条（不可恢复）。"""
        service = self._service
        if service is None:
            self._emit_status("trash_unavailable", "error")
            return
        entry_id = str(entryId or "")
        self._run(lambda: service.purge(entry_id), "purge", f"trash.purge.{entry_id}")

    @Slot()
    def empty(self) -> None:
        """清空回收站。"""
        service = self._service
        if service is None:
            self._emit_status("trash_unavailable", "error")
            return
        self._run(lambda: service.empty(), "empty", "trash.empty")

    @Slot()
    def runAutoPurge(self) -> None:  # noqa: N802
        """启动后跑一次过期 / 配额清理（整个进程只跑一次）。"""
        service = self._service
        if service is None or self._gc_ran:
            return
        self._gc_ran = True
        self._run(lambda: service.auto_purge(), "gc", "trash.gc")

    @Slot(result=bool)
    def openFolder(self) -> bool:  # noqa: N802
        """打开回收站目录。"""
        service = self._service
        if service is None:
            return False
        target = str(getattr(service, "root_path", "") or "")
        if not target:
            return False
        try:
            return bool(QDesktopServices.openUrl(QUrl.fromLocalFile(target)))
        except Exception as e:  # noqa: BLE001 - 打不开目录只提示，不抛给界面
            logger.warning("打开回收站目录失败: %s", e)
            return False

    # ─── 内部 ───────────────────────────────────────────────

    def _restore(self, entryId: str, mode: str) -> None:
        service = self._service
        if service is None:
            self._emit_status("trash_unavailable", "error")
            return
        entry_id = str(entryId or "")

        def work() -> Any:
            #: 跨盘恢复会退化成"复制 + 删除"，把进度回灌到状态条（同盘是一次 rename）。
            return service.restore(entry_id, mode=mode, on_progress=self._on_progress)

        self._run(work, "restore:" + mode, f"trash.restore.{entry_id}")

    def _run(self, work: Any, kind: str, name: str) -> None:
        """把文件操作交给任务队列；结果统一走 `posted` 回主线程。"""
        if self._busy:
            return
        self._busy = True
        self._error = ""
        self._progress_percent = -1
        self._progress_at = 0.0
        self.busyChanged.emit()
        if self._tasks is None:
            # 没有任务队列（探针 / 单测）时同步执行：宁可短暂阻塞，也不静默什么都不做。
            try:
                result = work()
            except Exception as e:  # noqa: BLE001
                self._post({"kind": kind, "ok": False, "error": str(e)})
            else:
                self._post({"kind": kind, "ok": True, "result": result})
            return
        try:
            self._tasks.submit(
                work,
                name=name,
                on_done=lambda result: self._post({"kind": kind, "ok": True, "result": result}),
                on_error=lambda error: self._post({"kind": kind, "ok": False, "error": str(error)}),
            )
        except Exception as e:  # noqa: BLE001 - 提交失败要复原忙碌态
            logger.warning("回收站任务提交失败: %s", e)
            self._busy = False
            self._error = str(e)
            self.busyChanged.emit()
            self.viewChanged.emit()

    def _on_progress(self, done: Any, total: Any) -> None:
        """搬移进度（worker 线程）：节流后排队回主线程，只更新状态条。"""
        try:
            total_value = int(total or 0)
            done_value = int(done or 0)
        except (TypeError, ValueError):
            return
        if total_value <= 0:
            return
        percent = max(0, min(100, int(done_value * 100 / total_value)))
        now = time.monotonic()
        if percent < 100 and percent - self._progress_percent < 5 and now - self._progress_at < 0.3:
            return
        self._progress_percent = percent
        self._progress_at = now
        self._post({"kind": "progress", "percent": percent})

    def _post(self, item: Dict[str, Any]) -> None:
        if self._closing:
            return
        with self._pending_lock:
            self._pending.append(item)
        self.posted.emit()

    def _deliver(self) -> None:
        while True:
            with self._pending_lock:
                if not self._pending:
                    break
                item = self._pending.pop(0)
            if self._closing:
                return
            if str(item.get("kind", "")) == "progress":
                self._emit_status("trash_moving", "info", percent=int(item.get("percent", 0) or 0))
                continue
            self._apply(item)

    def _apply(self, item: Dict[str, Any]) -> None:
        self._busy = False
        self.busyChanged.emit()
        kind = str(item.get("kind", ""))
        ok = bool(item.get("ok"))
        if not ok:
            self._error = str(item.get("error", "") or "")
            logger.warning("回收站操作失败（%s）: %s", kind, self._error)
            self._emit_status("trash_action_failed", "error", error=self._error)
            self.viewChanged.emit()
            return

        result = item.get("result")
        if kind.startswith("restore"):
            self._emit_status("trash_restored", "success")
            path = str((result or {}).get("path", "")) if isinstance(result, dict) else ""
            self.restored.emit(path)
        elif kind == "purge":
            self._emit_status("trash_purged", "success")
        elif kind == "empty":
            count = int(result or 0)
            self._emit_status("trash_emptied", "success", count=count)
        elif kind == "gc":
            counts = result if isinstance(result, dict) else {}
            total = int(counts.get("expired", 0) or 0) + int(counts.get("quota", 0) or 0)
            if total > 0:
                self._emit_status("trash_gc_done", "info", count=total)
        self.refresh()

    def _emit_status(self, key: str, level: str = "info", **params: Any) -> None:
        try:
            text = _(key, **params)
        except Exception:  # noqa: BLE001 - 缺参不该让状态条炸掉
            text = key
        self.statusMessage.emit(str(text), level)


__all__ = ["TrashBridge", "QML_NAME"]
