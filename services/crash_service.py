"""崩溃诊断与 AI 分析。

本模块负责：崩溃类型识别（``CRASH_TYPES``）、诊断（``diagnose_crash``）、
读取文件尾部（``read_file_tail``）、收集 AI 上下文（``collect_ai_context`` /
``collect_server_ai_context``）、以及 AI 分析的"建消息 + 发请求"
（``analyze_crash`` / ``analyze_server_crash``）。

**纯逻辑、不碰 Tk、不起线程**：``analyze_*`` 是同步阻塞调用，跑在哪个线程由
调用方决定；崩溃对话框、隐私同意弹窗、AI 结果弹窗与加载窗口留在界面侧。

上下文以形参传入（不读界面对象的 ``self``）：

===================  ==========================  ==================================
形参                  含义                        缺省值
===================  ==========================  ==================================
``log_buffer``       当前日志缓冲                ``None``
``version_id``       服务器版本 ID               ``""``
``server_log_lines`` 服务器日志行                ``[]``
===================  ==========================  ==================================

**网络调用可注入替换**：``analyze_crash`` / ``analyze_server_crash`` 接受
``transport`` 参数，签名 ``(url, data, headers, timeout) -> dict``；默认走
``_http_post_json()`` 的真实 urllib 实现。单测注入假实现即可完全离线，
也能断言真实发出的 URL / 请求体 / 请求头 / 超时。

失败表达：AI 请求失败时抛 ``NetworkError``，其 ``message`` 与显示给用户的
``_err_msg`` 一致（``HTTP {code}: {body[:200]}`` 或 ``str(e)``）；
界面捕获同一个字符串。
"""

import os
import platform
import tempfile
import zipfile
from datetime import datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable, Dict, List, Optional

from logzero import logger

from services import crash_actions, crash_mods
from services.base import Service
from services.errors import InvalidArgument, NetworkError, NotFound

if TYPE_CHECKING:  # pragma: no cover - 仅供类型检查
    from app.context import AppContext

#: AI 分析接口地址（净读根域；已随域名迁移更新）
AI_ENDPOINT = "https://jingdu.org/api/deepseek/v1/chat/completions"

#: 可注入的传输实现：``(url, data, headers, timeout) -> 解析后的 JSON dict``
Transport = Callable[[str, bytes, Dict[str, str], int], Any]


#: 单个崩溃文件最多读这么多字符（崩溃报告可能因模组列表变得很大）。
CRASH_TEXT_LIMIT = 200_000


def read_crash_texts(crash_files: Dict[str, Any], *, limit: int = CRASH_TEXT_LIMIT) -> Dict[str, str]:
    """按 utf-8 → gbk → latin-1 读取崩溃材料，返回 `{key: 文本}`。

    与旧实现同样的编码回退顺序；区别是**单个文件按 limit 截断**，
    避免超大崩溃报告把内存与后续正则拖慢。
    """
    texts: Dict[str, str] = {}
    for key in ("crash_report", "game_log", "debug_log", "jvm_crash_log"):
        path = str((crash_files or {}).get(key) or "")
        if not path or not os.path.exists(path):
            continue
        content = ""
        for encoding in ("utf-8", "gbk", "latin-1"):
            try:
                content = Path(path).read_text(encoding=encoding)
                break
            except (UnicodeDecodeError, UnicodeError):
                continue
            except Exception as e:  # noqa: BLE001 - 读不了就当没有这个文件
                logger.debug("读取崩溃文件失败（%s）: %s", path, e)
                content = ""
                break
        if content:
            texts[key] = content[:limit]
    return texts


