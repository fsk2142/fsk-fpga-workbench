# -*- coding: utf-8 -*-
"""用途：检查 V22c 非打拍寄存器禁止滥用 _d/_stageN_d 后缀，输出可定位的源码诊断。"""

from bisect import bisect_right
from collections import defaultdict
import re

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_check_naming_v22 import DECLARATION, SINGLE_BIT_RANGE, family
from fpga_rtl_format_check_naming_v22b import (
    DATA_STEM_RE,
    _classify_write,
    _collect_signal_drives,
    _stems_compatible,
)


RULE_ID = "V22c"
TITLE = "非打拍寄存器禁止滥用 _d 后缀"
CATEGORY = "naming"
COVERAGE = "partial"

D_SUFFIX_RE = re.compile(r"(?:_stage\d+)?_d$")
AXIS_SIDEBAND_SRC_RE = re.compile(
    r"^(?:s|m)_axis(?:_[a-z0-9]+)*_t(?:last|keep|strb|user|id|dest)$", re.I
)


def _is_axis_sideband(name, upstreams):
    return (
        len(upstreams) == 1
        and bool(AXIS_SIDEBAND_SRC_RE.fullmatch(upstreams[0]))
        and _stems_compatible(name, upstreams[0])
    )


def check(source):
    """拦截非打拍寄存器滥用 _d/_stageN_d 后缀（FSK 单一语义口径）。"""
    units, comb_assign, comb_proc, clocked_writes = _collect_signal_drives(source)
    for declaration in DECLARATION.finditer(source.code):
        name = declaration["name"]
        if not D_SUFFIX_RE.search(name):
            continue
        scope = bisect_right(units, declaration.start("name"))
        if (scope, name) not in clocked_writes:
            if (scope, name) in comb_assign:
                yield Finding(
                    *declaration.span("name"),
                    f"`{name}` 由组合 assign 驱动而非数据打拍寄存器，禁止使用 `_d` 后缀，请改用裸语义名。",
                )
            elif (scope, name) in comb_proc:
                yield Finding(
                    *declaration.span("name"),
                    f"`{name}` 在组合过程中赋值而非数据打拍寄存器，禁止使用 `_d` 后缀，请改用裸语义名。",
                )
            continue

        entries = clocked_writes[scope, name]
        kinds = defaultdict(list)
        for lhs_text, rhs in entries:
            kind, detail = _classify_write(name, lhs_text, rhs)
            kinds[kind].append(detail)

        if kinds["next_state"]:
            src = kinds["next_state"][0]
            yield Finding(
                *declaration.span("name"),
                f"`{name}` 采样次态变量 `{src}`，属于独立状态寄存器而非数据打拍副本；请去掉 `_d` 后缀改用裸语义名。",
            )
            continue

        if kinds["expr"] or kinds["self_shift"]:
            snippet = (kinds["expr"] or kinds["self_shift"])[0][:48]
            yield Finding(
                *declaration.span("name"),
                f"`{name}` 由运算/表达式驱动（如 `{snippet}`），属于独立功能寄存器而非数据打拍副本；"
                "请去掉 `_d` 后缀改用裸语义名（或若确属特殊例外请加 `// WAIVE[V22c]:`）。",
            )
            continue

        if not kinds["single_copy"]:
            yield Finding(
                *declaration.span("name"),
                f"`{name}` 仅被常量或枚举状态赋值，属于独立状态/标志寄存器而非数据打拍副本；请去掉 `_d` 后缀改用裸语义名。",
            )
            continue

        ranges = re.findall(r"\[[^\]]+\]", declaration["width"])
        is_single_bit = all(SINGLE_BIT_RANGE.fullmatch(item) for item in ranges)
        stem = family(name)
        is_data_stem = bool(DATA_STEM_RE.search(stem))
        upstreams = list(dict.fromkeys(kinds["single_copy"]))

        if is_single_bit and not is_data_stem:
            if not _is_axis_sideband(name, upstreams):
                yield Finding(
                    *declaration.span("name"),
                    f"单比特非数据信号 `{name}` 采样 `{upstreams[0]}`，控制打拍请改用 `_r` 后缀，"
                    "若为独立寄存器请使用裸语义名。",
                )
            continue

        if all(_stems_compatible(name, src) for src in upstreams):
            continue

        yield Finding(
            *declaration.span("name"),
            f"`{name}` 采样不同词根信号 `{upstreams[0]}`，请核对是否为数据打拍副本或应改为裸语义名。",
            "review",
            None,
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
