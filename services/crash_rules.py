"""按证据分阶段判定崩溃原因。

## 参考实现

移植 PCL-CE 的 ``CrashRuleCatalog``（27 条「文本里出现这串就判定成因」的规则；
同原因的条目合并成一条，最终 23 条）、
``CrashEvidenceExtractor``（模组点名 / 缺失依赖 / 重复 / Mixin / 短输出等需要提取证据的
规则）与 ``CrashDetector`` 的阶段机（Fatal → Primary → 堆栈 → Secondary，命中「确定」级
证据就停）。C# 的 ``ShouldStop`` 语义原样保留：一旦某条结论是确定的，后面的阶段
不再猜 —— 这正是它比「关键词打分取前 3」准的原因。

## 和 PCL-CE 的差异

1. **不重复实现模组归因**：``confirmed_mod_crash`` / ``mod_mixin_failed`` /
   ``suspected_mod_crash`` / ``missing_dependency`` / ``incompatible_mods`` /
   ``duplicate_mods`` 直接复用 ``services.crash_mods.analyze()`` 的结论，本模块只做
   「落到哪个阶段、要不要停」。
2. **``Failed to create mod instance`` 归到次要阶段**（PCL-CE 的模组初始化失败也在
   Secondary），而不是当成「确定点名的模组」。
3. **堆栈关键词命中模组时不再单出一条诊断**：命中的模组已在「疑似模组」区块里，
   只有「关键词没解析出模组」时才给 ``stack_keywords``（对应 PCL-CE 的
   ``StackKeywordFound``）。
4. **文本匹配区分大小写**（与 C# 的 ``StringComparison.Ordinal`` 一致）；少数真实日志里
   大小写不一致的短语补了两份字面量（如 ``an out of memory error``）。
5. **「输出过短」只在没有任何其他结论时才报**：PCL-CE 会把它和其他次要结论并列，
   但「模组初始化失败」旁边再挂一条「游戏输出过短」只会误导。

## 输出

``analyze()`` 返回 ``Finding`` 列表（按阶段顺序、同因合并），``describe()`` 把它们翻成
弹窗直接渲染的字典：``{causeId, name, cause, advice, evidence, actions}``。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Sequence, Tuple

from logzero import logger

from services import crash_mods
from services.crash_causes import CAUSES
from services.i18n_service import _translate

PHASE_FATAL = "fatal"
PHASE_PRIMARY = "primary"
PHASE_SECONDARY = "secondary"
#: 堆栈分析夹在 Primary 与 Secondary 之间，单独给个阶段名便于日志与排查。
PHASE_STACK = "stack"

#: 一次最多给几条诊断：再多用户也不会逐条读。
MAX_DIAGNOSES = 5

#: 一条诊断最多合并几条证据。
MAX_EVIDENCE = 3

#: 证据文本上限：崩溃报告里的原始句子可能很长，弹窗里放不下。
EVIDENCE_LIMIT = 240


@dataclass(frozen=True)
class Rule:
    """一条「文本匹配」规则。"""

    cause: str
    phase: str
    #: 在哪些文件的文本里找（``game_log`` / ``crash_report`` / ``debug_log`` /
    #: ``jvm_crash_log``，见 ``crash_service.read_crash_texts`` 的键）。
    sources: Tuple[str, ...]
    #: 待匹配的字面量。
    patterns: Tuple[str, ...]
    #: ``any``：任一命中即算；``all``：全部命中才算（PCL-CE 的 _ContainsAll）。
    mode: str = "any"
    #: 命中后是否「确定」——为真时后续阶段不再执行。
    stop: bool = True


#: 规则表。顺序即同阶段内的判定顺序（与 PCL-CE 的 CrashRuleCatalog 一致）。
RULES: Tuple[Rule, ...] = (
    Rule(
        "java_too_new",
        PHASE_FATAL,
        ("crash_report", "game_log"),
        (
            "Unable to make protected final java.lang.Class java.lang.ClassLoader.defineClass",
            "java.lang.NoSuchFieldException: ucp",
            "because module java.base does not export",
            "java.lang.ClassNotFoundException: jdk.nashorn.api.scripting.NashornScriptEngineFactory",
            "java.lang.ClassNotFoundException: java.lang.invoke.LambdaMetafactory",
        ),
    ),
    Rule(
        "multiple_forge_args",
        PHASE_FATAL,
        ("game_log",),
        ("Found multiple arguments for option fml.forgeVersion, but you asked for only one",),
    ),
    Rule(
        "graphics_driver",
        PHASE_FATAL,
        ("game_log", "crash_report"),
        (
            "The driver does not appear to support OpenGL",
            "Couldn't set pixel format",
            "Pixel format not accelerated",
        ),
    ),
    Rule(
        "using_jdk",
        PHASE_FATAL,
        ("game_log",),
        (
            "java.lang.ClassCastException: java.base/jdk",
            "java.lang.ClassCastException: class jdk.",
        ),
    ),
    Rule(
        "optifine_forge_incompatible",
        PHASE_FATAL,
        ("game_log",),
        (
            "TRANSFORMER/net.optifine/net.optifine.reflect.Reflector.<clinit>(Reflector.java",
            "java.lang.NoSuchMethodError: 'void net.minecraft.client.renderer.texture.SpriteContents.<init>",
            "java.lang.NoSuchMethodError: 'java.lang.String com.mojang.blaze3d.systems.RenderSystem.getBackendDescription",
            "java.lang.NoSuchMethodError: 'void net.minecraft.client.renderer.block.model.BakedQuad.<init>",
            "java.lang.NoSuchMethodError: 'void net.minecraftforge.client.gui.overlay.ForgeGui.renderSelectedItemName",
            "java.lang.NoSuchMethodError: 'void net.minecraft.server.level.DistanceManager",
            "java.lang.NoSuchMethodError: 'net.minecraft.network.chat.FormattedText net.minecraft.client.gui.Font.ellipsize",
        ),
    ),
    Rule(
        "using_openj9",
        PHASE_FATAL,
        ("game_log",),
        ("Open J9 is not supported", "OpenJ9 is incompatible", ".J9VMInternals."),
    ),
    Rule(
        "extracted_mod_file",
        PHASE_FATAL,
        ("game_log",),
        (
            "The directories below appear to be extracted jar files. Fix this before you continue.",
            "Extracted mod jars found, loading will NOT continue",
        ),
    ),
    Rule(
        "missing_mixin_bootstrap",
        PHASE_FATAL,
        ("game_log",),
        ("java.lang.ClassNotFoundException: org.spongepowered.asm.launch.MixinTweaker",),
    ),
    Rule(
        "shaders_mod_with_optifine",
        PHASE_FATAL,
        ("game_log",),
        (
            "java.lang.RuntimeException: Shaders Mod detected. Please remove it, OptiFine has built-in support for shaders.",
        ),
    ),
    Rule(
        "old_forge_new_java",
        PHASE_FATAL,
        ("game_log",),
        ("java.lang.NoSuchMethodError: sun.security.util.ManifestEntryVerifier",),
    ),
    Rule("opengl_1282", PHASE_FATAL, ("game_log",), ("1282: Invalid operation",)),
    Rule(
        "resource_pack_too_large",
        PHASE_FATAL,
        ("game_log",),
        ("Maybe try a lower resolution resourcepack?",),
    ),
    Rule(
        "optifine_world_load_crash",
        PHASE_FATAL,
        ("game_log",),
        (
            "java.lang.NoSuchMethodError: net.minecraft.world.server.ChunkManager$ProxyTicketManager.shouldForceTicks(J)Z",
            "OptiFine",
        ),
        mode="all",
    ),
    Rule(
        "java_incompatible",
        PHASE_FATAL,
        ("game_log",),
        ("Unsupported class file major version", "Unsupported major.minor version"),
    ),
    Rule(
        "night_config_bug",
        PHASE_FATAL,
        ("game_log",),
        ("com.electronwill.nightconfig.core.io.ParsingException: Not enough data available",),
    ),
    Rule(
        "incomplete_forge_installation",
        PHASE_FATAL,
        ("game_log",),
        ("Cannot find launch target fmlclient, unable to launch",),
    ),
    Rule(
        "incomplete_forge_installation",
        PHASE_FATAL,
        ("game_log",),
        ("Invalid paths argument, contained no existing paths", "libraries\\net\\minecraftforge\\fmlcore"),
        mode="all",
    ),
    Rule(
        "incomplete_forge_installation",
        PHASE_FATAL,
        ("game_log",),
        ("Invalid paths argument, contained no existing paths", "libraries/net/minecraftforge/fmlcore"),
        mode="all",
    ),
    Rule(
        "invalid_mod_file_name",
        PHASE_FATAL,
        ("game_log",),
        ("Invalid module name: '' is not a Java identifier",),
    ),
    Rule(
        "mod_requires_java11",
        PHASE_FATAL,
        ("game_log",),
        (
            "has been compiled by a more recent version of the Java Runtime (class file version 55.0), "
            "this version of the Java Runtime only recognizes class file versions up to",
            "java.lang.RuntimeException: java.lang.NoSuchMethodException: no such method: "
            "sun.misc.Unsafe.defineAnonymousClass(Class,byte[],Object[])Class/invokeVirtual",
            "java.lang.IllegalArgumentException: The requested compatibility level JAVA_11 could not be set. "
            "Level is not supported by the active JRE or ASM version",
        ),
    ),
    Rule("x86_java_memory_limit", PHASE_FATAL, ("game_log",), ("Invalid maximum heap size",)),
    Rule("too_many_mods_id_limit", PHASE_FATAL, ("crash_report",), ("maximum id range exceeded",)),
    Rule("manual_debug_crash", PHASE_FATAL, ("crash_report",), ("Manually triggered debug crash",)),
)


@dataclass
class Finding:
    """一条判定结论（同因合并后交给 ``describe``）。"""

    cause: str
    phase: str
    stop: bool = False
    confidence: str = "high"
    evidence: List[str] = field(default_factory=list)


# ─── 取文本 / 合并 ────────────────────────────────────────────


def _text_of(texts: Dict[str, str], sources: Sequence[str]) -> str:
    return "\n".join(str(texts.get(source, "") or "") for source in sources)


def _extend(result: List[Finding], findings: Sequence[Finding]) -> None:
    """按 cause 合并：追加证据、或上「确定」标记。"""
    index = {item.cause: item for item in result}
    for finding in findings:
        existing = index.get(finding.cause)
        if existing is None:
            result.append(finding)
            index[finding.cause] = finding
            continue
        for evidence in finding.evidence:
            value = str(evidence or "").strip()
            if value and value not in existing.evidence:
                existing.evidence.append(value)
        existing.stop = existing.stop or finding.stop


def _should_stop(result: Sequence[Finding]) -> bool:
    return any(item.stop for item in result)


# ─── 阶段一：规则表 ──────────────────────────────────────────


def _run_rules(phase: str, texts: Dict[str, str]) -> List[Finding]:
    findings: List[Finding] = []
    for rule in RULES:
        if rule.phase != phase:
            continue
        blob = _text_of(texts, rule.sources)
        if not blob:
            continue
        if rule.mode == "all":
            if all(pattern in blob for pattern in rule.patterns):
                findings.append(
                    Finding(rule.cause, phase, rule.stop, "high", [" | ".join(rule.patterns)])
                )
            continue
        for pattern in rule.patterns:
            if pattern in blob:
                findings.append(Finding(rule.cause, phase, rule.stop, "high", [pattern]))
                break
    return findings


# ─── 阶段一：需要提取证据的检测 ──────────────────────────────

_OOM_PATTERNS: Tuple[Tuple[str, str], ...] = (
    ("game_log", "java.lang.OutOfMemoryError"),
    ("game_log", "an out of memory error"),
    ("game_log", "An out of memory error"),
    ("jvm_crash_log", "The system is out of physical RAM or swap space"),
    ("jvm_crash_log", "Out of Memory Error"),
    ("crash_report", "java.lang.OutOfMemoryError"),
    #: PCL-CE 不读 debug 日志；FMCL 会收集它，OOM 出现在这里同样算数。
    ("debug_log", "java.lang.OutOfMemoryError"),
)

#: 显卡驱动在 hs_err 里的调用栈标记（Intel / AMD / NVIDIA）。
DRIVER_MARKERS: Tuple[str, ...] = ("# C  [ig", "# C  [atio", "# C  [nvoglv")

_SIGNER_MARKER = "signer information does not match signer information of other classes in the same package"

_OPTIFINE_MISSING = re.compile(
    r"The Mod File[^\n]*optifine[\\/]+OptiFine[^\n]* has mods that were not found",
    re.IGNORECASE,
)


def _detect_out_of_memory(texts: Dict[str, str]) -> List[Finding]:
    hits = [pattern for source, pattern in _OOM_PATTERNS if pattern in str(texts.get(source, "") or "")]
    if not hits:
        return []
    return [Finding("out_of_memory", PHASE_FATAL, True, "high", hits)]


def _detect_jvm_memory(texts: Dict[str, str]) -> List[Finding]:
    blob = str(texts.get("game_log", "") or "")
    if "Could not reserve enough space" not in blob:
        return []
    cause = "x86_java_memory_limit" if "for 1048576KB object heap" in blob else "out_of_memory"
    return [Finding(cause, PHASE_FATAL, True, "high", ["Could not reserve enough space"])]


def _detect_access_violation(texts: Dict[str, str]) -> List[Finding]:
    blob = str(texts.get("jvm_crash_log", "") or "")
    if "EXCEPTION_ACCESS_VIOLATION" not in blob:
        return []
    for marker in DRIVER_MARKERS:
        if marker in blob:
            return [Finding("graphics_driver", PHASE_FATAL, True, "high", [marker])]
    return []


def _detect_signer(texts: Dict[str, str]) -> List[Finding]:
    blob = str(texts.get("game_log", "") or "")
    if _SIGNER_MARKER not in blob:
        return []
    match = re.search(r'class "([^"\n]+)"\'s signer information', blob)
    return [Finding("file_validation_failed", PHASE_FATAL, True, "high", [match.group(1)] if match else [])]


def _detect_optifine_missing(texts: Dict[str, str]) -> List[Finding]:
    crash = str(texts.get("crash_report", "") or "")
    if "has mods that were not found" not in crash or not _OPTIFINE_MISSING.search(crash):
        return []
    return [Finding("optifine_forge_incompatible", PHASE_FATAL, True, "high", ["OptiFine"])]


def _mod_findings(mod_analysis: Dict[str, Any]) -> Dict[str, List[Finding]]:
    """把 ``crash_mods.analyze()`` 的结论落到阶段上。

    顺序照 PCL-CE 的抽取器：确定点名的模组 → 重复 → 不兼容 → 缺失依赖；
    Mixin 与「崩溃报告标注」在 Primary，初始化失败在 Secondary。
    """
    buckets: Dict[str, List[Finding]] = {PHASE_FATAL: [], PHASE_PRIMARY: [], PHASE_SECONDARY: []}
    for row in mod_analysis.get("mods") or []:
        reason = str(row.get("reason", "") or "")
        detail = str(row.get("detail", "") or "")
        if reason == "confirmed":
            if detail == "config for modid":
                buckets[PHASE_FATAL].append(Finding("mod_config_crash", PHASE_FATAL, True, "high"))
            elif detail == "mod init failed":
                buckets[PHASE_SECONDARY].append(Finding("mod_initialization_failed", PHASE_SECONDARY, False, "high"))
            else:
                buckets[PHASE_FATAL].append(
                    Finding("confirmed_mod_crash", PHASE_FATAL, True, str(row.get("confidence") or "high"))
                )
        elif reason == "mixin":
            buckets[PHASE_PRIMARY].append(
                Finding("mod_mixin_failed", PHASE_PRIMARY, True, str(row.get("confidence") or "high"))
            )
        elif reason == "suspected":
            buckets[PHASE_PRIMARY].append(Finding("suspected_mod_crash", PHASE_PRIMARY, True, "medium"))
    if mod_analysis.get("duplicates"):
        buckets[PHASE_FATAL].append(Finding("duplicate_mods", PHASE_FATAL, True, "high"))
    if mod_analysis.get("incompatible"):
        buckets[PHASE_FATAL].append(Finding("incompatible_mods", PHASE_FATAL, True, "high"))
    if mod_analysis.get("missingDependencies"):
        buckets[PHASE_FATAL].append(Finding("missing_dependency", PHASE_FATAL, True, "high"))
    return buckets


# ─── 阶段二：Primary ─────────────────────────────────────────

_FORGE_ERROR_MARKER = "An exception was thrown, the game will display an error screen and halt."

_FABRIC_SOLUTION_MARKERS: Tuple[str, ...] = (
    "A potential solution has been determined:",
    "A potential solution has been determined, this may resolve your problem:",
    "确定了一种可能的解决方法，这样做可能会解决你的问题：",
)


def _message_after(blob: str, marker: str, *, limit: int = 400) -> str:
    """取 marker 之后第一段异常消息（撞到 ``\tat`` 或空行就停）。"""
    start = blob.find(marker)
    if start < 0:
        return ""
    window = blob[start + len(marker) : start + len(marker) + limit]
    match = re.search(r"Exception:\s*(.+?)(?=\n\s*at |\n\n|$)", window, re.DOTALL)
    if not match:
        return ""
    return " ".join(match.group(1).split())


def _detect_forge_error(texts: Dict[str, str]) -> List[Finding]:
    blob = str(texts.get("game_log", "") or "")
    if _FORGE_ERROR_MARKER not in blob:
        return []
    message = _message_after(blob, _FORGE_ERROR_MARKER)
    return [Finding("forge_error", PHASE_PRIMARY, True, "high", [message] if message else [])]


def _solution_lines(blob: str, marker: str, *, limit: int = 6) -> List[str]:
    """Fabric 建议段的条目：从 marker 之后取 `` - xxx`` 行。"""
    start = blob.find(marker) + len(marker)
    rows: List[str] = []
    for raw_line in blob[start : start + 2000].splitlines():
        line = raw_line.strip()
        if not line:
            if rows:
                break
            continue
        if line.startswith("- "):
            rows.append(line[2:].strip())
        elif rows:
            break
        if len(rows) >= limit:
            break
    return rows


def _detect_fabric_solution(texts: Dict[str, str]) -> List[Finding]:
    blob = str(texts.get("game_log", "") or "")
    for marker in _FABRIC_SOLUTION_MARKERS:
        if marker not in blob:
            continue
        rows = _solution_lines(blob, marker)
        if rows:
            return [Finding("fabric_solution", PHASE_PRIMARY, True, "high", rows)]
    return []


# ─── 阶段三：堆栈 ───────────────────────────────────────────


def _detect_stack(mod_analysis: Dict[str, Any]) -> List[Finding]:
    """关键词没解析出模组时才给诊断（解析出模组的已在「疑似模组」区块里）。"""
    keywords = [str(item) for item in (mod_analysis.get("keywords") or []) if str(item).strip()]
    if not keywords:
        return []
    return [Finding("stack_keywords", PHASE_STACK, True, "low", keywords[:MAX_EVIDENCE])]


# ─── 阶段四：Secondary ──────────────────────────────────────


def _detect_short_output(texts: Dict[str, str]) -> List[Finding]:
    game = str(texts.get("game_log", "") or "")
    if not game or texts.get("jvm_crash_log") or texts.get("crash_report"):
        return []
    if "at net." in game or "INFO]" in game or len(game) >= 100:
        return []
    return [Finding("short_output", PHASE_SECONDARY, False, "medium", [" ".join(game.split())])]


def _detect_mod_loader_error(texts: Dict[str, str]) -> List[Finding]:
    blob = str(texts.get("game_log", "") or "")
    if "Mod resolution failed" not in blob:
        return []
    return [Finding("mod_loader_error", PHASE_SECONDARY, False, "high")]


def _first_group(blob: str, pattern: str) -> str:
    match = re.search(pattern, blob)
    return match.group(1).strip() if match else ""


def _detect_block_and_entity(texts: Dict[str, str]) -> List[Finding]:
    crash = str(texts.get("crash_report", "") or "")
    findings: List[Finding] = []
    if "\tBlock location: World: " in crash:
        block = _first_group(crash, r"\tBlock: Block\{([^}]+)\}")
        location = _first_group(crash, r"\tBlock location: World: (\([^)]+\))")
        evidence = " ".join(part for part in (block, location) if part)
        findings.append(Finding("specific_block_crash", PHASE_SECONDARY, False, "medium", [evidence] if evidence else []))
    if "\tEntity's Exact location: " in crash:
        entity = _first_group(crash, r"\tEntity Type: ([^\n(]+)")
        location = _first_group(crash, r"\tEntity's Exact location: ([^\n]+)")
        evidence = f"{entity} ({location})" if entity and location else (entity or location)
        findings.append(
            Finding("specific_entity_crash", PHASE_SECONDARY, False, "medium", [evidence] if evidence else [])
        )
    return findings


# ─── 对外入口 ─────────────────────────────────────────────────


def analyze(texts: Dict[str, str], mod_analysis: Optional[Dict[str, Any]] = None) -> List[Finding]:
    """按阶段判定崩溃原因。

    Args:
        texts: ``{来源: 文本}``（键见 ``crash_service.read_crash_texts``）。
        mod_analysis: 已经算好的 ``crash_mods.analyze()`` 结果；不传就现算一份
            （``describe_crash`` 会把同一份结果复用给弹窗的「疑似模组」区块）。
    """
    cleaned = {str(key): str(value or "") for key, value in (texts or {}).items()}
    if not any(value.strip() for value in cleaned.values()):
        return []

    mods = mod_analysis if mod_analysis is not None else crash_mods.analyze(cleaned)
    buckets = _mod_findings(mods)
    result: List[Finding] = []

    _extend(result, _run_rules(PHASE_FATAL, cleaned))
    _extend(result, _detect_out_of_memory(cleaned))
    _extend(result, _detect_jvm_memory(cleaned))
    _extend(result, _detect_access_violation(cleaned))
    _extend(result, _detect_signer(cleaned))
    _extend(result, _detect_optifine_missing(cleaned))
    _extend(result, buckets[PHASE_FATAL])
    if _should_stop(result):
        return result

    _extend(result, _run_rules(PHASE_PRIMARY, cleaned))
    _extend(result, buckets[PHASE_PRIMARY])
    _extend(result, _detect_forge_error(cleaned))
    _extend(result, _detect_fabric_solution(cleaned))
    if _should_stop(result):
        return result

    _extend(result, _detect_stack(mods))
    if _should_stop(result):
        return result

    _extend(result, _run_rules(PHASE_SECONDARY, cleaned))
    _extend(result, buckets[PHASE_SECONDARY])
    #: 「输出过短」是"没有别的线索"时的兜底，与其他结论并列只会误导。
    if not result:
        _extend(result, _detect_short_output(cleaned))
    _extend(result, _detect_mod_loader_error(cleaned))
    _extend(result, _detect_block_and_entity(cleaned))

    if not result:
        result.append(Finding("unknown", PHASE_SECONDARY, False, "low"))
    return result


def _evidence_text(evidence: Sequence[str]) -> str:
    rows: List[str] = []
    for item in evidence:
        value = " ".join(str(item or "").split())
        if value and value not in rows:
            rows.append(value)
        if len(rows) >= MAX_EVIDENCE:
            break
    text = "；".join(rows)
    return text[:EVIDENCE_LIMIT] + ("…" if len(text) > EVIDENCE_LIMIT else "")


def describe(findings: Sequence[Finding]) -> List[Dict[str, Any]]:
    """把结论翻成弹窗直接渲染的字典（语言取当前语言）。"""
    rows: List[Dict[str, Any]] = []
    for finding in findings:
        if len(rows) >= MAX_DIAGNOSES:
            break
        cause = CAUSES.get(finding.cause)
        if cause is None:
            logger.warning("未知的崩溃原因 id，已跳过: %s", finding.cause)
            continue
        rows.append(
            {
                "causeId": cause.id,
                "name": _translate(cause.title_key),
                "cause": _translate(cause.reason_key),
                "advice": _translate(cause.advice_key),
                "evidence": _evidence_text(finding.evidence),
                "actions": list(cause.actions),
            }
        )
    return rows


__all__ = [
    "CAUSES",
    "EVIDENCE_LIMIT",
    "Finding",
    "MAX_DIAGNOSES",
    "PHASE_FATAL",
    "PHASE_PRIMARY",
    "PHASE_SECONDARY",
    "PHASE_STACK",
    "RULES",
    "Rule",
    "analyze",
    "describe",
]
