"""基岩版在线资源桥 —— QML 上下文属性 ``BedrockBrowse``。

链路：
    qml/pages/bedrock/BedrockBrowsePage.qml
        -> 本模块（Qt 属性 / 信号 / TaskRunner / posted 队列）
        -> services/bedrock_browse_session.py（筛选、分页、详情、下载单飞）
        -> services/bedrock_browse_service.py（CurseForge 搜索、下载、安装）

线程约定与其余桥一致：长任务全部走 TaskRunner；worker 只 _post 入队，主线程 _deliver 改状态。
"""

from __future__ import annotations

import logging
import threading
from functools import partial
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Property, QObject, Qt, Signal, Slot

from launcher.archive_store import format_size
from services.bedrock_browse_service import BedrockBrowseService
from services.bedrock_browse_session import STATE_ERROR, STATE_IDLE, STATE_LOADING, STATE_READY, BedrockBrowseSession
from services.bedrock_content_service import BedrockContentService
from services.i18n_service import _

logger = logging.getLogger("app.bridges.bedrock_browse_bridge")

QML_NAME = "BedrockBrowse"
TASK_CATEGORIES = "bedrock_browse.categories"
TASK_SEARCH = "bedrock_browse.search"
TASK_DETAIL = "bedrock_browse.detail"
TASK_INSTALL = "bedrock_browse.install"

KIND_TABS = {"resource": "resource", "behavior": "behavior", "skin": "skin", "template": "template"}
SORT_KEYS = ("popularity", "downloads", "updated")


