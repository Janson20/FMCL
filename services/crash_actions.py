"""崩溃后的"下一步"动作（纯函数：不碰 Qt、不弹窗、不起线程）。

## 它解决什么

崩溃弹窗原先只有"打开文件 / 导出 / 上传 / AI 分析"这些**看**的出口，诊断结论里的
`advice` 是一段文字，用户读完还要自己去设置里找 Java、自己去 `mods` 里翻最近装的模组。
本模块把高频修复动作变成可执行项，供桥分派：

| 动作 | 行为 | 可撤销 |
| --- | --- | --- |
| `disable_recent_mods` | 把 `mods/` 下最近 24 小时新增的 `*.jar` 改名成 `*.jar.disabled` | 是（再点一次即恢复） |
| `retry_launch` | 用同一实例重新启动（跳过启动前体检） | 不适用 |
| `open_instance_folder` | 打开实例目录 `versions/<id>/` | 不适用 |
| `change_java` | 跳转「设置 → Java」 | 不适用 |
| `open_verify` | 触发该实例的文件校验并跳转版本详情 | 不适用 |

动作与崩溃原因的对应关系写在 `services/crash_causes.py` 的 `CAUSES` 表里
（每个原因带一组 `actions`），本模块只负责"去重取前三个"与"真的去做"。
"""
from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence

logger = logging.getLogger("services.crash_actions")

DISABLE_RECENT_MODS = "disable_recent_mods"
RETRY_LAUNCH = "retry_launch"
OPEN_INSTANCE_FOLDER = "open_instance_folder"
CHANGE_JAVA = "change_java"
OPEN_VERIFY = "open_verify"

#: 动作元数据：`label_key` 由界面翻译，`requires` 说明这个动作需要什么上下文。
ACTIONS: Dict[str, Dict[str, str]] = {
    DISABLE_RECENT_MODS: {"label_key": "crash_action_disable_recent_mods", "requires": "mods"},
    RETRY_LAUNCH: {"label_key": "crash_action_retry_launch", "requires": "instance"},
    OPEN_INSTANCE_FOLDER: {"label_key": "crash_action_open_instance", "requires": "instance"},
    CHANGE_JAVA: {"label_key": "crash_action_change_java", "requires": ""},
    OPEN_VERIFY: {"label_key": "crash_action_open_verify", "requires": "instance"},
}

#: 一次最多给三个动作：超过三个按钮的弹窗没人会读。
MAX_ACTIONS = 3

#: 新增模组的判定窗口（小时）。
RECENT_MOD_HOURS = 24


def plan(diagnoses: Sequence[Dict[str, Any]], *, limit: int = MAX_ACTIONS) -> List[str]:
    """按诊断顺序收集动作 id：去重、保序、最多 `limit` 个。"""
    out: List[str] = []
    for item in diagnoses or []:
        for action in item.get("actions") or []:
            value = str(action or "").strip()
            if value and value in ACTIONS and value not in out:
                out.append(value)
                if len(out) >= limit:
                    return out
    return out


def describe(action_ids: Sequence[str]) -> List[Dict[str, str]]:
    """把动作 id 变成界面能直接渲染的 `[{id, labelKey}]`。"""
    rows: List[Dict[str, str]] = []
    for action in action_ids or []:
        meta = ACTIONS.get(str(action))
        if meta is None:
            continue
        rows.append({"id": str(action), "labelKey": meta["label_key"]})
    return rows


def recent_mods(mods_dir: Any, *, hours: int = RECENT_MOD_HOURS, now: Optional[float] = None) -> List[Path]:
    """列出 `mods_dir` 下最近 `hours` 小时内新增 / 修改的 jar（不含已禁用项）。"""
    folder = Path(str(mods_dir or ""))
    if not folder.is_dir():
        return []
    cutoff = (now if now is not None else time.time()) - max(1, int(hours)) * 3600
    rows: List[Path] = []
    for item in sorted(folder.glob("*.jar")):
        try:
            if item.stat().st_mtime >= cutoff:
                rows.append(item)
        except OSError:
            continue
    return rows


def disable_recent_mods(
    mods_dir: Any, *, hours: int = RECENT_MOD_HOURS, now: Optional[float] = None
) -> List[str]:
    """禁用最近新增的模组，返回操作后的文件名列表（失败的不在列表里）。

    启用 / 禁用只走 `resource_service.toggle_mod` 这一份约定（`.disabled` 后缀），
    本模块不重复实现改名逻辑。
    """
    from services.resource_service import toggle_mod

    done: List[str] = []
    for item in recent_mods(mods_dir, hours=hours, now=now):
        try:
            # `toggle_mod(path, is_disabled)` 的第二个参数是"当前是否已禁用"：
            # 传 False 才是"去禁用"（见 resource_service.toggle_mod 的约定）。
            done.append(str(toggle_mod(item, False)))
        except Exception as e:  # noqa: BLE001 - 单个文件失败不打断整批
            logger.warning("禁用最近模组失败（%s）: %s", item, e)
    return done


__all__ = [
    "ACTIONS",
    "CHANGE_JAVA",
    "DISABLE_RECENT_MODS",
    "MAX_ACTIONS",
    "OPEN_INSTANCE_FOLDER",
    "OPEN_VERIFY",
    "RECENT_MOD_HOURS",
    "RETRY_LAUNCH",
    "describe",
    "disable_recent_mods",
    "plan",
    "recent_mods",
]
