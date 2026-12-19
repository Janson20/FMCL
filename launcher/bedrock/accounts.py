"""基岩版微软账户 —— 加密多账户存储、设备码登录、Xbox 资料与令牌刷新。

存储文件为 `<base_dir>/bedrock_accounts.json`，整份 JSON 经 `secure_storage` 加密后原子写盘。
对外只暴露 `public_view()` 字段；令牌仅在需要注入启动或刷新时由本模块内部读取。
旧单账户缓存 `bedrock_msa_cache.json` 在新存储不存在时迁移，写入并回读校验成功后才删除旧文件。
"""

from __future__ import annotations

import json
import os
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

import requests
from logzero import logger

from launcher.bedrock.source import USER_AGENT

ACCOUNTS_FILE_NAME = "bedrock_accounts.json"
SCHEMA_VERSION = 1
REFRESH_SKEW_SECONDS = 300
XBL_AUTH_URL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS_AUTH_URL = "https://xsts.auth.xboxlive.com/xsts/authorize"
PROFILE_URL = "https://profile.xboxlive.com/users/me/profile/settings?settings=Gamertag,GameDisplayPicRaw"

_LOCK = threading.RLock()
_REFRESH_LOCKS: Dict[str, threading.Lock] = {}
_store_dir: Optional[Path] = None


class AccountAuthError(RuntimeError):
    """账户认证链错误；``code`` 为可映射成界面文案的错误码。"""

    def __init__(self, code: str, detail: str = ""):
        super().__init__(detail or code)
        self.code = str(code or "login_failed")
        self.detail = str(detail or "")


def set_store_dir(directory: Optional[Path]) -> None:
    """测试与工具用：覆盖账户存储目录；传 None 恢复默认解析。"""
    global _store_dir
    _store_dir = Path(directory) if directory else None


def _base_dir() -> Path:
    if _store_dir is not None:
        return _store_dir
    try:
        from launcher.bedrock import msauth

        if getattr(msauth, "_cache_dir", None) is not None:
            return Path(msauth._cache_dir)
    except Exception:  # noqa: BLE001
        pass
    try:
        from config import config

        return Path(config.base_dir)
    except Exception:  # noqa: BLE001
        return Path.cwd()


def _store_path() -> Path:
    return _base_dir() / ACCOUNTS_FILE_NAME


def _legacy_path() -> Path:
    try:
        from launcher.bedrock import msauth

        return Path(msauth.get_cache_file())
    except Exception:  # noqa: BLE001
        return _base_dir() / "bedrock_msa_cache.json"


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def _mask(value: Any) -> str:
    text = str(value or "")
    if not text:
        return "***"
    if len(text) <= 4:
        return "***" + text
    return "***" + text[-4:]


def _default_state() -> Dict[str, Any]:
    return {"schema": SCHEMA_VERSION, "launchMode": "system", "selected": "", "accounts": []}


def _normalize_tokens(raw: Any, expires_at: Optional[int] = None) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    try:
        expires = int(expires_at if expires_at is not None else data.get("expires_at", 0) or 0)
    except (TypeError, ValueError):
        expires = 0
    return {
        "access_token": str(data.get("access_token", "") or ""),
        "refresh_token": str(data.get("refresh_token", "") or ""),
        "expires_at": max(0, expires),
    }


