"""启动前体检：在点"启动"到真正拉起 JVM 之间做一次廉价自检。

## 为什么需要它

`GameService.launch()` 原先直接把状态推到 `LAUNCHING` 再提交后台任务，缺库、JSON
损坏、没有可用 Java 这些问题要等到 `launch_game` 抛异常或游戏闪退才暴露，用户只看到
"启动失败"。本服务把"确定起不来"的情况提前成一张可操作的检查表。

## 判定口径（重要）

**只有确定的失败才 block**：实例 JSON 缺失 / 损坏、主类缺失、库文件缺太多（>20）、
没有可用 Java、游戏已经在跑。其余一律 warn —— 体检的目的不是拦住能玩的人，
所以界面上永远保留"仍然启动"。

## 成本

全部是 `stat` 与内存里的 JSON 解析，不做哈希。整体有 `deadline_ms`（默认 800ms）
硬上限，超时就返回已完成的项并标 `truncated`；结果缓存 `cache_ttl` 秒（默认 60），
缓存键含 `versions/` 目录 mtime 与 Java 设置，避免连点启动重复扫。

**游戏运行状态每轮都现查**，不进缓存 —— 那是最容易变的一项。
"""
from __future__ import annotations

import copy
import json
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

from logzero import logger

from services.base import Service
from services.errors import InvalidArgument
from version_utils import find_version_json_in, has_mod_loader_from_json

LEVEL_OK = "ok"
LEVEL_WARN = "warn"
LEVEL_BLOCK = "block"

_LEVEL_ORDER = {LEVEL_OK: 0, LEVEL_WARN: 1, LEVEL_BLOCK: 2}

#: 缺多少库文件就从 warn 升级成 block（大量缺失基本等于没装完）。
LIBRARY_BLOCK_THRESHOLD = 20

#: 剩余空间低于这个值给一条警告（不拦，只提示）。
DISK_WARN_BYTES = 1024 ** 3


def _read_json(path: Optional[Path]) -> Optional[Dict[str, Any]]:
    if path is None:
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 - 坏 JSON 也是一种体检结论
        logger.info("读取版本 JSON 失败（%s）: %s", path, e)
        return None
    return data if isinstance(data, dict) else None


def _worse(left: str, right: str) -> str:
    return left if _LEVEL_ORDER.get(left, 0) >= _LEVEL_ORDER.get(right, 0) else right


def _check(check_id: str, level: str, params: Optional[Dict[str, Any]] = None, action: str = "") -> Dict[str, Any]:
    return {"id": check_id, "level": level, "action": action, "params": dict(params or {})}