#: 崩溃类型检测表。原为 ``CrashHandlerMixin.CRASH_TYPES``，**同一个 list 对象**：
#: ``ui/app_crash.py`` 里仍然以 ``CRASH_TYPES = _CRASH_TYPES`` 绑定它，外部
#: 通过 ``self.CRASH_TYPES`` / ``CrashHandlerMixin.CRASH_TYPES`` 看到的还是这一份。
CRASH_TYPES = [
    {
        "name": "Mixin 错误",
        "icon": "\U0001f9ec",
        "required": ["org.spongepowered.asm.mixin"],
        "optional": ["mixin apply for mod", ".mixins.json"],
        "cause": "优化类模组（如 Sodium、OptiFine）在修改游戏底层代码时注入失败，可能因目标代码不存在、签名不匹配或版本错误。",
        "advice": "检查崩溃报告中 .mixins.json 前的模组名，更新或移除该模组。",
        "actions": ["disable_recent_mods", "open_instance_folder"],
    },
    {
        "name": "模组加载异常",
        "icon": "\u26a0\ufe0f",
        "required": ["Mod Loading has failed", "net.minecraftforge.fml.LoadingFailedException"],
        "optional": ["Could not execute entrypoint stage"],
        "cause": "某个模组初始化失败（配置文件错误、注册表溢出等）。",
        "advice": "查看崩溃报告中 Suspected Mod 字段或 Mod List 中标记为 E 的模组，更新或移除该模组。",
        "actions": ["disable_recent_mods", "open_instance_folder"],
    },
    {
        "name": "依赖缺失/版本错误",
        "icon": "\U0001f517",
        "required": ["ClassNotFoundException", "NoClassDefFoundError", "NoSuchMethodError", "NoSuchFieldError"],
        "optional": ["Missing mod", "Requires", "depends"],
        "cause": "缺少必需的模组、模组版本与游戏或其他模组不兼容，或 API 版本不匹配。",
        "advice": "安装缺失的依赖模组，或更新相关模组到兼容版本。",
        "actions": ["open_verify", "open_instance_folder"],
    },
    {
        "name": "模组冲突",
        "icon": "\u2694\ufe0f",
        "required": ["Exception caught during firing event: null"],
        "optional": ["conflict", "incompatible", "already registered", "Duplicate"],
        "cause": "两个或多个模组同时修改同一游戏内容，或模组之间不兼容。",
        "advice": "查看 Suspected Mods 字段，逐个禁用可疑模组定位冲突来源。",
        "actions": ["disable_recent_mods", "open_instance_folder"],
    },
    {
        "name": "内存溢出",
        "icon": "\U0001f4be",
        "required": ["java.lang.OutOfMemoryError"],
        "optional": ["Unable to allocate", "heap space", "Metaspace", "GC overhead limit exceeded"],
        "cause": "分配给 Minecraft 的内存不足、内存泄漏（通常由模组引起）或数据集过大。",
        "advice": "在启动器设置中增加最大内存分配（建议 4-8GB），或检查是否有模组导致内存泄漏。",
        "actions": ["disable_recent_mods", "open_instance_folder"],
    },
    {
        "name": "渲染与图形错误",
        "icon": "\U0001f3a8",
        "required": ["OpenGL"],
        "optional": ["GL error", "Shader", "Tesselator", "Rendering", "GPU", "Driver"],
        "cause": "显卡驱动问题、过时的 OpenGL 版本、着色器编译错误或显卡不兼容。",
        "advice": "更新显卡驱动，移除或更新光影/渲染优化模组，确保显卡支持所需 OpenGL 版本。",
        "actions": ["open_instance_folder", "retry_launch"],
    },
    {
        "name": "线程与并发错误",
        "icon": "\U0001f9f5",
        "required": ["ConcurrentModificationException"],
        "optional": ["Deadlock", "Thread stuck", "Wait timed out"],
        "cause": "模组在多线程环境下未正确处理同步。",
        "advice": "更新相关模组，或尝试移除最近添加的模组。",
        "actions": ["disable_recent_mods", "retry_launch"],
    },
    {
        "name": "网络同步错误",
        "icon": "\U0001f310",
        "required": ["Connection refused"],
        "optional": ["Read timed out", "Packet handler", "NetworkManager"],
        "cause": "模组自定义网络包未正确注册、数据结构不一致或网络环境不稳定。",
        "advice": "检查网络连接，更新涉及网络功能的模组。",
        "actions": ["retry_launch", "open_instance_folder"],
    },
    {
        "name": "世界生成错误",
        "icon": "\U0001f5fa\ufe0f",
        "required": ["World Generation"],
        "optional": ["Chunk Loading", "Structure", "Biome", "Feature"],
        "cause": "模组的生物群系、结构或特征注册错误、生成算法有 bug，或与其他修改世界生成的模组冲突。",
        "advice": "更新涉及世界生成的模组，或创建新世界测试。",
        "actions": ["open_instance_folder", "retry_launch"],
    },
    {
        "name": "服务端/客户端逻辑错误",
        "icon": "\U0001f9e9",
        "required": ["Integrated Server"],
        "optional": ["Dedicated Server", "Logic error"],
        "cause": "模组未正确区分逻辑客户端与逻辑服务器，导致数据不同步。",
        "advice": "更新相关模组，检查模组是否支持当前游戏版本。",
        "actions": ["open_instance_folder", "retry_launch"],
    },
    {
        "name": "Java 虚拟机崩溃",
        "icon": "\U0001f4a5",
        "required": ["SIGSEGV", "EXCEPTION_ACCESS_VIOLATION"],
        "optional": ["Problematic frame", "fatal error"],
        "cause": "Java 版本不兼容、JVM 参数错误、本地代码崩溃（通常由模组触发）或硬件/驱动问题。",
        "advice": "更换兼容的 Java 版本，检查 JVM 参数，更新显卡驱动。",
        "actions": ["change_java", "retry_launch"],
    },
]


def read_file_tail(filepath: str, lines: int = 200) -> str:
    """读取文件最后 lines 行。

    三个编码上都用 ``errors="ignore"`` 时，``UnicodeDecodeError``
    **永远不会抛出** ——
    于是 gbk/latin-1 两级回退是**不可达的死代码**，GBK 编码的日志会被当作
    utf-8 逐字节丢弃（中文全部消失）后送给 AI 分析。

    现在前两级用严格解码（失败才换下一级），latin-1 作为最后一档
    （它把每个字节一一映射成码点，永不失败，因此必须放在最后）。

    ``lines <= 0`` 视为"不限行数、读全文"：原文是 ``readlines()[-lines:]``，
    当 ``lines=0`` 时 ``-0 == 0`` 取到整份文件、当 ``lines<0`` 时变成
    "掐掉开头若干行"，两种行为都不像本意，这里显式写明。
    """
    if not filepath or not os.path.exists(filepath):
        return ""
    try:
        for enc in ("utf-8", "gbk", "latin-1"):
            try:
                with open(filepath, "r", encoding=enc) as f:
                    rows = f.readlines()
                    return "".join(rows) if lines <= 0 else "".join(rows[-lines:])
            except (UnicodeDecodeError, UnicodeError):
                continue
    except Exception:
        pass
    return ""


