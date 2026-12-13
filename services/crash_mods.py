"""从崩溃日志里回答两个问题：**是哪个模组**、**缺了什么模组**。

## 参考实现

结论与正则照抄 PCL-CE 的 `PCL.Launcher.Core/Minecraft/CrashAnalysis`（C#），
但按 FMCL 的分层重写：纯函数、不碰 Qt、不做界面文案。

PCL-CE 的做法值得学的三点：

1. **先建 Mod 索引，再谈"是哪个模组"**。崩溃报告里的 Fabric Mod 表、Forge Mod 表、
   Forge debug 的 `valid mod file ... with {...}`、加载器日志里的 `ModID: xxx`、
   以及实例 `mods/` 目录里的 jar 名，五个来源合成一张表。之后所有线索都先查表，
   查不到才把原始线索原样给用户。
2. **证据分级**：加载器明确点名的（`Caught exception from X`、`-- MOD`、
   `ModID: X`）算 confirmed；Mixin 失败按 `from mod X` / `X.mixins.json` 取线索；
   崩溃报告的 `Suspected Mods` 段单独算一类；都拿不到时才做堆栈反查（中等置信度）。
3. **堆栈反查要过滤**：JDK / Minecraft / 加载器 / 常见库的包名前缀必须剔除，
   再取包名前 4 段当关键词，还要过滤 `core` / `util` / `client` 这类通用词，
   否则经常"匹配"到一堆无关模组。

## 输出

`analyze()` 返回普通字典（QML 直读）：

::

    {
      "hasLoader": True,
      "mods": [{"label": "Sodium", "reason": "confirmed", "confidence": "high",
                "detail": "caught exception", "fileName": "sodium.jar"}],
      "missingDependencies": [{"raw": "Mod ID: 'sodium', Requested by: 'x', ...",
                               "modId": "sodium", "requestedBy": "x",
                               "expected": "0.5+", "actual": "[MISSING]"}],
      "incompatible": ["..."],
      "duplicates": ["a.jar"],
      "keywords": ["create", "flywheel"]
    }

`reason` 是稳定标识（`confirmed` / `mixin` / `suspected` / `stack`），
界面按它翻译；`detail` 只用于排查，可以直接展示原始线索。
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple

#: 单个来源最多读这么多字符：崩溃报告偶尔能有几十 MB（大量 Mod 列表），没必要全量扫。
SOURCE_LIMIT = 200_000

#: 这些词出现才认为装了模组加载器（没有加载器就不做"哪个模组"的分析）。
LOADER_HINTS = ("forge", "fabric", "quilt", "liteloader", "neoforge")

#: 堆栈里必然出现、但**不代表**某个模组的包名前缀（PCL-CE 的 IgnoredPrefixes）。
IGNORED_PREFIXES: Tuple[str, ...] = (
    "java",
    "sun",
    "javax",
    "jdk",
    "com.sun",
    "com.mojang",
    "net.minecraft",
    "mojangtricksinteldriversforperformance",
    "net.minecraftforge",
    "cpw.mods",
    "net.fabricmc",
    "org.quiltmc",
    "org.spongepowered",
    "com.mumfrey",
    "org.lwjgl",
    "paulscode.sound",
    "com.google",
    "org.apache",
    "com.electronwill.nightconfig",
    "it.unimi",
    "oolloo",
)

#: 堆栈关键词里要丢掉的通用词（PCL-CE 的 IgnoredWords，按需保留常用项）。
IGNORED_WORDS: Set[str] = {
    "com",
    "org",
    "net",
    "top",
    "dev",
    "gitlab",
    "github",
    "sun",
    "lib",
    "nio",
    "api",
    "asm",
    "reflect",
    "internal",
    "microsoft",
    "mcp",
    "fml",
    "forge",
    "fabricmc",
    "neoforge",
    "neoforged",
    "minecraftforge",
    "minecraft",
    "mojang",
    "mod",
    "mods",
    "modapi",
    "jar",
    "loader",
    "launch",
    "preinit",
    "preload",
    "init",
    "setup",
    "plugin",
    "mixin",
    "mixins",
    "injection",
    "transformer",
    "transformers",
    "spongepowered",
    "game",
    "world",
    "server",
    "client",
    "common",
    "entity",
    "block",
    "item",
    "tile",
    "blockentity",
    "gui",
    "model",
    "render",
    "shader",
    "optifine",
    "config",
    "data",
    "file",
    "read",
    "recipe",
    "content",
    "general",
    "event",
    "events",
    "handler",
    "listeners",
    "assist",
    "override",
    "netty",
    "packet",
    "channel",
    "task",
    "pool",
    "scheduler",
    "systems",
    "system",
    "modules",
    "service",
    "platform",
    "core",
    "main",
    "base",
    "util",
    "impl",
    "done",
    "map",
    "load",
    "machine",
    "dsi",
    "unimi",
    "fastutil",
    "lwjgl",
    "oshi",
    "electronwill",
    "compat",
    "universal",
    "multipart",
}

#: 最多给几条"疑似模组"，太多等于没结论。
MAX_MODS = 6

#: 最多列几条缺失依赖。
MAX_MISSING = 8


# ─── 小工具 ────────────────────────────────────────────────────


def _norm(value: str) -> str:
    """归一化：小写、去掉 `_ - 空格 .jar`（与 PCL-CE 的 _Normalize 同口径）。"""
    text = str(value or "").lower()
    for token in ("_", "-", " ", ".jar"):
        text = text.replace(token, "")
    return text.strip()


def _dedupe(values: Iterable[str]) -> List[str]:
    out: List[str] = []
    seen: Set[str] = set()
    for value in values:
        text = str(value or "").strip()
        key = _norm(text)
        if not text or not key or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out


@dataclass
class CrashMod:
    """一条模组记录（可能只知道其中一部分字段）。"""

    mod_id: str = ""
    display_name: str = ""
    file_name: str = ""
    version: str = ""
    source: str = ""

    @property
    def label(self) -> str:
        return self.display_name or self.file_name or self.mod_id

    def as_dict(self) -> Dict[str, Any]:
        return {
            "label": self.label,
            "modId": self.mod_id,
            "displayName": self.display_name,
            "fileName": self.file_name,
            "version": self.version,
        }


class CrashModIndex:
    """从崩溃材料 + 实例目录里建立"模组名 → 模组"的索引。"""

    def __init__(self) -> None:
        self._mods: List[CrashMod] = []

    @classmethod
    def build(cls, texts: Dict[str, str], mods_dir: Optional[Any] = None) -> "CrashModIndex":
        index = cls()
        crash = str(texts.get("crash_report", "") or "")
        game = str(texts.get("game_log", "") or "")
        debug = str(texts.get("debug_log", "") or "")
        index._read_fabric_table(crash)
        index._read_forge_table(crash)
        index._read_debug_log(debug)
        index._read_loader_messages(game)
        index._read_mod_files(mods_dir)
        return index

    # ── 来源 1：崩溃报告的 Fabric Mod 表 ────────────────────

    def _read_fabric_table(self, crash: str) -> None:
        marker = "Fabric Mods"
        pos = crash.find(marker)
        if pos < 0:
            return
        section = crash[pos + len(marker) : pos + len(marker) + SOURCE_LIMIT]
        for raw_line in section.splitlines():
            line = raw_line.rstrip("\r\n")
            if not line.startswith("\t\t"):
                continue
            body = line.strip()
            if not body or body.startswith("fabric") or ":" not in body:
                continue
            mod_id, _, rest = body.partition(":")
            rest = rest.strip()
            version = ""
            parts = rest.rsplit(" ", 1)
            if len(parts) == 2 and re.fullmatch(r"[\w.+\-]+", parts[1] or ""):
                rest, version = parts[0].strip(), parts[1].strip()
            self._add(CrashMod(mod_id=mod_id.strip(), display_name=rest, version=version, source="crash-report-fabric"))

    # ── 来源 2：崩溃报告的 Forge Mod 表 ─────────────────────

    def _read_forge_table(self, crash: str) -> None:
        for raw_line in crash.splitlines():
            line = raw_line.rstrip("\r\n")
            if ".jar" not in line.lower():
                continue
            file_match = re.search(r"[^\s()|]+\.jar", line, re.IGNORECASE)
            if file_match is None:
                continue
            #: 有的表里写的是完整路径（`/mods/x.jar`），统一只留文件名。
            file_name = Path(file_match.group(0).strip().replace("\\", "/")).name
            mod_id_match = re.search(r"\|\s*([\w.\-]+)\s*\|", line)
            display_match = re.search(r"\t([^\t|]+?)\s+\(", line)
            self._add(
                CrashMod(
                    mod_id=mod_id_match.group(1).strip() if mod_id_match else "",
                    display_name=display_match.group(1).strip() if display_match else "",
                    file_name=file_name,
                    source="crash-report-forge",
                )
            )

    # ── 来源 3：Forge debug 的 "valid mod file" 行 ───────────

    def _read_debug_log(self, debug: str) -> None:
        for line in re.findall(r"(?<=valid mod file ).*", debug):
            file_name = re.split(r"\s+with\b", line, maxsplit=1)[0].strip()
            mod_id_match = re.search(r"with\s*\{([^}]+)\}", line)
            version_match = re.search(r"versions\s*\{([^}]+)\}", line)
            self._add(
                CrashMod(
                    mod_id=mod_id_match.group(1).strip() if mod_id_match else "",
                    file_name=file_name,
                    version=version_match.group(1).strip() if version_match else "",
                    source="debug-log",
                )
            )

    # ── 来源 4：加载器日志里的 ModID 行 ─────────────────────

    def _read_loader_messages(self, game: str) -> None:
        for match in re.finditer(r"ModID:\s*([^,\n]+)|ModId\s+([^\n]+?)\s+for\b", game, re.IGNORECASE):
            mod_id = (match.group(1) or match.group(2) or "").strip()
            if mod_id:
                self._add(CrashMod(mod_id=mod_id, source="loader-message"))

    # ── 来源 5：实例 mods 目录 ─────────────────────────────

    def _read_mod_files(self, mods_dir: Optional[Any]) -> None:
        folder = Path(str(mods_dir or ""))
        if not folder.is_dir():
            return
        try:
            for item in sorted(folder.glob("*.jar")):
                self._add(CrashMod(file_name=item.name, source="instance-mods"))
        except OSError:
            return

    # ── 查询 ───────────────────────────────────────────────

    def _add(self, mod: CrashMod) -> None:
        if not (mod.mod_id or mod.display_name or mod.file_name):
            return
        self._mods.append(mod)

    def resolve(self, hint: str) -> List[CrashMod]:
        key = _norm(hint)
        if not key:
            return []
        exact = [mod for mod in self._mods if key in {_norm(mod.mod_id), _norm(mod.file_name), _norm(mod.display_name)}]
        if exact:
            return exact
        return [
            mod
            for mod in self._mods
            if key in _norm(mod.mod_id) or key in _norm(mod.file_name) or key in _norm(mod.display_name)
        ]

    def resolve_labels(self, hints: Sequence[str], limit: int = MAX_MODS) -> List[str]:
        """线索 → 展示名；解析不出来就原样返回线索本身。"""
        out: List[str] = []
        for hint in _dedupe(hints):
            matches = self.resolve(hint)
            if matches:
                out.extend(mod.label for mod in matches)
            else:
                out.append(hint)
            if len(out) >= limit:
                break
        return _dedupe(out)[:limit]

    def resolve_mod(self, hint: str) -> Optional[CrashMod]:
        matches = self.resolve(hint)
        return matches[0] if matches else None


# ─── 证据提取 ──────────────────────────────────────────────────


def _joined(texts: Dict[str, str], keys: Sequence[str]) -> str:
    return "\n".join(str(texts.get(key, "") or "") for key in keys)


def _section_after(blob: str, marker: str, limit: int = 4000) -> str:
    pos = blob.find(marker)
    if pos < 0:
        return ""
    return blob[pos + len(marker) : pos + len(marker) + limit]


#: 缺失依赖每行里的四个字段。NeoForge 用单引号包值，老版本不加引号，两种都认。
_DEPENDENCY_FIELDS: Tuple[Tuple[str, str], ...] = (
    ("modId", r"Mod ID:\s*'([^']+)'|Mod ID:\s*([^,\s]+)"),
    ("requestedBy", r"Requested by:\s*'([^']+)'|Requested by:\s*([^,\s]+)"),
    ("expected", r"Expected range:\s*'([^']+)'|Expected range:\s*(.+?)(?=,\s*Actual version:|$)"),
    ("actual", r"Actual version:\s*'([^']*)'|Actual version:\s*([^,\n]+)"),
)


def _dependency_row(text: str) -> Dict[str, str]:
    """把一行加载器原文拆成结构化字段；拆不出来时只留 `raw`。

    界面按结构化字段排版（依赖名 + 谁需要 + 要求/当前），并据此给「安装」按钮；
    `raw` 始终保留，字段解析失败时退回原文直接展示。
    """
    row: Dict[str, str] = {"raw": text}
    for key, pattern in _DEPENDENCY_FIELDS:
        match = re.search(pattern, text)
        if match is None:
            continue
        value = next((group for group in match.groups() if group), "").strip()
        if value:
            row[key] = value
    return row


def _extract_missing_dependencies(texts: Dict[str, str]) -> List[Dict[str, str]]:
    """NeoForge/Forge 的 `Missing or unsupported mandatory dependencies:` 段。

    段内每项以制表符缩进；遇到不缩进的行就结束（后面通常紧接堆栈）。
    """
    blob = _joined(texts, ("game_log", "crash_report"))
    section = _section_after(blob, "Missing or unsupported mandatory dependencies:", limit=6000)
    if not section:
        return []
    rows: List[Dict[str, str]] = []
    seen: Set[str] = set()
    for raw_line in section.splitlines():
        line = raw_line.rstrip()
        if not line.strip():
            continue
        if not line.startswith(("\t", "    ")):
            break
        text = line.strip()
        #: 段后面紧跟堆栈（每行以 tab + at 开头），别把第一帧当成依赖。
        if text.startswith("at "):
            break
        key = _norm(text)
        if key and key not in seen:
            seen.add(key)
            rows.append(_dependency_row(text))
        if len(rows) >= MAX_MISSING:
            break
    return rows


def _extract_incompatible(texts: Dict[str, str]) -> List[str]:
    """`Incompatible mods found!` 后面的原因块（Fabric/Quilt 常见）。"""
    blob = _joined(texts, ("game_log", "crash_report"))
    section = _section_after(blob, "Incompatible mods found!", limit=4000)
    if not section:
        return []
    cut = section.find("\tat ")
    if cut > 0:
        section = section[:cut]
    rows = [line.strip() for line in section.splitlines()[1:] if line.strip()]
    return _dedupe(rows)[:MAX_MISSING]


def _jar_names(text: str) -> List[str]:
    """从一段文本里取 jar 文件名（去掉 Windows / POSIX 路径前缀）。"""
    names: List[str] = []
    for raw in re.findall(r"[^\s\\/]+\.jar", text, re.IGNORECASE):
        names.append(raw.strip())
    return names


def _extract_duplicates(texts: Dict[str, str]) -> List[str]:
    """重复模组：四种加载器写法里的 jar 名 / mod id。

    PCL-CE 的 `CrashEvidenceExtractor._ExtractDuplicateMods` 认这四样：
    `DuplicateModsFoundException`、`Found a duplicate mod`、`Found duplicate mods`
    与 `ModResolutionException: Duplicate`。FMCL 原先只认第四种，前三种在
    Forge/NeoForge 的日志里很常见，一并补上。
    """
    blob = _joined(texts, ("game_log", "crash_report"))
    jars: List[str] = []

    for match in re.finditer(r"ModResolutionException:\s*Duplicate[^\n]*", blob):
        jars.extend(_jar_names(match.group(0)))

    if "DuplicateModsFoundException" in blob:
        section = _section_after(blob, "DuplicateModsFoundException", limit=20000)
        for line in section.splitlines():
            if re.match(r"\s+\w+\s*:\s*\S", line):
                jars.extend(_jar_names(line))

    if "Found a duplicate mod" in blob:
        for match in re.finditer(r"Found a duplicate mod[^\n]*", blob):
            jars.extend(_jar_names(match.group(0)))

    if "Found duplicate mods" in blob:
        section = _section_after(blob, "Found duplicate mods", limit=4000)
        jars.extend(re.findall(r"Mod ID: '([^']+)' from mod files:", section))

    section = _section_after(blob, "Duplicate mods:", limit=2000)
    if section:
        for line in section.splitlines():
            jars.extend(_jar_names(line))
            if len(jars) >= MAX_MISSING:
                break
    return _dedupe(jars)[:MAX_MISSING]


_CONFIRMED_PATTERNS: Tuple[Tuple[str, str], ...] = (
    (r"Caught exception from ([^\n\r]+)", "caught exception"),
    (r"LoaderExceptionModCrash:\s*Caught exception from ([^\n\r]+)", "loader crash"),
    (r"Mod File:\s*([^\n\r]+)", "mod file"),
    (r"Failed to create mod instance\.\s*ModID:\s*([^,\n\r]+)", "mod init failed"),
    (r"Failed to create mod instance\.\s*ModId\s+([^\n\r]+?)\s+for\b", "mod init failed"),
    (r"Failed loading config file .+?\sfor modid\s+([^\n\r]+)", "config for modid"),
    (r"Multiple entries with same key:\s*([^=\n\r]+)", "duplicate registry key"),
    (r"due to errors, provided by '([^']+)'", "fabric provided"),
)


def _extract_confirmed_hints(texts: Dict[str, str]) -> List[Tuple[str, str]]:
    """加载器明确点名"某个模组崩了"的线索：`(线索, 说明)`。"""
    blob = _joined(texts, ("crash_report", "game_log"))
    out: List[Tuple[str, str]] = []
    for pattern, detail in _CONFIRMED_PATTERNS:
        for match in re.finditer(pattern, blob, re.IGNORECASE):
            hint = (match.group(1) or "").strip()
            if hint:
                out.append((hint, detail))
    return out


MIXIN_MARKERS = (
    "Mixin apply failed",
    "Mixin prepare failed",
    "MixinApplyError",
    "MixinTransformerError",
    "mixin.injection.throwables",
    ".mixins.json] FAILED",
    ".mixins.json] failed during",
)

_MIXIN_HINT_PATTERNS: Tuple[str, ...] = (
    r"from mod\s+([^\s/\]\]]+)",
    r"for mod\s+([^\s/]+)\s+failed",
    r"([\w.$]+?)\.mixins?\.json",
)


def _looks_like_mixin_failure(blob: str) -> bool:
    return any(marker in blob for marker in MIXIN_MARKERS)


def _extract_mixin_hints(texts: Dict[str, str]) -> List[str]:
    blob = _joined(texts, ("crash_report", "game_log"))
    if not _looks_like_mixin_failure(blob):
        return []
    hints: List[str] = []
    for pattern in _MIXIN_HINT_PATTERNS:
        for match in re.finditer(pattern, blob, re.IGNORECASE):
            value = (match.group(1) or "").strip().strip("[](){}.,;")
            value = value.replace("$", ".").replace("mixins", "mixin").replace(".mixin", "").replace("mixin.", "")
            if value:
                hints.append(value)
    return _dedupe(hints)[:MAX_MODS]


def _extract_suspected_hints(texts: Dict[str, str]) -> List[str]:
    """崩溃报告的 `Suspected Mods` 段：每行形如 `\t<class> (<modid>)`。"""
    crash = str(texts.get("crash_report", "") or "")
    pos = crash.find("Suspected Mod")
    if pos < 0:
        return []
    section = crash[pos : pos + 4000]
    stop = section.find("Stacktrace")
    if stop > 0:
        section = section[:stop]
    lines = section.splitlines()
    if not lines:
        return []
    hints: List[str] = []
    #: Forge 形如 `Suspected Mods: create`（值在同一行）；
    #: Fabric 形如 `Suspected Mods:` 换行后每项 `\t<class> (modid)`。
    head = lines[0]
    if ":" in head:
        value = head.split(":", 1)[1].strip()
        if value and value.lower() != "none":
            hints.append(value)
        elif value.lower() == "none":
            return []
    for raw_line in lines[1:]:
        line = raw_line.strip()
        if not line or line.lower().startswith("stacktrace"):
            continue
        inside = re.search(r"\(([^)]+)\)", line)
        if inside:
            hints.append(inside.group(1).strip())
    return _dedupe(hints)[:MAX_MODS]


def _stack_text(texts: Dict[str, str]) -> str:
    parts: List[str] = []
    crash = str(texts.get("crash_report", "") or "")
    cut = crash.find("System Details")
    parts.append(crash[:cut] if cut > 0 else crash)
    game = str(texts.get("game_log", "") or "")
    parts.extend(re.findall(r"/FATAL\] .+?(?=\n+\[)", game, re.DOTALL))
    jvm = str(texts.get("jvm_crash_log", "") or "")
    start = jvm.find("T H R E A D")
    if start >= 0:
        end = jvm.find("Registers:", start)
        parts.append(jvm[start:end] if end > start else jvm[start:])
    return "\n".join(parts)[:SOURCE_LIMIT]


def _stack_keywords(texts: Dict[str, str]) -> List[str]:
    """从堆栈帧里取"疑似模组包名"的关键词（PCL-CE 的 _ExtractKeywords）。"""
    blob = _stack_text(texts)
    if not blob:
        return []
    packages: List[str] = []
    for match in re.finditer(r"^\s*at\s+([A-Za-z_$][\w.$]*)", blob, re.MULTILINE):
        cls = match.group(1).replace("$", ".")
        if cls.startswith(tuple(IGNORED_PREFIXES)):
            continue
        packages.append(cls)
    if not packages:
        return []
    words: List[str] = []
    for package in packages:
        segments = package.split(".")
        for word in segments[:4]:
            text = word.strip()
            if len(text) <= 2 or text.startswith("func_") or text.lower() in IGNORED_WORDS:
                continue
            words.append(text)
    keywords = _dedupe(words)
    #: PCL-CE 的经验：关键词超过 10 个基本等于匹配失败，不纳入结论。
    if not keywords or len(keywords) > 10:
        return []
    return keywords[:MAX_MODS]


# ─── 对外入口 ──────────────────────────────────────────────────


def analyze(texts: Dict[str, str], mods_dir: Optional[Any] = None) -> Dict[str, Any]:
    """分析一组崩溃文本，返回"疑似模组 + 缺失依赖"的结论。"""
    index = CrashModIndex.build(texts, mods_dir)
    blob = _joined(texts, ("crash_report", "game_log", "debug_log", "jvm_crash_log"))
    has_loader = any(hint in blob.lower() for hint in LOADER_HINTS)

    mods: List[Dict[str, Any]] = []
    seen: Dict[str, Dict[str, Any]] = {}

    def add_mod(label: str, reason: str, confidence: str, detail: str, hint: str = "") -> None:
        text = str(label or "").strip()
        search = str(hint or text).strip()
        #: 崩溃报告给的是 `/mods/xxx.jar` 这种路径：查索引与展示都只用文件名。
        if search.lower().endswith(".jar"):
            search = Path(search.replace("\\", "/")).name
            text = search or text
        key = _norm(text)
        if not text or not key or key in seen or len(mods) >= MAX_MODS:
            return
        record = index.resolve_mod(search)
        row: Dict[str, Any] = {
            "label": text,
            "reason": reason,
            "confidence": confidence,
            "detail": detail,
            "fileName": record.file_name if record else "",
            "version": record.version if record else "",
        }
        seen[key] = row
        mods.append(row)

    confirmed = _extract_confirmed_hints(texts)
    for hint, detail in confirmed:
        for label in index.resolve_labels([hint]):
            add_mod(label, "confirmed", "high", detail, hint)

    mixin_hints = _extract_mixin_hints(texts)
    for hint in mixin_hints:
        labels = index.resolve_labels([hint])
        for label in labels:
            add_mod(label, "mixin", "high" if index.resolve_mod(hint) else "medium", "mixin failed", hint)

    suspected = _extract_suspected_hints(texts)
    for hint in suspected:
        for label in index.resolve_labels([hint]):
            add_mod(label, "suspected", "medium", "suspected mods", hint)

    keywords = _stack_keywords(texts) if has_loader else []
    if keywords:
        for keyword in keywords:
            matches = index.resolve(keyword)
            for mod in matches:
                add_mod(mod.label, "stack", "medium", "stack trace", keyword)

    missing = _extract_missing_dependencies(texts)
    incompatible = _extract_incompatible(texts)
    duplicates = _extract_duplicates(texts)

    #: 堆栈关键词只在"没找到任何具名模组"时才展示，避免噪音。
    if mods:
        keywords = []

    return {
        "hasLoader": bool(has_loader),
        "mods": mods,
        "missingDependencies": missing,
        "incompatible": incompatible,
        "duplicates": duplicates,
        "keywords": keywords,
    }


__all__ = ["CrashMod", "CrashModIndex", "analyze", "MAX_MODS", "MAX_MISSING"]
