# -*- coding: utf-8 -*-
"""用途：检查 R08 等号列，输出可定位的源码诊断。"""

import re
from collections import Counter

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_check_layout_r59 import ASSIGN


RULE_ID = "R08"
TITLE = "等号列"
CATEGORY = "layout"
COVERAGE = "partial"


def assign_columns(source, group):
    """成组 assign 的等号须对齐到同一 4 空格制表位（>= 最长左侧后 1 个制表位）。"""
    if len(group) < 2:
        return
    columns = Counter(column for _, column, _ in group)
    max_lhs = max(lhs_len for _, _, lhs_len in group)
    min_grid = ((max_lhs // 4) + 1) * 4
    target = min((column for column in columns if column >= min_grid and column % 4 == 0),
                 key=lambda column: (-columns[column], column), default=min_grid)
    for position, column, _ in group:
        if column != target:
            if column % 4 != 0 or column < min_grid:
                yield Finding(
                    position,
                    position + 1,
                    f"连续赋值组的等号应落在 4 空格制表位（第 {target + 1} 列，最长左侧后补 1–4 空格），实际为第 {column + 1} 列。",
                )
            else:
                yield Finding(
                    position,
                    position + 1,
                    f"连续赋值组的等号应对齐到第 {target + 1} 列，实际为第 {column + 1} 列。",
                )


def check(source):
    """按完整赋值语句分组，组内空行保留。"""
    group = []
    previous_end = 0
    previous_indent = None
    for assignment in ASSIGN.finditer(source.code):
        start, end = assignment.span()
        before = source.text[start:assignment.start(1)]
        indent = len(before) - len(before.lstrip(" \t"))
        if source.text[previous_end:start].strip() or indent != previous_indent:
            yield from assign_columns(source, group)
            group.clear()
        group.append((assignment.start(1), len(before.expandtabs(4)), len(before.rstrip(" \t").expandtabs(4))))
        previous_end = end
        previous_indent = indent
    yield from assign_columns(source, group)

    # 参数组保留原有的候选诊断，等号可能还受声明列约束。
    group=[]
    for i,line in enumerate(source.code_lines+[""]):
        m=re.match(r"[ \t]*(?:parameter|localparam)\b[^=\r\n]*(?<![<>=!])=(?!=)",line)
        if m:
            group.append((i,m.end()-1))
            continue
        for row,col in group[1:]:
            if col!=group[0][1]:
                yield source.line(row,"相邻同类赋值号存在不同列，需核对是否属于同组。","review",None)
        group=[]


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
