"""启动前体检桥 —— QML 侧的 `Preflight` 上下文属性。

## 它是什么

`GameService.launch()` 在真正启动前会要一份体检报告：`block` 时**不启动**，
把报告发出来；`warn` 时照常启动，只发一条提示。本桥是那份报告的落点：

* 属性 `blocked` / `report` / `version` 给壳层的「启动前检查」弹窗绑；
* 槽 `launchAnyway()` 走 `launch(force=True)`（**永远保留的逃生口**）；
* 槽 `repair()` 调版本服务的"修复文件"；
* 槽 `dismiss()` 只关弹窗，不做别的。

## 为什么单独一座桥

首页与版本页各有一座桥，两边都能启动。把"体检被拦下"塞进任意一边，
另一边就看不到；单独立一座桥、以观察者身份挂到 `GameService` 上，
两处启动共用同一份状态，也避免两个桥各写一遍弹窗接线。

## 线程约定

观察者回调由 `GameService._emit` 在调用线程里触发（启动按钮所在的主线程），
桥内只改属性 + 发信号，不碰 worker。
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from PySide6.QtCore import Property, QObject, Signal, Slot

from services.i18n_service import _

logger = logging.getLogger("app.bridges.preflight_bridge")

QML_NAME = "Preflight"


class PreflightBridge(QObject):
    """上下文属性 `Preflight`。"""

    blockedChanged = Signal()
    reportChanged = Signal()
    #: 状态条文案（已翻译；页面转给 `Shell.setStatus`）。
    statusMessage = Signal(str, str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._context: Any = None
        self._game: Any = None
        self._version_service: Any = None
        self._blocked = False
        self._version = ""
        self._report: Dict[str, Any] = {}
        self._attached = False

    # ─── 装配 ───────────────────────────────────────────────

    def bind(self, context: Any = None) -> None:
        self._context = context
        self._game = self._service_of("game")
        self._version_service = self._service_of("version")
        if self._game is not None and hasattr(self._game, "add_observer"):
            try:
                self._game.add_observer(self)
                self._attached = True
            except Exception as e:  # noqa: BLE001 - 挂不上观察者不该让页面打不开
                logger.warning("启动前体检桥挂观察者失败: %s", e)
                self._attached = False

    def detach(self) -> None:
        if self._game is not None and self._attached and hasattr(self._game, "remove_observer"):
            try:
                self._game.remove_observer(self)
            except Exception as e:  # noqa: BLE001
                logger.warning("摘除体检观察者失败: %s", e)
        self._attached = False

    def _service_of(self, name: str) -> Any:
        if self._context is None:
            return None
        try:
            return self._context.try_get(name)
        except Exception as e:  # noqa: BLE001 - 单个服务缺失不该让整页打不开
            logger.warning("体检桥取服务 %s 失败: %s", name, e)
            return None

    # ─── 属性 ───────────────────────────────────────────────

    @Property(bool, constant=True)
    def available(self) -> bool:
        return self._game is not None

    @Property(bool, notify=blockedChanged)
    def blocked(self) -> bool:
        return self._blocked

    @Property("QVariantMap", notify=reportChanged)
    def report(self) -> Dict[str, Any]:
        return self._report

    @Property(str, notify=reportChanged)
    def version(self) -> str:
        return self._version

    # ─── 观察者回调（GameService._emit 调用）────────────────

    def on_preflight_blocked(self, version: Any, report: Any) -> None:
        """体检拦下了这次启动：存下报告，让壳层弹窗。"""
        self._version = str(version or "")
        self._report = dict(report or {})
        self._blocked = True
        self.reportChanged.emit()
        self.blockedChanged.emit()

    def on_preflight_report(self, version: Any, report: Any) -> None:
        """体检通过但有警告：照常启动，只在状态条提示一下。"""
        if str((report or {}).get("level")) != "warn":
            return
        counts = (report or {}).get("counts") or {}
        warn_count = int(counts.get("warn", 0) or 0)
        if warn_count <= 0:
            return
        try:
            text = _("preflight_warn_count", count=warn_count)
        except Exception:  # noqa: BLE001 - 缺参不该让状态条炸掉
            text = "preflight_warn_count"
        self.statusMessage.emit(str(text), "warning")

    # ─── 动作 ───────────────────────────────────────────────

    @Slot()
    def dismiss(self) -> None:
        """关掉弹窗（不启动、不修复）。"""
        if not self._blocked and not self._report:
            return
        self._blocked = False
        self._report = {}
        self._version = ""
        self.reportChanged.emit()
        self.blockedChanged.emit()

    @Slot()
    def launchAnyway(self) -> None:  # noqa: N802
        """跳过体检直接启动（弹窗上的"仍然启动"）。"""
        version = self._version
        self.dismiss()
        if self._game is None or not version:
            return
        try:
            self._game.launch(version, force=True)
        except Exception as e:  # noqa: BLE001 - 启动失败由 GameService 自己报状态
            logger.warning("跳过体检启动失败: %s", e)

    @Slot()
    def repair(self) -> None:
        """按体检结论去修文件（缺失的库 / 主 jar 重新下载）。"""
        version = self._version
        self.dismiss()
        if self._version_service is None or not version:
            return
        self.statusMessage.emit(_("preflight_fixing"), "info")
        try:
            self._version_service.repair(version)
        except Exception as e:  # noqa: BLE001 - 修复失败由版本服务发状态
            logger.warning("修复实例 %s 失败: %s", version, e)


__all__ = ["PreflightBridge", "QML_NAME"]