class BedrockBrowseBridge(QObject):
    """上下文属性 BedrockBrowse。"""

    viewChanged = Signal()
    busyChanged = Signal()
    progressChanged = Signal()
    pendingChanged = Signal()
    noticeRequested = Signal(str, str)
    statusMessage = Signal(str, str)
    posted = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._context: Any = None
        self._service: Optional[BedrockBrowseService] = None
        self._content_service: Optional[BedrockContentService] = None
        self._session: Optional[BedrockBrowseSession] = None
        self._tasks: Any = None
        self._launcher: Any = None
        self._engine: Any = None
        self._startup: Any = None
        self._tr: Any = None
        self._closing = False
        self._core_ready_seen = False
        self._route = ""
        self._route_name = ""
        self._categories: List[Dict[str, Any]] = []
        self._items: List[Dict[str, Any]] = []
        self._detail: Dict[str, Any] = {}
        self._files: List[Dict[str, Any]] = []
        self._busy = False
        self._busy_kind = ""
        self._busy_name = ""
        self._cancel_event: Optional[threading.Event] = None
        self._active_install: Dict[str, Any] = {}
        self._install_result: Dict[str, Any] = {}
        self._categories_token = 0
        self._detail_token = 0
        self._op_token = 0
        self._handles: Dict[str, Any] = {}
        self._pending: List[Dict[str, Any]] = []
        self._pending_lock = threading.Lock()
        self.posted.connect(self._deliver, Qt.QueuedConnection)

    # ─── 装配 ───────────────────────────────────────────────

    def bind(self, context: Any = None) -> None:
        self._context = context
        self._service = self._service_of(context, "bedrock_browse") or BedrockBrowseService()
        self._content_service = self._service_of(context, "bedrock_content") or BedrockContentService()
        self._tasks = getattr(context, "tasks", None) if context is not None else None
        self._launcher = self._service_of(context, "launcher")
        self._session = BedrockBrowseSession(
            self._service, content_service=self._content_service, launcher=self._launcher
        )
        self._closing = False
        self._core_ready_seen = bool(self._session.core_ready)
        self._route = ""
        self._route_name = ""
        self._categories = []
        self._items = []
        self._detail = {}
        self._files = []
        self._busy = False
        self._busy_kind = ""
        self._busy_name = ""
        self._cancel_event = None
        self._active_install = {}
        self._install_result = {}
        self._handles = {}
        with self._pending_lock:
            self._pending.clear()
        self._sync()

    def _service_of(self, context: Any, name: str) -> Any:
        if context is None:
            return None
        try:
            return context.try_get(name)
        except Exception as exc:  # noqa: BLE001 - 单个服务缺失不阻塞页面
            logger.warning("基岩在线资源桥取服务 %s 失败: %s", name, exc)
            return None

    def use_engine(self, engine: Any) -> None:
        self._engine = engine
        registry = getattr(engine, "_fmcl_bridges", None) or {}
        tr = registry.get("Tr")
        if tr is not None and tr is not self._tr and hasattr(tr, "languageChanged"):
            self._tr = tr
            try:
                tr.languageChanged.connect(self._on_language_changed)
            except Exception as exc:  # noqa: BLE001
                logger.warning("连接语言切换信号失败: %s", exc)
        startup = registry.get("Startup")
        if startup is not None and startup is not self._startup:
            self._startup = startup
            for signal_name in ("phaseChanged", "chainFinished"):
                signal = getattr(startup, signal_name, None)
                if signal is None:
                    continue
                try:
                    signal.connect(self._on_startup_signal)
                except Exception as exc:  # noqa: BLE001
                    logger.warning("接 Startup.%s 失败: %s", signal_name, exc)
            self._on_startup_signal()

    @Slot()
    def _on_startup_signal(self) -> None:
        if self._closing:
            return
        session = self._ensure_ready()
        if session is None or not session.core_ready:
            self._sync()
            return
        if not self._core_ready_seen:
            self._core_ready_seen = True
            if self._route:
                self.activate(self._route, self._route_name)
            return
        self._sync()

    @Slot()
    def _on_language_changed(self) -> None:
        self._sync()

    def detach(self) -> None:
        self._closing = True
        if self._cancel_event is not None:
            self._cancel_event.set()
        with self._pending_lock:
            self._pending.clear()
        for handle in list(self._handles.values()):
            try:
                handle.cancel()
            except Exception:  # noqa: BLE001
                pass
        self._handles.clear()

    def _ensure_ready(self) -> Optional[BedrockBrowseSession]:
        if self._session is None:
            return None
        if self._context is None:
            return self._session
        launcher = self._service_of(self._context, "launcher")
        if launcher is not self._launcher:
            self._launcher = launcher
            self._session.use_launcher(launcher)
        return self._session

    # ─── 只读属性 ───────────────────────────────────────────

    @Property(bool, notify=viewChanged)
    def available(self) -> bool:
        return self._session is not None

    @Property(bool, notify=viewChanged)
    def coreReady(self) -> bool:  # noqa: N802
        return bool(self._session is not None and self._session.core_ready)

    @Property(bool, notify=viewChanged)
    def configured(self) -> bool:
        return bool(self._session is not None and self._session.configured)

    @Property(str, notify=viewChanged)
    def instanceName(self) -> str:  # noqa: N802
        return self._session.target_name if self._session is not None else ""

    @Property(str, notify=viewChanged)
    def rootPath(self) -> str:  # noqa: N802
        root = self._session.data_root if self._session is not None else None
        return str(getattr(root, "root", "") or "")

    @Property(str, notify=viewChanged)
    def gameVersion(self) -> str:  # noqa: N802
        return self._session.game_version if self._session is not None else ""

    @Property(str, notify=viewChanged)
    def instanceError(self) -> str:  # noqa: N802
        code = self._session.instance_error if self._session is not None else ""
        return self._error_text(code) if code else ""

    @Property("QVariantList", notify=viewChanged)
    def instanceOptions(self) -> List[Dict[str, Any]]:  # noqa: N802
        rows: List[Dict[str, Any]] = []
        if self._session is None:
            return rows
        for item in self._session.instances:
            name = str(item.get("name", "") or "")
            if not name:
                continue
            rows.append(
                {
                    "name": name,
                    "label": name,
                    "version": str(item.get("version", "") or ""),
                    "buildType": str(item.get("build_type", "UWP") or "UWP"),
                    "gameType": str(item.get("game_type", "release") or "release"),
                }
            )
        return rows

    @Property(str, notify=viewChanged)
    def query(self) -> str:
        return self._session.query if self._session is not None else ""

    @Property("QVariantList", notify=viewChanged)
    def categories(self) -> List[Dict[str, Any]]:
        rows = [{"id": 0, "name": _("bedrock_browse_all_categories"), "label": _("bedrock_browse_all_categories")}]
        rows.extend(dict(row) for row in self._categories)
        return rows

    @Property(int, notify=viewChanged)
    def categoryId(self) -> int:  # noqa: N802
        return self._session.category_id if self._session is not None else 0

    @Property("QVariantList", notify=viewChanged)
    def sortOptions(self) -> List[Dict[str, Any]]:  # noqa: N802
        return [
            {"key": "popularity", "label": _("bedrock_browse_sort_popularity")},
            {"key": "downloads", "label": _("bedrock_browse_sort_downloads")},
            {"key": "updated", "label": _("bedrock_browse_sort_updated")},
        ]

    @Property(str, notify=viewChanged)
    def sortKey(self) -> str:  # noqa: N802
        return self._session.sort if self._session is not None else "popularity"

    @Property(str, notify=viewChanged)
    def searchState(self) -> str:  # noqa: N802
        return self._session.state if self._session is not None else STATE_IDLE

    @Property(str, notify=viewChanged)
    def searchError(self) -> str:  # noqa: N802
        code = self._session.error if self._session is not None else ""
        return self._error_text(code) if code else ""

    @Property("QVariantList", notify=viewChanged)
    def items(self) -> List[Dict[str, Any]]:
        return [dict(row) for row in self._items]

    @Property(int, notify=viewChanged)
    def totalCount(self) -> int:  # noqa: N802
        return self._session.total_count if self._session is not None else 0

    @Property(int, notify=viewChanged)
    def page(self) -> int:
        return self._session.page if self._session is not None else 1

    @Property(int, notify=viewChanged)
    def pageCount(self) -> int:  # noqa: N802
        return self._session.page_count if self._session is not None else 1

    @Property("QVariantMap", notify=viewChanged)
    def detail(self) -> Dict[str, Any]:
        return dict(self._detail)

    @Property("QVariantList", notify=viewChanged)
    def detailFiles(self) -> List[Dict[str, Any]]:  # noqa: N802
        return [dict(row) for row in self._files]

    @Property(int, notify=viewChanged)
    def detailProjectId(self) -> int:  # noqa: N802
        return self._session.detail_project_id if self._session is not None else 0

    @Property(str, notify=viewChanged)
    def detailState(self) -> str:  # noqa: N802
        return self._session.detail_state if self._session is not None else STATE_IDLE

    @Property(str, notify=viewChanged)
    def detailError(self) -> str:  # noqa: N802
        code = self._session.detail_error if self._session is not None else ""
        return self._error_text(code) if code else ""

    @Property(str, notify=viewChanged)
    def filesError(self) -> str:  # noqa: N802
        code = self._session.files_error if self._session is not None else ""
        return self._error_text(code) if code else ""

    @Property(int, notify=viewChanged)
    def detailAllCount(self) -> int:  # noqa: N802
        return self._session.detail_all_count if self._session is not None else 0

    @Property(int, notify=viewChanged)
    def detailCompatibleCount(self) -> int:  # noqa: N802
        return self._session.detail_compatible_count if self._session is not None else 0

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return bool(self._busy or (self._session is not None and self._session.busy))

    @Property(str, notify=busyChanged)
    def busyKind(self) -> str:  # noqa: N802
        return self._busy_kind

    @Property("QVariantMap", notify=progressChanged)
    def progress(self) -> Dict[str, Any]:
        return self._session.progress if self._session is not None else {}

    @Property("QVariantList", notify=pendingChanged)
    def duplicates(self) -> List[Dict[str, Any]]:
        if self._session is None:
            return []
        pending = self._session.pending
        rows: List[Dict[str, Any]] = []
        for row in pending.get("duplicates") or []:
            item = dict(row)
            item["name"] = str(item.get("name", "") or item.get("uuidLower", "") or item.get("uuid", ""))
            item["versionText"] = str(item.get("versionText", "") or "")
            rows.append(item)
        return rows

    @Property("QVariantMap", notify=viewChanged)
    def installResult(self) -> Dict[str, Any]:  # noqa: N802
        return dict(self._install_result)

    # ─── 路由 / 目标实例 ────────────────────────────────────

    @Slot(str, str)
    def activate(self, route_id: str, name: str = "") -> None:
        session = self._ensure_ready()
        if session is None:
            return
        self._route = str(route_id or "")
        self._route_name = str(name or "")
        self._install_result = {}
        session.clear_pending()
        self.pendingChanged.emit()
        session.refresh_configured()
        if not session.core_ready:
            self._sync()
            return
        result = session.activate(self._route_name)
        self._sync()
        if not result.get("ok"):
            return
        if not session.configured:
            return
        self._load_categories()
        self._start_search()

    @Slot()
    def refresh(self) -> None:
        self.activate(self._route, self._route_name)

    @Slot()
    def onGameDirChanged(self) -> None:  # noqa: N802
        self._core_ready_seen = False
        self.activate(self._route, self._route_name)

    @Slot(str)
    def selectInstance(self, name: str) -> None:  # noqa: N802
        self._route_name = str(name or "")
        self.activate(self._route, self._route_name)

    @Slot(str)
    def setQuery(self, text: str) -> None:  # noqa: N802
        session = self._session
        if session is not None and session.set_query(text):
            self._sync()

    @Slot()
    def submitSearch(self) -> None:  # noqa: N802
        self._start_search()

    @Slot(int)
    def setCategory(self, category_id: int) -> None:  # noqa: N802
        session = self._session
        if session is not None and session.set_category(category_id):
            self._sync()
            self._start_search()

    @Slot(str)
    def setSort(self, key: str) -> None:  # noqa: N802
        session = self._session
        if session is not None and session.set_sort(key):
            self._sync()
            self._start_search()

    @Slot(int)
    def goToPage(self, page: int) -> None:  # noqa: N802
        session = self._session
        if session is not None and session.go_to_page(page):
            self._sync()
            self._start_search()

    @Slot()
    def dismissInstallResult(self) -> None:  # noqa: N802
        if self._install_result:
            self._install_result = {}
            self._sync()

    # ─── 内部：任务 ─────────────────────────────────────────

    def _load_categories(self) -> None:
        session = self._session
        if session is None or self._tasks is None or not session.configured:
            return
        if session.categories_state == STATE_READY and session.categories:
            return
        self._categories_token += 1
        token = self._categories_token
        session.mark_categories_loading()
        self._submit(
            TASK_CATEGORIES,
            self._service.categories_payload,
            partial(self._task_done, "categories-done", token),
            partial(self._task_error, "categories-error", token),
        )

    def _start_search(self) -> None:
        session = self._session
        if session is None or self._tasks is None or not session.configured or not session.core_ready:
            return
        session.refresh_configured()
        if not session.configured:
            self._sync()
            return
        token = session.next_search_token()
        params = session.search_params()
        session.mark_search_loading()
        self._sync()
        self._submit(
            TASK_SEARCH,
            partial(
                self._service.search,
                params["query"],
                category_id=params["category_id"],
                game_version=params["game_version"],
                sort_field=params["sort_field"],
                index=params["index"],
                page_size=params["page_size"],
            ),
            partial(self._task_done, "search-done", token),
            partial(self._task_error, "search-error", token),
        )

    @Slot(int)
    def openProject(self, project_id: int) -> None:  # noqa: N802
        session = self._session
        if session is None or not session.open_project(project_id):
            return
        self._detail_token += 1
        token = self._detail_token
        game_version = session.game_version

        def work() -> Dict[str, Any]:
            return {
                "detail": self._service.project_detail(int(project_id)),
                "files": self._service.project_files_payload(int(project_id), game_version=game_version),
            }

        self._sync()
        if self._tasks is None:
            session.fail_project("service_unavailable")
            self._sync()
            return
        self._submit(
            TASK_DETAIL,
            work,
            partial(self._task_done, "detail-done", token),
            partial(self._task_error, "detail-error", token),
        )

    @Slot()
    def closeProject(self) -> None:  # noqa: N802
        session = self._session
        if session is not None:
            session.close_project()
            self._detail_token += 1
            self._sync()

    @Slot(int, int)
    def installFile(self, project_id: int, file_id: int) -> None:  # noqa: N802
        self._start_install(int(project_id), int(file_id), [])

    @Slot()
    def confirmReplace(self) -> None:  # noqa: N802
        session = self._session
        if session is None:
            return
        pending = session.pending
        project_id = int(pending.get("projectId", 0) or 0)
        file_id = int(pending.get("fileId", 0) or 0)
        if project_id <= 0 or file_id <= 0:
            return
        uuids = [
            str(row.get("uuidLower") or row.get("uuid") or "").lower()
            for row in pending.get("duplicates") or []
            if str(row.get("uuidLower") or row.get("uuid") or "").strip()
        ]
        self._start_install(project_id, file_id, uuids)

    @Slot()
    def skipDuplicates(self) -> None:  # noqa: N802
        session = self._session
        if session is not None:
            session.clear_pending()
            self.pendingChanged.emit()
            self._sync()

    def _start_install(self, project_id: int, file_id: int, replace_uuids: List[str]) -> None:
        session = self._session
        if session is None or not session.configured or not session.core_ready:
            return
        if not session.root_available or session.paths is None:
            self._notice_text(_("bedrock_browse_err_instance_missing"), "error")
            return
        if session.game_running():
            self._notice_text(_("bedrock_browse_err_game_running"), "warning")
            return
        if self._tasks is None or not session.begin_download(f"{project_id}:{file_id}"):
            return
        self._op_token += 1
        token = self._op_token
        event = threading.Event()
        self._cancel_event = event
        self._busy = True
        self._busy_kind = "download"
        self._busy_name = f"{project_id}:{file_id}"
        self._active_install = {"projectId": int(project_id), "fileId": int(file_id)}
        session.update_progress(0, 0, _("bedrock_browse_downloading"))
        session.clear_pending()
        self.busyChanged.emit()
        self.progressChanged.emit()
        self.pendingChanged.emit()
        title = ""
        detail = session.detail
        if int(detail.get("id", 0) or 0) == int(project_id):
            title = str(detail.get("title") or detail.get("name") or "")
        root = session.data_root
        root_dir = str(getattr(root, "root", "") or "")
        work = partial(
            self._service.download_and_install,
            int(project_id),
            int(file_id),
            root_dir=root_dir,
            game_type=session.game_type,
            progress=self._progress_callback(token),
            cancel=event.is_set,
            replace_uuids=list(replace_uuids or []),
            title=title,
            game_version=session.game_version,
        )
        self._submit(
            TASK_INSTALL,
            work,
            partial(self._task_done, "install-done", token),
            partial(self._task_error, "install-error", token),
        )

    @Slot()
    def cancelDownload(self) -> None:  # noqa: N802
        if self._cancel_event is not None:
            self._cancel_event.set()

    def _submit(self, task_name: str, work: Any, on_done: Any, on_error: Any) -> None:
        if self._tasks is None:
            on_error(RuntimeError("tasks_unavailable"))
            return
        old = self._handles.get(task_name)
        if old is not None:
            try:
                old.cancel()
            except Exception:  # noqa: BLE001
                pass
        try:
            self._handles[task_name] = self._tasks.submit(work, name=task_name, on_done=on_done, on_error=on_error)
        except Exception as exc:  # noqa: BLE001
            on_error(exc)

    def _progress_callback(self, token: int) -> Callable[[int, int], None]:
        def callback(current: int, total: int) -> None:
            self._post({"kind": "progress", "token": int(token), "current": int(current), "total": int(total)})

        return callback

    def _task_done(self, kind: str, token: int, result: Any) -> None:
        self._post({"kind": kind, "token": int(token), "result": result})

    def _task_error(self, kind: str, token: int, error: Any) -> None:
        self._post({"kind": kind, "token": int(token), "error": str(error)})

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
                    return
                item = self._pending.pop(0)
            if self._closing:
                return
            try:
                self._dispatch(item)
            except Exception as exc:  # noqa: BLE001 - 单个队列项失败不堵住后续事件
                logger.exception("处理基岩版在线资源事件失败: %s", exc)

    def _finish_install_op(self) -> None:
        if self._session is not None:
            self._session.finish_download()
        self._busy = False
        self._busy_kind = ""
        self._busy_name = ""
        self._cancel_event = None
        self._active_install = {}
        self.busyChanged.emit()
        self.progressChanged.emit()

    def _dispatch(self, item: Dict[str, Any]) -> None:
        session = self._session
        if session is None:
            return
        kind = str(item.get("kind", ""))
        token = int(item.get("token", 0) or 0)
        if kind in ("categories-done", "categories-error"):
            if token != self._categories_token:
                return
            if kind == "categories-done":
                session.apply_categories(item.get("result") or {})
            else:
                session.fail_categories("network_error")
            self._sync()
        elif kind in ("search-done", "search-error"):
            if token != session.search_token:
                return
            if kind == "search-done":
                session.apply_search(item.get("result") or {})
            else:
                session.fail_search("network_error")
            self._sync()
        elif kind in ("detail-done", "detail-error"):
            if token != self._detail_token:
                return
            if kind == "detail-done":
                session.apply_project_bundle(item.get("result") or {})
            else:
                session.fail_project("network_error")
            self._sync()
        elif kind == "progress":
            if token != self._op_token:
                return
            session.update_progress(item.get("current", 0), item.get("total", 0))
            self.progressChanged.emit()
        elif kind in ("install-done", "install-error"):
            if token != self._op_token:
                return
            active = dict(self._active_install)
            self._finish_install_op()
            if kind == "install-error":
                self._notice_text(
                    _("bedrock_browse_install_failed", error=self._error_text("download_failed")), "error"
                )
                self._sync()
                return
            result = item.get("result") if isinstance(item.get("result"), dict) else {}
            if result.get("ok"):
                packs = list(result.get("packs") or [])
                names = _("bedrock_browse_pack_join").join(
                    str(row.get("name", "") or row.get("uuid", "") or "") for row in packs
                )
                if not names:
                    names = str(result.get("title", "") or "")
                title = str(result.get("title", "") or names)
                tab = KIND_TABS.get(str(result.get("firstKind", "") or ""), "resource")
                message = _("bedrock_browse_install_success", title=title, names=names)
                self._install_result = {
                    "message": message,
                    "title": title,
                    "names": names,
                    "tab": tab,
                    "instance": session.target_name,
                }
                session.close_project()
                self._detail_token += 1
                self._notice_text(message, "success")
                if not result.get("sourceSaved", True):
                    self._notice_text(_("bedrock_browse_source_warning"), "warning")
                self._sync()
            elif str(result.get("error", "")) == "duplicate":
                session.set_pending(
                    {
                        "projectId": int(active.get("projectId", 0) or 0),
                        "fileId": int(active.get("fileId", 0) or 0),
                        "title": str(session.detail.get("title") or session.detail.get("name") or ""),
                        "duplicates": list(result.get("duplicates") or []),
                    }
                )
                self.pendingChanged.emit()
                self._sync()
            elif str(result.get("error", "")) == "cancelled":
                self._notice_text(_("bedrock_browse_cancelled"), "warning")
                self._sync()
            else:
                self._notice_text(
                    _(
                        "bedrock_browse_install_failed",
                        error=self._error_text(str(result.get("error", "download_failed"))),
                    ),
                    "error",
                )
                self._sync()

    # ─── 内部：同步 / 装饰 / 文案 ──────────────────────────

    def _decorate_project(self, row: Dict[str, Any]) -> Dict[str, Any]:
        authors = [str(item or "") for item in row.get("authors") or [] if str(item or "")]
        categories = [str(item.get("name", "") or "") for item in row.get("categories") or [] if isinstance(item, dict)]
        return {
            "id": int(row.get("id", 0) or 0),
            "name": str(row.get("name", "") or row.get("title", "") or ""),
            "title": str(row.get("title", "") or row.get("name", "") or ""),
            "summary": str(row.get("summary", "") or ""),
            "authorsText": ", ".join(authors),
            "categoriesText": ", ".join(categories),
            "downloadCount": int(row.get("downloadCount", 0) or 0),
            "downloadCountText": f"{int(row.get('downloadCount', 0) or 0):,}",
        }

    def _decorate_detail(self, row: Dict[str, Any]) -> Dict[str, Any]:
        if not row:
            return {}
        authors = [str(item or "") for item in row.get("authors") or [] if str(item or "")]
        categories = [str(item.get("name", "") or "") for item in row.get("categories") or [] if isinstance(item, dict)]
        return {
            "id": int(row.get("id", 0) or 0),
            "name": str(row.get("name", "") or row.get("title", "") or ""),
            "title": str(row.get("title", "") or row.get("name", "") or ""),
            "summary": str(row.get("summary", "") or ""),
            "description": str(row.get("description", "") or ""),
            "authorsText": ", ".join(authors),
            "categoriesText": ", ".join(categories),
            "downloadCount": int(row.get("downloadCount", 0) or 0),
            "downloadCountText": f"{int(row.get('downloadCount', 0) or 0):,}",
            "dateModified": str(row.get("dateModified", "") or ""),
        }

    def _decorate_file(self, row: Dict[str, Any]) -> Dict[str, Any]:
        compatible = bool(row.get("compatible", False))
        date_text = str(row.get("fileDate", "") or "").replace("T", " ")[:16]
        return {
            "id": int(row.get("id", 0) or 0),
            "fileId": int(row.get("id", 0) or 0),
            "displayName": str(row.get("displayName", "") or ""),
            "versionLabel": str(row.get("versionLabel", "") or row.get("displayName", "") or ""),
            "fileName": str(row.get("fileName", "") or ""),
            "releaseType": str(row.get("releaseType", "") or ""),
            "sizeText": format_size(int(row.get("fileLength", 0) or 0)),
            "dateText": date_text,
            "gameVersionsText": ", ".join(str(v) for v in (row.get("gameVersions") or [])),
            "compatible": compatible,
            "compatibleText": _("bedrock_browse_compatible") if compatible else _("bedrock_browse_incompatible"),
            "compatibleLevel": "success" if compatible else "neutral",
        }

    def _sync(self) -> None:
        session = self._session
        if session is None:
            self._categories = []
            self._items = []
            self._detail = {}
            self._files = []
            self.viewChanged.emit()
            return
        self._categories = [dict(row) for row in session.categories if isinstance(row, dict)]
        self._items = [self._decorate_project(row) for row in session.items]
        self._detail = self._decorate_detail(session.detail)
        self._files = [self._decorate_file(row) for row in session.detail_files]
        self.viewChanged.emit()

    @staticmethod
    def _error_text(code: str) -> str:
        value = str(code or "network_error")
        mapping = {
            "not_configured": _("bedrock_browse_err_not_configured"),
            "network_error": _("bedrock_browse_err_network_error"),
            "not_found": _("bedrock_browse_err_not_found"),
            "not_bedrock": _("bedrock_browse_err_not_bedrock"),
            "file_missing": _("bedrock_browse_err_file_missing"),
            "unsupported_file": _("bedrock_browse_err_unsupported_file"),
            "download_url_failed": _("bedrock_browse_err_download_url_failed"),
            "download_failed": _("bedrock_browse_err_download_failed"),
            "hash_mismatch": _("bedrock_browse_err_hash_mismatch"),
            "cancelled": _("bedrock_browse_err_cancelled"),
            "permission_denied": _("bedrock_browse_err_permission_denied"),
            "duplicate": _("bedrock_browse_err_duplicate"),
            "invalid_manifest": _("bedrock_browse_err_invalid_archive"),
            "invalid_archive": _("bedrock_browse_err_invalid_archive"),
            "zip_unsafe": _("bedrock_browse_err_invalid_archive"),
            "too_large": _("bedrock_browse_err_invalid_archive"),
            "replace_failed": _("bedrock_browse_err_replace_failed"),
            "game_running": _("bedrock_browse_err_game_running"),
            "instance_missing": _("bedrock_browse_err_instance_missing"),
            "no_instances": _("bedrock_browse_err_instance_missing"),
            "service_unavailable": _("bedrock_browse_err_service_unavailable"),
            "tasks_unavailable": _("bedrock_browse_err_service_unavailable"),
        }
        return mapping.get(value, _("bedrock_browse_err_generic"))

    def _notice_text(self, message: str, level: str = "info") -> None:
        self.noticeRequested.emit(str(message), str(level))
        self.statusMessage.emit(str(message), str(level))


__all__ = ["BedrockBrowseBridge", "QML_NAME"]