def diagnose_crash(crash_files: dict, *, texts: Optional[Dict[str, str]] = None) -> list:
    """根据崩溃日志内容分析崩溃类型，返回匹配到的崩溃类型列表。

    Args:
        crash_files: 崩溃文件表（`crash_report` / `game_log` / `debug_log` /
            `jvm_crash_log` 的路径）。
        texts: 已经读好的文本。给了就不重复读盘（`describe_crash` 会复用同一份）。
    """
    combined_text = "\n".join((texts if texts is not None else read_crash_texts(crash_files)).values())
    if not combined_text.strip():
        return []

    matched = []
    for crash_type in CRASH_TYPES:
        required_hits = sum(1 for kw in crash_type["required"] if kw in combined_text)
        optional_hits = sum(1 for kw in crash_type["optional"] if kw in combined_text)
        if required_hits > 0:
            matched.append(
                {
                    "name": crash_type["name"],
                    "icon": crash_type["icon"],
                    "cause": crash_type["cause"],
                    "advice": crash_type["advice"],
                    "actions": list(crash_type.get("actions") or []),
                    "score": required_hits + optional_hits * 0.5,
                }
            )

    # 按匹配得分降序排列
    matched.sort(key=lambda x: x["score"], reverse=True)
    return matched[:3]  # 最多返回前 3 个最可能的崩溃类型


def describe_crash(
    crash_files: Dict[str, Any],
    exit_code: int = -1,
    *,
    instance_id: str = "",
    mods_dir: Optional[Any] = None,
) -> Dict[str, Any]:
    """把“崩溃文件 + 诊断结果”整理成界面能直接渲染的一份快照。

    QML 只读这份普通字典，不需要知道 CRASH_TYPES 的 icon/score 细节；
    icon 是 emoji（服务层的历史字段），这里刻意不往界面层透传。

    `actions` 是"下一步"动作 id（见 `services/crash_actions.py`）：标签由桥补，
    因为文案归界面层；这里是纯数据。
    """
    files = dict(crash_files or {})
    texts = read_crash_texts(files)
    diagnoses = [
        {
            "name": str(item.get("name", "")),
            "cause": str(item.get("cause", "")),
            "advice": str(item.get("advice", "")),
            "actions": list(item.get("actions") or []),
            "score": float(item.get("score", 0.0) or 0.0),
        }
        for item in diagnose_crash(files, texts=texts)
    ]
    report = str(files.get("crash_report") or "")
    #: "哪个模组 / 缺了什么"的结论；没有模组加载器时会是空表（不报错）。
    mod_analysis = crash_mods.analyze(texts, mods_dir)
    return {
        "exitCode": int(exit_code),
        "instanceId": str(instance_id or ""),
        "actions": crash_actions.plan(diagnoses),
        "modAnalysis": mod_analysis,
        "hasCrashReport": bool(report),
        "hasCrashReportList": bool(files.get("crash_report_list")),
        "hasGameLog": bool(files.get("game_log")),
        "hasDebugLog": bool(files.get("debug_log")),
        "hasJvmCrashLog": bool(files.get("jvm_crash_log")),
        "diagnoses": diagnoses,
    }


def _launcher_log_text(log_buffer: Any = None) -> str:
    """取启动器日志全文：优先内存缓冲区，其次当前日志 handler，最后配置路径。

    崩溃导出要求的是完整启动器日志（旧实现 ZIP 里的 launcher.log），不能像
    AI 上下文那样只取最后 200 行。这里集中一处，避免导出路径自己维护一套
    编码回退。
    """
    if log_buffer is not None:
        try:
            buffered = log_buffer.getvalue()
        except Exception:
            buffered = ""
        if str(buffered).strip():
            return str(buffered)

    candidates: List[Path] = []

    # logzero 的文件 handler 记录的是最终路径（目录不可写时会回退），
    # 比 config.log_file 更可信。
    try:
        import logging

        for logger_name in ("logzero", ""):
            for handler in logging.getLogger(logger_name).handlers:
                name = getattr(handler, "baseFilename", None)
                if name:
                    candidates.append(Path(str(name)))
    except Exception:
        pass

    try:
        from config import config as _cfg

        configured = getattr(_cfg, "log_file", None)
        if configured:
            candidates.append(Path(str(configured)))
    except Exception:
        pass

    if platform.system().lower() == "linux":
        candidates.append(Path.home() / ".local" / "share" / "fmcl" / "fmcl.log")
    else:
        candidates.append(Path("latest.log"))

    seen = set()
    for candidate in candidates:
        try:
            key = os.path.normcase(os.path.abspath(str(candidate)))
        except Exception:
            continue
        if key in seen:
            continue
        seen.add(key)
        try:
            if not candidate.is_file():
                continue
        except (OSError, ValueError):
            continue
        for encoding in ("utf-8", "gbk", "latin-1"):
            try:
                return candidate.read_text(encoding=encoding)
            except (UnicodeDecodeError, UnicodeError):
                continue
            except (OSError, ValueError):
                break
    return ""


def _dedupe_arcname(arcname: str, used: set) -> str:
    """ZIP 内同名的第二个文件加 -2 / -3，不覆盖前一个。"""
    if arcname not in used:
        used.add(arcname)
        return arcname
    stem, suffix = os.path.splitext(arcname)
    index = 2
    while f"{stem}-{index}{suffix}" in used:
        index += 1
    unique = f"{stem}-{index}{suffix}"
    used.add(unique)
    return unique