class PreflightService(Service):
    """启动前体检（上下文属性 `Preflight` 的数据来源）。"""

    name = "preflight"
    label = "启动前体检"

    def __init__(
        self,
        context: Any = None,
        *,
        clock: Optional[Callable[[], float]] = None,
        deadline_ms: int = 800,
        cache_ttl: float = 60.0,
    ) -> None:
        super().__init__(context)
        self._clock = clock or time.monotonic
        self._deadline_s = max(0.05, float(deadline_ms) / 1000.0)
        self._cache_ttl = max(0.0, float(cache_ttl))
        self._cache: Dict[str, Any] = {}

    # ─── 依赖 ───────────────────────────────────────────────

    def _launcher(self) -> Any:
        try:
            return self.try_get("launcher")
        except Exception:  # noqa: BLE001 - 未注册时退化为只读 JSON 检查
            return None

    def _game(self) -> Any:
        try:
            return self.try_get("game")
        except Exception:  # noqa: BLE001
            return None

    def _config_value(self, name: str, default: Any = None) -> Any:
        try:
            return getattr(self.config, name, default)
        except Exception:  # noqa: BLE001 - 脱离上下文时没有 config
            return default

    # ─── 对外 ───────────────────────────────────────────────

    def check(self, version_id: str, *, use_cache: bool = True) -> Dict[str, Any]:
        """体检一个实例，返回界面可直接渲染的报告。

        Raises:
            InvalidArgument: 版本 ID 为空。
        """
        vid = str(version_id or "").strip()
        if not vid:
            raise InvalidArgument("缺少版本 ID")

        started = self._clock()
        ctx = self._build_context(vid)
        key = self._cache_key(ctx)
        cache_hit = False
        cached = self._cache.get(key) if use_cache else None

        if cached is not None and (started - float(cached.get("at", 0.0))) <= self._cache_ttl:
            checks = copy.deepcopy(cached.get("checks") or [])
            truncated = bool(cached.get("truncated"))
            cache_hit = True
        else:
            checks, truncated = self._run_checks(ctx, started)
            if use_cache:
                self._cache = {
                    key: {"at": started, "checks": copy.deepcopy(checks), "truncated": bool(truncated)}
                }

        # 运行状态不进缓存：它随时会变。
        running = self._check_running()
        checks = [item for item in checks if item.get("id") != "game_running"]
        if running is not None:
            checks.append(running)

        counts = {LEVEL_OK: 0, LEVEL_WARN: 0, LEVEL_BLOCK: 0}
        level = LEVEL_OK
        for item in checks:
            item_level = str(item.get("level", LEVEL_OK))
            counts[item_level] = counts.get(item_level, 0) + 1
            level = _worse(level, item_level)

        elapsed_ms = int(max(0.0, self._clock() - started) * 1000)
        return {
            "versionId": vid,
            "level": level,
            "elapsedMs": elapsed_ms,
            "truncated": truncated,
            "cacheHit": cache_hit,
            "checks": checks,
            "counts": counts,
        }

    # ─── 上下文 ─────────────────────────────────────────────

    def _build_context(self, version_id: str) -> Dict[str, Any]:
        launcher = self._launcher()
        mc_dir = None
        if launcher is not None:
            try:
                mc_dir = Path(str(launcher.get_minecraft_dir()))
            except Exception:  # noqa: BLE001 - 核心没就绪时退回配置
                mc_dir = None
        if mc_dir is None:
            configured = self._config_value("minecraft_dir")
            mc_dir = Path(str(configured)) if configured else None

        versions_dir = (mc_dir / "versions") if mc_dir is not None else None
        version_dir = (versions_dir / version_id) if versions_dir is not None else None
        json_path = find_version_json_in(versions_dir, version_id) if versions_dir is not None else None
        data = _read_json(json_path)
        has_loader = False
        if mc_dir is not None:
            try:
                has_loader = bool(has_mod_loader_from_json(version_id, str(mc_dir)))
            except Exception:  # noqa: BLE001 - 判定失败按"没有加载器"处理，最多多一条警告
                has_loader = False

        return {
            "version_id": version_id,
            "launcher": launcher,
            "mc_dir": mc_dir,
            "versions_dir": versions_dir,
            "version_dir": version_dir,
            "json_path": json_path,
            "data": data,
            "has_loader": has_loader,
        }

    def _cache_key(self, ctx: Dict[str, Any]) -> str:
        versions_dir = ctx.get("versions_dir")
        try:
            stamp = int(Path(versions_dir).stat().st_mtime) if versions_dir is not None else 0
        except OSError:
            stamp = 0
        return "|".join(
            [
                str(ctx.get("version_id", "")),
                str(versions_dir or ""),
                str(stamp),
                str(self._config_value("java_mode", "")),
                str(self._config_value("java_custom_path", "")),
            ]
        )

    # ─── 检查项 ─────────────────────────────────────────────

    def _run_checks(self, ctx: Dict[str, Any], started: float) -> Tuple[List[Dict[str, Any]], bool]:
        checks: List[Dict[str, Any]] = []
        truncated = False
        for runner in (
            self._check_version_json,
            self._check_main_class,
            self._check_libraries,
            self._check_assets,
            self._check_java,
            self._check_java_version,
            self._check_disk_space,
            self._check_mods_loader,
        ):
            if self._clock() - started > self._deadline_s:
                #: 超时后不再继续扫，但仍把已经算完的项交出去。
                truncated = True
                break
            try:
                item = runner(ctx)
            except Exception as e:  # noqa: BLE001 - 单项异常降级成警告，绝不拖垮体检
                logger.warning("体检项 %s 失败: %s", getattr(runner, "__name__", "?"), e)
                item = None
            if item is not None:
                checks.append(item)
        return checks, truncated

    def _check_version_json(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        version_dir = ctx.get("version_dir")
        json_path = ctx.get("json_path")
        if ctx.get("mc_dir") is None:
            #: 连游戏目录都定位不到时不做判断：交给启动核心报它自己的错。
            return None
        if version_dir is None or not Path(version_dir).exists():
            return _check(
                "version_json",
                LEVEL_BLOCK,
                {"path": str(version_dir or "")},
                action="repair",
            )
        if json_path is None or ctx.get("data") is None:
            return _check("version_json", LEVEL_BLOCK, {"path": str(json_path or "")}, action="repair")
        inner_id = str((ctx.get("data") or {}).get("id", "") or "")
        if inner_id and inner_id != str(ctx.get("version_id", "")):
            return _check("version_json", LEVEL_WARN, {"inner": inner_id})
        return _check("version_json", LEVEL_OK)

    def _check_main_class(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = ctx.get("data")
        if not data:
            return None
        if not str(data.get("mainClass", "") or ""):
            return _check("main_class", LEVEL_BLOCK, action="repair")
        # 有 inheritsFrom 的实例用父版本的 jar；独立实例且不是加载器时才要求自己的 jar。
        if not data.get("inheritsFrom") and not ctx.get("has_loader"):
            jar = Path(ctx["version_dir"]) / f"{ctx['version_id']}.jar"
            if not jar.exists():
                return _check("main_class", LEVEL_BLOCK, {"jar": jar.name}, action="repair")
        return _check("main_class", LEVEL_OK)

    def _check_libraries(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = ctx.get("data")
        mc_dir = ctx.get("mc_dir")
        if not data or mc_dir is None:
            return None
        libraries_dir = Path(mc_dir) / "libraries"
        missing = 0
        checked = 0
        for lib in data.get("libraries") or []:
            if not isinstance(lib, dict):
                continue
            artifact = ((lib.get("downloads") or {}).get("artifact") or {})
            relative = str(artifact.get("path", "") or "")
            if not relative:
                continue
            checked += 1
            try:
                if not (libraries_dir / relative).exists():
                    missing += 1
            except OSError:
                missing += 1
        if checked and missing:
            level = LEVEL_BLOCK if missing > LIBRARY_BLOCK_THRESHOLD else LEVEL_WARN
            return _check("libraries", level, {"missing": missing, "checked": checked}, action="repair")
        if checked:
            return _check("libraries", LEVEL_OK, {"missing": 0, "checked": checked})
        return None

    def _check_assets(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        data = ctx.get("data")
        mc_dir = ctx.get("mc_dir")
        if not data or mc_dir is None:
            return None
        index_id = str(((data.get("assetIndex") or {}).get("id")) or data.get("assets") or "")
        if not index_id:
            return None
        index_path = Path(mc_dir) / "assets" / "indexes" / f"{index_id}.json"
        if index_path.exists():
            return _check("assets_index", LEVEL_OK, {"index": index_id})
        return _check("assets_index", LEVEL_WARN, {"index": index_id}, action="repair")

    def _check_java(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        launcher = ctx.get("launcher")
        if launcher is None:
            return None
        resolve = getattr(launcher, "resolve_java", None)
        if not callable(resolve):
            #: 不是真实核心（测试替身）时跳过 Java 检查，别把替身当"没有 Java"。
            return None
        try:
            java_path = str(resolve(str(ctx.get("version_id", ""))) or "")
        except Exception as e:  # noqa: BLE001 - 解析失败按"没找到"处理
            logger.warning("解析 Java 失败: %s", e)
            java_path = ""
        if not java_path:
            return _check("java", LEVEL_BLOCK, {"found": ""}, action="change_java")
        if not (os.path.isfile(java_path) or shutil.which(java_path)):
            return _check("java", LEVEL_BLOCK, {"found": java_path}, action="change_java")
        ctx["java_path"] = java_path
        return _check("java", LEVEL_OK, {"found": java_path})

    def _check_java_version(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        launcher = ctx.get("launcher")
        java_path = str(ctx.get("java_path", "") or "")
        data = ctx.get("data") or {}
        if launcher is None or not java_path:
            return None
        major_of = getattr(launcher, "java_major_of", None)
        required_of = getattr(launcher, "required_java_major", None)
        if not callable(major_of) or not callable(required_of):
            return None
        required = 0
        try:
            required = int(((data.get("javaVersion") or {}).get("majorVersion")) or 0)
        except (TypeError, ValueError):
            required = 0
        if required <= 0:
            try:
                required = int(launcher.required_java_major(str(ctx.get("version_id", ""))) or 0)
            except Exception:  # noqa: BLE001
                required = 0
        if required <= 0:
            return None
        actual = None
        try:
            actual = launcher.java_major_of(java_path)
        except Exception:  # noqa: BLE001
            actual = None
        if actual is None:
            return _check("java_version", LEVEL_WARN, {"required": required, "actual": 0}, action="change_java")
        if int(actual) < required:
            return _check(
                "java_version", LEVEL_WARN, {"required": required, "actual": int(actual)}, action="change_java"
            )
        return _check("java_version", LEVEL_OK, {"required": required, "actual": int(actual)})

    def _check_disk_space(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        mc_dir = ctx.get("mc_dir")
        if mc_dir is None or not Path(mc_dir).exists():
            return None
        try:
            import psutil
        except Exception:  # noqa: BLE001 - 没有 psutil 就跳过这一项
            return None
        try:
            free = int(psutil.disk_usage(str(mc_dir)).free)
        except Exception as e:  # noqa: BLE001
            logger.debug("读取磁盘剩余空间失败: %s", e)
            return None
        params = {"freeMb": free // (1024 * 1024)}
        if free < DISK_WARN_BYTES:
            return _check("disk_space", LEVEL_WARN, params)
        return _check("disk_space", LEVEL_OK, params)

    def _check_mods_loader(self, ctx: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        mc_dir = ctx.get("mc_dir")
        version_dir = ctx.get("version_dir")
        if mc_dir is None or version_dir is None:
            return None
        isolated = Path(version_dir) / "mods"
        mods_dir = isolated if isolated.is_dir() else Path(mc_dir) / "mods"
        if not mods_dir.is_dir():
            return None
        try:
            count = len(list(mods_dir.glob("*.jar")))
        except OSError:
            return None
        if count and not ctx.get("has_loader"):
            return _check("mods_loader", LEVEL_WARN, {"count": count})
        return _check("mods_loader", LEVEL_OK, {"count": count})

    def _check_running(self) -> Optional[Dict[str, Any]]:
        game = self._game()
        if game is None:
            return None
        try:
            running = bool(game.game_running)
        except Exception:  # noqa: BLE001 - 探测失败当作"没在跑"
            running = False
        return _check("game_running", LEVEL_BLOCK if running else LEVEL_OK)


__all__ = [
    "PreflightService",
    "LEVEL_BLOCK",
    "LEVEL_OK",
    "LEVEL_WARN",
    "LIBRARY_BLOCK_THRESHOLD",
]
