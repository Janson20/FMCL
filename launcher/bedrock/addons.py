"""基岩版附加包 —— 扫描、类型判定、导入计划与安装（.mcpack / .mcaddon / .mctemplate）。

包类型只看 ``manifest.json`` 的 ``modules[].type``，顺序与 BedrockBoot 的
``ResourcePackAnalysis.GetPackType`` 对齐：resources -> 资源包，data/script -> 行为包，
skin_pack/skin -> 皮肤包，world_template/template -> 世界模板。安装目录按规范化 UUID 小写命名；
导入先完整解压到同一数据根下的暂存目录并校验，再移动落位；重复 UUID 默认跳过，
只有调用方明确传入 ``replace_uuids`` 才通过 ``replace_hook`` 移走旧包后替换。
"""

from __future__ import annotations

import io
import json
import os
import secrets
import shutil
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Sequence, Tuple
from zipfile import ZipFile

from logzero import logger

from launcher.bedrock import safezip, worlds
from launcher.bedrock.data import ContentPaths

KINDS: Tuple[str, ...] = ("resource", "behavior", "skin", "template")
KIND_DIRS = {
    "resource": "resource_packs",
    "behavior": "behavior_packs",
    "skin": "skin_packs",
    "template": "world_templates",
}
PACK_EXTENSIONS = (".mcpack", ".mcaddon")
WORLD_EXTENSIONS = (".mcworld",)
TEMPLATE_EXTENSIONS = (".mctemplate",)
SUPPORTED_EXTENSIONS = PACK_EXTENSIONS + WORLD_EXTENSIONS + TEMPLATE_EXTENSIONS
ICON_MAX_BYTES = 2 * 1024 * 1024
MANIFEST_MAX_BYTES = 2 * 1024 * 1024


class ManifestError(ValueError):
    """manifest.json 缺失必需字段或类型无法识别。"""


def normalize_version(value: Any) -> List[int]:
    """把版本号归一成整数列表：接受列表、整数与 ``1.2.3`` / ``1,2,3`` 字符串。"""
    if isinstance(value, list):
        return [int(item) for item in value if isinstance(item, int) and not isinstance(item, bool)]
    if isinstance(value, int) and not isinstance(value, bool):
        return [value]
    if isinstance(value, str):
        result: List[int] = []
        for part in value.replace(",", ".").split("."):
            text = part.strip()
            if text.isdigit():
                result.append(int(text))
        return result
    return []


def _version_text(version: Sequence[int]) -> str:
    return ".".join(str(item) for item in version)


def _kind_from_modules(modules: Any) -> str:
    if not isinstance(modules, list):
        return ""
    types: List[str] = []
    for module in modules:
        if isinstance(module, dict):
            value = module.get("type")
            if isinstance(value, str):
                types.append(value.strip().lower())
    if "resources" in types:
        return "resource"
    if "data" in types or "script" in types:
        return "behavior"
    if "skin_pack" in types or "skin" in types:
        return "skin"
    if "world_template" in types or "template" in types:
        return "template"
    return ""