def _crash_zip_sources(crash_files: Dict[str, Any]) -> List[tuple]:
    """把崩溃文件表整理成 [(源路径, ZIP 内路径)]，按旧界面同样的顺序。"""
    files = crash_files or {}
    sources: List[tuple] = []
    seen_paths = set()

    def add_arc(key: Any, arcname: str) -> None:
        if not key:
            return
        try:
            path = Path(str(key))
        except Exception:
            return
        try:
            marker = os.path.normcase(os.path.abspath(str(path)))
        except Exception:
            marker = str(path)
        if marker in seen_paths:
            return
        try:
            if not path.is_file():
                return
        except (OSError, ValueError):
            return
        seen_paths.add(marker)
        sources.append((path, arcname))

    # 崩溃报告：最新一个 + crash_report_list（GameService 已按时间倒序取了最多 10 个）。
    add_arc(files.get("crash_report"), "")
    report_list = files.get("crash_report_list") or []
    if isinstance(report_list, (str, bytes)):
        report_list = [report_list]
    try:
        for item in report_list:
            add_arc(item, "")
    except TypeError:
        pass

    add_arc(files.get("game_log"), "logs/latest.log")
    add_arc(files.get("debug_log"), "logs/debug.log")
    add_arc(files.get("jvm_crash_log"), "hs_err_pid.log")

    normalized: List[tuple] = []
    for path, arcname in sources:
        if not arcname:
            arcname = f"crash-reports/{path.name or 'crash-report.txt'}"
        normalized.append((path, arcname))
    return normalized


def export_crash_report(
    crash_files: Dict[str, Any], dest: str, exit_code: int = -1, *, launcher_log: Optional[str] = None
) -> Dict[str, Any]:
    """把一次崩溃的现场打包成 ZIP（旧界面 _export_crash_report 的服务化版本）。

    ZIP 内容与旧实现一致：崩溃报告、游戏日志/debug 日志、JVM 崩溃日志、
    启动器日志、系统信息。额外只多一个 system-info.txt 里的归档清单。

    先写同目录临时文件再 os.replace，中途失败不会留下半截 ZIP，也不会
    破坏用户已经选好的同名文件。

    Raises:
        InvalidArgument: 目标路径为空、是目录或不可写。
    """
    if not str(dest or "").strip():
        raise InvalidArgument("导出路径为空")

    target = Path(str(dest)).expanduser()
    try:
        if target.exists() and target.is_dir():
            raise InvalidArgument("导出路径是目录")
        target.parent.mkdir(parents=True, exist_ok=True)
    except InvalidArgument:
        raise
    except (OSError, ValueError) as e:
        raise InvalidArgument(f"无法写入导出路径: {e}", detail=str(target), cause=e) from e

    entries: List[str] = []
    skipped: List[str] = []
    used_arcnames = set()

    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{target.name or 'FMCL-crash'}.", suffix=".tmp", dir=str(target.parent)
        )
        os.close(fd)
    except (OSError, ValueError) as e:
        raise InvalidArgument(f"无法写入导出路径: {e}", detail=str(target), cause=e) from e

    try:
        with zipfile.ZipFile(temp_name, "w", zipfile.ZIP_DEFLATED) as archive:
            for source, arcname in _crash_zip_sources(crash_files):
                unique = _dedupe_arcname(arcname, used_arcnames)
                try:
                    archive.write(str(source), unique)
                except FileNotFoundError:
                    # 文件在收集后、写 ZIP 前被游戏/系统清理掉：跳过它，不毁掉整包。
                    skipped.append(str(source))
                    used_arcnames.discard(unique)
                    continue
                entries.append(unique)

            log_text = (
                str(launcher_log) if launcher_log is not None and str(launcher_log).strip() else _launcher_log_text()
            )
            if log_text.strip():
                archive.writestr("launcher.log", log_text.encode("utf-8", errors="replace"))
                entries.append("launcher.log")

            info_lines = [
                "FMCL Crash Report",
                f"Time: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S %z')}",
                f"Exit Code: {int(exit_code)}",
                f"OS: {platform.system()} {platform.release()}",
                f"OS Version: {platform.version()}",
                f"Architecture: {platform.machine()}",
                f"Python: {platform.python_version()}",
                "",
                "Archived files:",
            ]
            info_lines.extend(f"- {name}" for name in entries)
            if skipped:
                info_lines.append("")
                info_lines.append("Skipped (disappeared before packaging):")
                info_lines.extend(f"- {path}" for path in skipped)
            archive.writestr("system-info.txt", "\n".join(info_lines) + "\n")
            entries.append("system-info.txt")

        os.replace(temp_name, target)
    except (OSError, ValueError, zipfile.BadZipFile) as e:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise InvalidArgument(f"导出崩溃报告失败: {e}", detail=str(target), cause=e) from e
    except Exception:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise

    try:
        size = target.stat().st_size
    except OSError:
        size = 0

    try:
        from structured_logger import slog

        slog.info(
            "crash_report_exported", exit_code=int(exit_code), entry_count=len(entries), skipped_count=len(skipped)
        )
    except Exception:
        pass
    return {"path": str(target), "entries": entries, "skipped": skipped, "bytes": size}


