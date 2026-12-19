"""应用内回收站。

## 它解决什么

删掉一个实例、一个模组或一个基岩版版本，原先是 `shutil.rmtree` 一步到底
（`launcher/core.py` 的 `remove_version`、`services/resource_service.py` 的
`delete_path`），错了没法找回来。本模块把"删除"改造成"搬进回收站"，并提供
列举、恢复、彻底删除、清空与配额清理。

## 存储布局

::

    <base_dir>/trash/
    ├── index.json               # 全量索引（唯一权威，原子替换写入）
    └── <entry-id>/
        ├── meta.json            # 单条元数据（索引损坏时的自愈来源）
        └── payload/
            ├── <原名>           # 被删的东西，保持原始文件名
            └── extras/<n>-<原名>  # 同一删除动作里顺带移走的次要路径（如版本 JSON）

`index.json` 损坏时改名成 `index.json.bad` 留档，然后扫描各条目目录的
`meta.json` 重建；重建不出来的目录保留在磁盘上但不展示（日志里记数量）。

## 线程约定

本模块不 import GUI、不起线程、不碰 Qt，只在被调用的那一层做文件操作。
所有公开方法内部持一把重入锁，**同一时刻只允许一个条目操作**（回收站不是高并发场景）。
耗时与体积相关的方法（`send` / `restore` / `empty` / `auto_purge`）由桥放进
任务队列执行，服务自身不调度。
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from logzero import logger

from services.base import Service
from services.errors import InvalidArgument, NotFound, OperationCancelled
from services.trash_platform import same_volume

#: 条目类型。与调用方写入时用的字符串一一对应，界面按它显示类型标签。
KIND_VERSION = "version"
KIND_RESOURCE = "resource"
KIND_SERVER_RESOURCE = "server_resource"
KIND_BEDROCK = "bedrock"
KIND_WORLD = "world"
KIND_BEDROCK_WORLD = "bedrock_world"
KIND_BEDROCK_PACK = "bedrock_pack"
KINDS: Tuple[str, ...] = (
    KIND_VERSION,
    KIND_RESOURCE,
    KIND_SERVER_RESOURCE,
    KIND_BEDROCK,
    KIND_WORLD,
    KIND_BEDROCK_WORLD,
    KIND_BEDROCK_PACK,
)

#: 索引格式版本（结构不兼容时靠它做迁移；当前只有 1）。
INDEX_VERSION = 1

#: 默认配额与保留期。批次 2 先写死，设置项留到下一批。
DEFAULT_MAX_BYTES = 5 * 1024**3
DEFAULT_MAX_DAYS = 30

#: 多少小时内的条目**永不**自动清理（刚删完就被清掉是最糟的体验）。
KEEP_HOURS = 24

INDEX_NAME = "index.json"
META_NAME = "meta.json"
PAYLOAD_NAME = "payload"
EXTRAS_NAME = "extras"


# ─── 小工具 ────────────────────────────────────────────────────


def format_size(size: int) -> str:
    """人读体积（与界面其余地方口径一致：1 位小数 + 单位）。"""
    value = float(max(0, int(size or 0)))
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if value < 1024.0 or unit == "TB":
            if unit == "B":
                return f"{int(value)} {unit}"
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} TB"


def _now() -> datetime:
    return datetime.now().astimezone()


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _parse_iso(text: Any) -> Optional[datetime]:
    value = str(text or "").strip()
    if not value:
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def _path_size(path: Path) -> int:
    """目录 / 文件的字节数；读不到的条目按 0 计，绝不因为一个坏文件让整个删除失败。"""
    total = 0
    try:
        if path.is_file():
            return int(path.stat().st_size)
        for base, dirs, files in os.walk(str(path)):
            for name in files:
                try:
                    total += int(os.stat(os.path.join(base, name)).st_size)
                except OSError:
                    continue
            dirs[:] = [d for d in dirs if not os.path.islink(os.path.join(base, d))]
    except OSError:
        return total
    return total


def _remove_path(path: Path) -> None:
    """删除文件或目录（不存在时什么也不做）。"""
    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(str(path))
        elif path.exists() or path.is_symlink():
            path.unlink()
    except FileNotFoundError:
        return


def _copy_with_progress(src: Path, dest: Path, on_progress: Optional[Any] = None) -> None:
    """跨盘搬移时的"复制 + 报告进度"；进度回调异常不影响复制。"""
    dest.parent.mkdir(parents=True, exist_ok=True)
    if src.is_dir():
        total = _path_size(src)
        done = 0
        for base, _dirs, files in os.walk(str(src)):
            base_path = Path(base)
            relative = base_path.relative_to(src)
            (dest / relative).mkdir(parents=True, exist_ok=True)
            for name in files:
                item = base_path / name
                try:
                    size = int(item.stat().st_size)
                except OSError:
                    size = 0
                shutil.copy2(str(item), str(dest / relative / name))
                done += size
                if on_progress is not None:
                    try:
                        on_progress(done, total)
                    except Exception:  # noqa: BLE001 - 进度回调坏了不能打断搬移
                        pass
        return
    shutil.copy2(str(src), str(dest))
    if on_progress is not None:
        try:
            on_progress(1, 1)
        except Exception:  # noqa: BLE001
            pass


def _move_path(src: Path, dest: Path, on_progress: Optional[Any] = None) -> None:
    """把 src 搬到 dest：同盘用 rename（瞬时），跨盘退化成复制 + 删除并报告进度。"""
    if same_volume(src, dest.parent):
        shutil.move(str(src), str(dest))
        return
    _copy_with_progress(src, dest, on_progress)
    _remove_path(src)


def _unique_target(path: Path) -> Path:
    """同名时生成 `<名字> (恢复 N)`：先试一次 `(恢复)`，再 `(恢复 2)` 递增。"""
    if not path.exists():
        return path
    parent, name = path.parent, path.name
    candidate = parent / f"{name} (恢复)"
    index = 2
    while candidate.exists():
        candidate = parent / f"{name} (恢复 {index})"
        index += 1
        if index > 999:
            candidate = parent / f"{name} (恢复 {uuid.uuid4().hex[:6]})"
            break
    return candidate


class TrashService(Service):
    """回收站服务（上下文属性 `Trash` 的数据来源）。"""

    name = "trash"
    label = "回收站"

    def __init__(
        self,
        context: Any = None,
        *,
        root: Optional[Path] = None,
        max_bytes: int = DEFAULT_MAX_BYTES,
        max_days: int = DEFAULT_MAX_DAYS,
    ) -> None:
        super().__init__(context)
        self._root_override = Path(root) if root is not None else None
        self._max_bytes = int(max_bytes)
        self._max_days = int(max_days)
        self._lock = threading.RLock()
        self._index_cache: Optional[Dict[str, Any]] = None
        self._last_gc: Dict[str, int] = {"expired": 0, "quota": 0, "freed": 0}

    # ─── 目录 / 可用性 ──────────────────────────────────────

    def _base_dir(self) -> Optional[Path]:
        try:
            config = self.config
        except Exception:  # noqa: BLE001 - 脱离上下文单独实例化时没有 config
            return None
        base = getattr(config, "base_dir", None) if config is not None else None
        return Path(base) if base else None

    @property
    def available(self) -> bool:
        """有没有地方放回收站（测试 / 探针里 config 为 None 时是 False）。"""
        return self._root_override is not None or self._base_dir() is not None

    @property
    def root(self) -> Path:
        if self._root_override is not None:
            return self._root_override
        base = self._base_dir()
        if base is None:
            raise InvalidArgument("回收站不可用", detail="配置缺少 base_dir")
        return base / "trash"

    @property
    def root_path(self) -> str:
        try:
            return str(self.root)
        except InvalidArgument:
            return ""

    @property
    def max_bytes(self) -> int:
        return self._max_bytes

    @property
    def max_days(self) -> int:
        return self._max_days

    # ─── 生命周期 ───────────────────────────────────────────

    def start(self) -> None:
        """只做"预热"：根目录不存在就什么都不做，绝不因为启动就创建目录。"""
        super().start()
        if not self.available:
            logger.info("回收站不可用（配置缺少 base_dir）")
            return
        try:
            if self.root.exists():
                self._load_index()
        except Exception as e:  # noqa: BLE001 - 索引坏了不能拖垮启动
            logger.warning("预热回收站索引失败: %s", e)

    # ─── 对外 API ───────────────────────────────────────────

    def send(
        self, path: Any, kind: str, *, name: str = "", extra: Sequence[Any] = (), on_progress: Optional[Any] = None
    ) -> Dict[str, Any]:
        """把一个文件 / 目录（及若干次要路径）移入回收站，返回条目元数据。

        Raises:
            InvalidArgument: 路径不存在、类型非法、或回收站不可用。
        """
        source = Path(path)
        if kind not in KINDS:
            raise InvalidArgument(f"未知的回收站类型: {kind}")
        if not source.exists():
            raise InvalidArgument("要删除的路径不存在", detail=str(source))
        if not self.available:
            raise InvalidArgument("回收站不可用", detail="配置缺少 base_dir")

        with self._lock:
            root = self._ensure_root()
            entry_id = self._new_id()
            entry_dir = root / entry_id
            payload = entry_dir / PAYLOAD_NAME
            payload.mkdir(parents=True, exist_ok=True)

            payload_name = source.name or f"{kind}-{entry_id}"
            moved: List[Tuple[Path, Path]] = []
            try:
                target = payload / payload_name
                _move_path(source, target, on_progress)
                moved.append((target, source))

                extras: List[Dict[str, str]] = []
                for order, item in enumerate(extra):
                    item_path = Path(item)
                    if not item_path.exists():
                        continue
                    extra_dir = payload / EXTRAS_NAME
                    extra_dir.mkdir(exist_ok=True)
                    extra_name = f"{order}-{item_path.name}"
                    extra_target = extra_dir / extra_name
                    _move_path(item_path, extra_target, on_progress)
                    moved.append((extra_target, item_path))
                    extras.append({"origin": str(item_path), "path": f"{EXTRAS_NAME}/{extra_name}"})

                entry = {
                    "id": entry_id,
                    "kind": kind,
                    "name": str(name or payload_name),
                    "originPath": str(source),
                    "payloadName": payload_name,
                    "extras": extras,
                    "bytes": _path_size(payload),
                    "deletedAt": _iso(_now()),
                    "expiresAt": _iso(_now() + timedelta(days=self._max_days)),
                    "state": "ready",
                }
                self._write_meta(entry_dir, entry)
                index = self._load_index()
                index["entries"].insert(0, entry)
                self._save_index(index)
                logger.info("已移入回收站: %s (%s, %s)", entry["name"], kind, format_size(entry["bytes"]))
                return dict(entry)
            except Exception as e:
                logger.error("移入回收站失败（回滚）: %s", e)
                for moved_path, origin in reversed(moved):
                    try:
                        shutil.move(str(moved_path), str(origin))
                    except Exception as rollback_error:  # noqa: BLE001
                        logger.error("回滚失败，内容留在 %s: %s", moved_path, rollback_error)
                shutil.rmtree(str(entry_dir), ignore_errors=True)
                raise

    def send_many(
        self, paths: Sequence[Any], kind: str, *, name: str = "", on_progress: Optional[Any] = None
    ) -> Dict[str, Any]:
        """第一个路径是主条目，其余作为 `extra` 一起搬走（实例目录 + 版本 JSON）。"""
        items = [Path(p) for p in paths if p is not None]
        if not items:
            raise InvalidArgument("没有要移入回收站的内容")
        return self.send(items[0], kind, name=name, extra=items[1:], on_progress=on_progress)

    def entries(self) -> List[Dict[str, Any]]:
        """回收站条目（新的在前）；磁盘上已经不存在的条目会被跳过。"""
        with self._lock:
            index = self._load_index()
            rows: List[Dict[str, Any]] = []
            now = _now()
            for entry in index.get("entries", []):
                entry_id = str(entry.get("id", ""))
                if not entry_id:
                    continue
                entry_dir = self.root / entry_id
                if not entry_dir.exists():
                    continue
                expires = _parse_iso(entry.get("expiresAt"))
                if expires is None:
                    #: 旧条目 / 手工改坏的索引没有 expiresAt：按"删除时间 + 保留期"补算，
                    #: 让界面永远拿到一个数字，而不是 null。
                    deleted = _parse_iso(entry.get("deletedAt"))
                    if deleted is not None:
                        expires = deleted + timedelta(days=self._max_days)
                days_left = 0 if expires is None else max(0, int((expires - now).total_seconds() // 86400))
                rows.append(
                    {
                        "id": entry_id,
                        "kind": str(entry.get("kind", "")),
                        "name": str(entry.get("name", "")),
                        "originPath": str(entry.get("originPath", "")),
                        "bytes": int(entry.get("bytes", 0) or 0),
                        "sizeText": format_size(int(entry.get("bytes", 0) or 0)),
                        "deletedAt": str(entry.get("deletedAt", "")),
                        "expiresAt": str(entry.get("expiresAt", "")),
                        "daysLeft": days_left,
                    }
                )
            rows.sort(key=lambda row: str(row.get("deletedAt", "")), reverse=True)
            return rows

    def restore(self, entry_id: str, *, mode: str = "rename", on_progress: Optional[Any] = None) -> Dict[str, Any]:
        """把条目搬回原位置。

        Args:
            entry_id: 条目 id。
            mode: `rename`（默认，同名时自动改名）/ `overwrite`（覆盖原位置）/
                `cancel`（抛 OperationCancelled，供界面"取消"按钮复用）。

        Raises:
            NotFound: 条目不存在。
            OperationCancelled: `mode == "cancel"`。
            InvalidArgument: `mode` 非法。
        """
        if mode not in ("rename", "overwrite", "cancel"):
            raise InvalidArgument(f"未知的恢复方式: {mode}")
        if mode == "cancel":
            raise OperationCancelled()

        with self._lock:
            index, entry = self._find(entry_id)
            if entry is None:
                raise NotFound("回收站里没有这条记录", detail=entry_id)
            entry_dir = self.root / entry_id
            payload = entry_dir / PAYLOAD_NAME
            payload_name = str(entry.get("payloadName") or Path(str(entry.get("originPath", ""))).name)
            source = payload / payload_name
            origin = Path(str(entry.get("originPath", "")))
            if not source.exists():
                raise NotFound("回收站里的内容已丢失", detail=str(source))

            target = origin
            if mode == "overwrite":
                _remove_path(target)
            elif target.exists():
                target = _unique_target(target)

            target.parent.mkdir(parents=True, exist_ok=True)
            _move_path(source, target, on_progress)

            restored: List[str] = [str(target)]
            for extra in entry.get("extras", []) or []:
                extra_source = payload / str(extra.get("path", ""))
                extra_origin = Path(str(extra.get("origin", "")))
                if not extra_source.exists() or not str(extra_origin):
                    continue
                if mode == "overwrite":
                    _remove_path(extra_origin)
                extra_origin.parent.mkdir(parents=True, exist_ok=True)
                _move_path(extra_source, extra_origin, on_progress)
                restored.append(str(extra_origin))

            shutil.rmtree(str(entry_dir), ignore_errors=True)
            remaining = [item for item in index.get("entries", []) if str(item.get("id")) != entry_id]
            index["entries"] = remaining
            self._save_index(index)
            logger.info("已从回收站恢复: %s → %s", entry.get("name", ""), target)
            return {"id": entry_id, "path": str(target), "paths": restored, "mode": mode}

    def purge(self, entry_id: str) -> bool:
        """彻底删除一条（不进系统回收站，直接删）。"""
        with self._lock:
            index, entry = self._find(entry_id)
            if entry is None:
                return False
            shutil.rmtree(str(self.root / entry_id), ignore_errors=True)
            index["entries"] = [item for item in index.get("entries", []) if str(item.get("id")) != entry_id]
            self._save_index(index)
            logger.info("回收站条目已彻底删除: %s", entry.get("name", ""))
            return True

    def empty(self) -> int:
        """清空回收站，返回删掉的条目数。"""
        with self._lock:
            index = self._load_index()
            count = 0
            for entry in list(index.get("entries", [])):
                entry_id = str(entry.get("id", ""))
                if not entry_id:
                    continue
                shutil.rmtree(str(self.root / entry_id), ignore_errors=True)
                count += 1
            index["entries"] = []
            self._save_index(index)
            # 索引外的孤儿目录（例如重建失败过）也一并清掉，避免"清空了却还占地方"。
            if self.root.exists():
                for child in self.root.iterdir():
                    if child.is_dir() and child.name != EXTRAS_NAME:
                        shutil.rmtree(str(child), ignore_errors=True)
            logger.info("回收站已清空（%d 条）", count)
            return count

    def stats(self) -> Dict[str, Any]:
        """条目数 / 占用 / 最早条目（界面与设置分区都用它）。"""
        rows = self.entries()
        total = sum(int(row.get("bytes", 0) or 0) for row in rows)
        oldest = rows[-1]["deletedAt"] if rows else ""
        return {
            "count": len(rows),
            "bytes": total,
            "sizeText": format_size(total),
            "oldestAt": oldest,
            "maxBytes": self._max_bytes,
            "maxSizeText": format_size(self._max_bytes),
            "maxDays": self._max_days,
            "available": self.available,
            "rootPath": self.root_path,
        }

    def target_of(self, entry_id: str) -> Dict[str, Any]:
        """恢复前查一下目标位置是否已有东西（界面据此决定是否弹"三选"）。"""
        with self._lock:
            _index, entry = self._find(entry_id)
            if entry is None:
                raise NotFound("回收站里没有这条记录", detail=entry_id)
            origin = Path(str(entry.get("originPath", "")))
            return {"id": entry_id, "target": str(origin), "exists": origin.exists()}

    def auto_purge(self) -> Dict[str, int]:
        """过期清理 + 配额清理；返回 `{"expired", "quota", "freed"}`。

        - 先删超过保留期的条目；
        - 再按最旧优先删到配额以内；
        - `KEEP_HOURS` 小时内删掉的条目**不动**，避免"刚删就被清".
        """
        result = {"expired": 0, "quota": 0, "freed": 0}
        if not self.available:
            return result
        with self._lock:
            if not self.root.exists():
                return result
            index = self._load_index()
            now = _now()
            keep: List[Dict[str, Any]] = []
            for entry in index.get("entries", []):
                expires = _parse_iso(entry.get("expiresAt"))
                recent = self._is_recent(entry, now)
                if expires is not None and expires < now and not recent:
                    shutil.rmtree(str(self.root / str(entry.get("id", ""))), ignore_errors=True)
                    result["expired"] += 1
                    result["freed"] += int(entry.get("bytes", 0) or 0)
                else:
                    keep.append(entry)
            index["entries"] = keep

            total = sum(int(item.get("bytes", 0) or 0) for item in keep)
            while total > self._max_bytes and keep:
                victims = [item for item in keep if not self._is_recent(item, now)]
                if not victims:
                    break
                victim = min(victims, key=lambda item: str(item.get("deletedAt", "")))
                keep.remove(victim)
                shutil.rmtree(str(self.root / str(victim.get("id", ""))), ignore_errors=True)
                removed = int(victim.get("bytes", 0) or 0)
                total -= removed
                result["quota"] += 1
                result["freed"] += removed

            index["entries"] = keep
            self._save_index(index)
            self._last_gc = dict(result)
            if result["expired"] or result["quota"]:
                logger.info(
                    "回收站自动清理：过期 %d 条、超额 %d 条，释放 %s",
                    result["expired"],
                    result["quota"],
                    format_size(result["freed"]),
                )
            return result

    # ─── 内部：索引 ─────────────────────────────────────────

    def _ensure_root(self) -> Path:
        root = self.root
        root.mkdir(parents=True, exist_ok=True)
        index_path = root / INDEX_NAME
        if not index_path.exists():
            self._save_index({"version": INDEX_VERSION, "entries": []})
        return root

    def _find(self, entry_id: str) -> Tuple[Dict[str, Any], Optional[Dict[str, Any]]]:
        index = self._load_index()
        for entry in index.get("entries", []):
            if str(entry.get("id", "")) == str(entry_id):
                return index, entry
        return index, None

    def _load_index(self) -> Dict[str, Any]:
        if not self.available:
            return {"version": INDEX_VERSION, "entries": []}
        if self._index_cache is not None:
            return self._index_cache
        root = self.root
        path = root / INDEX_NAME
        if not path.exists():
            index = self._rebuild_index() if root.exists() else {"version": INDEX_VERSION, "entries": []}
            self._index_cache = index
            return index
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
                raise ValueError("索引结构不合法")
            data.setdefault("version", INDEX_VERSION)
            self._index_cache = data
            return data
        except Exception as e:  # noqa: BLE001 - 坏了就自愈，不能把回收站整个废掉
            logger.warning("回收站索引损坏（%s），改用 meta.json 重建", e)
            self._quarantine_index(path)
            index = self._rebuild_index()
            self._index_cache = index
            return index

    def _quarantine_index(self, path: Path) -> None:
        try:
            if path.exists():
                path.replace(path.with_suffix(".json.bad"))
        except OSError as e:
            logger.warning("备份损坏索引失败: %s", e)

    def _rebuild_index(self) -> Dict[str, Any]:
        entries: List[Dict[str, Any]] = []
        skipped = 0
        root = self.root
        if root.exists():
            for child in sorted(root.iterdir()):
                if not child.is_dir() or child.name in (EXTRAS_NAME,):
                    continue
                meta_path = child / META_NAME
                try:
                    entry = json.loads(meta_path.read_text(encoding="utf-8"))
                except Exception:  # noqa: BLE001 - 认不出的目录不展示，也不删
                    skipped += 1
                    continue
                if isinstance(entry, dict) and entry.get("id"):
                    entries.append(entry)
                else:
                    skipped += 1
        if skipped:
            logger.warning("回收站里有 %d 个目录重建不出记录（保留原样，不展示）", skipped)
        entries.sort(key=lambda item: str(item.get("deletedAt", "")), reverse=True)
        index = {"version": INDEX_VERSION, "entries": entries}
        try:
            self._save_index(index)
        except Exception as e:  # noqa: BLE001 - 重建后写不回去只影响下次，不影响本次
            logger.warning("重建的索引写盘失败: %s", e)
        return index

    def _save_index(self, index: Dict[str, Any]) -> None:
        root = self.root
        root.mkdir(parents=True, exist_ok=True)
        path = root / INDEX_NAME
        temp = root / f"{INDEX_NAME}.tmp"
        text = json.dumps(index, ensure_ascii=False, indent=2)
        temp.write_text(text, encoding="utf-8")
        os.replace(str(temp), str(path))
        self._index_cache = index

    def _write_meta(self, entry_dir: Path, entry: Dict[str, Any]) -> None:
        (entry_dir / META_NAME).write_text(json.dumps(entry, ensure_ascii=False, indent=2), encoding="utf-8")

    def _new_id(self) -> str:
        root = self.root
        while True:
            candidate = f"{datetime.now().strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
            if not (root / candidate).exists():
                return candidate

    @staticmethod
    def _is_recent(entry: Dict[str, Any], now: datetime) -> bool:
        deleted = _parse_iso(entry.get("deletedAt"))
        if deleted is None:
            return False
        return (now - deleted) < timedelta(hours=KEEP_HOURS)


__all__ = [
    "TrashService",
    "KIND_VERSION",
    "KIND_RESOURCE",
    "KIND_SERVER_RESOURCE",
    "KIND_BEDROCK",
    "KIND_WORLD",
    "KINDS",
    "DEFAULT_MAX_BYTES",
    "DEFAULT_MAX_DAYS",
    "format_size",
]
