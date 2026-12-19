"""基岩版内容桥 —— QML 上下文属性 ``BedrockContent``。

链路：

    qml/pages/bedrock/BedrockContentPage.qml
        -> 本模块（Qt 属性 / 信号 / TaskRunner / posted 队列，零业务规则）
        -> services/bedrock_content_session.py（实例、数据根、扫描状态、单飞）
        -> services/bedrock_content_service.py（扫描 / 导入 / 导出 / 启停 / 删除）

线程约定与 BedrockBridge 一致：长活全部走 TaskRunner，worker 只 _post 排队，
真正改状态的是主线程 _deliver()。桥自己不做文件操作、不拼业务判断。
"""

from __future__ import annotations

import base64
import logging
import threading
from collections import Counter
from datetime import datetime
from functools import partial
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from PySide6.QtCore import Property, QObject, QUrl, Signal, Slot

from services.bedrock_backup_service import BedrockBackupService
from services.bedrock_content_service import BedrockContentService
from services.bedrock_content_session import (
    PACK_TABS,
    STATE_ERROR,
    STATE_IDLE,
    STATE_LOADING,
    STATE_READY,
    BedrockContentSession,
)
from services.i18n_service import _

logger = logging.getLogger("app.bridges.bedrock_content_bridge")

QML_NAME = "BedrockContent"

TASK_SCAN = "bedrock_content.scan"
TASK_SIZES = "bedrock_content.sizes"
TASK_PLAN = "bedrock_content.plan"
TASK_IMPORT = "bedrock_content.import"
TASK_EXPORT = "bedrock_content.export"
TASK_DELETE = "bedrock_content.delete"
TASK_WORLD_PACKS = "bedrock_content.world_packs"
TASK_TOGGLE = "bedrock_content.toggle"
TASK_SERVER_PING = "bedrock_content.server_ping"
TASK_BACKUP_LIST = "bedrock_content.backup_list"
TASK_BACKUP_CREATE = "bedrock_content.backup_create"
TASK_BACKUP_RESTORE = "bedrock_content.backup_restore"
TASK_BACKUP_VERIFY = "bedrock_content.backup_verify"
TASK_BACKUP_EXPORT = "bedrock_content.backup_export"
TASK_BACKUP_DELETE = "bedrock_content.backup_delete"
TASK_UPDATE_CHECK = "bedrock_content.update_check"
TASK_UPDATE_INSTALL = "bedrock_content.update_install"

TYPE_KEYS = {"release": "bedrock_type_release", "preview": "bedrock_type_preview", "beta": "bedrock_type_beta"}

PACK_KIND_KEYS = {
    "resource": "bedrock_content_kind_resource",
    "behavior": "bedrock_content_kind_behavior",
    "skin": "bedrock_content_kind_skin",
    "template": "bedrock_content_kind_template",
}