def save_ai_analysis(content: str, dest: str) -> Dict[str, Any]:
    """把一次 AI 崩溃分析的正文写成 TXT（旧界面 ``_show_ai_result_dialog`` 的“保存为 TXT”）。

    文件正文与旧实现同构：标题 + 生成时间 + 50 个等号的分隔线 + 分析全文。
    编码固定 UTF-8（不写 BOM）。标题用工程内导出文件的既有写法（英文 ASCII，
    与 :func:`export_crash_report` 写进 ZIP 的 ``system-info.txt`` 一致；QML 界面
    的文案仍走四语言语言文件），分析正文原样保留。

    先写同目录临时文件再 ``os.replace``：中途失败不会留下半截文件，也不会
    破坏用户已经选好的同名文件（与导出 ZIP 同一套原子写）。

    Raises:
        InvalidArgument: 分析正文为空、路径为空、是目录或不可写。
    """
    text = str(content or "")
    if not text.strip():
        raise InvalidArgument("分析结果为空")

    if not str(dest or "").strip():
        raise InvalidArgument("保存路径为空")

    target = Path(str(dest)).expanduser()
    try:
        if target.exists() and target.is_dir():
            raise InvalidArgument("保存路径是目录")
        target.parent.mkdir(parents=True, exist_ok=True)
    except InvalidArgument:
        raise
    except (OSError, ValueError) as e:
        raise InvalidArgument(f"无法写入保存路径: {e}", detail=str(target), cause=e) from e

    body = (
        "FMCL AI Crash Analysis\n"
        f"Generated: {datetime.now().astimezone().strftime('%Y-%m-%d %H:%M:%S')}\n"
        f"{'=' * 50}\n\n"
        f"{text}\n"
    )

    try:
        fd, temp_name = tempfile.mkstemp(
            prefix=f".{target.name or 'FMCL-AI-analysis'}.", suffix=".tmp", dir=str(target.parent)
        )
        os.close(fd)
    except (OSError, ValueError) as e:
        raise InvalidArgument(f"无法写入保存路径: {e}", detail=str(target), cause=e) from e

    try:
        with open(temp_name, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(body)
        os.replace(temp_name, target)
    except (OSError, ValueError) as e:
        try:
            os.unlink(temp_name)
        except OSError:
            pass
        raise InvalidArgument(f"保存分析结果失败: {e}", detail=str(target), cause=e) from e

    try:
        size = target.stat().st_size
    except OSError:
        size = 0

    try:
        from structured_logger import slog

        slog.info("ai_analysis_saved", result_length=len(text), bytes=size)
    except Exception:  # noqa: BLE001 - 统计失败不影响保存结果
        pass
    return {"path": str(target), "bytes": size}


def share_game_log(crash_files: Dict[str, Any], *, uploader: Optional[Callable[[str], Optional[str]]] = None) -> str:
    """把本次崩溃的游戏日志上传到 LogShare.CN，返回分享 URL。

    旧界面直接调 api.logshare.upload_game_log，这里只把“从崩溃文件表取
    game_log”和“把上传器异常收敛成服务层错误”两步放进来；网络客户端仍
    复用 api/logshare.py。uploader 可注入，便于离线验证。

    Raises:
        NotFound: 没有游戏日志，或日志文件已经不存在。
        NetworkError: 上传失败 / 服务端没有返回链接。
    """
    path_text = str((crash_files or {}).get("game_log") or "").strip()
    if not path_text:
        raise NotFound("未找到游戏日志文件")
    path = Path(path_text)
    try:
        if not path.is_file():
            raise NotFound("未找到游戏日志文件")
    except (OSError, ValueError) as e:
        raise NotFound("未找到游戏日志文件", detail=path_text, cause=e) from e

    upload = uploader
    if upload is None:
        from api.logshare import upload_game_log as upload  # noqa: PLC0415 - 网络依赖按需加载

    try:
        url = upload(str(path))
    except Exception as e:  # noqa: BLE001 - LogShareError / URLError 统一成服务层表达
        raise NetworkError(str(e) or "日志上传失败", detail=path_text, cause=e) from e

    url_text = str(url or "").strip()
    if not url_text:
        raise NetworkError("日志上传失败：服务端未返回分享链接", detail=path_text)

    try:
        from structured_logger import slog

        slog.info("game_log_shared", size=path.stat().st_size if path.exists() else 0)
    except Exception:
        pass
    return url_text


def collect_ai_context(crash_files: dict, exit_code: int, log_buffer: Any = None) -> str:
    """收集发送给 AI 的崩溃上下文信息

    Args:
        crash_files: 崩溃相关文件路径字典（crash_report / game_log / debug_log /
            jvm_crash_log / crash_report_list / _mc_dir）。
        exit_code: 游戏进程退出码。
        log_buffer: 原 ``self._log_buffer``（内存中的启动器日志缓冲区，需有
            ``getvalue()``）。为假值时回落到磁盘日志，与原实现一致。
    """
    parts = []

    # 系统信息
    parts.append(
        f"[系统信息]\nOS: {platform.system()} {platform.release()}\n"
        f"Python: {platform.python_version()}\n"
        f"Architecture: {platform.machine()}\n"
        f"退出码: {exit_code}"
    )

    # 崩溃报告（完整内容，通常不大）
    crash_report = crash_files.get("crash_report")
    if crash_report:
        content = read_file_tail(crash_report, 99999)
        if content:
            parts.append(f"[崩溃报告]\n{content}")

    # 游戏日志最后 200 行
    game_log = crash_files.get("game_log")
    if game_log:
        content = read_file_tail(game_log, 200)
        if content:
            parts.append(f"[游戏日志（最后200行）]\n{content}")

    # debug 日志最后 200 行
    debug_log = crash_files.get("debug_log")
    if debug_log:
        content = read_file_tail(debug_log, 200)
        if content:
            parts.append(f"[Debug 日志（最后200行）]\n{content}")

    # JVM 崩溃日志
    jvm_log = crash_files.get("jvm_crash_log")
    if jvm_log:
        content = read_file_tail(jvm_log, 200)
        if content:
            parts.append(f"[JVM 崩溃日志（最后200行）]\n{content}")

    # 启动器日志最后 200 行
    launcher_log = ""
    if log_buffer:
        launcher_log = log_buffer.getvalue()
    if not launcher_log.strip():
        disk_log = None
        try:
            from config import config as _cfg

            disk_log = _cfg.log_file
        except Exception:
            system = platform.system().lower()
            if system == "linux":
                disk_log = Path.home() / ".local" / "share" / "fmcl" / "fmcl.log"
            else:
                disk_log = Path("latest.log")
        if disk_log and disk_log.exists():
            for enc in ("utf-8", "gbk", "latin-1"):
                try:
                    # 严格解码：失败才换下一级（原 errors="ignore" 让回退不可达）
                    launcher_log = disk_log.read_text(enc)
                    break
                except (UnicodeDecodeError, UnicodeError):
                    continue
    if launcher_log.strip():
        log_lines = launcher_log.strip().splitlines()[-200:]
        parts.append(f"[启动器日志（最后200行）]\n" + "\n".join(log_lines))

    # 结构化日志（JSONL 格式，包含安装/启动/崩溃等核心流程的结构化记录）
    try:
        from config import config

        structured_log_path = config.base_dir / "latest_structured.log"
        if structured_log_path.exists():
            structured_content = read_file_tail(str(structured_log_path), 100)
            if structured_content:
                parts.append(f"[结构化日志（最后100行）]\n{structured_content}")
    except Exception:
        pass

    from structured_logger import slog

    slog.info(
        "ai_context_collected",
        exit_code=exit_code,
        has_crash_report=bool(crash_files.get("crash_report")),
        has_game_log=bool(crash_files.get("game_log")),
        has_debug_log=bool(crash_files.get("debug_log")),
        has_jvm_log=bool(crash_files.get("jvm_crash_log")),
        has_launcher_log=bool(launcher_log.strip()),
        context_length=len("\n\n".join(parts)),
    )

    return "\n\n".join(parts)


def collect_server_ai_context(
    exit_code: int, version_id: str = "", server_log_lines: Optional[List[str]] = None, log_buffer: Any = None
) -> str:
    """收集发送给 AI 的服务器崩溃上下文

    Args:
        exit_code: 服务器进程退出码。
        version_id: 原 ``self.selected_server_version``。
        server_log_lines: 原 ``self._server_log_lines``（在 ``_watch_server_exit``
            中收集的服务器控制台日志行）。
        log_buffer: 原 ``self._log_buffer``。
    """
    parts = []

    # 系统信息
    parts.append(
        f"[系统信息]\nOS: {platform.system()} {platform.release()}\n"
        f"Python: {platform.python_version()}\n"
        f"Architecture: {platform.machine()}\n"
        f"退出码: {exit_code}\n"
        f"场景: 服务器崩溃分析"
    )

    # 服务器版本
    if version_id:
        parts.append(f"[服务器版本]\n{version_id}")

    # 服务器控制台日志（_server_log_lines 在 _watch_server_exit 中收集）
    if server_log_lines:
        parts.append(f"[服务器日志（最后200行）]\n" + "\n".join(server_log_lines[-200:]))

    # 启动器日志最后 200 行
    launcher_log = ""
    if log_buffer:
        launcher_log = log_buffer.getvalue()
    if not launcher_log.strip():
        disk_log = None
        try:
            from config import config as _cfg

            disk_log = _cfg.log_file
        except Exception:
            system = platform.system().lower()
            if system == "linux":
                disk_log = Path.home() / ".local" / "share" / "fmcl" / "fmcl.log"
            else:
                disk_log = Path("latest.log")
        if disk_log and disk_log.exists():
            for enc in ("utf-8", "gbk", "latin-1"):
                try:
                    # 严格解码：失败才换下一级（原 errors="ignore" 让回退不可达）
                    launcher_log = disk_log.read_text(enc)
                    break
                except (UnicodeDecodeError, UnicodeError):
                    continue
    if launcher_log.strip():
        log_lines = launcher_log.strip().splitlines()[-200:]
        parts.append(f"[启动器日志（最后200行）]\n" + "\n".join(log_lines))

    # 结构化日志
    try:
        from config import config

        structured_log_path = config.base_dir / "latest_structured.log"
        if structured_log_path.exists():
            structured_content = read_file_tail(str(structured_log_path), 100)
            if structured_content:
                parts.append(f"[结构化日志（最后100行）]\n{structured_content}")
    except Exception:
        pass

    from structured_logger import slog

    slog.info(
        "server_ai_context_collected",
        exit_code=exit_code,
        has_server_log=bool(server_log_lines),
        has_launcher_log=bool(launcher_log.strip()),
        context_length=len("\n\n".join(parts)),
    )

    return "\n\n".join(parts)


def _http_post_json(url: str, data: bytes, headers: Dict[str, str], timeout: int) -> Any:
    """默认传输实现：POST 一段 JSON 并把响应体解析成 dict。

    与改造前 ``ui/app_crash.py`` 内联的 ``urllib.request.Request(...)`` +
    ``urllib.request.urlopen(req, timeout=120)`` + ``json.loads(resp.read()...)``
    逐字等价；``urllib.error.HTTPError`` 照旧向上冒泡给调用方处理。
    """
    import json
    import urllib.request

    req = urllib.request.Request(url, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def analyze_crash(context: str, exit_code: int, token: str, *, transport: Optional[Transport] = None) -> str:
    """调用净读 AI 接口分析崩溃，返回分析正文。

    原实现是 ``ui/app_crash.py`` 的 ``_do_ai_analyze`` 里那个 ``_do_analyze()``
    线程函数，去掉 Tk 加载窗口、``self.after(0, …)`` 回调与 ``threading.Thread``
    之后剩下的部分。同步阻塞（原 ``urlopen`` 超时 120 秒）。

    Args:
        context: ``collect_ai_context()`` 的产物。
        exit_code: 游戏进程退出码（只进结构化日志）。
        token: 净读账号 token。
        transport: 可注入的传输实现，默认 ``_http_post_json``。

    Returns:
        AI 分析正文；AI 返回空内容时是 ``"AI 未返回有效分析结果。"``。

    Raises:
        NetworkError: 请求失败。``message`` 与旧实现交给 ``_show_error()`` 显示的
            文本逐字一致（HTTP 错误 → ``HTTP {code}: {body[:200]}``，
            其它异常 → ``str(e)``）。
    """
    # 构建请求消息
    system_prompt = (
        "你是一个 Minecraft 崩溃日志分析专家。根据用户提供的崩溃报告、游戏日志和系统信息，"
        "分析崩溃原因并给出具体、可操作的建议。\n"
        "请用中文回复，格式如下：\n"
        "## 崩溃原因分析\n（简明扼要地说明崩溃原因）\n\n"
        "## 建议操作\n（列出具体的解决步骤，每步用数字编号）"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请分析以下 Minecraft 崩溃信息：\n\n{context}"},
    ]

    import json
    import urllib.error

    try:
        req_data = json.dumps({"model": "deepseek-chat", "messages": messages, "stream": False}).encode("utf-8")

        send = transport if transport is not None else _http_post_json
        result = send(
            AI_ENDPOINT,
            req_data,
            {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "FMCL/1.0 (Minecraft Launcher; crash-analyzer)",
            },
            120,
        )

        ai_content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not ai_content:
            ai_content = "AI 未返回有效分析结果。"
        from structured_logger import slog

        slog.info("ai_crash_analysis", exit_code=exit_code, result_length=len(ai_content))
        return ai_content
    except urllib.error.HTTPError as e:
        _code = e.code
        body = ""
        try:
            body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        _err_msg = f"HTTP {_code}: {body[:200]}"
        from structured_logger import slog

        slog.error("ai_crash_analysis_failed", exit_code=exit_code, error=_err_msg)
        raise NetworkError(_err_msg, detail=f"endpoint={AI_ENDPOINT}", cause=e) from e
    except Exception as e:
        _err_msg = str(e)
        from structured_logger import slog

        slog.error("ai_crash_analysis_failed", exit_code=exit_code, error=_err_msg)
        raise NetworkError(_err_msg, detail=f"endpoint={AI_ENDPOINT}", cause=e) from e


def analyze_game_crash(
    crash_files: Dict[str, Any],
    exit_code: int,
    token: str,
    log_buffer: Any = None,
    *,
    transport: Optional[Transport] = None,
) -> str:
    """收集游戏崩溃上下文并调用 AI（旧界面 _do_ai_analyze 的“服务化”版本）。

    只做组合：上下文收集用 collect_ai_context，请求用 analyze_crash；两者都已
    有独立测试。线程/进度/弹窗仍由界面侧负责。
    """
    context = collect_ai_context(crash_files, exit_code, log_buffer=log_buffer)
    return analyze_crash(context, exit_code, token, transport=transport)


def analyze_server_crash(context: str, exit_code: int, token: str, *, transport: Optional[Transport] = None) -> str:
    """调用净读 AI 接口分析服务器崩溃，返回分析正文。

    原实现是 ``ui/app_crash.py`` 的 ``_do_server_ai_analyze`` 里那个
    ``_do_analyze()`` 线程函数，去掉 Tk 加载窗口、``self.after(0, …)`` 回调与
    ``threading.Thread`` 之后剩下的部分。与 :func:`analyze_crash` 的唯一差别是
    提示词、User-Agent 与结构化日志事件名（与改造前一样保持两份独立实现）。
    """
    system_prompt = (
        "你是一个 Minecraft 服务器崩溃日志分析专家。根据用户提供的服务器日志、启动器日志和系统信息，"
        "分析服务器崩溃或异常退出的原因并给出具体、可操作的建议。\n"
        "请用中文回复，格式如下：\n"
        "## 崩溃原因分析\n（简明扼要地说明崩溃原因）\n\n"
        "## 建议操作\n（列出具体的解决步骤，每步用数字编号）"
    )
    messages = [
        {"role": "system", "content": system_prompt},
        {"role": "user", "content": f"请分析以下 Minecraft 服务器异常退出信息：\n\n{context}"},
    ]

    import json
    import urllib.error

    try:
        req_data = json.dumps({"model": "deepseek-chat", "messages": messages, "stream": False}).encode("utf-8")

        send = transport if transport is not None else _http_post_json
        result = send(
            AI_ENDPOINT,
            req_data,
            {
                "Content-Type": "application/json",
                "Authorization": f"Bearer {token}",
                "User-Agent": "FMCL/1.0 (Minecraft Launcher; server-crash-analyzer)",
            },
            120,
        )

        ai_content = result.get("choices", [{}])[0].get("message", {}).get("content", "")
        if not ai_content:
            ai_content = "AI 未返回有效分析结果。"
        from structured_logger import slog

        slog.info("ai_server_crash_analysis", exit_code=exit_code, result_length=len(ai_content))
        return ai_content
    except urllib.error.HTTPError as e:
        _code = e.code
        body = ""
        try:
            body = e.read().decode("utf-8", errors="ignore")
        except Exception:
            pass
        _err_msg = f"HTTP {_code}: {body[:200]}"
        from structured_logger import slog

        slog.error("ai_server_crash_analysis_failed", exit_code=exit_code, error=_err_msg)
        raise NetworkError(_err_msg, detail=f"endpoint={AI_ENDPOINT}", cause=e) from e
    except Exception as e:
        _err_msg = str(e)
        from structured_logger import slog

        slog.error("ai_server_crash_analysis_failed", exit_code=exit_code, error=_err_msg)
        raise NetworkError(_err_msg, detail=f"endpoint={AI_ENDPOINT}", cause=e) from e


class CrashService(Service):
    """崩溃诊断与 AI 分析服务（``name = "crash"``）。

    每个方法都是上文模块级函数的薄转发。保留实例方法这一层：界面侧统一写
    ``self._crash_service().diagnose_crash(...)``，换成注册表里的实例时调用点不用动。

    本服务**不需要** ``AppContext``：``CrashService()`` 可以独立实例化并直接使用，
    也不访问 ``self.ui`` / ``self.tasks`` / ``self.config`` ——
    需要弹窗或后台线程时由调用方负责。

    Args:
        context: 可选 ``AppContext``。
        transport: 可选默认传输实现（供单测注入假 AI 接口），
            单次调用仍可用 ``transport=`` 覆盖。
    """

    name = "crash"
    label = "崩溃诊断"

    def __init__(self, context: Optional["AppContext"] = None, *, transport: Optional[Transport] = None) -> None:
        super().__init__(context)
        self._transport = transport

    # ─── 崩溃诊断 ────────────────────────────────────────────

    def diagnose_crash(self, crash_files: dict) -> list:
        """转发 :func:`diagnose_crash`。"""
        return diagnose_crash(crash_files)

    def read_file_tail(self, filepath: str, lines: int = 200) -> str:
        """转发 :func:`read_file_tail`。"""
        return read_file_tail(filepath, lines)

    # ─── AI 上下文 ───────────────────────────────────────────

    def collect_ai_context(self, crash_files: dict, exit_code: int, log_buffer: Any = None) -> str:
        """转发 :func:`collect_ai_context`。"""
        return collect_ai_context(crash_files, exit_code, log_buffer)

    def collect_server_ai_context(
        self, exit_code: int, version_id: str = "", server_log_lines: Optional[List[str]] = None, log_buffer: Any = None
    ) -> str:
        """转发 :func:`collect_server_ai_context`。"""
        return collect_server_ai_context(exit_code, version_id, server_log_lines, log_buffer)

    @staticmethod
    def describe_crash(
        crash_files: Dict[str, Any],
        exit_code: int = -1,
        *,
        instance_id: str = "",
        mods_dir: Optional[Any] = None,
    ) -> Dict[str, Any]:
        """转发 :func:`describe_crash`。"""
        return describe_crash(crash_files, exit_code, instance_id=instance_id, mods_dir=mods_dir)

    # ─── 崩溃现场导出 / 日志分享 ─────────────────────────────

    def export_crash_report(
        self, crash_files: Dict[str, Any], dest: str, exit_code: int = -1, *, launcher_log: Optional[str] = None
    ) -> Dict[str, Any]:
        """转发模块级 export_crash_report。"""
        return export_crash_report(crash_files, dest, exit_code, launcher_log=launcher_log)

    def save_ai_analysis(self, content: str, dest: str) -> Dict[str, Any]:
        """转发模块级 save_ai_analysis（AI 分析结果保存为 TXT）。"""
        return save_ai_analysis(content, dest)

    def share_game_log(
        self, crash_files: Dict[str, Any], *, uploader: Optional[Callable[[str], Optional[str]]] = None
    ) -> str:
        """转发模块级 share_game_log。"""
        return share_game_log(crash_files, uploader=uploader)

    # ─── AI 分析 ─────────────────────────────────────────────

    def analyze_crash(self, context: str, exit_code: int, token: str, *, transport: Optional[Transport] = None) -> str:
        """转发 :func:`analyze_crash`（``transport`` 缺省时用构造期注入的那个）。"""
        return analyze_crash(context, exit_code, token, transport=transport or self._transport)

    def analyze_server_crash(
        self, context: str, exit_code: int, token: str, *, transport: Optional[Transport] = None
    ) -> str:
        """转发 :func:`analyze_server_crash`（``transport`` 缺省时用构造期注入的那个）。"""
        return analyze_server_crash(context, exit_code, token, transport=transport or self._transport)

    def analyze_game_crash(
        self,
        crash_files: Dict[str, Any],
        exit_code: int,
        token: str,
        log_buffer: Any = None,
        *,
        transport: Optional[Transport] = None,
    ) -> str:
        """转发 :func:`analyze_game_crash`（上下文收集 + AI 请求一次完成）。"""
        return analyze_game_crash(crash_files, exit_code, token, log_buffer, transport=transport or self._transport)


__all__ = [
    "AI_ENDPOINT",
    "CRASH_TYPES",
    "CrashService",
    "Transport",
    "analyze_crash",
    "analyze_game_crash",
    "analyze_server_crash",
    "collect_ai_context",
    "collect_server_ai_context",
    "describe_crash",
    "diagnose_crash",
    "export_crash_report",
    "read_file_tail",
    "save_ai_analysis",
    "share_game_log",
]
