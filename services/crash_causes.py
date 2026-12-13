"""崩溃原因目录（Cause Catalog）。

## 这是什么

把「一次崩溃可能归到哪些原因」集中成一张表：每个原因有稳定的 id、三个 i18n 键
（标题 / 说明 / 建议）和一组「下一步」动作 id。**文案不在这里**，服务层只认键，
展示时由 ``services.i18n_service`` 现翻（与其他服务用 ``_()`` 的做法一致）。

原因 id 与 PCL-CE 的 ``CrashCause`` 枚举一一对应，但**按 FMCL 的展示需要合并**：

* ``IntelDriverAccessViolation`` / ``AmdDriverAccessViolation`` /
  ``NvidiaDriverAccessViolation`` / ``PixelFormatNotSupported`` / ``UnsupportedOpenGl``
  合并成 ``graphics_driver`` —— PCL-CE 的 ``CrashResultFormatter`` 对它们输出同一段
  文案（只在命中 ``hd graphics`` 时换一句），分成五个 id 只会让规则表出现五份重复；
* ``StackModNameFound`` 不再单列：命中的模组已经出现在「疑似模组」区块里，
  再给一条诊断等于同一件事说两遍；
* ``NoAnalyzableFile`` 交给弹窗已有的「没有崩溃报告」提示，不重复弹诊断。

诊断顺序与置信度由 ``services/crash_rules.py`` 的阶段机决定，本模块只提供元数据。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

from services.crash_actions import (
    CHANGE_JAVA,
    DISABLE_RECENT_MODS,
    OPEN_INSTANCE_FOLDER,
    OPEN_VERIFY,
    RETRY_LAUNCH,
)


@dataclass(frozen=True)
class Cause:
    """一个崩溃原因的元数据。"""

    id: str
    #: 短标题，弹窗里加粗那行。
    title_key: str
    #: 一句说明「为什么会崩」。
    reason_key: str
    #: 一句建议「接下来怎么做」；空文本表示不显示。
    advice_key: str
    #: 「下一步」动作 id，取值必须是 ``services.crash_actions.ACTIONS`` 的键。
    actions: Tuple[str, ...] = ()


def _cause(cause_id: str, *actions: str) -> Cause:
    """按约定生成键名：``crash_cause_<id>_{title,reason,advice}``。"""
    return Cause(
        id=cause_id,
        title_key=f"crash_cause_{cause_id}_title",
        reason_key=f"crash_cause_{cause_id}_reason",
        advice_key=f"crash_cause_{cause_id}_advice",
        actions=tuple(actions),
    )


#: 全部原因（顺序只影响文档可读性，判定顺序见 ``crash_rules.RULES``）。
CAUSES: Dict[str, Cause] = {
    cause.id: cause
    for cause in (
        _cause("out_of_memory", OPEN_INSTANCE_FOLDER, RETRY_LAUNCH),
        _cause("x86_java_memory_limit", CHANGE_JAVA, RETRY_LAUNCH),
        _cause("java_too_new", CHANGE_JAVA),
        _cause("java_incompatible", CHANGE_JAVA),
        _cause("using_jdk", CHANGE_JAVA),
        _cause("using_openj9", CHANGE_JAVA),
        _cause("mod_requires_java11", CHANGE_JAVA),
        _cause("graphics_driver", RETRY_LAUNCH),
        _cause("opengl_1282", RETRY_LAUNCH, OPEN_INSTANCE_FOLDER),
        _cause("resource_pack_too_large", OPEN_INSTANCE_FOLDER, RETRY_LAUNCH),
        _cause("optifine_forge_incompatible", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("optifine_world_load_crash", OPEN_INSTANCE_FOLDER, RETRY_LAUNCH),
        _cause("shaders_mod_with_optifine", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("old_forge_new_java", CHANGE_JAVA, OPEN_VERIFY),
        _cause("multiple_forge_args", OPEN_VERIFY),
        _cause("incomplete_forge_installation", OPEN_VERIFY, RETRY_LAUNCH),
        _cause("extracted_mod_file", OPEN_INSTANCE_FOLDER, DISABLE_RECENT_MODS),
        _cause("missing_mixin_bootstrap", OPEN_VERIFY, DISABLE_RECENT_MODS),
        _cause("invalid_mod_file_name", OPEN_INSTANCE_FOLDER),
        _cause("night_config_bug", OPEN_INSTANCE_FOLDER, DISABLE_RECENT_MODS),
        _cause("too_many_mods_id_limit", OPEN_INSTANCE_FOLDER, DISABLE_RECENT_MODS),
        _cause("manual_debug_crash"),
        _cause("file_validation_failed", OPEN_VERIFY),
        _cause("confirmed_mod_crash", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("mod_config_crash", OPEN_INSTANCE_FOLDER, DISABLE_RECENT_MODS),
        _cause("mod_mixin_failed", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("suspected_mod_crash", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("missing_dependency", OPEN_INSTANCE_FOLDER, DISABLE_RECENT_MODS),
        _cause("incompatible_mods", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("duplicate_mods", OPEN_INSTANCE_FOLDER, DISABLE_RECENT_MODS),
        _cause("mod_loader_error", OPEN_VERIFY, OPEN_INSTANCE_FOLDER),
        _cause("mod_initialization_failed", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("forge_error", OPEN_INSTANCE_FOLDER, OPEN_VERIFY),
        _cause("fabric_solution", OPEN_INSTANCE_FOLDER),
        _cause("stack_keywords", DISABLE_RECENT_MODS, OPEN_INSTANCE_FOLDER),
        _cause("specific_block_crash", OPEN_INSTANCE_FOLDER),
        _cause("specific_entity_crash", OPEN_INSTANCE_FOLDER),
        _cause("short_output", OPEN_INSTANCE_FOLDER, RETRY_LAUNCH),
        _cause("unknown"),
    )
}

__all__ = ["CAUSES", "Cause"]
