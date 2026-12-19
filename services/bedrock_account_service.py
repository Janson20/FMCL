"""基岩版账户服务 —— 多账户编排、设备码添加/重登与启动令牌解析。

不 import Qt、不持有译文、不创建线程；设备码轮询与刷新由桥放进 TaskRunner。
服务对外只返回 ``public_view()`` 字段，令牌只在 ``resolve_launch_token()`` 返回值里交给启动链路。
"""

from __future__ import annotations

from typing import Any, Callable, Dict, List, Mapping, Optional, Tuple

from logzero import logger

from services.base import Service


def _mask(value: Any) -> str:
    text = str(value or "")
    if not text:
        return "***"
    return "***" + text[-4:] if len(text) > 4 else "***" + text


class BedrockAccountService(Service):
    """基岩版微软账户业务入口（注册名 ``bedrock_accounts``）。"""

    name = "bedrock_accounts"
    label = "基岩版账户"

    def __init__(self, context: Any = None, *, accounts_module: Any = None) -> None:
        super().__init__(context)
        self._accounts_module = accounts_module

    def _accounts(self) -> Any:
        if self._accounts_module is not None:
            return self._accounts_module
        from launcher.bedrock import accounts

        return accounts

    # ─── 查询 ────────────────────────────────────────────────

    def accounts_public(self) -> Dict[str, Any]:
        """返回公开账户列表、启动方式与选中账户；不含任何令牌字段。"""
        try:
            mod = self._accounts()
            rows = list(mod.list_accounts() or [])
            mode = str(mod.get_launch_mode() if hasattr(mod, "get_launch_mode") else "system")
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取微软账户列表失败: %s", type(exc).__name__)
            return {"accounts": [], "launchMode": "system", "selectedId": "", "selected": None, "error": "load_failed"}
        selected_id = ""
        selected: Optional[Dict[str, Any]] = None
        try:
            selected = mod.selected_account()
            if isinstance(selected, dict):
                selected_id = str(selected.get("id", "") or "")
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取选中微软账户失败: %s", type(exc).__name__)
        if not selected_id:
            selected = None
        return {"accounts": rows, "launchMode": mode, "selectedId": selected_id, "selected": selected, "error": ""}

    def summary(self) -> Dict[str, Any]:
        data = self.accounts_public()
        data["count"] = len(data.get("accounts") or [])
        data["mode"] = data.get("launchMode", "system")
        return data

    def launch_mode(self) -> str:
        try:
            mod = self._accounts()
            if hasattr(mod, "get_launch_mode"):
                mode = str(mod.get_launch_mode() or "system")
            else:
                # 兼容只暴露 accounts 模块函数的环境：启动方式从存储状态推断
                mode = "system"
                if hasattr(mod, "_load_state"):
                    mode = str((mod._load_state() or {}).get("launchMode", "system") or "system")
            return mode if mode in ("system", "account") else "system"
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取微软账户启动方式失败: %s", type(exc).__name__)
            return "system"

    # ─── 启动方式 / 选择 ─────────────────────────────────────

    def set_launch_mode(self, mode: str) -> Dict[str, Any]:
        value = str(mode or "")
        if value not in ("system", "account"):
            return {"ok": False, "error": "invalid_mode"}
        try:
            ok = bool(self._accounts().set_launch_mode(value))
        except Exception as exc:  # noqa: BLE001
            logger.warning("保存微软账户启动方式失败: %s", type(exc).__name__)
            return {"ok": False, "error": "save_failed"}
        return {"ok": ok, "error": "" if ok else "save_failed"}

    def select(self, account_id: str) -> Dict[str, Any]:
        try:
            ok = bool(self._accounts().select_account(str(account_id or "")))
        except Exception as exc:  # noqa: BLE001
            logger.warning("选择微软账户失败 id=%s: %s", _mask(account_id), type(exc).__name__)
            return {"ok": False, "error": "save_failed"}
        if not ok:
            return {"ok": False, "error": "account_missing"}
        logger.info("已选择微软账户启动 id=%s", _mask(account_id))
        return {"ok": True, "error": ""}

    # ─── 添加 / 重新登录 / 删除 / 刷新 ───────────────────────

    def add_account(self, sinks: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        data = dict(sinks or {})

        def status(text: str) -> None:
            cb = data.get("status_cb")
            if callable(cb):
                cb(str(text or ""))

        def code(user_code: str, uri: str) -> None:
            cb = data.get("code_cb")
            if callable(cb):
                cb(str(user_code or ""), str(uri or ""))

        def done(_token: str, error: str) -> None:
            cb = data.get("done_cb")
            if callable(cb):
                cb("", str(error or ""))

        try:
            result = self._accounts().add_account_with_device_code(status_cb=status, code_cb=code, done_cb=done)
        except Exception as exc:  # noqa: BLE001
            logger.warning("添加微软账户失败: %s", type(exc).__name__)
            return {"ok": False, "error": "login_failed"}
        if not isinstance(result, dict):
            return {"ok": False, "error": "login_failed"}
        if not result.get("ok"):
            return {"ok": False, "error": str(result.get("error", "login_failed") or "login_failed")}
        account = result.get("account") if isinstance(result.get("account"), dict) else None
        if account is None:
            return {"ok": False, "error": "login_failed"}
        logger.info("已添加微软账户 id=%s", _mask(account.get("id", "")))
        return {"ok": True, "account": account}

    def relogin(self, account_id: str, sinks: Optional[Mapping[str, Any]] = None) -> Dict[str, Any]:
        wanted = str(account_id or "")
        try:
            old = self._accounts().get_account(wanted)
        except Exception as exc:  # noqa: BLE001
            logger.warning("读取待重登录微软账户失败 id=%s: %s", _mask(wanted), type(exc).__name__)
            return {"ok": False, "error": "account_missing"}
        if not old:
            return {"ok": False, "error": "account_missing"}
        result = self.add_account(sinks)
        if not result.get("ok"):
            return result
        new_account = result.get("account") or {}
        new_id = str(new_account.get("id", "") or "")
        if new_id and new_id != wanted and hasattr(self._accounts(), "replace_account"):
            try:
                self._accounts().replace_account(wanted, new_id)
            except Exception as exc:  # noqa: BLE001
                logger.warning("重登录后转移账户选中关系失败 id=%s: %s", _mask(wanted), type(exc).__name__)
        try:
            latest = self._accounts().get_account(new_id) if new_id else None
        except Exception:  # noqa: BLE001
            latest = None
        return {"ok": True, "account": latest or new_account}

    def remove(self, account_id: str) -> Dict[str, Any]:
        wanted = str(account_id or "")
        try:
            ok = bool(self._accounts().remove_account(wanted))
        except Exception as exc:  # noqa: BLE001
            logger.warning("删除微软账户失败 id=%s: %s", _mask(wanted), type(exc).__name__)
            return {"ok": False, "error": "save_failed"}
        if not ok:
            return {"ok": False, "error": "account_missing"}
        logger.info("已删除微软账户 id=%s", _mask(wanted))
        return {"ok": True, "error": ""}

    def refresh(self, account_id: str) -> Dict[str, Any]:
        wanted = str(account_id or "")
        try:
            mod = self._accounts()
            account = mod.get_account(wanted)
            if not account:
                return {"ok": False, "error": "account_missing"}
            token = str(mod.refresh_account(wanted, force=True) or "")
            latest = mod.get_account(wanted) or account
        except Exception as exc:  # noqa: BLE001
            logger.warning("刷新微软账户失败 id=%s: %s", _mask(wanted), type(exc).__name__)
            return {"ok": False, "error": "refresh_failed"}
        if not token:
            error = "auth_required" if latest.get("needsRelogin") else "refresh_failed"
            return {"ok": False, "error": error, "account": latest}
        return {"ok": True, "error": "", "account": latest}

    # ─── 启动令牌 ────────────────────────────────────────────

    def resolve_launch_token(self) -> Tuple[str, str]:
        """解析当前选中账户的有效令牌；失败时不回退系统身份。

        - 跟随系统且没有任何已保存账户：返回 ("", "")，由旧自动设备码流程处理；
        - 指定账户模式缺少账户/未选/需要重登录/刷新失败：返回明确错误码；
        - 成功返回 (access_token, "")，并在内部记录 lastUsedAt。
        """
        mode = self.launch_mode()
        try:
            mod = self._accounts()
            rows = list(mod.list_accounts() or [])
            selected = mod.selected_account()
        except Exception as exc:  # noqa: BLE001
            logger.warning("解析启动账户失败: %s", type(exc).__name__)
            return "", "auth_required" if mode == "account" else ""
        if not rows:
            return "", "no_account" if mode == "account" else ""
        if not isinstance(selected, dict) or not selected.get("id"):
            return "", "account_not_selected" if mode == "account" else ""
        account_id = str(selected.get("id", "") or "")
        if selected.get("needsRelogin"):
            return "", "auth_required"
        try:
            token = str(mod.valid_access_token(account_id) or "")
        except Exception as exc:  # noqa: BLE001
            logger.warning("获取微软账户令牌失败 id=%s: %s", _mask(account_id), type(exc).__name__)
            token = ""
        if not token:
            try:
                latest = mod.get_account(account_id) or {}
            except Exception:  # noqa: BLE001
                latest = {}
            need = bool(latest.get("needsRelogin")) or bool(selected.get("needsRelogin"))
            return "", "auth_required" if need else "refresh_failed"
        try:
            if hasattr(mod, "mark_used"):
                mod.mark_used(account_id)
        except Exception as exc:  # noqa: BLE001
            logger.debug("更新账户最后使用时间失败 id=%s: %s", _mask(account_id), type(exc).__name__)
        return token, ""


__all__ = ["BedrockAccountService"]
