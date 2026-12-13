"""首页桥 —— QML 侧的 `Home` 上下文属性。

## 它是什么

首页要显示的东西只有五类：**当前账号、皮肤、最近启动的版本、游戏进程状态、
成就与签到摘要**（IA 见 `docs/refactor/02-architecture-and-pages.md` 第 4.1 节）。
桥的职责是把它们从服务里取出来、变成 QML 能绑定的属性与信号，
**一句业务规则都不写**（红线 2）：皮肤尺寸校验在 `AccountService`、
退出码归因在 `GameService`、成就统计在 `AchievementService`。

## 三条设计约束

1. **状态条文案由桥翻译**：`GameService` 报的是 i18n 键 + 参数（它不持有界面文案），
   QML 又没法做 `str.format`，所以由桥用 `services.i18n_service._` 翻好，
   再发 `statusMessage(text, level)`。App.qml 收到后转手给 `Shell.setStatus`。
   键都以**字面量**形式写在本文件里（`_("game_crashed", code=…)` 那种），
   这样 `scripts/check_i18n.py` 的静态扫描看得见它们（写成变量就查不到了）。
2. **观察者回调可能在任意线程**：`GameService` 的启动/退出监控在工作线程里回调，
   所以回调里**只做两件事**：写普通 Python 属性 + `emit` 信号。
   不碰 Q_PROPERTY 的背后存储以外的东西、更不碰 QML 引擎（契约第三节硬规则 3）。
3. **桥缺席也要能用**：任一服务取不到时属性返回"空"值、槽只记日志不抛异常 ——
   首页少一块信息可以接受，整页打不开不行。

## 为什么 `refresh()` 是显式槽而不是属性依赖

账号、皮肤、最近版本、成就数这四份数据来自**四个不同的服务**，没有一个共同的
"变了"信号可订阅（账号变更由 3.5 的账号页通知、皮肤由本页自己改、最近版本由
启动成功触发、成就在解锁时变）。硬造一个聚合信号只会让"什么时候该刷新"变得
不可推理；显式 `refresh()` 配上"页面出现时刷一次 + 每次操作后刷一次"更简单，
也更好在测试里断言（`tests/test_home_bridge.py`）。
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Dict, List, Optional

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot
from PySide6.QtGui import QDesktopServices

from services.game_service import STATE_LAUNCHING, STATE_RUNNING, STATE_WAITING
from services import crash_actions
from services.i18n_service import _

logger = logging.getLogger("app.bridges.home_bridge")

#: 游戏状态里"正在进行中"的那几个（决定按钮该显示"启动"还是"忙碌"）。
BUSY_STATES = (STATE_LAUNCHING, STATE_WAITING, STATE_RUNNING)


class HomeBridge(QObject):
    """上下文属性 `Home`。"""

    #: 账号信息变了（切换账号、刷新）。
    accountChanged = Signal()
    #: 第一次刷新做完了（页面据此从"加载中"切到内容/空态）。
    readyChanged = Signal()
    #: 皮肤路径变了（选择/移除）。
    skinChanged = Signal()
    #: 最近启动的版本变了。
    recentVersionChanged = Signal()
    #: 游戏状态、进程可用性变了。
    gameChanged = Signal()
    #: 成就摘要 / 签到天数变了。
    achievementsChanged = Signal()
    #: 公告可用性变了（启动流程拉到公告，或本次会话根本没有公告）。
    noticeChanged = Signal()
    #: 状态条文案（**已翻译**；由 App.qml 转给 `Shell.setStatus`）。
    statusMessage = Signal(str, str)
    #: 请求最小化主窗口（`GameService` 说"游戏窗口出现了"，B-03 的最小化开关）。
    minimizeWindowRequested = Signal()
    #: 游戏崩溃（退出码非 0 且非用户强杀）。`message` 已翻译（B-07）。
    crashDetected = Signal(int, str)
    #: 崩溃详情（退出码, 已整理的快照）—— 壳层据此弹崩溃/AI 分析对话框。
    #: 与 crashDetected 分开是为了不改动它的两参数信号契约。
    crashDialogRequested = Signal(int, "QVariantMap")
    #: AI 分析开始 / 完成 / 失败（失败参数为**已翻译**的整句）。
    crashAnalysisStarted = Signal()
    crashAnalysisReady = Signal(str)
    crashAnalysisFailed = Signal(str)
    #: 崩溃报告 ZIP 导出开始 / 完成（参数 = 路径, 已翻译消息）/ 失败（已翻译消息）。
    crashExportStarted = Signal()
    crashExportFinished = Signal(str, str)
    crashExportFailed = Signal(str)
    #: 游戏日志上传开始 / 完成（参数 = 分享 URL, 已翻译消息）/ 失败（已翻译消息）。
    #: 不在这里写剪贴板：QML 收到完成信号后走 Dialogs.set_clipboard（主线程硬约束）。
    crashShareStarted = Signal()
    crashShareFinished = Signal(str, str)
    crashShareFailed = Signal(str)
    #: AI 分析结果保存为 TXT 完成（参数 = 已保存路径, 已翻译消息）/ 失败（已翻译消息）。
    #: 写盘只有几 KB，走同步槽（与服务器控制台导出同一惯例），失败必须让用户看见。
    crashSaveFinished = Signal(str, str)
    crashSaveFailed = Signal(str)
    #: 请求重新展示公告（首页的"公告入口"，A-22）。
    noticeRequested = Signal()
    #: 崩溃弹窗"下一步"动作的结果：动作 id / 是否成功 / 已翻译的一句话。
    crashActionFinished = Signal(str, bool, str)

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._context: Any = None
        self._game: Any = None
        self._account: Any = None
        self._achievement: Any = None
        self._crash: Any = None
        self._tasks: Any = None
        self._startup: Any = None
        self._nav: Any = None

        #: 最近一次崩溃的原始文件表与退出码（只由主线程/游戏观察者写）。
        self._last_crash_files: Dict[str, Any] = {}
        self._last_crash_exit = -1
        #: 本次会话是否已经有"最近一次崩溃"。**不能只看文件表**：有些崩溃
        #: （例如启动失败、被系统结束时）没有崩溃报告/日志，旧实现照样允许分析
        #: （上下文里至少有系统信息与启动器日志），这里也保持同一语义。
        self._crash_available = False
        #: 上次分析成功的正文（H-11 保存 TXT 的来源）；新分析或新崩溃时清空。
        self._last_analysis_text = ""
        self._crash_analysis_running = False
        #: 代次号：分析期间又崩了一次时，旧任务的结果必须丢掉。
        self._crash_seq = 0
        #: 崩溃现场导出 / 日志分享的并发闸与代次（新崩溃后旧任务结果作废）。
        self._crash_generation = 0
        self._crash_export_running = False
        self._crash_share_running = False
        #: 本次崩溃的实例 id（"下一步"动作要用；空串表示拿不到）。
        self._crash_instance = ""

        # ── 全部是普通 Python 属性（工作线程会写它们，R7 只允许这么写）──
        self._account_summary: Dict[str, Any] = {}
        self._skin_path = ""
        self._recent_version = ""
        self._game_state = ""
        self._achievement_unlocked = 0
        self._achievement_total = 0
        self._checkin_streak = 0
        self._achievements_loaded = False
        self._ready = False

    # ─── 装配期注入 ─────────────────────────────────────────

    def bind(self, context: Any = None) -> None:
        """`main_qml.register_bridges` 在注册前调它：取四个服务 + 任务调度器。"""
        self._context = context
        self._game = self._service(context, "game")
        self._account = self._service(context, "account")
        self._achievement = self._service(context, "achievement")
        self._crash = self._service(context, "crash")
        self._tasks = getattr(context, "tasks", None) if context is not None else None
        if self._game is not None:
            # 观察者协议见 services/game_service.py 的模块文档。
            # 3.2 起 `GameService` 支持多观察者（版本页也要看游戏状态），所以这里
            # **追加**而不是替换：否则装配顺序一变（版本页先注册）就会把对方踢掉。
            add = getattr(self._game, "add_observer", None)
            try:
                if callable(add):
                    add(self)
                else:
                    self._game.set_observer(self)
            except Exception as e:  # noqa: BLE001 - 观察不上只是状态不刷新
                logger.warning("首页观察游戏服务失败: %s", e)
        self.refresh()

    def use_engine(self, engine: Any) -> None:
        """接上 `Startup`（公告入口要它）与 `Nav`（空态里的跳转）。

        **只从引擎的桥表里取，不猜**（缺陷 D-153 的教训）。`Startup` 是在
        `register_bridges` 之后才注册进桥表的（见 `main_qml.assemble`），所以这里
        还顺手接一下它的启动链条信号：启动流程跑完（或阶段变化）时刷一次首页 ——
        否则"账号卡片 / 成就摘要"要等到用户手动操作才会出现（启动流程是异步的，
        `bind()` 那一刻 launcher 与账号系统都还没就绪）。
        """
        registry = getattr(engine, "_fmcl_bridges", None) or {}
        startup = registry.get("Startup")
        if startup is not None:
            self._startup = startup
            self._connect_startup(startup)
        nav = registry.get("Nav")
        if nav is not None:
            self._nav = nav

    def _connect_startup(self, startup: Any) -> None:
        """接启动流程的进度信号 → 首页刷新（接不上只记日志，不影响其它功能）。"""
        for signal_name in ("phaseChanged", "chainFinished"):
            signal = getattr(startup, signal_name, None)
            if signal is None:
                continue
            try:
                signal.connect(self._on_startup_progress)
            except Exception as e:  # noqa: BLE001
                logger.warning("接 Startup.%s 失败: %s", signal_name, e)
        notice_signal = getattr(startup, "noticeChanged", None)
        if notice_signal is not None:
            try:
                # 公告到位/消失 → 首页那个"查看公告"入口的可用性跟着变
                notice_signal.connect(self.noticeChanged.emit)
            except Exception as e:  # noqa: BLE001
                logger.warning("接 Startup.noticeChanged 失败: %s", e)

    def _on_startup_progress(self, *_args: Any) -> None:
        self.refresh()

    @staticmethod
    def _service(context: Any, name: str) -> Any:
        if context is None:
            return None
        try:
            return context.try_get(name)
        except Exception as e:  # noqa: BLE001 - 单个服务取不到不该让首页整页打不开
            logger.warning("首页取服务 %s 失败: %s", name, e)
            return None

    # ─── 账号（B-16）───────────────────────────────────────

    @Property(bool, notify=accountChanged)
    def hasAccount(self) -> bool:  # noqa: N802
        return bool(self._account_summary.get("has_account"))

    @Property(str, notify=accountChanged)
    def accountName(self) -> str:  # noqa: N802
        return str(self._account_summary.get("name", ""))

    @Property(str, notify=accountChanged)
    def accountTypeKey(self) -> str:  # noqa: N802
        """账号类型的 **i18n 键**（QML 里 `Tr.map[Home.accountTypeKey]` 才会跟着语言切换）。"""
        return str(self._account_summary.get("type_key", ""))

    @Property(str, notify=accountChanged)
    def accountUuid(self) -> str:  # noqa: N802
        return str(self._account_summary.get("uuid", ""))

    # ─── 皮肤（B-17）───────────────────────────────────────

    @Property(bool, notify=skinChanged)
    def hasSkin(self) -> bool:  # noqa: N802
        return bool(self._skin_path)

    @Property(str, notify=skinChanged)
    def skinPath(self) -> str:  # noqa: N802
        return self._skin_path

    @Property(str, notify=skinChanged)
    def skinFileName(self) -> str:  # noqa: N802
        """皮肤文件名（页面只显示文件名，不显示整条路径）。"""
        if not self._skin_path:
            return ""
        return self._skin_path.replace("\\", "/").rsplit("/", 1)[-1]

    # ─── 最近启动的版本（3.1 的"最近版本一键启动"）──────────

    @Property(str, notify=recentVersionChanged)
    def recentVersion(self) -> str:  # noqa: N802
        return self._recent_version

    @Property(bool, notify=recentVersionChanged)
    def hasRecentVersion(self) -> bool:  # noqa: N802
        return bool(self._recent_version)

    # ─── 游戏进程（B-03 / B-04）────────────────────────────

    @Property(str, notify=gameChanged)
    def gameState(self) -> str:  # noqa: N802
        return self._game_state or "idle"

    @Property(bool, notify=gameChanged)
    def gameRunning(self) -> bool:  # noqa: N802
        return self.gameState in BUSY_STATES

    @Property(bool, notify=gameChanged)
    def gameBusy(self) -> bool:  # noqa: N802
        """正在启动/运行 —— 状态区据此给出"忙"的观感。"""
        return self.gameState in BUSY_STATES

    @Property(bool, notify=gameChanged)
    def gameStarting(self) -> bool:  # noqa: N802
        """**正在启动**（进程已起、窗口还没出现）—— 启动按钮的 loading 绑它。

        与 :attr:`gameBusy` 刻意不同：旧界面在 `launch_done` 那一刻就把启动按钮恢复
        可点了（`ui/app_handlers.py:1160`），也就是**游戏跑着也允许再点启动**。
        本轮保持这个行为（红线 1：功能只增不减、既有行为不擅自改），
        所以 loading 只在"启动中/等窗口"两态显示。
        """
        return self.gameState in (STATE_LAUNCHING, STATE_WAITING)

    @Property(bool, notify=gameChanged)
    def canLaunch(self) -> bool:  # noqa: N802
        """能不能启动：有最近版本、且当前没有在启动/运行。"""
        return bool(self._recent_version) and self.gameState not in (STATE_LAUNCHING, STATE_WAITING)

    @Property(bool, notify=gameChanged)
    def canKill(self) -> bool:  # noqa: N802
        """能不能强杀：进程在跑（含"等窗口"阶段 —— 旧界面在这时就放开强杀按钮了）。"""
        return self.gameState in BUSY_STATES

    # ─── 成就与签到（F-09 / 3.1 的摘要）────────────────────

    @Property(int, notify=achievementsChanged)
    def achievementUnlocked(self) -> int:  # noqa: N802
        return self._achievement_unlocked

    @Property(int, notify=achievementsChanged)
    def achievementTotal(self) -> int:  # noqa: N802
        return self._achievement_total

    @Property(bool, notify=achievementsChanged)
    def achievementsLoaded(self) -> bool:  # noqa: N802
        return self._achievements_loaded

    @Property(int, notify=achievementsChanged)
    def checkinStreak(self) -> int:  # noqa: N802
        return self._checkin_streak

    @Property(bool, notify=noticeChanged)
    def hasNotice(self) -> bool:  # noqa: N802
        """本次会话是否拉到过公告（决定首页那个"查看公告"入口是否可用）。"""
        if self._startup is None:
            return False
        try:
            return bool(self._startup.property("hasNotice"))
        except Exception as e:  # noqa: BLE001
            logger.warning("读 Startup.hasNotice 失败: %s", e)
            return False

    # ─── 槽 ─────────────────────────────────────────────────

    @Slot()
    def onGameDirChanged(self) -> None:  # noqa: N802
        """当前游戏目录切换后重取首页数据（最近版本按目录隔离）。"""
        self.refresh()

    @Slot()
    def refresh(self) -> None:  # noqa: N802
        """重取账号 / 皮肤 / 最近版本 / 成就摘要（见模块文档第 3 条）。"""
        self._refresh_account()
        self._refresh_skin()
        self._refresh_recent_version()
        self._refresh_achievements()
        self._refresh_game_state()
        if not self._ready:
            self._ready = True
            self.readyChanged.emit()

    @Property(bool, notify=readyChanged)
    def ready(self) -> bool:
        """是否已经取过一轮数据（页面用它区分"加载中"与"真的没有内容"）。"""
        return self._ready

    @Slot()
    @Slot(str)
    def launch(self, versionId: str = "") -> None:  # noqa: N802
        """启动一个版本；`versionId` 为空时用"最近使用的版本"。"""
        version = str(versionId or "").strip() or self._recent_version
        if not version:
            self.statusMessage.emit(_("version_id_required"), "error")
            return
        if self._game is None:
            logger.warning("Home.launch(%s)：游戏服务不可用", version)
            return
        self._game.launch(version)

    @Slot()
    def killGame(self) -> None:  # noqa: N802
        """强制结束游戏进程（B-04）。"""
        if self._game is None:
            return
        self._game.kill()

    @Slot(result=bool)
    def requestCrashAnalysis(self) -> bool:  # noqa: N802
        """对最近一次游戏崩溃做 AI 分析（异步；结果走信号）。

        **隐私同意不在这里再问一次**（H-10）：启动链的 `_continue_to_agreement()`
        已经把 `config.ai_privacy_consent` 为假的情况挡在统一协议弹窗里，
        点过「同意并继续」才写回配置并继续启动；崩溃弹窗里重复弹同一份协议
        只会让用户每次崩溃都被打断一次。依据见 16 执行日志 §52.2。
        """
        # 文件表可以为空：旧实现在没有崩溃报告时仍用系统信息 + 启动器日志分析。
        if self._crash is None or not self._crash_available:
            return False
        if self._crash_analysis_running:
            return False
        token = self._ai_token()
        if not token:
            self.statusMessage.emit(_("ai_search_login_required"), "warning")
            return False
        tasks = self._tasks
        if tasks is None:
            message = _("crash_analyze_failed", error="task_unavailable")
            self.statusMessage.emit(message, "error")
            self.crashAnalysisFailed.emit(message)
            return False

        files = dict(self._last_crash_files)
        code = int(self._last_crash_exit)
        self._crash_seq += 1
        seq = self._crash_seq
        self._crash_analysis_running = True
        self._last_analysis_text = ""
        self.crashAnalysisStarted.emit()

        def work() -> Any:
            return self._crash.analyze_game_crash(files, code, token)

        def done(result: Any) -> None:
            if seq != self._crash_seq:
                return
            self._crash_analysis_running = False
            text = str(result or "")
            self._last_analysis_text = text
            self.crashAnalysisReady.emit(text)

        def failed(error: Any) -> None:
            if seq != self._crash_seq:
                return
            self._crash_analysis_running = False
            message = _("crash_analyze_failed", error=str(error))
            self.statusMessage.emit(message, "error")
            self.crashAnalysisFailed.emit(message)

        try:
            tasks.submit(work, name="game.crash", on_done=done, on_error=failed)
        except Exception as e:  # noqa: BLE001 - 提交失败按分析失败收尾
            failed(e)
        return True

    @Slot(str)
    def openCrashFile(self, kind: str) -> None:  # noqa: N802
        """打开崩溃报告 / 游戏日志（路径只来自本次崩溃的检测结果）。"""
        target = str(kind or "")
        path = str(self._last_crash_files.get(target, "") or "")
        if not path or not Path(path).is_file():
            return
        if not QDesktopServices.openUrl(QUrl.fromLocalFile(path)):
            self.statusMessage.emit(_("rm_open_folder_failed", error=path), "error")
            return
        if target == "game_log":
            # 旧实现 _open_game_log 在成功打开后触发“日志猎人”。
            self._trigger_achievement("advanced_log_hunter")

    @Slot(str)
    def exportCrashReport(self, path: str) -> None:  # noqa: N802
        """把最近一次崩溃现场导出为 ZIP（路径由 QML 的 FileDialog 给）。"""
        if self._crash_export_running:
            return
        if self._crash is None:
            message = _("crash_export_failed", error="task_unavailable")
            self.statusMessage.emit(message, "error")
            self.crashExportFailed.emit(message)
            return
        target = str(path or "").strip()
        if not target:
            message = _("crash_export_failed", error="empty_path")
            self.statusMessage.emit(message, "error")
            self.crashExportFailed.emit(message)
            return
        tasks = self._tasks
        if tasks is None:
            message = _("crash_export_failed", error="task_unavailable")
            self.statusMessage.emit(message, "error")
            self.crashExportFailed.emit(message)
            return

        files = dict(self._last_crash_files)
        code = int(self._last_crash_exit)
        generation = self._crash_generation
        crash = self._crash
        self._crash_export_running = True
        self.crashExportStarted.emit()

        def work() -> Any:
            return crash.export_crash_report(files, target, code)

        def done(result: Any) -> None:
            if generation != self._crash_generation:
                return
            self._crash_export_running = False
            data = result if isinstance(result, dict) else {}
            saved = str(data.get("path") or target)
            message = _("crash_export_success", path=saved)
            self.statusMessage.emit(message, "success")
            self.crashExportFinished.emit(saved, message)

        def failed(error: Any) -> None:
            if generation != self._crash_generation:
                return
            self._crash_export_running = False
            message = _("crash_export_failed", error=str(error) or type(error).__name__)
            self.statusMessage.emit(message, "error")
            self.crashExportFailed.emit(message)

        try:
            tasks.submit(work, name="game.crash.export", on_done=done, on_error=failed)
        except Exception as e:  # noqa: BLE001 - 提交失败按导出失败收尾
            failed(e)

    @Slot()
    def shareCrashLog(self) -> None:  # noqa: N802
        """把本次崩溃的游戏日志上传到 LogShare.CN（结果 URL 由 QML 写剪贴板）。"""
        if self._crash_share_running:
            return
        files = dict(self._last_crash_files)
        if not str(files.get("game_log") or "").strip():
            message = _("crash_share_no_log")
            self.statusMessage.emit(message, "warning")
            self.crashShareFailed.emit(message)
            return
        if self._crash is None:
            message = _("crash_share_failed", error="task_unavailable")
            self.statusMessage.emit(message, "error")
            self.crashShareFailed.emit(message)
            return
        tasks = self._tasks
        if tasks is None:
            message = _("crash_share_failed", error="task_unavailable")
            self.statusMessage.emit(message, "error")
            self.crashShareFailed.emit(message)
            return

        generation = self._crash_generation
        crash = self._crash
        self._crash_share_running = True
        self.crashShareStarted.emit()

        def work() -> Any:
            return crash.share_game_log(files)

        def done(result: Any) -> None:
            if generation != self._crash_generation:
                return
            self._crash_share_running = False
            url = str(result or "").strip()
            if not url:
                failed("empty_url")
                return
            message = _("crash_share_success")
            self.statusMessage.emit(message, "success")
            self.crashShareFinished.emit(url, message)

        def failed(error: Any) -> None:
            if generation != self._crash_generation:
                return
            self._crash_share_running = False
            message = _("crash_share_failed", error=str(error) or type(error).__name__)
            self.statusMessage.emit(message, "error")
            self.crashShareFailed.emit(message)

        try:
            tasks.submit(work, name="game.crash.share", on_done=done, on_error=failed)
        except Exception as e:  # noqa: BLE001 - 提交失败按分享失败收尾
            failed(e)

    @Slot(str)
    def saveCrashAnalysis(self, path: str) -> None:  # noqa: N802
        """把最近一次 AI 分析正文保存为 TXT（路径由 QML 的 FileDialog 给）。"""
        text = self._last_analysis_text
        if not str(text or "").strip():
            message = _("crash_save_failed", error="no_content")
            self.statusMessage.emit(message, "error")
            self.crashSaveFailed.emit(message)
            return
        target = str(path or "").strip()
        if not target:
            message = _("crash_save_failed", error="empty_path")
            self.statusMessage.emit(message, "error")
            self.crashSaveFailed.emit(message)
            return
        crash = self._crash
        if crash is None:
            message = _("crash_save_failed", error="task_unavailable")
            self.statusMessage.emit(message, "error")
            self.crashSaveFailed.emit(message)
            return
        try:
            result = crash.save_ai_analysis(text, target)
        except Exception as e:  # noqa: BLE001 - 保存失败必须回到界面上，不能静默
            message = _("crash_save_failed", error=str(e) or type(e).__name__)
            self.statusMessage.emit(message, "error")
            self.crashSaveFailed.emit(message)
            return
        data = result if isinstance(result, dict) else {}
        saved = str(data.get("path") or target)
        message = _("crash_save_success", path=saved)
        self.statusMessage.emit(message, "success")
        self.crashSaveFinished.emit(saved, message)

    def _trigger_achievement(self, achievement_id: str) -> bool:
        """推进一次成就进度（与 Home 已有的成就服务共用同一个引擎）。"""
        service = self._achievement
        engine = None
        getter = getattr(service, "engine", None)
        if callable(getter):
            try:
                engine = getter()
            except Exception as e:  # noqa: BLE001 - 成就失败不能影响日志查看
                logger.warning("取成就引擎失败: %s", e)
        if engine is None:
            return False
        try:
            engine.update_progress(achievement_id, value=1, trigger_type="increment")
        except Exception as e:  # noqa: BLE001
            logger.warning("触发成就 %s 失败: %s", achievement_id, e)
            return False
        return True

    @Slot(str)
    def selectSkin(self, path: str) -> None:  # noqa: N802
        """选定一个皮肤文件（尺寸校验与复制在 `AccountService`，B-17）。"""
        if self._account is None:
            return
        ok, key, params = self._account.select_skin(path)
        self.refresh()
        self.statusMessage.emit(_(key, **params), "success" if ok else "warning")

    @Slot()
    def removeSkin(self) -> None:  # noqa: N802
        if self._account is None:
            return
        self._account.remove_skin()
        self.refresh()
        self.statusMessage.emit(_("skin_remove"), "info")

    @Slot()
    def openNotice(self) -> None:  # noqa: N802
        """请求重看公告（真正的展示在 `StartupDialogs.qml`，这里只发请求）。"""
        if self._startup is None or not self.hasNotice:
            logger.debug("Home.openNotice()：本次会话没有公告可看")
            return
        self.noticeRequested.emit()

    @Slot()
    def openVersions(self) -> None:  # noqa: N802
        """跳到版本页（空态里的"去安装/管理版本"入口）。"""
        if self._nav is None:
            logger.debug("Home.openVersions()：Nav 未注入，跳过")
            return
        try:
            self._nav.push("versions")
        except Exception as e:  # noqa: BLE001
            logger.warning("跳转版本页失败: %s", e)

    # ─── GameService 的观察者回调（**任意线程**）───────────

    def on_state(self, state: str) -> None:
        self._game_state = state
        self.gameChanged.emit()

    def on_status(self, key: str, level: str, params: Dict[str, Any]) -> None:
        text = self._status_text(key, params)
        self.statusMessage.emit(text, level)

    def on_launch_result(self, version_id: str, target_version: Optional[str], success: bool, error: str) -> None:
        if success:
            self._recent_version = str(target_version or version_id)
            self.recentVersionChanged.emit()
        self._refresh_game_state()

    def on_window_detected(self) -> None:
        # 旧实现在这一步才决定要不要最小化（B-03）：动画停下 + 按开关最小化
        try:
            minimize = bool(self._game.minimize_after) if self._game is not None else False
        except Exception:  # noqa: BLE001
            minimize = False
        if minimize:
            self.statusMessage.emit(_("game_window_detected"), "success")
            self.minimizeWindowRequested.emit()
        else:
            self.statusMessage.emit(_("game_window_ready"), "success")
        self._refresh_game_state()

    def on_game_exit(self, exit_code: int, crashed: bool, crash_files: Dict[str, Any], killed: bool) -> None:
        """退出/崩溃。与旧实现一致：强杀时不再重复发"已退出"状态（`ui/app_handlers.py:1304`）。"""
        if not crashed and not killed:
            self.statusMessage.emit(_("game_exited"), "info")
        if crashed:
            code = int(exit_code)
            files = dict(crash_files or {})
            self._last_crash_files = files
            self._last_crash_exit = code
            # 新崩溃：即使没有任何崩溃文件，也仍可做 AI 分析（旧实现同语义）。
            self._crash_available = True
            self._last_analysis_text = ""
            # 新崩溃：让还在飞的上一条分析结果失效，并允许对这次新崩溃重新分析。
            self._crash_seq += 1
            # 新崩溃：旧的导出/分享任务即使晚到也不能覆盖新弹窗的状态。
            self._crash_generation += 1
            self._crash_export_running = False
            self._crash_share_running = False
            self._crash_analysis_running = False
            instance = ""
            if self._game is not None:
                try:
                    instance = str(self._game.current_version or "")
                except Exception:  # noqa: BLE001 - 拿不到实例只是少几个动作
                    instance = ""
            self._crash_instance = instance
            info = self._describe_crash(files, code, instance)
            has_artifact = bool(files.get("crash_report") or files.get("jvm_crash_log"))
            if code == 0 and has_artifact:
                # 退出码 0 但有本次新生成的崩溃报告：不能对用户说“正常退出”。
                message = _("game_crashed_report")
            else:
                message = _("game_crashed", code=code)
            info["message"] = message
            info["canAnalyze"] = bool(self._ai_token()) and self._crash is not None
            self.crashDetected.emit(code, str(message))
            self.crashDialogRequested.emit(code, info)
            logger.warning("游戏崩溃（退出码 %s），崩溃文件: %s", exit_code, sorted(crash_files))
        self._refresh_game_state()

    # ─── 崩溃后的"下一步"动作 ───────────────────────────────

    @Slot(str)
    def crashAction(self, actionId: str) -> None:  # noqa: N802
        """执行崩溃弹窗里的一个动作；结果统一走 `crashActionFinished`。

        所有动作都**只做一件小事**：禁用最近模组、重试启动、打开实例目录、跳 Java 设置、
        触发文件校验。真正的失败原因回给界面（弹窗里一行提示），不弹二次对话框。
        """
        action = str(actionId or "").strip()
        version = str(self._crash_instance or "")
        ok = False
        message = ""
        try:
            if action == crash_actions.DISABLE_RECENT_MODS:
                names = crash_actions.disable_recent_mods(self._instance_mods_dir(version))
                ok = bool(names)
                message = (
                    _("crash_action_done", count=len(names))
                    if names
                    else _("crash_action_none_recent")
                )
            elif action == crash_actions.RETRY_LAUNCH:
                if self._game is not None and version:
                    self._game.launch(version, force=True)
                    ok = True
                    message = _("crash_action_retrying")
            elif action == crash_actions.OPEN_INSTANCE_FOLDER:
                path = self._instance_dir(version)
                opened = bool(path) and bool(QDesktopServices.openUrl(QUrl.fromLocalFile(path)))
                ok = opened
                if not opened:
                    message = _("rm_open_folder_failed", error=path or version)
            elif action == crash_actions.CHANGE_JAVA:
                if self._nav is not None:
                    self._nav.push("settings/java")
                    ok = True
            elif action == crash_actions.OPEN_VERIFY:
                service = self._service(self._context, "version")
                if service is not None and version:
                    service.verify(version)
                    ok = True
                if self._nav is not None and version:
                    self._nav.push("versions/detail", {"version": version})
        except Exception as e:  # noqa: BLE001 - 动作失败只回报，不抛给界面
            logger.warning("崩溃动作 %s 执行失败: %s", action, e)
            ok = False
            message = _("crash_action_failed", error=str(e))
        self.crashActionFinished.emit(action, ok, message)
        if message:
            self.statusMessage.emit(message, "success" if ok else "error")

    def _minecraft_dir(self) -> str:
        """当前 .minecraft 目录（动作要用；取不到返回空串）。"""
        launcher = self._service(self._context, "launcher")
        try:
            if launcher is not None:
                value = str(launcher.get_minecraft_dir() or "")
                if value:
                    return value
        except Exception as e:  # noqa: BLE001 - 退回配置里的目录
            logger.warning("取 .minecraft 目录失败: %s", e)
        try:
            return str(getattr(self._context.config, "minecraft_dir", "") or "")
        except Exception:  # noqa: BLE001
            return ""

    def _instance_dir(self, version: str) -> str:
        base = self._minecraft_dir()
        if not base or not version:
            return ""
        return str(Path(base) / "versions" / version)

    def _instance_mods_dir(self, version: str) -> str:
        """实例隔离的 mods 优先，其次全局 mods（与资源页同一口径）。"""
        base = self._minecraft_dir()
        if not base:
            return ""
        root = Path(base)
        isolated = root / "versions" / version / "mods"
        return str(isolated if isolated.is_dir() else root / "mods")

    def _describe_crash(
        self, crash_files: Dict[str, Any], exit_code: int, instance_id: str = ""
    ) -> Dict[str, Any]:
        """崩溃文件 → 界面快照（诊断失败时也要给出可渲染的兜底表）。

        动作 id 在这里补上 `labelKey`：文案归界面层，服务层只给 id。
        """
        info: Dict[str, Any] = {}
        mods_dir = self._instance_mods_dir(instance_id) if instance_id else ""
        if self._crash is not None:
            try:
                info = dict(
                    self._crash.describe_crash(
                        crash_files, exit_code, instance_id=instance_id, mods_dir=mods_dir
                    )
                )
            except Exception as e:  # noqa: BLE001 - 诊断失败只降级，不能吞掉崩溃提示
                logger.warning("整理崩溃信息失败: %s", e)
                info = {}
        if not info:
            info = {
                "exitCode": int(exit_code),
                "instanceId": str(instance_id or ""),
                "hasCrashReport": bool(crash_files.get("crash_report")),
                "hasCrashReportList": bool(crash_files.get("crash_report_list")),
                "hasGameLog": bool(crash_files.get("game_log")),
                "hasDebugLog": bool(crash_files.get("debug_log")),
                "hasJvmCrashLog": bool(crash_files.get("jvm_crash_log")),
                "diagnoses": [],
                "actions": [],
                "modAnalysis": {},
            }
        info["actions"] = crash_actions.describe(info.get("actions") or [])
        info.setdefault("instanceId", str(instance_id or ""))
        return info

    def _ai_token(self) -> str:
        """净读 AI Token：优先核心回调，取不到再退回配置单例（与旧窗口同源）。"""
        launcher = self._service(self._context, "launcher")
        getter = getattr(launcher, "get_jdz_token", None)
        if callable(getter):
            try:
                token = str(getter() or "").strip()
                if token:
                    return token
            except Exception as e:  # noqa: BLE001 - 只影响 AI 按钮可用性
                logger.warning("读取净读 Token 失败: %s", e)
        try:
            from config import config

            return str(getattr(config, "jdz_token", "") or "").strip()
        except Exception:  # noqa: BLE001
            return ""

    def on_killed(self, exit_code: int) -> None:
        self._refresh_game_state()

    def on_auto_backup(self, world: str, message: str, success: bool) -> None:
        # 自动备份是"顺手做的事"，成功就别打扰用户；失败要看得见（旧实现也是只记日志）
        if not success:
            logger.warning("自动备份失败（%s）: %s", world, message)

    # ─── 内部 ───────────────────────────────────────────────

    def _refresh_account(self) -> None:
        if self._account is None:
            return
        try:
            self._account_summary = self._account.account_summary()
        except Exception as e:  # noqa: BLE001 - 账号服务坏了不该让首页整页打不开
            logger.warning("读账号摘要失败: %s", e)
            self._account_summary = {}
        self.accountChanged.emit()

    def _refresh_skin(self) -> None:
        if self._account is None:
            return
        try:
            path = self._account.skin_path()
        except Exception as e:  # noqa: BLE001
            logger.warning("读皮肤路径失败: %s", e)
            path = ""
        if path != self._skin_path:
            self._skin_path = path
            self.skinChanged.emit()

    def _refresh_recent_version(self) -> None:
        if self._game is None:
            return
        try:
            version = self._game.last_launched_version
        except Exception as e:  # noqa: BLE001
            logger.warning("读最近启动版本失败: %s", e)
            version = ""
        if version != self._recent_version:
            self._recent_version = version
            self.recentVersionChanged.emit()

    def _refresh_achievements(self) -> None:
        if self._achievement is None:
            return
        try:
            self._checkin_streak = self._achievement.checkin_streak()
        except Exception as e:  # noqa: BLE001
            logger.warning("读签到天数失败: %s", e)
        self._notify_achievements()

    def publish_achievements(self, data: Optional[List[Dict[str, Any]]]) -> None:
        """由启动流程把"刚取到的成就总表"喂进来（避免首页再查一次库）。

        `data` 为 None（引擎未初始化）时**保持上一次的数字**，只把
        `achievementsLoaded` 留在 False —— 与旧界面"取不到就不渲染"一致。
        """
        if data is None:
            self._achievements_loaded = False
            self._notify_achievements()
            return
        summary = None
        if self._achievement is not None:
            summary = self._achievement.summarize(data)
        if summary is None:
            self._achievements_loaded = False
        else:
            self._achievement_total = int(summary.total)
            self._achievement_unlocked = int(summary.unlocked)
            self._achievements_loaded = True
        self._notify_achievements()

    def _notify_achievements(self) -> None:
        self.achievementsChanged.emit()

    def _refresh_game_state(self) -> None:
        if self._game is not None:
            self._game_state = self._game.state
        self.gameChanged.emit()

    def _status_text(self, key: str, params: Dict[str, Any]) -> str:
        """把 `GameService` 报的 i18n 键翻成当前语言的一句话。

        键是**字面量**（见模块文档第 1 条）；未知键回退成键名本身 ——
        与旧界面 `_(key)` 的行为一致（缺键时界面显示键名，不显示空白）。
        """
        data = params or {}
        if key == "game_launching":
            return _("game_launching", version=data.get("version", ""))
        if key == "game_launched":
            return _("game_launched", version=data.get("version", ""))
        if key == "game_launch_failed":
            return _("game_launch_failed", version=data.get("version", ""))
        if key == "game_launch_error":
            return _("game_launch_error", error=data.get("error", ""))
        if key == "game_window_detected":
            return _("game_window_detected")
        if key == "game_window_ready":
            return _("game_window_ready")
        if key == "game_exited":
            return _("game_exited")
        if key == "game_crashed":
            return _("game_crashed", code=data.get("code", -1))
        if key == "game_crashed_report":
            return _("game_crashed_report")
        if key == "game_process_killed":
            return _("game_process_killed")
        if key == "game_no_process":
            return _("game_no_process")
        if key == "version_id_required":
            return _("version_id_required")
        logger.warning("HomeBridge 收到未知状态键 %r（回退成键名）", key)
        return key


__all__ = ["BUSY_STATES", "HomeBridge"]