class BedrockContentBridge(QObject):
    """上下文属性 BedrockContent。"""

    viewChanged = Signal()
    busyChanged = Signal()
    progressChanged = Signal()
    pendingChanged = Signal()
    updatePendingChanged = Signal()
    worldPacksChanged = Signal()
    statusMessage = Signal(str, str)
    noticeRequested = Signal(str, str)
    posted = Signal()

    def __init__(self, parent: Optional[QObject] = None) -> None:
        super().__init__(parent)
        self._context: Any = None
        self._service: Optional[BedrockContentService] = None
        self._session: Optional[BedrockContentSession] = None
        self._tasks: Any = None
        self._engine: Any = None
        self._launcher: Any = None
        self._tr: Any = None
        self._startup: Any = None
        self._closing = False
        self._core_ready_seen = False
        self._route = ""
        self._route_name = ""
        self._instance_error = ""
        self._instance_name = ""
        self._instance_info: Dict[str, Any] = {}
        self._root_path = ""
        self._root_available = False
        self._data_users: List[str] = []
        self._data_user = ""
        self._tab = "worlds"
        self._scan_state = STATE_IDLE
        self._scan_error = ""
        self._worlds: List[Dict[str, Any]] = []
        self._packs_by_kind: Dict[str, List[Dict[str, Any]]] = {kind: [] for kind in PACK_TABS}
        self._invalid_count = 0
        self._busy = False
        self._busy_kind = ""
        self._busy_name = ""
        self._progress: Dict[str, Any] = {}
        self._duplicates: List[Dict[str, Any]] = []
        self._pending_files: List[str] = []
        self._pending_update: Dict[str, Any] = {}
        self._cancel_event: Optional[threading.Event] = None
        self._world_packs_world_id = ""
        self._world_packs_resource: List[Dict[str, Any]] = []
        self._world_packs_behavior: List[Dict[str, Any]] = []
        self._world_packs_loading = False
        self._world_packs_error = ""
        self._backup_service: Optional[BedrockBackupService] = None
        self._servers: List[Dict[str, Any]] = []
        self._servers_state = STATE_IDLE
        self._servers_error = ""
        self._servers_malformed = 0
        self._server_pings: Dict[str, Dict[str, Any]] = {}
        self._backup_world_id = ""
        self._backup_world_name = ""
        self._backup_rows: List[Dict[str, Any]] = []
        self._backup_state = STATE_IDLE
        self._backup_error = ""
        self._backup_settings: Dict[str, Any] = {"autoLaunch": False, "autoExit": False, "maxPerWorld": 5}
        self._backup_token = 0
        self._instance_meta: Dict[str, Any] = {}
        self._scan_token = 0
        self._sizes_token = 0
        self._op_token = 0
        self._wp_token = 0
        self._handles: Dict[str, Any] = {}
        self._pending: List[Dict[str, Any]] = []
        self._pending_lock = threading.Lock()
        self.posted.connect(self._deliver)

    # ─── 装配 ───────────────────────────────────────────────

    def bind(self, context: Any = None) -> None:
        self._context = context
        self._service = self._service_of(context, "bedrock_content") or BedrockContentService()
        self._backup_service = self._service_of(context, "bedrock_backup") or BedrockBackupService()
        self._tasks = getattr(context, "tasks", None) if context is not None else None
        self._launcher = self._service_of(context, "launcher")
        self._session = BedrockContentSession(self._service, launcher=self._launcher)
        self._closing = False
        self._core_ready_seen = False
        self._instance_error = ""
        self._instance_name = ""
        self._instance_info = {}
        self._root_path = ""
        self._root_available = False
        self._data_users = []
        self._data_user = ""
        self._scan_state = STATE_IDLE
        self._scan_error = ""
        self._worlds = []
        self._packs_by_kind = {kind: [] for kind in PACK_TABS}
        self._invalid_count = 0
        self._duplicates = []
        self._pending_files = []
        self._pending_update = {}
        self._world_packs_world_id = ""
        self._world_packs_resource = []
        self._world_packs_behavior = []
        self._world_packs_loading = False
        self._world_packs_error = ""
        self._servers = []
        self._servers_state = STATE_IDLE
        self._servers_error = ""
        self._servers_malformed = 0
        self._server_pings = {}
        self._backup_world_id = ""
        self._backup_world_name = ""
        self._backup_rows = []
        self._backup_state = STATE_IDLE
        self._backup_error = ""
        self._instance_meta = {}
        self._sync()

    def _service_of(self, context: Any, name: str) -> Any:
        if context is None:
            return None
        try:
            return context.try_get(name)
        except Exception as exc:  # noqa: BLE001 - 单个服务缺失不该让整页打不开
            logger.warning("基岩内容桥取服务 %s 失败: %s", name, exc)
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
            for signal_name, slot in (
                ("phaseChanged", self._on_startup_signal),
                ("chainFinished", self._on_startup_signal),
            ):
                sig = getattr(startup, signal_name, None)
                if sig is None:
                    continue
                try:
                    sig.connect(slot)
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
        self._pending_files = []
        self._duplicates = []
        with self._pending_lock:
            self._pending.clear()
        for handle in list(self._handles.values()):
            try:
                handle.cancel()
            except Exception:  # noqa: BLE001
                pass
        self._handles.clear()

    def _ensure_ready(self) -> Optional[BedrockContentSession]:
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

    @Property(str, notify=viewChanged)
    def instanceName(self) -> str:  # noqa: N802
        return self._instance_name

    @Property("QVariantMap", notify=viewChanged)
    def instance(self) -> Dict[str, Any]:
        return dict(self._instance_info)

    @Property(str, notify=viewChanged)
    def instanceError(self) -> str:  # noqa: N802
        return self._instance_error

    @Property(str, notify=viewChanged)
    def rootPath(self) -> str:  # noqa: N802
        return self._root_path

    @Property(bool, notify=viewChanged)
    def rootAvailable(self) -> bool:  # noqa: N802
        return self._root_available

    @Property("QVariantList", notify=viewChanged)
    def dataUsers(self) -> List[str]:  # noqa: N802
        return list(self._data_users)

    @Property(str, notify=viewChanged)
    def dataUser(self) -> str:  # noqa: N802
        return self._data_user

    @Property(int, notify=viewChanged)
    def dataUserIndex(self) -> int:  # noqa: N802
        try:
            return self._data_users.index(self._data_user)
        except ValueError:
            return 0

    @Property(str, notify=viewChanged)
    def tab(self) -> str:
        return self._tab

    @Property(str, notify=viewChanged)
    def scanState(self) -> str:  # noqa: N802
        return self._scan_state

    @Property(str, notify=viewChanged)
    def scanError(self) -> str:  # noqa: N802
        return self._scan_error

    @Property("QVariantList", notify=viewChanged)
    def worlds(self) -> List[Dict[str, Any]]:
        return list(self._worlds)

    @Property("QVariantList", notify=viewChanged)
    def resourcePacks(self) -> List[Dict[str, Any]]:  # noqa: N802
        return list(self._packs_by_kind.get("resource", []))

    @Property("QVariantList", notify=viewChanged)
    def behaviorPacks(self) -> List[Dict[str, Any]]:  # noqa: N802
        return list(self._packs_by_kind.get("behavior", []))

    @Property("QVariantList", notify=viewChanged)
    def skinPacks(self) -> List[Dict[str, Any]]:  # noqa: N802
        return list(self._packs_by_kind.get("skin", [])) + list(self._packs_by_kind.get("template", []))

    @Property(int, notify=viewChanged)
    def invalidCount(self) -> int:  # noqa: N802
        return self._invalid_count

    @Property(bool, notify=busyChanged)
    def busy(self) -> bool:
        return bool(self._busy or (self._session is not None and self._session.busy))

    @Property(str, notify=busyChanged)
    def busyKind(self) -> str:  # noqa: N802
        return self._busy_kind

    @Property("QVariantMap", notify=progressChanged)
    def progress(self) -> Dict[str, Any]:
        return dict(self._progress)

    @Property("QVariantList", notify=pendingChanged)
    def duplicates(self) -> List[Dict[str, Any]]:
        return list(self._duplicates)

    @Property(str, notify=worldPacksChanged)
    def worldPacksWorldId(self) -> str:  # noqa: N802
        return self._world_packs_world_id

    @Property("QVariantList", notify=worldPacksChanged)
    def worldPacksResource(self) -> List[Dict[str, Any]]:  # noqa: N802
        return list(self._world_packs_resource)

    @Property("QVariantList", notify=worldPacksChanged)
    def worldPacksBehavior(self) -> List[Dict[str, Any]]:  # noqa: N802
        return list(self._world_packs_behavior)

    @Property(bool, notify=worldPacksChanged)
    def worldPacksLoading(self) -> bool:  # noqa: N802
        return self._world_packs_loading

    @Property(str, notify=worldPacksChanged)
    def worldPacksError(self) -> str:  # noqa: N802
        return self._world_packs_error

    @Property("QVariantList", notify=viewChanged)
    def servers(self) -> List[Dict[str, Any]]:
        return [self._decorate_server(row) for row in self._servers]

    @Property(str, notify=viewChanged)
    def serversState(self) -> str:  # noqa: N802
        return self._servers_state

    @Property(str, notify=viewChanged)
    def serversError(self) -> str:  # noqa: N802
        return self._servers_error

    @Property(int, notify=viewChanged)
    def serversMalformedCount(self) -> int:  # noqa: N802
        return self._servers_malformed

    @Property(str, notify=viewChanged)
    def backupWorldId(self) -> str:  # noqa: N802
        return self._backup_world_id

    @Property(str, notify=viewChanged)
    def backupWorldName(self) -> str:  # noqa: N802
        return self._backup_world_name

    @Property("QVariantList", notify=viewChanged)
    def backups(self) -> List[Dict[str, Any]]:
        return [self._decorate_backup(row) for row in self._backup_rows]

    @Property(str, notify=viewChanged)
    def backupState(self) -> str:  # noqa: N802
        return self._backup_state

    @Property(str, notify=viewChanged)
    def backupError(self) -> str:  # noqa: N802
        return self._backup_error

    @Property("QVariantMap", notify=viewChanged)
    def backupSettings(self) -> Dict[str, Any]:  # noqa: N802
        return dict(self._backup_settings)

    @Property("QVariantMap", notify=viewChanged)
    def launchSettings(self) -> Dict[str, Any]:  # noqa: N802
        launch = self._instance_meta.get("launch") if isinstance(self._instance_meta.get("launch"), dict) else {}
        return {"args": str(launch.get("args", "") or ""), "editorMode": bool(launch.get("editorMode", False))}

    @Property("QVariantMap", notify=viewChanged)
    def playStats(self) -> Dict[str, Any]:  # noqa: N802
        play = self._instance_meta.get("play") if isinstance(self._instance_meta.get("play"), dict) else {}
        total = 0
        try:
            total = max(0, int(play.get("totalSeconds", 0) or 0))
        except (TypeError, ValueError):
            total = 0
        return {
            "totalSeconds": total,
            "totalText": self._format_duration(total),
            "sessions": max(0, int(play.get("sessions", 0) or 0)),
            "firstLaunchedAt": str(play.get("firstLaunchedAt", "") or ""),
            "lastLaunchedAt": str(play.get("lastLaunchedAt", "") or ""),
            "lastExitCode": play.get("lastExitCode"),
        }

    @Property(str, notify=viewChanged)
    def updateState(self) -> str:  # noqa: N802
        return self._session.update_state if self._session is not None else STATE_IDLE

    @Property(str, notify=viewChanged)
    def updateError(self) -> str:  # noqa: N802
        if self._session is None or not self._session.update_error:
            return ""
        return self._error_text(self._session.update_error)

    @Property(int, notify=viewChanged)
    def updatableCount(self) -> int:  # noqa: N802
        return self._session.updatable_count() if self._session is not None else 0

    @Property(int, notify=viewChanged)
    def updateFailedCount(self) -> int:  # noqa: N802
        return self._session.update_failed if self._session is not None else 0

    @Property("QVariantMap", notify=updatePendingChanged)
    def pendingUpdate(self) -> Dict[str, Any]:  # noqa: N802
        return dict(self._pending_update)

    # ─── 路由 / 刷新 / 页签 ─────────────────────────────────

    @Slot(str, str)
    def activate(self, route_id: str, name: str = "") -> None:
        session = self._ensure_ready()
        if session is None:
            return
        self._route = str(route_id or "")
        self._route_name = str(name or "")
        self._duplicates = []
        self._pending_files = []
        self._pending_update = {}
        self.updatePendingChanged.emit()
        self._world_packs_world_id = ""
        self._world_packs_resource = []
        self._world_packs_behavior = []
        self._world_packs_error = ""
        self._servers = []
        self._servers_state = STATE_IDLE
        self._servers_error = ""
        self._servers_malformed = 0
        self._server_pings = {}
        self._backup_world_id = ""
        self._backup_world_name = ""
        self._backup_rows = []
        self._backup_state = STATE_IDLE
        self._backup_error = ""
        self._instance_meta = {}
        pending_changed = True
        self._instance_error = ""
        if not session.core_ready:
            self._sync()
            if pending_changed:
                self.pendingChanged.emit()
            self.worldPacksChanged.emit()
            return
        try:
            installed = session.load_installed()
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取已安装基岩版失败: %s", exc)
            session.clear()
            self._instance_error = "load_failed"
            self._sync()
            return
        names = [str(row.get("name", "") or "") for row in installed]
        wanted = self._route_name
        if not wanted:
            wanted = session.instance_name if session.instance_name in names else (names[0] if names else "")
        if not wanted:
            session.clear()
            self._instance_error = "no_instances"
            self._sync()
            self.pendingChanged.emit()
            self.worldPacksChanged.emit()
            return
        result = session.activate(wanted, installed)
        if not result.get("ok"):
            self._instance_error = str(result.get("error", "instance_missing"))
            self._sync()
            self.pendingChanged.emit()
            self.worldPacksChanged.emit()
            return
        self._load_instance_meta()
        self._reload_backup_settings()
        self._reload_servers_now()
        self._sync()
        self.pendingChanged.emit()
        self.worldPacksChanged.emit()
        self._start_scan()

    @Slot()
    def refresh(self) -> None:
        self._ensure_ready()
        self.activate(self._route, self._route_name)

    @Slot()
    def onGameDirChanged(self) -> None:  # noqa: N802
        self._ensure_ready()
        self._core_ready_seen = bool(self._session is not None and self._session.core_ready)
        self.activate(self._route, self._route_name)

    @Slot(str)
    def setTab(self, key: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is not None and session.set_tab(key):
            self._sync()

    @Slot(str)
    def selectDataUser(self, user: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.info:
            return
        result = self._service.select_data_user(session.info, user)
        if not result.get("ok"):
            self._notice_text(self._error_text(str(result.get("error", "operation_failed"))), "error")
            return
        self.activate(self._route, session.instance_name)

    # ─── 扫描 ───────────────────────────────────────────────

    def _start_scan(self) -> None:
        session = self._session
        if session is None or not session.root_available or self._tasks is None:
            if session is not None and not session.root_available:
                self._sync()
            return
        if self._busy:
            return
        self._scan_token += 1
        self._sizes_token += 1
        token = self._scan_token
        session.mark_scan_loading()
        self._sync()
        self._submit(
            TASK_SCAN,
            session.load_scan,
            partial(self._task_done, "scan-done", token),
            partial(self._task_error, "scan-error", token),
        )

    def _start_world_sizes(self) -> None:
        """扫描第二阶段：补算世界大小并回填（不阻塞首屏展示）。"""
        session = self._session
        if session is None or self._tasks is None or not session.root_available:
            return
        if not any(row.get("sizeBytes") is None for row in session.worlds):
            return
        self._sizes_token += 1
        token = self._sizes_token
        self._submit(
            TASK_SIZES,
            session.load_world_sizes,
            partial(self._task_done, "sizes-done", token),
            partial(self._task_error, "sizes-error", token),
        )

    # ─── 导入 ───────────────────────────────────────────────

    @Slot("QVariantList")
    def importFiles(self, items: Any) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.core_ready or self._busy or not session.root_available:
            return
        files = self._to_local_paths(items)
        if not files:
            return
        if session.game_running():
            self._fail_guard()
            return
        token, _event = self._begin_op("plan", "", _("bedrock_content_busy_plan"))
        if token is None:
            return
        self._pending_files = files
        self._duplicates = []
        self.pendingChanged.emit()
        self._submit(
            TASK_PLAN,
            partial(self._service.plan_import, session.paths, files),
            partial(self._task_done, "plan-done", token),
            partial(self._task_error, "plan-error", token),
        )

    @Slot()
    def confirmReplace(self) -> None:  # noqa: N802
        if not self._duplicates or not self._pending_files:
            return
        uuids = [str(row.get("uuidLower", "")) for row in self._duplicates if row.get("uuidLower")]
        self._start_import(uuids)

    @Slot()
    def skipDuplicates(self) -> None:  # noqa: N802
        if not self._pending_files:
            return
        self._start_import([])

    @Slot()
    def cancelPendingImport(self) -> None:  # noqa: N802
        self._pending_files = []
        self._duplicates = []
        self.pendingChanged.emit()

    def _start_import(self, replace_uuids: List[str]) -> None:
        session = self._session
        if session is None or not self._pending_files:
            return
        if session.game_running():
            self._fail_guard()
            return
        token, event = self._begin_op("import", "", _("bedrock_content_busy_import"))
        if token is None:
            return
        self._duplicates = []
        self.pendingChanged.emit()
        files = list(self._pending_files)
        self._submit(
            TASK_IMPORT,
            partial(
                self._service.import_files,
                session.paths,
                files,
                replace_uuids=list(replace_uuids),
                progress=self._progress_callback(token),
                cancel=event.is_set,
            ),
            partial(self._task_done, "import-done", token),
            partial(self._task_error, "import-error", token),
        )

    # ─── 导出 / 删除 / 打开 ────────────────────────────────

    @Slot(str, str)
    def exportWorld(self, world_id: str, target: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.core_ready or self._busy or not session.root_available:
            return
        if session.game_running():
            self._fail_guard()
            return
        target_text = self._local_path(target)
        if not world_id or not target_text:
            return
        token, event = self._begin_op("export", world_id, _("bedrock_content_busy_export"))
        if token is None:
            return
        self._submit(
            TASK_EXPORT,
            partial(
                self._service.export_world,
                session.paths,
                world_id,
                target_text,
                progress=self._progress_callback(token),
                cancel=event.is_set,
            ),
            partial(self._task_done, "export-done", token),
            partial(self._task_error, "export-error", token),
        )

    @Slot(str)
    def deleteWorld(self, world_id: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.core_ready or self._busy or not world_id:
            return
        if session.game_running():
            self._fail_guard()
            return
        token, _event = self._begin_op("delete", world_id, _("bedrock_content_busy_delete"))
        if token is None:
            return
        self._submit(
            TASK_DELETE,
            partial(self._service.delete_world, session.paths, world_id),
            partial(self._task_done, "delete-done", token),
            partial(self._task_error, "delete-error", token),
        )

    @Slot(str, str)
    def deletePack(self, kind: str, pack_uuid: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.core_ready or self._busy or not pack_uuid:
            return
        if session.game_running():
            self._fail_guard()
            return
        token, _event = self._begin_op("delete", pack_uuid, _("bedrock_content_busy_delete"))
        if token is None:
            return
        self._submit(
            TASK_DELETE,
            partial(self._service.delete_pack, session.paths, kind, pack_uuid),
            partial(self._task_done, "delete-done", token),
            partial(self._task_error, "delete-error", token),
        )

    @Slot(str)
    def openFolder(self, path: str) -> None:  # noqa: N802
        if not path:
            return
        result = self._service.open_folder(path)
        if not result.get("ok"):
            self._notice_text(self._error_text(str(result.get("error", "open_failed"))), "error")

    @Slot()
    def cancelTask(self) -> None:  # noqa: N802
        if self._cancel_event is not None:
            self._cancel_event.set()

    # ─── 服务器列表 ────────────────────────────────────────

    @staticmethod
    def _server_key(address: Any, port: Any) -> str:
        return f"{str(address or '').strip()}:{str(port or '').strip()}"

    def _reload_servers_now(self) -> None:
        session = self._session
        if session is None or not session.root_available or session.paths is None:
            self._servers = []
            self._servers_state = STATE_IDLE
            self._servers_error = ""
            self._servers_malformed = 0
            self._server_pings = {}
            return
        result = self._service.read_servers(session.paths)
        if not result.get("ok"):
            self._servers = []
            self._servers_state = STATE_ERROR
            self._servers_error = self._error_text(str(result.get("error", "operation_failed")))
            self._servers_malformed = 0
            return
        self._servers = list(result.get("rows") or [])
        self._servers_malformed = len(result.get("malformed") or [])
        self._servers_state = STATE_READY
        self._servers_error = ""
        keys = {self._server_key(row.get("address"), row.get("port")) for row in self._servers}
        self._server_pings = {key: value for key, value in self._server_pings.items() if key in keys}

    @Slot()
    def refreshServers(self) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.root_available:
            self._sync()
            return
        self._reload_servers_now()
        self.viewChanged.emit()

    def _save_server(self, action: str, payload: Dict[str, Any]) -> bool:
        session = self._ensure_ready()
        if session is None or not session.core_ready or not session.root_available:
            return False
        if session.game_running():
            self._fail_guard()
            return False
        result = self._service.save_server(session.paths, action, payload)
        if not result.get("ok"):
            self._notice_text(self._error_text(str(result.get("error", "operation_failed"))), "error")
            return False
        self._reload_servers_now()
        self._notice_text(_("bedrock_content_server_saved"), "success")
        self.viewChanged.emit()
        return True

    @Slot(str, str, str, result=bool)
    def addServer(self, name: str, address: str, port: str) -> bool:  # noqa: N802
        return self._save_server("add", {"name": name, "address": address, "port": port})

    @Slot(str, str, str, str, str, str, result=bool)
    def updateServer(
        self, orig_name: str, orig_address: str, orig_port: str, name: str, address: str, port: str
    ) -> bool:  # noqa: N802
        return self._save_server(
            "update",
            {
                "original": {"name": orig_name, "address": orig_address, "port": orig_port},
                "name": name,
                "address": address,
                "port": port,
            },
        )

    @Slot(str, str, str, result=bool)
    def deleteServer(self, name: str, address: str, port: str) -> bool:  # noqa: N802
        return self._save_server("delete", {"original": {"name": name, "address": address, "port": port}})

    def _apply_ping(self, key: str, result: Dict[str, Any]) -> None:
        row_exists = any(self._server_key(row.get("address"), row.get("port")) == key for row in self._servers)
        if not row_exists:
            return
        data = dict(result or {})
        data["state"] = "online" if data.get("online") else "offline"
        self._server_pings[key] = data
        self.viewChanged.emit()

    @Slot(str, str)
    def pingServer(self, address: str, port: str) -> None:  # noqa: N802
        session = self._session
        if session is None or not session.root_available or not address or not port:
            return
        key = self._server_key(address, port)
        if not any(self._server_key(row.get("address"), row.get("port")) == key for row in self._servers):
            return
        if (self._server_pings.get(key) or {}).get("state") == "testing":
            return
        self._server_pings[key] = {"state": "testing"}
        self.viewChanged.emit()
        if self._tasks is None:
            self._apply_ping(key, self._service.ping_server(address, port))
            return

        def done(result: Any) -> None:
            self._post({"kind": "ping-done", "key": key, "result": result})

        def fail(error: Any) -> None:
            self._post({"kind": "ping-error", "key": key, "error": str(error)})

        self._submit(TASK_SERVER_PING + ":" + key, partial(self._service.ping_server, address, port), done, fail)

    @Slot()
    def pingAllServers(self) -> None:  # noqa: N802
        for row in list(self._servers):
            self.pingServer(str(row.get("address", "")), str(row.get("port", "")))

    # ─── 实例 sidecar / 启动设置 ───────────────────────────

    def _load_instance_meta(self) -> None:
        session = self._session
        if session is None or not session.info:
            self._instance_meta = {}
            return
        path_text = str(session.info.get("path", "") or "")
        try:
            self._instance_meta = self._service.read_instance_meta(path_text) if path_text else {}
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取基岩版实例 sidecar 失败: %s", exc)
            self._instance_meta = {}

    @Slot(bool, str, result=bool)
    def saveLaunchSettings(self, editor_mode: bool, args: str) -> bool:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.info or not session.info.get("path"):
            return False
        result = self._service.save_launch_settings(str(session.info.get("path", "")), bool(editor_mode), args)
        if not result.get("ok"):
            self._notice_text(self._error_text(str(result.get("error", "operation_failed"))), "error")
            return False
        self._instance_meta = dict(result.get("meta") or {})
        self._notice_text(_("bedrock_content_settings_saved"), "success")
        self.viewChanged.emit()
        return True

    # ─── 世界备份 ──────────────────────────────────────────

    def _reload_backup_settings(self) -> None:
        if self._backup_service is None:
            return
        try:
            self._backup_settings = dict(self._backup_service.get_settings())
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取基岩版备份设置失败: %s", exc)
            self._backup_settings = {"autoLaunch": False, "autoExit": False, "maxPerWorld": 5}

    @Slot(bool, bool, str, result=bool)
    def saveBackupSettings(self, auto_launch: bool, auto_exit: bool, max_per_world: str) -> bool:  # noqa: N802
        if self._backup_service is None:
            return False
        result = self._backup_service.save_settings(bool(auto_launch), bool(auto_exit), max_per_world)
        if not result.get("ok"):
            self._notice_text(self._error_text(str(result.get("error", "operation_failed"))), "error")
            return False
        self._reload_backup_settings()
        self._notice_text(_("bedrock_content_settings_saved"), "success")
        self.viewChanged.emit()
        return True

    @Slot(str)
    def requestBackups(self, world_id: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if (
            session is None
            or not session.core_ready
            or not session.root_available
            or not world_id
            or self._tasks is None
            or self._backup_service is None
        ):
            return
        self._backup_token += 1
        token = self._backup_token
        name = next((str(row.get("name", "")) for row in self._worlds if str(row.get("id", "")) == world_id), world_id)
        self._backup_world_id = world_id
        self._backup_world_name = name
        self._backup_rows = []
        self._backup_state = STATE_LOADING
        self._backup_error = ""
        self.viewChanged.emit()
        self._submit(
            TASK_BACKUP_LIST,
            partial(self._backup_service.list_backups, world_id),
            partial(self._task_done, "backups-done", token),
            partial(self._task_error, "backups-error", token),
        )

    @Slot()
    def closeBackups(self) -> None:  # noqa: N802
        self._backup_token += 1
        self._backup_world_id = ""
        self._backup_world_name = ""
        self._backup_rows = []
        self._backup_state = STATE_IDLE
        self._backup_error = ""
        self.viewChanged.emit()

    @Slot(str, str)
    def createBackup(self, world_id: str, note: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if (
            session is None
            or not session.core_ready
            or self._busy
            or not session.root_available
            or self._backup_service is None
        ):
            return
        row = next((item for item in self._worlds if str(item.get("id", "")) == world_id), None)
        if row is None:
            return
        if session.game_running():
            self._fail_guard()
            return
        token, event = self._begin_op("backup", world_id, _("bedrock_content_busy_backup"))
        if token is None:
            return
        work = partial(
            self._backup_service.create_backup,
            Path(str(row.get("path", ""))),
            kind="manual",
            note=str(note or ""),
            progress=self._progress_callback(token),
            cancel=event.is_set,
        )
        self._submit(
            TASK_BACKUP_CREATE,
            work,
            partial(self._task_done, "backup-create-done", token),
            partial(self._task_error, "backup-create-error", token),
        )

    @Slot(str, str)
    def restoreBackup(self, world_id: str, entry_id: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if (
            session is None
            or not session.core_ready
            or self._busy
            or not session.root_available
            or self._backup_service is None
        ):
            return
        if not world_id or not entry_id:
            return
        if session.game_running():
            self._fail_guard()
            return
        token, event = self._begin_op("restore", entry_id, _("bedrock_content_busy_restore"))
        if token is None:
            return
        work = partial(
            self._backup_service.restore_backup,
            session.paths,
            world_id,
            entry_id,
            progress=self._progress_callback(token),
            cancel=event.is_set,
        )
        self._submit(
            TASK_BACKUP_RESTORE,
            work,
            partial(self._task_done, "backup-restore-done", token),
            partial(self._task_error, "backup-restore-error", token),
        )

    @Slot(str, str)
    def verifyBackup(self, world_id: str, entry_id: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if (
            session is None
            or not session.core_ready
            or self._busy
            or not session.root_available
            or self._backup_service is None
        ):
            return
        token, _event = self._begin_op("verify", entry_id, _("bedrock_content_busy_verify"))
        if token is None:
            return
        self._submit(
            TASK_BACKUP_VERIFY,
            partial(self._backup_service.verify_backup, world_id, entry_id),
            partial(self._task_done, "backup-verify-done", token),
            partial(self._task_error, "backup-verify-error", token),
        )

    @Slot(str, str, str)
    def exportBackup(self, world_id: str, entry_id: str, target: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if (
            session is None
            or not session.core_ready
            or self._busy
            or not session.root_available
            or self._backup_service is None
        ):
            return
        target_text = self._local_path(target)
        if not target_text:
            return
        token, event = self._begin_op("backup_export", entry_id, _("bedrock_content_busy_backup_export"))
        if token is None:
            return
        work = partial(
            self._backup_service.export_backup,
            world_id,
            entry_id,
            target_text,
            progress=self._progress_callback(token),
            cancel=event.is_set,
        )
        self._submit(
            TASK_BACKUP_EXPORT,
            work,
            partial(self._task_done, "backup-export-done", token),
            partial(self._task_error, "backup-export-error", token),
        )

    @Slot(str, str)
    def deleteBackup(self, world_id: str, entry_id: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if (
            session is None
            or not session.core_ready
            or self._busy
            or not session.root_available
            or self._backup_service is None
        ):
            return
        token, _event = self._begin_op("backup_delete", entry_id, _("bedrock_content_busy_backup_delete"))
        if token is None:
            return
        self._submit(
            TASK_BACKUP_DELETE,
            partial(self._backup_service.delete_backup, world_id, entry_id),
            partial(self._task_done, "backup-delete-done", token),
            partial(self._task_error, "backup-delete-error", token),
        )

    def _reload_backups(self) -> None:
        if self._backup_world_id:
            self.requestBackups(self._backup_world_id)

    # ─── 世界附加包对话框 ──────────────────────────────────

    @Slot(str)
    def requestWorldPacks(self, world_id: str) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.core_ready or not world_id:
            return
        if self._tasks is None:
            return
        self._wp_token += 1
        token = self._wp_token
        name = next((str(row.get("name", "")) for row in self._worlds if str(row.get("id", "")) == world_id), world_id)
        self._world_packs_world_id = world_id
        self._world_packs_resource = []
        self._world_packs_behavior = []
        self._world_packs_loading = True
        self._world_packs_error = ""
        self.worldPacksChanged.emit()
        self._submit(
            TASK_WORLD_PACKS,
            partial(self._service.read_world_packs, session.paths, world_id),
            partial(self._task_done, "packs-done", token),
            partial(self._task_error, "packs-error", token),
        )

    @Slot()
    def closeWorldPacks(self) -> None:  # noqa: N802
        self._wp_token += 1
        self._world_packs_world_id = ""
        self._world_packs_resource = []
        self._world_packs_behavior = []
        self._world_packs_loading = False
        self._world_packs_error = ""
        self.worldPacksChanged.emit()

    @Slot(str, str, str, bool)
    def toggleWorldPack(self, world_id: str, kind: str, pack_uuid: str, enabled: bool) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.core_ready or self._busy or not world_id or not pack_uuid:
            return
        if session.game_running():
            self._fail_guard()
            self._reload_world_packs_failed()
            return
        token, _event = self._begin_op("world_pack", pack_uuid, _("bedrock_content_busy_world_pack"))
        if token is None:
            return
        self._world_packs_loading = True
        self._world_packs_error = ""
        self.worldPacksChanged.emit()

        def work() -> Dict[str, Any]:
            outcome = self._service.set_world_pack(session.paths, world_id, kind, pack_uuid, bool(enabled))
            if outcome.get("ok"):
                latest = self._service.read_world_packs(session.paths, world_id)
                if latest.get("ok"):
                    outcome["packs"] = latest.get("packs")
            outcome["worldId"] = world_id
            return outcome

        self._submit(
            TASK_TOGGLE,
            work,
            partial(self._task_done, "toggle-done", token),
            partial(self._task_error, "toggle-error", token),
        )

    # ─── 在线来源：检查更新 / 更新 ───────────────────────────

    @Slot()
    def checkUpdates(self) -> None:  # noqa: N802
        session = self._ensure_ready()
        if session is None or not session.core_ready or not session.root_available or self._busy:
            return
        token, event = self._begin_op("update_check", "", _("bedrock_content_busy_update_check"))
        if token is None:
            return
        session.mark_update_checking()
        self._sync()
        self._submit(
            TASK_UPDATE_CHECK,
            partial(
                self._service.check_updates,
                session.paths,
                game_version=str(session.info.get("version", "") or ""),
                progress=self._progress_callback(token),
                cancel=event.is_set,
            ),
            partial(self._task_done, "update-check-done", token),
            partial(self._task_error, "update-check-error", token),
        )

    @Slot(str)
    def requestUpdate(self, install_id: str) -> None:  # noqa: N802
        session = self._session
        if session is None or not install_id:
            return
        info = session.update_info(str(install_id))
        if not info or not info.get("latestFileId"):
            return
        self._pending_update = {
            "installId": str(info.get("installId", install_id) or ""),
            "fileId": int(info.get("latestFileId", 0) or 0),
            "projectId": int(info.get("projectId", 0) or 0),
            "title": str(info.get("title", "") or ""),
            "currentVersion": str(info.get("currentVersionLabel", "") or ""),
            "newVersion": str(info.get("latestVersionLabel", "") or ""),
            "worldCount": int(info.get("worldCount", 0) or 0),
            "packKind": str(info.get("packKind", "") or ""),
            "packName": str(info.get("packName", "") or ""),
        }
        self.updatePendingChanged.emit()

    @Slot()
    def cancelUpdate(self) -> None:  # noqa: N802
        if self._pending_update:
            self._pending_update = {}
            self.updatePendingChanged.emit()

    @Slot()
    def confirmUpdate(self) -> None:  # noqa: N802
        pending = dict(self._pending_update)
        self._pending_update = {}
        self.updatePendingChanged.emit()
        if not pending or not pending.get("installId") or not pending.get("fileId"):
            return
        session = self._ensure_ready()
        if session is None or not session.core_ready or not session.root_available or self._busy:
            return
        if session.game_running():
            self._fail_guard()
            return
        install_id = str(pending.get("installId", ""))
        file_id = int(pending.get("fileId", 0) or 0)
        token, event = self._begin_op("update", install_id, _("bedrock_content_busy_update"))
        if token is None:
            return
        self._submit(
            TASK_UPDATE_INSTALL,
            partial(
                self._service.update_install,
                session.paths,
                install_id,
                file_id,
                game_version=str(session.info.get("version", "") or ""),
                progress=self._progress_callback(token),
                cancel=event.is_set,
                is_running=session.game_running,
            ),
            partial(self._task_done, "update-done", token),
            partial(self._task_error, "update-error", token),
        )

    # ─── 内部：任务投递 ────────────────────────────────────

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
            if self._closing:
                return
            try:
                cur = int(current)
                tot = int(total)
            except (TypeError, ValueError):
                cur = 0
                tot = 0
            self._post({"kind": "progress", "token": int(token), "current": cur, "total": tot})

        return callback

    def _task_done(self, kind: str, token: int, result: Any) -> None:
        self._post({"kind": kind, "token": int(token), "result": result})

    def _task_error(self, kind: str, token: int, error: Any) -> None:
        self._post({"kind": kind, "token": int(token), "error": str(error)})

    def _next_op_token(self) -> int:
        self._op_token += 1
        return self._op_token

    def _begin_op(self, kind: str, name: str, message: str) -> tuple[Optional[int], Optional[threading.Event]]:
        session = self._session
        if session is None or self._tasks is None or not session.begin(kind, name):
            return None, None
        token = self._next_op_token()
        event = threading.Event()
        self._cancel_event = event
        self._begin_busy(kind, name, message)
        return token, event

    def _begin_busy(self, kind: str, name: str, message: str) -> None:
        self._busy = True
        self._busy_kind = str(kind or "")
        self._busy_name = str(name or "")
        self._progress = {
            "message": str(message or ""),
            "current": 0,
            "total": 0,
            "fraction": 0.0,
            "indeterminate": True,
        }
        self.busyChanged.emit()
        self.progressChanged.emit()

    def _finish_op(self) -> None:
        if self._session is not None:
            self._session.finish()
        self._busy = False
        self._busy_kind = ""
        self._busy_name = ""
        self._progress = {}
        self._cancel_event = None
        self.busyChanged.emit()
        self.progressChanged.emit()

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
            except Exception as exc:  # noqa: BLE001 - 单个队列项失败不能堵住后续事件
                logger.exception("处理基岩内容事件失败: %s", exc)

    def _dispatch(self, item: Dict[str, Any]) -> None:
        session = self._session
        if session is None:
            return
        kind = str(item.get("kind", ""))
        token = int(item.get("token", 0) or 0)
        if kind == "scan-done":
            if token != self._scan_token:
                return
            session.apply_scan(item.get("result") or {})
            self._sync()
            self._start_world_sizes()
        elif kind == "sizes-done":
            if token != self._sizes_token:
                return
            session.apply_world_sizes(item.get("result") or {})
            self._sync()
        elif kind == "sizes-error":
            if token != self._sizes_token:
                return
            logger.debug("基岩版世界大小统计失败: %s", item.get("error", ""))
        elif kind == "scan-error":
            if token != self._scan_token:
                return
            session.fail_scan(str(item.get("error", "")))
            self._sync()
        elif kind in ("ping-done", "ping-error"):
            key = str(item.get("key", ""))
            if kind == "ping-done":
                self._apply_ping(key, item.get("result") or {})
            else:
                self._apply_ping(key, {"online": False, "error": "network_error"})
        elif kind == "backups-done":
            if token != self._backup_token:
                return
            result = item.get("result")
            self._backup_rows = list(result) if isinstance(result, list) else []
            self._backup_state = STATE_READY
            self._backup_error = ""
            self.viewChanged.emit()
        elif kind == "backups-error":
            if token != self._backup_token:
                return
            self._backup_rows = []
            self._backup_state = STATE_ERROR
            self._backup_error = self._error_text("operation_failed")
            self.viewChanged.emit()
        elif kind in ("backup-create-done", "backup-create-error"):
            if token != self._op_token:
                return
            self._finish_op()
            if kind == "backup-create-error":
                self._notice_text(
                    _("bedrock_content_backup_create_failed", error=self._error_text("operation_failed")), "error"
                )
            else:
                result = item.get("result") or {}
                if result.get("ok"):
                    self._notice_text(_("bedrock_content_backup_created"), "success")
                else:
                    self._notice_text(
                        _("bedrock_content_backup_create_failed", error=self._error_text(str(result.get("error", "")))),
                        "error",
                    )
            self._reload_backups()
        elif kind in ("backup-restore-done", "backup-restore-error"):
            if token != self._op_token:
                return
            self._finish_op()
            succeeded = False
            if kind == "backup-restore-error":
                self._notice_text(
                    _("bedrock_content_backup_restore_failed", error=self._error_text("operation_failed")), "error"
                )
            else:
                result = item.get("result") or {}
                if result.get("ok"):
                    succeeded = True
                    self._notice_text(_("bedrock_content_backup_restore_done"), "success")
                else:
                    self._notice_text(
                        _(
                            "bedrock_content_backup_restore_failed",
                            error=self._error_text(str(result.get("error", ""))),
                        ),
                        "error",
                    )
            self._reload_backups()
            if succeeded:
                self._start_scan()
        elif kind in ("backup-verify-done", "backup-verify-error"):
            if token != self._op_token:
                return
            self._finish_op()
            if kind == "backup-verify-error":
                self._notice_text(
                    _("bedrock_content_backup_verify_failed", error=self._error_text("operation_failed")), "error"
                )
            else:
                result = item.get("result") or {}
                if result.get("ok"):
                    self._notice_text(_("bedrock_content_backup_verify_ok"), "success")
                else:
                    self._notice_text(
                        _("bedrock_content_backup_verify_failed", error=self._error_text(str(result.get("error", "")))),
                        "error",
                    )
        elif kind in ("backup-export-done", "backup-export-error"):
            if token != self._op_token:
                return
            self._finish_op()
            if kind == "backup-export-error":
                self._notice_text(
                    _("bedrock_content_backup_export_failed", error=self._error_text("operation_failed")), "error"
                )
            else:
                result = item.get("result") or {}
                if result.get("ok"):
                    self._notice_text(
                        _("bedrock_content_backup_export_done", path=str(result.get("path", ""))), "success"
                    )
                else:
                    self._notice_text(
                        _("bedrock_content_backup_export_failed", error=self._error_text(str(result.get("error", "")))),
                        "error",
                    )
        elif kind in ("backup-delete-done", "backup-delete-error"):
            if token != self._op_token:
                return
            self._finish_op()
            if kind == "backup-delete-error":
                self._notice_text(
                    _("bedrock_content_backup_delete_failed", error=self._error_text("operation_failed")), "error"
                )
            else:
                result = item.get("result") or {}
                if result.get("ok"):
                    self._notice_text(_("bedrock_content_backup_deleted"), "success")
                else:
                    self._notice_text(
                        _("bedrock_content_backup_delete_failed", error=self._error_text(str(result.get("error", "")))),
                        "error",
                    )
            self._reload_backups()
        elif kind == "progress":
            if token != self._op_token:
                return
            current = int(item.get("current", 0) or 0)
            total = int(item.get("total", 0) or 0)
            fraction = (float(current) / float(total)) if total > 0 else 0.0
            self._progress = {
                "message": self._progress.get("message", ""),
                "current": current,
                "total": total,
                "fraction": fraction,
                "indeterminate": total <= 0,
            }
            self.progressChanged.emit()
        elif kind == "plan-done":
            if token != self._op_token:
                return
            self._finish_op()
            self._handle_plan(item.get("result") or {})
        elif kind == "plan-error":
            if token != self._op_token:
                return
            self._finish_op()
            self._pending_files = []
            self._duplicates = []
            self.pendingChanged.emit()
            self._notice_text(_("bedrock_content_op_failed", error=str(item.get("error", ""))), "error")
        elif kind in ("update-check-done", "update-check-error"):
            if token != self._op_token:
                return
            self._finish_op()
            if kind == "update-check-error":
                session.fail_update_check("network_error")
                self._notice_text(
                    _("bedrock_content_update_check_failed", error=self._error_text("network_error")), "error"
                )
            else:
                result = item.get("result") if isinstance(item.get("result"), dict) else {}
                session.apply_update_check(result)
                if not result.get("ok"):
                    self._notice_text(
                        _(
                            "bedrock_content_update_check_failed",
                            error=self._error_text(str(result.get("error", "network_error"))),
                        ),
                        "error",
                    )
                else:
                    failed = int(session.update_failed or 0)
                    available = int(session.updatable_count() or 0)
                    checked = int(session.update_checked or 0)
                    level = "warning" if failed > 0 else "success"
                    self._notice_text(
                        _("bedrock_content_update_check_summary", checked=checked, updatable=available, failed=failed),
                        level,
                    )
            self._sync()
        elif kind in ("update-done", "update-error"):
            if token != self._op_token:
                return
            self._finish_op()
            if kind == "update-error":
                self._notice_text(_("bedrock_content_update_failed", error=self._error_text("update_failed")), "error")
                self._sync()
                return
            result = item.get("result") if isinstance(item.get("result"), dict) else {}
            if result.get("ok"):
                self._notice_text(
                    _(
                        "bedrock_content_update_done",
                        title=str(result.get("title", "") or ""),
                        version=str(result.get("versionLabel", "") or ""),
                        worlds=int(result.get("worldsUpdated", 0) or 0),
                    ),
                    "success",
                )
                if not result.get("sourceSaved", True):
                    self._notice_text(_("bedrock_content_update_source_warning"), "warning")
                self._start_scan()
            else:
                self._notice_text(
                    _(
                        "bedrock_content_update_failed",
                        error=self._error_text(str(result.get("error", "update_failed"))),
                    ),
                    "error",
                )
                self._sync()
        elif kind == "import-done":
            if token != self._op_token:
                return
            self._finish_op()
            self._handle_import(item.get("result") or {})
        elif kind == "import-error":
            if token != self._op_token:
                return
            self._finish_op()
            self._pending_files = []
            self._duplicates = []
            self.pendingChanged.emit()
            self._notice_text(_("bedrock_content_op_failed", error=str(item.get("error", ""))), "error")
            self._start_scan()
        elif kind == "export-done":
            if token != self._op_token:
                return
            self._finish_op()
            result = item.get("result") or {}
            if result.get("ok"):
                self._notice_text(_("bedrock_content_export_done", path=str(result.get("path", ""))), "success")
            else:
                self._notice_text(
                    _("bedrock_content_export_failed", error=self._error_text(str(result.get("error", "")))), "error"
                )
        elif kind == "export-error":
            if token != self._op_token:
                return
            self._finish_op()
            self._notice_text(_("bedrock_content_export_failed", error=str(item.get("error", ""))), "error")
        elif kind in ("delete-done", "delete-error"):
            if token != self._op_token:
                return
            self._finish_op()
            if kind == "delete-error":
                self._notice_text(_("bedrock_content_delete_failed", error=str(item.get("error", ""))), "error")
            else:
                result = item.get("result") or {}
                if result.get("ok"):
                    self._notice_text(_("bedrock_content_delete_done"), "success")
                else:
                    self._notice_text(
                        _("bedrock_content_delete_failed", error=self._error_text(str(result.get("error", "")))),
                        "error",
                    )
            self._start_scan()
        elif kind in ("packs-done", "packs-error"):
            if token != self._wp_token:
                return
            self._world_packs_loading = False
            if kind == "packs-error":
                self._world_packs_error = _("bedrock_content_err_operation_failed")
                self.worldPacksChanged.emit()
                return
            result = item.get("result") or {}
            if not result.get("ok"):
                self._world_packs_error = self._error_text(str(result.get("error", "world_missing")))
                self._world_packs_resource = []
                self._world_packs_behavior = []
            else:
                blocks = result.get("packs") or {}
                error_code = next((str(block.get("error")) for block in blocks.values() if block.get("error")), "")
                self._world_packs_error = self._error_text(error_code) if error_code else ""
                self._apply_world_packs(blocks)
            self.worldPacksChanged.emit()
        elif kind in ("toggle-done", "toggle-error"):
            if token != self._op_token:
                return
            self._finish_op()
            self._world_packs_loading = False
            if kind == "toggle-error":
                self._world_packs_error = self._error_text("operation_failed")
                self.worldPacksChanged.emit()
                return
            result = item.get("result") or {}
            if result.get("ok"):
                self._world_packs_error = ""
                if result.get("packs"):
                    self._apply_world_packs(result.get("packs") or {})
            else:
                self._world_packs_error = self._error_text(str(result.get("error", "operation_failed")))
            self.worldPacksChanged.emit()
            self._sync()

    def _handle_plan(self, plan: Dict[str, Any]) -> None:
        if plan.get("error"):
            self._pending_files = []
            self._duplicates = []
            self.pendingChanged.emit()
            self._notice_text(_("bedrock_content_op_failed", error=self._error_text(str(plan.get("error")))), "error")
            return
        duplicates = list(plan.get("duplicates") or [])
        if duplicates:
            decorated: List[Dict[str, Any]] = []
            for row in duplicates:
                item = dict(row)
                key = PACK_KIND_KEYS.get(str(item.get("kind", "")), "")
                item["kindText"] = _(key) if key else str(item.get("kind", ""))
                decorated.append(item)
            self._duplicates = decorated
            self.pendingChanged.emit()
            self._sync()
            return
        self._start_import([])

    def _handle_import(self, outcome: Dict[str, Any]) -> None:
        results = list(outcome.get("results") or [])
        counts = Counter(str(row.get("status", "")) for row in results)
        installed = int(counts.get("installed", 0))
        replaced = int(counts.get("replaced", 0))
        skipped = int(counts.get("skipped_duplicate", 0))
        failed = int(counts.get("failed", 0)) + int(counts.get("invalid", 0))
        summary = _(
            "bedrock_content_import_summary", installed=installed, replaced=replaced, skipped=skipped, failed=failed
        )
        error_code = next(
            (
                str(row.get("error", ""))
                for row in results
                if row.get("status") in ("failed", "invalid") and row.get("error")
            ),
            "",
        )
        if error_code:
            summary = _("bedrock_content_import_summary_error", summary=summary, error=self._error_text(error_code))
        level = "success"
        if failed > 0:
            level = "warning" if installed + replaced > 0 else "error"
        self._pending_files = []
        self._duplicates = []
        self.pendingChanged.emit()
        self._notice_text(summary, level)
        self._start_scan()

    def _apply_world_packs(self, packs: Dict[str, Any]) -> None:
        session = self._session
        if session is None:
            return
        raw_packs = session.packs
        outcome: Dict[str, List[Dict[str, Any]]] = {"resource": [], "behavior": []}
        for kind in ("resource", "behavior"):
            block = packs.get(kind) or {}
            entries = block.get("entries") or []
            enabled_ids = {str(entry.get("packIdLower", "")) for entry in entries}
            rows: List[Dict[str, Any]] = []
            for pack in raw_packs.get(kind, []):
                uid = str(pack.get("uuid", ""))
                rows.append(
                    {
                        "uuid": uid,
                        "name": str(pack.get("name", "")),
                        "versionText": str(pack.get("versionText", "")),
                        "enabled": uid.lower() in enabled_ids,
                        "kind": kind,
                    }
                )
            outcome[kind] = rows
        self._world_packs_resource = outcome["resource"]
        self._world_packs_behavior = outcome["behavior"]

    def _reload_world_packs_failed(self) -> None:
        self._world_packs_loading = False
        self._world_packs_error = _("bedrock_content_err_game_running")
        self.worldPacksChanged.emit()

    # ─── 内部：同步 / 装饰 / 文案 ──────────────────────────

    def _sync(self) -> None:
        session = self._session
        if session is None:
            self._worlds = []
            self._packs_by_kind = {kind: [] for kind in PACK_TABS}
            self._instance_info = {}
            self.viewChanged.emit()
            return
        info = session.info
        dr = session.data_root
        self._instance_name = session.instance_name
        game_type = str(info.get("game_type", "release") or "release")
        self._instance_info = {
            "name": str(info.get("name", self._instance_name) or ""),
            "version": str(info.get("version", "") or ""),
            "buildType": str(info.get("build_type", "") or ""),
            "gameType": game_type,
            "typeText": _(TYPE_KEYS.get(game_type, "bedrock_type_release")),
        }
        self._root_path = str(dr.root) if dr is not None else ""
        self._root_available = bool(dr is not None and dr.available)
        self._data_users = list(dr.users) if dr is not None else []
        self._data_user = dr.user if dr is not None else ""
        self._tab = session.tab
        self._scan_state = session.scan_state
        self._scan_error = session.scan_error
        self._worlds = [self._decorate_world(row) for row in session.worlds]
        packs = session.packs
        self._packs_by_kind = {
            kind: [self._decorate_pack(row, kind) for row in packs.get(kind, [])] for kind in PACK_TABS
        }
        self._invalid_count = len(session.invalid_addons)
        self.viewChanged.emit()

    def _decorate_world(self, row: Dict[str, Any]) -> Dict[str, Any]:
        game_mode = row.get("gameMode")
        difficulty = row.get("difficulty")
        cheats = row.get("cheats")
        cheats_text = ""
        if cheats is True:
            cheats_text = _("bedrock_content_cheats_on")
        elif cheats is False:
            cheats_text = _("bedrock_content_cheats_off")
        return {
            "id": str(row.get("id", "")),
            "name": str(row.get("name", "")),
            "path": str(row.get("path", "")),
            "thumbnail": self._register_icon(str(row.get("path", "")) + "#world", row.get("iconBytes")),
            "sizeText": self._size_text(row.get("sizeBytes")),
            "lastPlayed": str(row.get("lastPlayed", "") or ""),
            "gameModeText": self._game_mode_text(game_mode),
            "difficultyText": self._difficulty_text(difficulty),
            "cheatsText": cheats_text,
            "versionText": str(row.get("inventoryVersion", "") or ""),
            "metaError": bool(row.get("metaError")),
        }

    def _decorate_pack(self, row: Dict[str, Any], kind: str) -> Dict[str, Any]:
        key = PACK_KIND_KEYS.get(kind, "")
        provider = str(row.get("sourceProvider", "manual") or "manual")
        source_title = str(row.get("sourceTitle", "") or "")
        if provider == "curseforge":
            source_label = source_title or _("bedrock_content_source_online")
        else:
            source_label = _("bedrock_content_source_manual")
        return {
            "kind": kind,
            "kindText": _(key) if key else kind,
            "name": str(row.get("name", "")),
            "description": str(row.get("description", "") or ""),
            "uuid": str(row.get("uuid", "")),
            "versionText": str(row.get("versionText", "") or ""),
            "minEngineText": ".".join(str(v) for v in (row.get("minEngineVersion") or [])),
            "sizeText": self._size_text(row.get("sizeBytes")),
            "thumbnail": self._register_icon(str(row.get("path", "")) + "#pack", row.get("iconBytes")),
            "path": str(row.get("folderPath", "") or row.get("path", "")),
            "sourceProvider": provider,
            "sourceTitle": source_title,
            "sourceLabel": source_label,
            "sourceInstallId": str(row.get("sourceInstallId", "") or ""),
            "sourceVersionLabel": str(row.get("sourceVersionLabel", "") or ""),
            "sourceProjectId": int(row.get("sourceProjectId", 0) or 0),
            "sourceFileId": int(row.get("sourceFileId", 0) or 0),
            "updatable": bool(row.get("updatable", False)),
            "latestFileId": int(row.get("latestFileId", 0) or 0),
            "latestVersionLabel": str(row.get("latestVersionLabel", "") or ""),
            "latestFileName": str(row.get("latestFileName", "") or ""),
            "worldCount": int(row.get("worldCount", 0) or 0),
        }

    def _decorate_server(self, row: Dict[str, Any]) -> Dict[str, Any]:
        address = str(row.get("address", "") or "")
        port = str(row.get("port", "") or "")
        key = self._server_key(address, port)
        ping = self._server_pings.get(key) or {}
        state = str(ping.get("state", "untested") or "untested")
        if state not in ("untested", "testing", "online", "offline"):
            state = "untested"
        return {
            "name": str(row.get("name", "") or ""),
            "address": address,
            "port": port,
            "addressPort": f"{address}:{port}",
            "state": state,
            "statusText": self._server_status_text(state, ping),
            "level": (
                "success"
                if state == "online"
                else ("error" if state == "offline" else ("accent" if state == "testing" else "neutral"))
            ),
            "latencyMs": int(ping.get("latencyMs", 0) or 0) if state == "online" else 0,
            "version": str(ping.get("version", "") or ""),
            "players": int(ping.get("players", 0) or 0),
            "maxPlayers": int(ping.get("maxPlayers", 0) or 0),
            "motd": str(ping.get("motd", "") or ""),
        }

    def _server_status_text(self, state: str, ping: Dict[str, Any]) -> str:
        if state == "testing":
            return _("bedrock_content_server_testing")
        if state == "online":
            return _(
                "bedrock_content_server_online",
                players=int(ping.get("players", 0) or 0),
                max=int(ping.get("maxPlayers", 0) or 0),
                latency=int(ping.get("latencyMs", 0) or 0),
                version=str(ping.get("version", "") or "-"),
            )
        if state == "offline":
            error = str(ping.get("error", "") or "network_error")
            if error == "timeout":
                return _("bedrock_content_server_timeout")
            if error == "resolve_failed":
                return _("bedrock_content_server_resolve_failed")
            if error == "invalid_response":
                return _("bedrock_content_server_invalid_response")
            if error == "invalid_address":
                return _("bedrock_content_server_invalid_address")
            return _("bedrock_content_server_network_error")
        return _("bedrock_content_server_untested")

    @staticmethod
    def _format_timestamp(timestamp: Any) -> str:
        text = str(timestamp or "").strip()
        if not text:
            return ""
        try:
            return datetime.fromisoformat(text).astimezone().strftime("%Y-%m-%d %H:%M")
        except ValueError:
            return text[:16]

    @staticmethod
    def _format_duration(seconds: int) -> str:
        total = max(0, int(seconds or 0))
        hours, remainder = divmod(total, 3600)
        minutes, secs = divmod(remainder, 60)
        if hours:
            return f"{hours}:{minutes:02d}:{secs:02d}"
        return f"{minutes}:{secs:02d}"

    def _decorate_backup(self, row: Dict[str, Any]) -> Dict[str, Any]:
        kind = str(row.get("kind", "manual") or "manual")
        trigger = str(row.get("trigger", "") or "")
        if kind == "auto":
            if trigger == "launch":
                kind_label = _("bedrock_content_backup_auto_launch")
            elif trigger == "exit":
                kind_label = _("bedrock_content_backup_auto_exit")
            else:
                kind_label = _("bedrock_content_backup_auto")
        else:
            kind_label = _("bedrock_content_backup_manual")
        return {
            "id": str(row.get("id", "") or ""),
            "kind": kind,
            "kindLabel": kind_label,
            "timestamp": self._format_timestamp(row.get("timestamp")),
            "sizeText": self._size_text(row.get("size_bytes")),
            "note": str(row.get("note", "") or ""),
            "gameVersion": str(row.get("game_version", "") or ""),
        }

    def _register_icon(self, key: str, raw: Any) -> str:
        if not isinstance(raw, (bytes, bytearray)) or not raw:
            return ""
        try:
            if self._engine is None:
                return ""
            from app.bridges.thumbnail_provider import installed as installed_thumb_provider

            provider = installed_thumb_provider(self._engine)
            if provider is None:
                return ""
            encoded = base64.b64encode(bytes(raw)).decode("ascii")
            return str(provider.register(key, encoded) or "")
        except Exception as exc:  # noqa: BLE001 - 图标失败退化为占位图
            logger.debug("注册基岩版缩略图失败: %s", exc)
            return ""

    def _game_mode_text(self, value: Any) -> str:
        if value == 0:
            return _("bedrock_content_mode_survival")
        if value == 1:
            return _("bedrock_content_mode_creative")
        if value == 2:
            return _("bedrock_content_mode_adventure")
        if value == 3:
            return _("bedrock_content_mode_spectator")
        if value is None:
            return ""
        return _("bedrock_content_mode_unknown", mode=str(value))

    def _difficulty_text(self, value: Any) -> str:
        if value == 0:
            return _("bedrock_content_difficulty_peaceful")
        if value == 1:
            return _("bedrock_content_difficulty_easy")
        if value == 2:
            return _("bedrock_content_difficulty_normal")
        if value == 3:
            return _("bedrock_content_difficulty_hard")
        if value is None:
            return ""
        return _("bedrock_content_difficulty_unknown", level=str(value))

    @staticmethod
    def _size_text(value: Any) -> str:
        if value is None:
            return ""
        try:
            size = int(value or 0)
        except (TypeError, ValueError):
            size = 0
        for unit in ("B", "KB", "MB", "GB", "TB"):
            if size < 1024 or unit == "TB":
                return f"{size} {unit}" if unit == "B" else f"{size:.1f} {unit}"
            size = size / 1024.0
        return f"{size:.1f} TB"

    @staticmethod
    def _error_text(code: str) -> str:
        value = str(code or "operation_failed")
        mapping = {
            "game_running": _("bedrock_content_err_game_running"),
            "instance_missing": _("bedrock_content_err_instance_missing"),
            "no_instances": _("bedrock_content_err_no_instances"),
            "trash_unavailable": _("bedrock_content_err_trash_unavailable"),
            "trash_failed": _("bedrock_content_err_trash_failed"),
            "world_missing": _("bedrock_content_err_world_missing"),
            "world_invalid": _("bedrock_content_err_world_invalid"),
            "world_incomplete": _("bedrock_content_err_world_incomplete"),
            "world_packs_invalid": _("bedrock_content_err_world_packs_invalid"),
            "pack_missing": _("bedrock_content_err_pack_missing"),
            "invalid_manifest": _("bedrock_content_err_invalid_manifest"),
            "invalid_archive": _("bedrock_content_err_invalid_archive"),
            "zip_unsafe": _("bedrock_content_err_zip_unsafe"),
            "too_large": _("bedrock_content_err_too_large"),
            "disk_full": _("bedrock_content_err_disk_full"),
            "permission_denied": _("bedrock_content_err_permission_denied"),
            "unsupported_file": _("bedrock_content_err_unsupported_file"),
            "file_missing": _("bedrock_content_err_file_missing"),
            "cancelled": _("bedrock_content_err_cancelled"),
            "replace_failed": _("bedrock_content_err_replace_failed"),
            "replace_unavailable": _("bedrock_content_err_replace_unavailable"),
            "target_exists": _("bedrock_content_err_target_exists"),
            "load_failed": _("bedrock_content_err_load_failed"),
            "args_too_long": _("bedrock_content_err_args_too_long"),
            "invalid_max": _("bedrock_content_err_invalid_max"),
            "busy": _("bedrock_content_err_busy"),
            "backup_missing": _("bedrock_content_err_backup_missing"),
            "invalid_target": _("bedrock_content_err_invalid_target"),
            "save_failed": _("bedrock_content_err_save_failed"),
            "server_name_required": _("bedrock_content_err_server_name_required"),
            "server_name_too_long": _("bedrock_content_err_server_name_too_long"),
            "server_name_invalid": _("bedrock_content_err_server_name_invalid"),
            "server_address_required": _("bedrock_content_err_server_address_required"),
            "server_address_invalid": _("bedrock_content_err_server_address_invalid"),
            "server_port_invalid": _("bedrock_content_err_server_port_invalid"),
            "server_missing": _("bedrock_content_err_server_missing"),
            "not_configured": _("bedrock_content_err_not_configured"),
            "not_bedrock": _("bedrock_content_err_not_bedrock"),
            "network_error": _("bedrock_content_err_network_error"),
            "structure_changed": _("bedrock_content_err_structure_changed"),
            "source_missing": _("bedrock_content_err_source_missing"),
            "source_write_failed": _("bedrock_content_err_source_write_failed"),
            "hash_mismatch": _("bedrock_content_err_hash_mismatch"),
            "duplicate": _("bedrock_content_err_duplicate"),
            "download_failed": _("bedrock_content_err_download_failed"),
            "download_url_failed": _("bedrock_content_err_download_url_failed"),
            "update_failed": _("bedrock_content_err_update_failed"),
            "not_found": _("bedrock_content_err_not_found"),
        }
        return mapping.get(value, _("bedrock_content_err_operation_failed"))

    def _fail_guard(self) -> None:
        message = _("bedrock_content_err_game_running")
        self._notice_text(message, "warning")
        self.statusMessage.emit(message, "warning")

    def _notice_text(self, message: str, level: str = "info") -> None:
        self.noticeRequested.emit(str(message), str(level))
        self.statusMessage.emit(str(message), str(level))

    @staticmethod
    def _local_path(raw: Any) -> str:
        text = raw.toString() if isinstance(raw, QUrl) else str(raw or "")
        text = text.strip()
        if not text:
            return ""
        if text.startswith("file:"):
            local = QUrl(text).toLocalFile()
            return local or text
        return text

    def _to_local_paths(self, items: Any) -> List[str]:
        out: List[str] = []
        for raw in list(items or []):
            text = self._local_path(raw)
            if text:
                out.append(text)
        return out


__all__ = ["BedrockContentBridge", "QML_NAME"]