def _normalize_account(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    account_id = str(data.get("id", "") or "").strip() or uuid.uuid4().hex
    return {
        "id": account_id,
        "xuid": str(data.get("xuid", "") or "").strip(),
        "gamertag": str(data.get("gamertag", "") or "").strip(),
        "gamerpic": str(data.get("gamerpic", "") or "").strip(),
        "tokens": _normalize_tokens(data.get("tokens")),
        "addedAt": str(data.get("addedAt", "") or ""),
        "lastUsedAt": str(data.get("lastUsedAt", "") or ""),
        "needsRelogin": bool(data.get("needsRelogin", False)),
    }


def _normalize_state(raw: Any) -> Dict[str, Any]:
    data = raw if isinstance(raw, dict) else {}
    state = _default_state()
    mode = str(data.get("launchMode", "system") or "system")
    state["launchMode"] = mode if mode in ("system", "account") else "system"
    accounts = data.get("accounts")
    rows = [_normalize_account(item) for item in accounts] if isinstance(accounts, list) else []
    state["accounts"] = rows
    selected = str(data.get("selected", "") or "")
    state["selected"] = selected if any(row["id"] == selected for row in rows) else ""
    return state


def _encrypt_state(state: Dict[str, Any]) -> str:
    from secure_storage import encrypt_token

    plaintext = json.dumps(state, ensure_ascii=False, separators=(",", ":"))
    token = encrypt_token(plaintext)
    if not token:
        raise RuntimeError("encrypt_failed")
    return token


def _decrypt_state(raw: str) -> Dict[str, Any]:
    from secure_storage import decrypt_token

    plaintext = decrypt_token(str(raw or "").strip())
    if not plaintext:
        raise ValueError("empty_plaintext")
    data = json.loads(plaintext)
    if not isinstance(data, dict):
        raise ValueError("invalid_state")
    return _normalize_state(data)


def _write_state(state: Dict[str, Any]) -> bool:
    path = _store_path()
    temp = path.with_name(f"{path.name}.tmp-{uuid.uuid4().hex[:8]}")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        ciphertext = _encrypt_state(state)
        temp.write_text(ciphertext, encoding="utf-8")
        os.replace(temp, path)
        return True
    except Exception as exc:  # noqa: BLE001
        logger.warning("保存微软账户存储失败: %s", exc)
        try:
            temp.unlink(missing_ok=True)
        except OSError:
            pass
        return False


def _read_state() -> Optional[Dict[str, Any]]:
    path = _store_path()
    if not path.exists():
        return None
    try:
        return _decrypt_state(path.read_text(encoding="utf-8"))
    except Exception as exc:  # noqa: BLE001
        logger.warning("读取微软账户存储失败（按空存储处理）: %s", exc)
        return None


def _load_state() -> Dict[str, Any]:
    return _read_state() or _default_state()


def _save_state(state: Dict[str, Any]) -> bool:
    return _write_state(_normalize_state(state))


def _legacy_cache_exists() -> bool:
    try:
        return _legacy_path().is_file()
    except Exception:  # noqa: BLE001
        return False


def _ensure_migrated() -> bool:
    """新存储不存在而旧缓存存在时迁移；成功返回 True，失败保留旧文件返回 False。"""
    with _LOCK:
        if _store_path().exists():
            return True
        legacy = _legacy_path()
        if not legacy.exists():
            return True
        try:
            from launcher.bedrock import msauth

            creds = msauth.load_credentials()
            access = str(creds.get("access_token", "") or "")
            refresh = str(creds.get("refresh_token", "") or "")
            if not access and not refresh:
                logger.warning("旧微软账户缓存无可用凭证，保留原文件")
                return False
            now = _now_iso()
            saved_at = int(creds.get("saved_at", 0) or 0)
            account = {
                "id": uuid.uuid4().hex,
                "xuid": "",
                "gamertag": "微软账户",
                "gamerpic": "",
                "tokens": {
                    "access_token": access,
                    "refresh_token": refresh,
                    "expires_at": int(saved_at + 3600) if saved_at else 0,
                },
                "addedAt": now,
                "lastUsedAt": "",
                "needsRelogin": False,
            }
            state = {"schema": SCHEMA_VERSION, "launchMode": "system", "selected": account["id"], "accounts": [account]}
            if not _save_state(state):
                logger.warning("旧微软账户缓存迁移写入失败，保留旧文件")
                return False
            readback = _read_state()
            if not readback or not any(row["id"] == account["id"] for row in readback.get("accounts", [])):
                logger.warning("旧微软账户缓存迁移回读校验失败，保留旧文件")
                return False
            try:
                legacy.unlink()
            except OSError as exc:
                logger.warning("旧微软账户缓存迁移后删除旧文件失败: %s", exc)
            logger.info("已迁移旧微软账户缓存到多账户存储")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.warning("迁移旧微软账户缓存失败（继续保留旧文件）: %s", exc)
            return False


def public_view(account: Dict[str, Any]) -> Dict[str, Any]:
    """只含公开展示字段的账户视图，绝不包含令牌。"""
    item = account if isinstance(account, dict) else {}
    tokens = item.get("tokens") if isinstance(item.get("tokens"), dict) else {}
    try:
        expires = int(tokens.get("expires_at", 0) or 0)
    except (TypeError, ValueError):
        expires = 0
    return {
        "id": str(item.get("id", "") or ""),
        "xuid": str(item.get("xuid", "") or ""),
        "gamertag": str(item.get("gamertag", "") or ""),
        "gamerpic": str(item.get("gamerpic", "") or ""),
        "addedAt": str(item.get("addedAt", "") or ""),
        "lastUsedAt": str(item.get("lastUsedAt", "") or ""),
        "expiresAt": expires,
        "needsRelogin": bool(item.get("needsRelogin", False)),
    }


def _find_raw(state: Dict[str, Any], account_id: str) -> Optional[Dict[str, Any]]:
    wanted = str(account_id or "")
    return next((row for row in state.get("accounts", []) if row.get("id") == wanted), None)


def _get_raw(account_id: str) -> Optional[Dict[str, Any]]:
    with _LOCK:
        return _find_raw(_load_state(), account_id)


def _selected_raw(state: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    selected = str(state.get("selected", "") or "")
    if selected:
        found = _find_raw(state, selected)
        if found is not None:
            return found
    accounts = state.get("accounts") or []
    return accounts[0] if accounts else None


def list_accounts() -> List[Dict[str, Any]]:
    _ensure_migrated()
    with _LOCK:
        state = _load_state()
        return [public_view(row) for row in state.get("accounts", [])]


def get_account(account_id: str) -> Optional[Dict[str, Any]]:
    _ensure_migrated()
    with _LOCK:
        raw = _find_raw(_load_state(), account_id)
        return public_view(raw) if raw is not None else None


def selected_account() -> Optional[Dict[str, Any]]:
    _ensure_migrated()
    with _LOCK:
        raw = _selected_raw(_load_state())
        return public_view(raw) if raw is not None else None


def select_account(account_id: str) -> bool:
    _ensure_migrated()
    with _LOCK:
        state = _load_state()
        if _find_raw(state, account_id) is None:
            return False
        state["selected"] = str(account_id)
        state["launchMode"] = "account"
        return _save_state(state)


def get_launch_mode() -> str:
    _ensure_migrated()
    with _LOCK:
        return str(_load_state().get("launchMode", "system") or "system")


def set_launch_mode(mode: str) -> bool:
    value = str(mode or "")
    if value not in ("system", "account"):
        return False
    _ensure_migrated()
    with _LOCK:
        state = _load_state()
        state["launchMode"] = value
        return _save_state(state)


def upsert_account(tokens: Dict[str, Any], profile: Dict[str, Any]) -> Dict[str, Any]:
    """按 xuid（或选中账户）新增或更新账户，返回公开视图。"""
    _ensure_migrated()
    token_data = tokens if isinstance(tokens, dict) else {}
    profile_data = profile if isinstance(profile, dict) else {}
    now = _now_iso()
    with _LOCK:
        state = _load_state()
        xuid = str(profile_data.get("xuid", "") or "").strip()
        target: Optional[Dict[str, Any]] = None
        if xuid:
            target = next((row for row in state["accounts"] if row.get("xuid") == xuid), None)
        if target is None:
            selected_id = str(state.get("selected", "") or "")
            if selected_id:
                candidate = _find_raw(state, selected_id)
                if candidate is not None and (not xuid or not candidate.get("xuid")):
                    target = candidate
        if target is None:
            target = _normalize_account({"id": uuid.uuid4().hex, "addedAt": now})
            state["accounts"].append(target)
        expires_at = token_data.get("expires_at")
        if expires_at is None:
            try:
                expires_in = int(token_data.get("expires_in", 3600) or 3600)
            except (TypeError, ValueError):
                expires_in = 3600
            expires_at = int(time.time()) + max(0, expires_in)
        target["tokens"] = _normalize_tokens(token_data, expires_at=int(expires_at))
        target["needsRelogin"] = False
        if xuid:
            target["xuid"] = xuid
        gamertag = str(profile_data.get("gamertag", "") or "").strip()
        if gamertag:
            target["gamertag"] = gamertag
        elif not target.get("gamertag"):
            target["gamertag"] = f"XUID {xuid}" if xuid else "微软账户"
        gamerpic = str(profile_data.get("gamerpic", "") or "").strip()
        if gamerpic:
            target["gamerpic"] = gamerpic
        if not target.get("addedAt"):
            target["addedAt"] = now
        if not state.get("selected"):
            state["selected"] = target["id"]
        if not _save_state(state):
            raise RuntimeError("save_failed")
        return public_view(target)


def remove_account(account_id: str) -> bool:
    _ensure_migrated()
    with _LOCK:
        state = _load_state()
        target = _find_raw(state, account_id)
        if target is None:
            return False
        state["accounts"] = [row for row in state["accounts"] if row.get("id") != account_id]
        if state.get("selected") == account_id:
            state["selected"] = state["accounts"][0]["id"] if state["accounts"] else ""
            if _legacy_cache_exists():
                try:
                    _legacy_path().unlink(missing_ok=True)
                except OSError:
                    pass
        saved = _save_state(state)
        logger.info("移除微软账户 id=%s", _mask(account_id))
        return saved


def mark_needs_relogin(account_id: str) -> bool:
    _ensure_migrated()
    with _LOCK:
        state = _load_state()
        target = _find_raw(state, account_id)
        if target is None:
            return False
        target["needsRelogin"] = True
        return _save_state(state)


def _refresh_lock(account_id: str) -> threading.Lock:
    with _LOCK:
        lock = _REFRESH_LOCKS.get(account_id)
        if lock is None:
            lock = threading.Lock()
            _REFRESH_LOCKS[account_id] = lock
        return lock


def _sync_legacy_mirror(account: Dict[str, Any]) -> None:
    if not _legacy_cache_exists():
        return
    try:
        tokens = account.get("tokens") if isinstance(account.get("tokens"), dict) else {}
        from launcher.bedrock import msauth

        msauth._write_legacy_cache(
            str(tokens.get("access_token", "") or ""),
            str(tokens.get("refresh_token", "") or ""),
            saved_at=int(time.time()),
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("同步旧微软凭证缓存失败: %s", exc)


def _refresh_locked(account_id: str, *, force: bool = False, status_cb: Optional[Callable[[str], None]] = None) -> str:
    with _LOCK:
        raw = _get_raw(account_id)
        if raw is None:
            return ""
        tokens = raw.get("tokens") or {}
        access = str(tokens.get("access_token", "") or "")
        refresh = str(tokens.get("refresh_token", "") or "")
        try:
            expires_at = int(tokens.get("expires_at", 0) or 0)
        except (TypeError, ValueError):
            expires_at = 0
        if (
            not force
            and not raw.get("needsRelogin")
            and access
            and expires_at > int(time.time()) + REFRESH_SKEW_SECONDS
        ):
            return access
    if raw.get("needsRelogin") and not refresh:
        return ""
    if not refresh:
        return ""
    if callable(status_cb):
        status_cb("正在刷新微软账户令牌...")
    from launcher.bedrock import msauth

    data = msauth.refresh_access_token(refresh)
    if not data or not data.get("access_token"):
        with _LOCK:
            state = _load_state()
            target = _find_raw(state, account_id)
            if target is not None:
                target["needsRelogin"] = True
                _save_state(state)
        logger.warning("微软账户令牌刷新失败，需要重新登录 id=%s", _mask(account_id))
        return ""
    new_access = str(data.get("access_token", "") or "")
    new_refresh = str(data.get("refresh_token", "") or "") or refresh
    try:
        expires_in = int(data.get("expires_in", 3600) or 3600)
    except (TypeError, ValueError):
        expires_in = 3600
    expires_at = int(time.time()) + max(0, expires_in)
    with _LOCK:
        state = _load_state()
        target = _find_raw(state, account_id)
        if target is None:
            return ""
        target["tokens"] = _normalize_tokens(
            {"access_token": new_access, "refresh_token": new_refresh}, expires_at=expires_at
        )
        target["needsRelogin"] = False
        if not _save_state(state):
            return ""
        current = _normalize_account(target)
    # 占位 Gamertag 在下次刷新时补拉资料
    if str(current.get("gamertag", "")).startswith("XUID ") or not str(current.get("gamertag", "")):
        try:
            profile = fetch_profile(new_access)
        except AccountAuthError as exc:
            logger.warning("刷新后获取 Xbox 资料失败 id=%s code=%s", _mask(account_id), exc.code)
        else:
            with _LOCK:
                state = _load_state()
                target = _find_raw(state, account_id)
                if target is not None:
                    target["gamertag"] = str(profile.get("gamertag", "") or target.get("gamertag", ""))
                    target["gamerpic"] = str(profile.get("gamerpic", "") or target.get("gamerpic", ""))
                    _save_state(state)
                    current = _normalize_account(target)
    _sync_legacy_mirror(current)
    logger.info("微软账户令牌已刷新 id=%s", _mask(account_id))
    return new_access


def refresh_account(account_id: str, *, force: bool = False, status_cb: Optional[Callable[[str], None]] = None) -> str:
    lock = _refresh_lock(str(account_id or ""))
    with lock:
        return _refresh_locked(str(account_id or ""), force=force, status_cb=status_cb)


def valid_access_token(account_id: str) -> str:
    _ensure_migrated()
    raw = _get_raw(account_id)
    if raw is None or raw.get("needsRelogin"):
        return ""
    tokens = raw.get("tokens") or {}
    try:
        expires = int(tokens.get("expires_at", 0) or 0)
    except (TypeError, ValueError):
        expires = 0
    if tokens.get("access_token") and expires > int(time.time()) + REFRESH_SKEW_SECONDS:
        return str(tokens["access_token"])
    return refresh_account(account_id)


def mark_used(account_id: str) -> None:
    _ensure_migrated()
    with _LOCK:
        state = _load_state()
        target = _find_raw(state, account_id)
        if target is None:
            return
        target["lastUsedAt"] = _now_iso()
        _save_state(state)


def _xsts_error_code(value: Any) -> str:
    mapping = {
        2148916233: "no_xbox_account",
        2148916235: "region_unsupported",
        2148916236: "adult_verification_required",
        2148916237: "adult_verification_required",
        2148916238: "child_account",
    }
    try:
        return mapping.get(int(value), "xsts_failed")
    except (TypeError, ValueError):
        return "xsts_failed"


def _post_json(url: str, payload: Dict[str, Any], timeout: int = 30) -> Dict[str, Any]:
    response = requests.post(
        url,
        json=payload,
        headers={"User-Agent": USER_AGENT, "Accept": "application/json", "Content-Type": "application/json"},
        timeout=timeout,
    )
    response.raise_for_status()
    data = response.json()
    return data if isinstance(data, dict) else {}


def fetch_profile(access_token: str) -> Dict[str, str]:
    """XBL -> XSTS -> Xbox Profile；资料接口失败但 xuid 已知时返回占位 Gamertag。"""
    if not access_token:
        raise AccountAuthError("xbl_failed", "missing access_token")
    try:
        xbl = _post_json(
            XBL_AUTH_URL,
            {
                "Properties": {
                    "AuthMethod": "RPS",
                    "SiteName": "user.auth.xboxlive.com",
                    "RpsTicket": f"d={access_token}",
                },
                "RelyingParty": "http://auth.xboxlive.com",
                "TokenType": "JWT",
            },
        )
    except Exception as exc:  # noqa: BLE001 - 不把响应体或令牌写进异常
        status = getattr(getattr(exc, "response", None), "status_code", None)
        logger.warning("Xbox Live 认证失败: %s status=%s", type(exc).__name__, status or "-")
        raise AccountAuthError("xbl_failed") from exc
    xbl_token = str(xbl.get("Token", "") or "")
    claims = ((xbl.get("DisplayClaims") or {}).get("xui") or [{}])[0]
    user_hash = str((claims or {}).get("uhs", "") or xbl.get("UserHash", "") or "")
    if not xbl_token or not user_hash:
        raise AccountAuthError("xbl_failed")
    try:
        xsts = _post_json(
            XSTS_AUTH_URL,
            {
                "Properties": {"SandboxId": "RETAIL", "UserTokens": [xbl_token]},
                "RelyingParty": "http://xboxlive.com",
                "TokenType": "JWT",
            },
        )
    except requests.HTTPError as exc:
        xerr: Any = ""
        try:
            xerr = (exc.response.json() or {}).get("XErr", "")
        except Exception:  # noqa: BLE001
            xerr = ""
        code = _xsts_error_code(xerr)
        logger.warning("XSTS 授权失败 code=%s", code)
        raise AccountAuthError(code) from exc
    except Exception as exc:  # noqa: BLE001
        logger.warning("XSTS 授权请求失败: %s", type(exc).__name__)
        raise AccountAuthError("xsts_failed") from exc
    xsts_token = str(xsts.get("Token", "") or "")
    claims = ((xsts.get("DisplayClaims") or {}).get("xui") or [{}])[0]
    xuid = str((claims or {}).get("xid", "") or "")
    if not xsts_token or not xuid:
        raise AccountAuthError("xsts_failed")
    gamertag = ""
    gamerpic = ""
    try:
        response = requests.get(
            PROFILE_URL,
            headers={
                "User-Agent": USER_AGENT,
                "Authorization": f"XBL3.0 x={user_hash};{xsts_token}",
                "x-xbl-contract-version": "3",
                "Accept": "application/json",
            },
            timeout=30,
        )
        response.raise_for_status()
        payload = response.json() or {}
        users = payload.get("profileUsers") or []
        settings = (users[0] if users else {}).get("settings") or []
        values = {str(row.get("id", "")): str(row.get("value", "") or "") for row in settings if isinstance(row, dict)}
        gamertag = values.get("Gamertag", "")
        gamerpic = values.get("GameDisplayPicRaw", "")
    except Exception as exc:  # noqa: BLE001 - 资料失败不阻断保存账户
        logger.warning("Xbox 资料获取失败，使用占位 Gamertag: %s", type(exc).__name__)
    if not gamertag:
        gamertag = f"XUID {xuid}"
    return {"xuid": xuid, "gamertag": gamertag, "gamerpic": gamerpic}


def add_account_with_device_code(
    status_cb: Optional[Callable[[str], None]] = None,
    code_cb: Optional[Callable[[str, str], None]] = None,
    done_cb: Optional[Callable[[str, str], None]] = None,
) -> Dict[str, Any]:
    """设备码添加账户；成功返回公开账户视图，失败返回错误码，不回调令牌。"""
    from launcher.bedrock import msauth

    try:
        device = msauth.request_device_code()
        code = str(device.get("user_code", "") or "")
        uri = str(device.get("verification_uri") or "https://www.microsoft.com/link")
        if code_cb is not None:
            code_cb(code, uri)
        if status_cb is not None:
            status_cb("等待用户在浏览器中完成登录...")
        token = msauth.poll_device_code(
            device["device_code"], interval=int(device.get("interval", 5)), status_cb=status_cb
        )
        access = str(token.get("access_token", "") or "")
        if not access:
            raise msauth.MsaAuthError("令牌响应缺少 access_token")
    except Exception as exc:  # noqa: BLE001
        code = "login_failed"
        logger.warning("微软账户设备码登录失败: %s", type(exc).__name__)
        if done_cb is not None:
            done_cb("", code)
        return {"ok": False, "error": code}
    try:
        profile = fetch_profile(access)
    except AccountAuthError as exc:
        if done_cb is not None:
            done_cb("", exc.code)
        return {"ok": False, "error": exc.code}
    try:
        account = upsert_account(token, profile)
    except Exception as exc:  # noqa: BLE001
        logger.warning("保存微软账户失败: %s", exc)
        if done_cb is not None:
            done_cb("", "save_failed")
        return {"ok": False, "error": "save_failed"}
    if done_cb is not None:
        done_cb("", "")
    return {"ok": True, "account": account}


def replace_account(old_id: str, new_id: str) -> bool:
    """重新登录后若生成了新条目，把旧条目的选中关系与启动方式转移过去并移除旧条目。"""
    _ensure_migrated()
    with _LOCK:
        state = _load_state()
        old = _find_raw(state, old_id)
        new = _find_raw(state, new_id)
        if old is None or new is None:
            return False
        was_selected = state.get("selected") == old_id
        if old.get("addedAt") and not new.get("addedAt"):
            new["addedAt"] = old["addedAt"]
        state["accounts"] = [row for row in state["accounts"] if row.get("id") != old_id]
        if was_selected or not state.get("selected"):
            state["selected"] = new_id
        return _save_state(state)


# ─── 旧单账户接口兼容（msauth 委托到这里）────────────────────


def save_legacy_credentials(access_token: str, refresh_token: str = "") -> bool:
    if not access_token:
        return False
    try:
        _ensure_migrated()
        with _LOCK:
            state = _load_state()
            target = _selected_raw(state)
            if target is None:
                # 旧 API 没有 xuid 信息；追加一个可被后续迁移/删除的账户条目
                target = _normalize_account({"id": uuid.uuid4().hex, "gamertag": "微软账户", "addedAt": _now_iso()})
                state["accounts"].append(target)
                if not state.get("selected"):
                    state["selected"] = target["id"]
            target["tokens"] = _normalize_tokens(
                {"access_token": access_token, "refresh_token": refresh_token}, expires_at=int(time.time()) + 3600
            )
            target["needsRelogin"] = False
            saved = _save_state(state)
            if not saved:
                return False
            from launcher.bedrock import msauth

            return bool(msauth._write_legacy_cache(access_token, refresh_token, saved_at=int(time.time())))
    except Exception as exc:  # noqa: BLE001
        logger.warning("保存旧版微软账户凭证失败: %s", exc)
        return False


def legacy_get_cached_token(status_cb: Optional[Callable[[str], None]] = None) -> str:
    if not _ensure_migrated():
        # 旧缓存无法迁移/无有效凭证，走旧读取路径的兼容返回
        try:
            from launcher.bedrock import msauth

            creds = msauth._legacy_get_cached_token(status_cb=status_cb)
            return str(creds or "")
        except Exception:  # noqa: BLE001
            return ""
    with _LOCK:
        state = _load_state()
        target = _selected_raw(state)
        if target is None:
            return ""
        account_id = target["id"]
        tokens = target.get("tokens") or {}
        refresh = str(tokens.get("refresh_token", "") or "")
        access = str(tokens.get("access_token", "") or "")
    if refresh:
        return refresh_account(account_id, force=True, status_cb=status_cb)
    try:
        expires = int(tokens.get("expires_at", 0) or 0)
    except (TypeError, ValueError):
        expires = 0
    if access and expires > int(time.time()) + 60:
        return access
    return ""


def clear_legacy_credentials() -> None:
    try:
        _ensure_migrated()
        with _LOCK:
            state = _load_state()
            target = _selected_raw(state)
            if target is not None and _store_path().exists():
                state["accounts"] = [row for row in state["accounts"] if row.get("id") != target["id"]]
                if state.get("selected") == target["id"]:
                    state["selected"] = state["accounts"][0]["id"] if state["accounts"] else ""
                _save_state(state)
        legacy = _legacy_path()
        if legacy.exists():
            legacy.unlink()
    except Exception as exc:  # noqa: BLE001
        logger.warning("清除微软账户凭证失败: %s", exc)


__all__ = [
    "ACCOUNTS_FILE_NAME",
    "AccountAuthError",
    "SCHEMA_VERSION",
    "add_account_with_device_code",
    "clear_legacy_credentials",
    "fetch_profile",
    "get_account",
    "get_launch_mode",
    "legacy_get_cached_token",
    "list_accounts",
    "mark_needs_relogin",
    "mark_used",
    "public_view",
    "refresh_account",
    "remove_account",
    "replace_account",
    "save_legacy_credentials",
    "select_account",
    "selected_account",
    "set_launch_mode",
    "set_store_dir",
    "upsert_account",
    "valid_access_token",
]
