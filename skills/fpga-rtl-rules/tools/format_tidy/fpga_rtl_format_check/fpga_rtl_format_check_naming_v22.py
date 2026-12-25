# -*- coding: utf-8 -*-
"""用途：检查 V22 延迟与 valid 后缀，输出可定位的源码诊断。"""

import re
from bisect import bisect_right
from collections import defaultdict

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import processes, writes
from fpga_rtl_format_check_layout_r59 import ASSIGN


RULE_ID = "V22"
TITLE = "延迟与 valid 后缀"
CATEGORY = "naming"
COVERAGE = "partial"

DECLARATION = re.compile(
    r"^[ \t]*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)[ \t]*)*"
    r"(?:wire|logic|reg|bit)[ \t]+(?:(?:signed|unsigned)[ \t]+)?"
    r"(?P<width>(?:\[[^\]\r\n]+\][ \t]*)*)(?P<name>[A-Za-z_]\w*)[ \t]*(?:;|=(?!=))",
    re.M,
)
COPY = re.compile(r"\s*([A-Za-z_]\w*)\s*;")
LEGACY_STAGE = re.compile(r"_(?:[drqp]\d+|(?:delay|pipe|reg|registered)(?:_?\d+)?)$")
STAGE_SUFFIX = re.compile(r"(?:_stage\d+_d|_r+|_d)$")
SINGLE_BIT_RANGE = re.compile(r"\[\s*(\d+)\s*:\s*\1\s*\]")


def family(name, source=False):
    """取阶段名称之前的词根，组合源允许带 _c。"""
    if source:
        name = re.sub(r"^i_", "", name)
        name = re.sub(r"_c$", "", name)
    return LEGACY_STAGE.sub("", STAGE_SUFFIX.sub("", name))


def stage_of(scope, name, stem, copies, clocked):
    """仅沿同一词根的直接采样链计算阶段。"""
    seen = set()
    while (scope, name) in copies:
        if name in seen:
            return None
        seen.add(name)
        sources = copies[scope, name]
        if len(sources) != 1:
            return None
        upstream = next(iter(sources))
        if upstream == name or family(upstream, source=True) != stem:
            return None
        name = upstream
    if not seen:
        return None
    if (scope, name) in clocked:
        suffix = re.search(r"_([r]+)$|_stage(\d+)_d$|_(?:d|r|p)(\d+)$|(_d)$", name)
        if suffix:
            return len(seen) + (len(suffix[1]) if suffix[1] else int(suffix[2] or suffix[3] or 1))
        return None
    return len(seen)


def check(source):
    """结合时序赋值和声明判断打拍名称。"""
    units = [unit.start(1) for unit in source.units]
    combinational = set()
    for assignment in ASSIGN.finditer(source.code):
        left = re.fullmatch(r"[ \t]*assign[ \t]+([A-Za-z_]\w*)[ \t]*", source.code[assignment.start():assignment.start(1)])
        if left:
            combinational.add((bisect_right(units, assignment.start()), left[1]))
    clocked = set()
    copies = defaultdict(set)
    for opening, end in processes(source):
        if end is None or (opening[1] != "always_ff" and not re.search(
            r"\balways\s*@\s*\(\s*(?:posedge|negedge)\b", opening[0]
        )):
            continue
        scope = bisect_right(units, opening.start())
        for name, operator, _, rhs_start, local in writes(source, opening, end):
            if local or operator != "<=":
                continue
            clocked.add((scope, name))
            if copy := COPY.match(source.code, rhs_start, end):
                copies[scope, name].add(copy[1])
    for declaration in DECLARATION.finditer(source.code):
        name = declaration["name"]
        if re.search(r"(?:_q|_v)$|^v_", name):
            yield Finding(*declaration.span("name"), "项目限制裸 _q、_v 尾缀及 v_ 前缀。")
            continue
        scope = bisect_right(units, declaration.start("name"))
        if (scope, name) not in clocked:
            if (scope, name) in combinational and name.endswith("_c"):
                yield Finding(*declaration.span("name"), f"{name} 由连续赋值驱动，组合量应使用基础名 {name[:-2]}。")
            continue
        legacy = LEGACY_STAGE.search(name)
        stem = family(name)
        stage = stage_of(scope, name, stem, copies, clocked)
        if stage is None:
            if legacy and not legacy[0].startswith("_reg"):
                yield Finding(*declaration.span("name"), f"{name} 使用了不允许的打拍尾缀，请按信号用途和实际阶段命名。")
            continue
        ranges = re.findall(r"\[[^\]]+\]", declaration["width"])
        is_single_bit = all(SINGLE_BIT_RANGE.fullmatch(item) for item in ranges)
        is_data_stem = stem.endswith(("_data", "_tdata", "_byte", "_payload", "_word", "_pkt", "_frame", "_pixel", "_img"))
        control = is_single_bit and not is_data_stem
        suffix = "_" + "r" * stage if control else "_d" if stage == 1 else f"_stage{stage}_d"
        target = stem + suffix
        if name != target:
            # 单比特非数据 _d/_stageN_d 统一由 V22c 独占报告，避免 V22 与 V22c 重复告警
            if control and re.search(r"(?:_stage\d+)?_d$", name):
                continue
            upstream = next(iter(copies[scope, name]))
            yield Finding(*declaration.span("name"),
                          f"{name} 采样 {upstream}，属于第 {stage} 级{'控制信号' if control else '数据'}，应命名为 {target}。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
