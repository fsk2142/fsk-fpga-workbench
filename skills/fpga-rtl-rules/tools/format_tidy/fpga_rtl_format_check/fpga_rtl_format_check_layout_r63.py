# -*- coding: utf-8 -*-
"""检查 R63 的四空格网格与调用续行层级，保留 R32 和 R59 的布局。"""

import re

from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import directives, read_list
from fpga_rtl_format_check_layout_r32 import operator_targets as r32_operator_targets
from fpga_rtl_format_check_layout_r59 import targets as r59_targets


RULE_ID = "R63"
TITLE = "续行缩进四空格网格"
CATEGORY = "layout"
COVERAGE = "partial"


def call_floors(source):
    """只对可配对的调用续行推导最小缩进。表格、条件区和独立闭括号各自处理。"""
    floors = {}
    directive_rows = {row for row, _, _ in directives(source)}
    assignment_call = r"(?m)^[ \t]*(?:assign[ \t]+)?[A-Za-z_$][\w$]*(?:[ \t]*\[[^\r\n\]]+\])*[ \t]*(?:=(?!=)|<=)[ \t]*[$\w]+[ \t]*\("
    for match in re.finditer(assignment_call, source.code):
        opening = match.end() - 1
        closing, _ = read_list(source.code, opening)
        if closing is None:
            continue
        first = source.point(opening)["line"] - 1
        last = source.point(closing)["line"] - 1
        if first == last or any(first <= row <= last for row in directive_rows):
            continue
        line = source.code_lines[first]
        floor = len(line) - len(line.lstrip(" ")) + 4
        floor = (floor + 3) // 4 * 4
        for row in range(first + 1, last + 1):
            if source.code_lines[row].lstrip().startswith(")"):
                continue
            floors[row] = max(floor, floors.get(row, 0))
    return floors


def targets(source):
    """返回已确认需要改缩进前缀的物理行及目标空格数。"""
    # R59 给出的期望列是**语义锚点**，不一定是 4 的倍数。
    # 这些行一律由 R59 判定，R63 放过 —— 判据取自 R59 的 targets()，
    # 普通分组圆括号后的直接换行由 R59 报告，函数调用括号内的参数续行由 R63 按四空格网格检查。
    # `grouped` 收「跨行分组括号内的三目」：这些行 R59 接受「基准列之后、四空格网格」，
    # 而落不落在那个网格上正是本规则的判据 —— 所以它们不能整行让给 R59。
    grouped = {}
    owned_rows = set(r59_targets(source, None, grouped)) - set(grouped)
    owned_rows.update(row for row, _, _ in r32_operator_targets(source))
    floors = call_floors(source)

    for index, line in enumerate(source.code_lines):
        if not line.strip() or index in owned_rows or "\t" in line:
            continue
        stripped = line.lstrip(" ")
        lead = len(line) - len(stripped)
        target = max(lead // 4 * 4, floors.get(index, 0))
        if target != lead:
            yield index, lead, target


def check(source):
    """制表符由 V16a 处理，R63 报告可确认的网格与续行深度。"""
    for index, lead, target in targets(source):
        yield source.line(index, f"前导空格为 {lead} 个，续行网格或层级要求 {target} 个。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