def parse_manifest_bytes(data: bytes) -> Dict[str, Any]:
    """解析 manifest 字节，返回归一后的字段；缺字段或类型未知抛 ``ManifestError``。"""
    try:
        raw = json.loads(bytes(data).decode("utf-8-sig"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ManifestError(f"invalid json: {exc}") from exc
    if not isinstance(raw, dict):
        raise ManifestError("manifest is not an object")
    header = raw.get("header")
    if not isinstance(header, dict):
        raise ManifestError("missing header")
    uuid = header.get("uuid")
    if not isinstance(uuid, str) or not uuid.strip():
        raise ManifestError("missing header.uuid")
    version = normalize_version(header.get("version"))
    if not version:
        raise ManifestError("missing header.version")
    modules = raw.get("modules")
    if not isinstance(modules, list) or not modules:
        raise ManifestError("missing modules")
    kind = _kind_from_modules(modules)
    if not kind:
        raise ManifestError("unknown module type")
    name = header.get("name")
    description = header.get("description")
    return {
        "kind": kind,
        "name": name.strip() if isinstance(name, str) and name.strip() else "",
        "description": description if isinstance(description, str) else "",
        "uuid": uuid.strip(),
        "version": version,
        "minEngineVersion": normalize_version(header.get("min_engine_version")),
    }


def _read_icon(path: Path) -> Optional[bytes]:
    try:
        if not path.is_file() or path.stat().st_size > ICON_MAX_BYTES:
            return None
        return path.read_bytes()
    except OSError:
        return None


def _entry_from_manifest(manifest_path: Path, top_dir: Path, *, with_icon: bool = True) -> Dict[str, Any]:
    try:
        if manifest_path.stat().st_size > MANIFEST_MAX_BYTES:
            raise ManifestError("manifest too large")
        parsed = parse_manifest_bytes(manifest_path.read_bytes())
    except OSError as exc:
        raise ManifestError(f"unreadable manifest: {exc}") from exc
    pack_root = manifest_path.parent
    entry = dict(parsed)
    entry["name"] = entry["name"] or pack_root.name
    entry["versionText"] = _version_text(entry["version"])
    entry["folder"] = top_dir.name
    entry["folderPath"] = str(top_dir)
    entry["path"] = str(pack_root)
    entry["sizeBytes"] = safezip.directory_size(top_dir)
    entry["iconBytes"] = _read_icon(pack_root / "pack_icon.png") if with_icon else None
    return entry


def _walk_manifests(root: Path, max_depth: int) -> List[Path]:
    """列出 ``root`` 下深度不超过 ``max_depth`` 的 manifest.json（不跟随符号链接）。"""
    result: List[Path] = []
    base = Path(root)
    root_depth = len(base.parts)
    for directory, dirs, files in os.walk(base):
        current = Path(directory)
        depth = len(current.parts) - root_depth
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name != "__MACOSX")
        if depth >= max_depth:
            dirs[:] = []
        for name in sorted(files):
            if name.lower() == "manifest.json":
                result.append(current / name)
    return result


def _pack_manifests_in_dir(pack_dir: Path) -> List[Path]:
    root_manifest = pack_dir / "manifest.json"
    if root_manifest.is_file():
        return [root_manifest]
    return _walk_manifests(pack_dir, 2)


def _kind_dir(paths: ContentPaths, kind: str) -> Path:
    return Path(getattr(paths, KIND_DIRS[kind]))


def scan_installed(paths: ContentPaths, *, with_icons: bool = True) -> Dict[str, Any]:
    """扫描四类目录，返回按类型分组的包与无法解析条目。"""
    result: Dict[str, Any] = {kind: [] for kind in KINDS}
    result["invalid"] = []
    for dir_kind in KINDS:
        root = _kind_dir(paths, dir_kind)
        try:
            children = sorted(root.iterdir(), key=lambda item: item.name.lower())
        except OSError:
            continue
        for child in children:
            if child.name.startswith(".") or not child.is_dir():
                continue
            for manifest in _pack_manifests_in_dir(child):
                try:
                    entry = _entry_from_manifest(manifest, child, with_icon=with_icons)
                except ManifestError as exc:
                    result["invalid"].append(
                        {
                            "folder": child.name,
                            "folderPath": str(child),
                            "path": str(manifest.parent),
                            "error": "invalid_manifest",
                            "detail": str(exc),
                        }
                    )
                    continue
                target_kind = entry["kind"]
                if target_kind in KINDS:
                    result[target_kind].append(entry)
    for kind in KINDS:
        result[kind].sort(key=lambda row: (str(row.get("name", "")).lower(), str(row.get("uuid", "")).lower()))
    return result


def _installed_index(paths: ContentPaths) -> Dict[str, Dict[str, Any]]:
    scanned = scan_installed(paths, with_icons=False)
    index: Dict[str, Dict[str, Any]] = {}
    for kind in KINDS:
        for entry in scanned[kind]:
            index.setdefault(str(entry.get("uuid", "")).lower(), entry)
    return index


def _manifests_from_zip(archive: ZipFile, *, depth: int = 0) -> List[Dict[str, Any]]:
    """从已打开的 ZIP 里读 manifest（含嵌套的 .mcpack 一层），不落盘。"""
    descriptors: List[Dict[str, Any]] = []
    seen: set = set()
    infos = archive.infolist()
    for info in infos:
        if info.is_dir():
            continue
        parts = [part for part in str(info.filename).replace("\\", "/").split("/") if part]
        if not parts or any(part.startswith(".") or part == "__MACOSX" for part in parts):
            continue
        lower = parts[-1].lower()
        if lower == "manifest.json":
            if int(info.file_size or 0) > MANIFEST_MAX_BYTES:
                continue
            try:
                parsed = parse_manifest_bytes(archive.read(info))
            except (ManifestError, KeyError, OSError, RuntimeError):
                continue
            parsed["versionText"] = _version_text(parsed["version"])
            key = (parsed["kind"], parsed["uuid"].lower())
            if key not in seen:
                seen.add(key)
                descriptors.append(parsed)
        elif lower.endswith(".mcpack") and depth < 2:
            if int(info.file_size or 0) > safezip.PACK_MAX_BYTES:
                raise safezip.ArchiveError("too_large", f"nested package too large: {info.filename}")
            try:
                nested_bytes = archive.read(info)
                safezip.inspect_archive(io.BytesIO(nested_bytes), max_total_bytes=safezip.PACK_MAX_BYTES)
                with ZipFile(io.BytesIO(nested_bytes)) as nested:
                    for child in _manifests_from_zip(nested, depth=depth + 1):
                        key = (child["kind"], child["uuid"].lower())
                        if key not in seen:
                            seen.add(key)
                            descriptors.append(child)
            except (safezip.ArchiveError, Exception) as exc:
                if isinstance(exc, safezip.ArchiveError):
                    raise
                continue
    return descriptors


def _duplicates_for(
    descriptors: Iterable[Dict[str, Any]], installed: Dict[str, Dict[str, Any]]
) -> List[Dict[str, Any]]:
    duplicates: List[Dict[str, Any]] = []
    for item in descriptors:
        uuid = str(item.get("uuid", "")).lower()
        if not uuid or uuid not in installed:
            continue
        old = installed[uuid]
        duplicates.append(
            {
                "uuid": item.get("uuid", ""),
                "uuidLower": uuid,
                "kind": item.get("kind", ""),
                "name": item.get("name", ""),
                "versionText": _version_text(item.get("version", [])),
                "installedName": old.get("name", ""),
                "installedVersion": _version_text(old.get("version", [])),
                "installedFolder": old.get("folder", ""),
            }
        )
    return duplicates


def _world_roots_in_zip(archive: ZipFile) -> List[str]:
    roots = set()
    for info in archive.infolist():
        parts = [part for part in str(info.filename).replace("\\", "/").split("/") if part]
        if parts and parts[-1].lower() == "level.dat" and not info.is_dir():
            roots.add("/".join(parts[:-1]))
    return sorted(roots)


def _plan_packs(path: Path) -> Dict[str, Any]:
    try:
        safezip.inspect_archive(path, max_total_bytes=safezip.PACK_MAX_BYTES)
        with ZipFile(path) as archive:
            descriptors = _manifests_from_zip(archive)
    except safezip.ArchiveError as exc:
        return {
            "path": str(path),
            "name": path.name,
            "type": "packs",
            "packs": [],
            "error": exc.code,
            "detail": exc.detail,
        }
    except (OSError, Exception) as exc:
        return {
            "path": str(path),
            "name": path.name,
            "type": "packs",
            "packs": [],
            "error": "invalid_archive",
            "detail": str(exc),
        }
    if not descriptors:
        return {
            "path": str(path),
            "name": path.name,
            "type": "packs",
            "packs": [],
            "error": "invalid_manifest",
            "detail": "no manifest found",
        }
    return {"path": str(path), "name": path.name, "type": "packs", "packs": descriptors, "error": ""}


def _plan_world(path: Path) -> Dict[str, Any]:
    try:
        safezip.inspect_archive(path)
        with ZipFile(path) as archive:
            roots = _world_roots_in_zip(archive)
            names = archive.namelist()
    except safezip.ArchiveError as exc:
        return {
            "path": str(path),
            "name": path.name,
            "type": "world",
            "packs": [],
            "error": exc.code,
            "detail": exc.detail,
        }
    except (OSError, Exception) as exc:
        return {
            "path": str(path),
            "name": path.name,
            "type": "world",
            "packs": [],
            "error": "invalid_archive",
            "detail": str(exc),
        }
    if len(roots) != 1:
        return {"path": str(path), "name": path.name, "type": "world", "packs": [], "error": "world_invalid"}
    root = roots[0]
    prefix = f"{root}/db/" if root else "db/"
    has_db = any(name.startswith(prefix) for name in names)
    if not has_db:
        return {"path": str(path), "name": path.name, "type": "world", "packs": [], "error": "world_incomplete"}
    return {"path": str(path), "name": path.name, "type": "world", "packs": [], "error": ""}


def _plan_template(path: Path) -> Dict[str, Any]:
    base = {"path": str(path), "name": path.name, "type": "template", "packs": []}
    try:
        safezip.inspect_archive(path, max_total_bytes=safezip.PACK_MAX_BYTES)
        with ZipFile(path) as archive:
            descriptors = _manifests_from_zip(archive)
            roots = _world_roots_in_zip(archive)
    except safezip.ArchiveError as exc:
        return {**base, "error": exc.code, "detail": exc.detail}
    except (OSError, Exception) as exc:
        return {**base, "error": "invalid_archive", "detail": str(exc)}
    if descriptors:
        return {**base, "packs": descriptors, "error": ""}
    if roots:
        return {
            **base,
            "packs": [{"kind": "template", "name": path.stem, "uuid": "", "version": [], "versionText": ""}],
            "error": "",
        }
    return {**base, "error": "invalid_manifest", "detail": "no manifest or world found"}


def plan_import(paths: ContentPaths, files: Sequence[Any]) -> Dict[str, Any]:
    """只解析与查重，不落盘。返回每个文件的计划与全部重复项。"""
    installed = _installed_index(paths)
    plans: List[Dict[str, Any]] = []
    duplicates: List[Dict[str, Any]] = []
    for item in files:
        path = Path(str(item))
        ext = path.suffix.lower()
        if not path.is_file():
            plans.append({"path": str(path), "name": path.name, "type": "", "packs": [], "error": "file_missing"})
            continue
        if ext in PACK_EXTENSIONS:
            plan = _plan_packs(path)
        elif ext in WORLD_EXTENSIONS:
            plan = _plan_world(path)
        elif ext in TEMPLATE_EXTENSIONS:
            plan = _plan_template(path)
        else:
            plans.append({"path": str(path), "name": path.name, "type": "", "packs": [], "error": "unsupported_file"})
            continue
        if plan.get("error"):
            plans.append(plan)
            continue
        if plan.get("type") == "world":
            plans.append(plan)
            continue
        found = _duplicates_for(plan.get("packs", []), installed)
        plan["duplicates"] = found
        duplicates.extend(found)
        plans.append(plan)
    return {"files": plans, "duplicates": duplicates}


def _collect_extracted_pack_roots(
    extracted: Path, staging: Path, *, tag: str, cancel: Optional[Callable[[], bool]]
) -> List[Path]:
    """解压目录内所有包根：松散 manifest 目录 + 递归发现并解压的嵌套 .mcpack。"""
    manifests = _walk_manifests(extracted, 3)
    roots: List[Path] = []
    for manifest in manifests:
        roots.append(manifest.parent)
    nested_files: List[Path] = []
    for directory, dirs, files in os.walk(extracted):
        dirs[:] = [name for name in dirs if not name.startswith(".") and name != "__MACOSX"]
        for name in files:
            if name.lower().endswith(".mcpack"):
                nested_files.append(Path(directory) / name)
    for index, nested_file in enumerate(nested_files[:50]):
        if callable(cancel) and cancel():
            raise safezip.ArchiveCancelled()
        nested_target = staging / f"{tag}-nested-{index}"
        try:
            safezip.extract_archive(nested_file, nested_target, max_total_bytes=safezip.PACK_MAX_BYTES, cancel=cancel)
        except safezip.ArchiveError:
            continue
        for manifest in _walk_manifests(nested_target, 2):
            roots.append(manifest.parent)
    unique: List[Path] = []
    seen: set = set()
    for item in roots:
        key = str(item.resolve()) if item.exists() else str(item)
        if key not in seen:
            seen.add(key)
            unique.append(item)
    return unique


def import_files(
    paths: ContentPaths,
    files: Sequence[Any],
    *,
    replace_uuids: Iterable[str] = (),
    replace_hook: Optional[Callable[[Path, Dict[str, Any]], bool]] = None,
    progress: Optional[Callable[[int, int], None]] = None,
    cancel: Optional[Callable[[], bool]] = None,
) -> Dict[str, Any]:
    """安装选中的文件；返回逐条结果（installed / replaced / skipped_duplicate / invalid / failed）。"""
    replace_set = {str(uuid or "").strip().lower() for uuid in (replace_uuids or ()) if str(uuid or "").strip()}
    installed = _installed_index(paths)
    results: List[Dict[str, Any]] = []
    root_parent = Path(paths.worlds).parent
    staging_root = root_parent / f".fmcl-tmp-{secrets.token_hex(6)}"
    try:
        root_parent.mkdir(parents=True, exist_ok=True)
        staging_root.mkdir(parents=True, exist_ok=False)
    except OSError as exc:
        return {
            "ok": False,
            "results": [
                {
                    "status": "failed",
                    "kind": "",
                    "name": "",
                    "uuid": "",
                    "version": [],
                    "error": "permission_denied",
                    "detail": str(exc),
                }
            ],
        }

    def _install_pack(pack_root: Path, top_dir: Path, *, tag: str) -> None:
        try:
            entry = _entry_from_manifest(pack_root / "manifest.json", top_dir, with_icon=False)
        except ManifestError as exc:
            results.append(
                {
                    "status": "invalid",
                    "kind": "",
                    "name": pack_root.name,
                    "uuid": "",
                    "version": [],
                    "error": "invalid_manifest",
                    "detail": str(exc),
                }
            )
            return
        uuid = entry["uuid"]
        uuid_lower = uuid.lower()
        kind = entry["kind"]
        target_dir = _kind_dir(paths, kind)
        target_path = target_dir / uuid_lower
        old = installed.get(uuid_lower)
        replaced = False
        if old is not None or (target_path.exists() and uuid_lower not in replace_set):
            if uuid_lower not in replace_set:
                results.append(
                    {
                        "status": "skipped_duplicate",
                        "kind": kind,
                        "name": entry.get("name", ""),
                        "uuid": uuid,
                        "version": entry["version"],
                        "error": "",
                    }
                )
                return
            old_path = Path(old["folderPath"]) if old is not None else target_path
            if old_path.exists():
                if replace_hook is None:
                    results.append(
                        {
                            "status": "failed",
                            "kind": kind,
                            "name": entry.get("name", ""),
                            "uuid": uuid,
                            "version": entry["version"],
                            "error": "replace_unavailable",
                        }
                    )
                    return
                try:
                    handled = bool(
                        replace_hook(
                            old_path,
                            old
                            or {"uuid": uuid, "name": entry.get("name", ""), "folderPath": str(old_path), "kind": kind},
                        )
                    )
                except Exception as exc:  # noqa: BLE001 - 旧包移走失败不该打挂整批导入
                    logger.warning("移走旧附加包失败 %s: %s", old_path, exc)
                    handled = False
                if not handled or old_path.exists():
                    results.append(
                        {
                            "status": "failed",
                            "kind": kind,
                            "name": entry.get("name", ""),
                            "uuid": uuid,
                            "version": entry["version"],
                            "error": "replace_failed",
                        }
                    )
                    return
                replaced = True
        if target_path.exists():
            results.append(
                {
                    "status": "failed",
                    "kind": kind,
                    "name": entry.get("name", ""),
                    "uuid": uuid,
                    "version": entry["version"],
                    "error": "target_exists",
                }
            )
            return
        try:
            target_dir.mkdir(parents=True, exist_ok=True)
            os.replace(pack_root, target_path)
        except OSError as exc:
            results.append(
                {
                    "status": "failed",
                    "kind": kind,
                    "name": entry.get("name", ""),
                    "uuid": uuid,
                    "version": entry["version"],
                    "error": "permission_denied",
                    "detail": str(exc),
                }
            )
            return
        results.append(
            {
                "status": "replaced" if replaced else "installed",
                "kind": kind,
                "name": entry.get("name", ""),
                "uuid": uuid,
                "version": entry["version"],
                "error": "",
            }
        )

    try:
        for file_index, item in enumerate(files):
            if callable(cancel) and cancel():
                results.append(
                    {"status": "failed", "kind": "", "name": "", "uuid": "", "version": [], "error": "cancelled"}
                )
                break
            path = Path(str(item))
            ext = path.suffix.lower()
            if not path.is_file():
                results.append(
                    {
                        "status": "failed",
                        "kind": "",
                        "name": path.name,
                        "uuid": "",
                        "version": [],
                        "error": "file_missing",
                    }
                )
                continue
            if ext in WORLD_EXTENSIONS:
                outcome = worlds.import_world(paths, path, progress=progress, cancel=cancel)
                if outcome.get("ok"):
                    world = outcome.get("world") or {}
                    results.append(
                        {
                            "status": "installed",
                            "kind": "world",
                            "name": str(world.get("name", path.stem)),
                            "uuid": "",
                            "version": [],
                            "error": "",
                            "id": outcome.get("id", ""),
                        }
                    )
                else:
                    error = str(outcome.get("error", "import_failed"))
                    status = "invalid" if error in ("world_invalid", "world_incomplete", "zip_unsafe") else "failed"
                    results.append(
                        {
                            "status": status,
                            "kind": "world",
                            "name": path.stem,
                            "uuid": "",
                            "version": [],
                            "error": error,
                        }
                    )
                continue
            if ext not in PACK_EXTENSIONS and ext not in TEMPLATE_EXTENSIONS:
                results.append(
                    {
                        "status": "invalid",
                        "kind": "",
                        "name": path.name,
                        "uuid": "",
                        "version": [],
                        "error": "unsupported_file",
                    }
                )
                continue
            stage = staging_root / f"file-{file_index}"
            try:
                safezip.extract_archive(
                    path, stage, max_total_bytes=safezip.PACK_MAX_BYTES, progress=progress, cancel=cancel
                )
            except safezip.ArchiveCancelled:
                results.append(
                    {"status": "failed", "kind": "", "name": path.name, "uuid": "", "version": [], "error": "cancelled"}
                )
                break
            except safezip.ArchiveError as exc:
                status = (
                    "invalid"
                    if exc.code in ("zip_unsafe", "too_large", "too_many_entries", "invalid_archive")
                    else "failed"
                )
                results.append(
                    {"status": status, "kind": "", "name": path.name, "uuid": "", "version": [], "error": exc.code}
                )
                continue
            if ext in TEMPLATE_EXTENSIONS:
                try:
                    pack_roots = _collect_extracted_pack_roots(
                        stage, staging_root, tag=f"file-{file_index}", cancel=cancel
                    )
                except safezip.ArchiveCancelled:
                    results.append(
                        {
                            "status": "failed",
                            "kind": "",
                            "name": path.name,
                            "uuid": "",
                            "version": [],
                            "error": "cancelled",
                        }
                    )
                    break
                if pack_roots:
                    for pack_root in pack_roots:
                        if (pack_root / "manifest.json").is_file():
                            _install_pack(pack_root, pack_root, tag=str(file_index))
                    continue
                world_roots: List[Path] = []
                for base, dirs, names in os.walk(stage):
                    dirs[:] = [name for name in dirs if not name.startswith(".")]
                    if "level.dat" in names:
                        world_roots.append(Path(base))
                        dirs[:] = []
                if len(world_roots) != 1:
                    results.append(
                        {
                            "status": "invalid",
                            "kind": "template",
                            "name": path.stem,
                            "uuid": "",
                            "version": [],
                            "error": "world_invalid",
                        }
                    )
                    continue
                target_dir = _kind_dir(paths, "template")
                target_dir.mkdir(parents=True, exist_ok=True)
                target_path = target_dir / f"template_{secrets.token_hex(6)}"
                try:
                    os.replace(world_roots[0], target_path)
                except OSError as exc:
                    results.append(
                        {
                            "status": "failed",
                            "kind": "template",
                            "name": path.stem,
                            "uuid": "",
                            "version": [],
                            "error": "permission_denied",
                            "detail": str(exc),
                        }
                    )
                    continue
                results.append(
                    {
                        "status": "installed",
                        "kind": "template",
                        "name": path.stem,
                        "uuid": "",
                        "version": [],
                        "error": "",
                    }
                )
                continue
            try:
                pack_roots = _collect_extracted_pack_roots(stage, staging_root, tag=f"file-{file_index}", cancel=cancel)
            except safezip.ArchiveCancelled:
                results.append(
                    {"status": "failed", "kind": "", "name": path.name, "uuid": "", "version": [], "error": "cancelled"}
                )
                break
            if not pack_roots:
                results.append(
                    {
                        "status": "invalid",
                        "kind": "",
                        "name": path.name,
                        "uuid": "",
                        "version": [],
                        "error": "invalid_manifest",
                    }
                )
                continue
            seen_roots: set = set()
            for pack_root in pack_roots:
                manifest = pack_root / "manifest.json"
                if not manifest.is_file():
                    continue
                key = str(pack_root.resolve())
                if key in seen_roots:
                    continue
                seen_roots.add(key)
                _install_pack(pack_root, pack_root, tag=str(file_index))
                if callable(cancel) and cancel():
                    results.append(
                        {
                            "status": "failed",
                            "kind": "",
                            "name": path.name,
                            "uuid": "",
                            "version": [],
                            "error": "cancelled",
                        }
                    )
                    break
    finally:
        if staging_root.exists():
            shutil.rmtree(staging_root, ignore_errors=True)
    ok = not any(str(row.get("status")) in ("failed", "invalid") for row in results)
    return {"ok": ok, "results": results}


__all__ = [
    "ICON_MAX_BYTES",
    "KINDS",
    "KIND_DIRS",
    "ManifestError",
    "SUPPORTED_EXTENSIONS",
    "import_files",
    "normalize_version",
    "parse_manifest_bytes",
    "plan_import",
    "scan_installed",
]
