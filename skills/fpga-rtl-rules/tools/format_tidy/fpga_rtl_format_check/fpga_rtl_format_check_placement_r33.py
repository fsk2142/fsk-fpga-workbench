# -*- coding: utf-8 -*-
"""用途：检查 R33 同级功能组之间留一空行，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import blocks, directives, is_tag_heading, nearest_comments, standalone_comments


RULE_ID = "R33"
TITLE = "同级功能组之间留一空行"
CATEGORY = "placement"
COVERAGE = "partial"


def r33_targets(source):
    """返回需要调整为单一空行的 (前代码行, 目标行, 原因) 列表。"""
    targets = []
    flagged = set()
    headings = [row for row, text, _ in standalone_comments(source) if is_tag_heading(text)]
    boundaries = sorted({i for row, _ in source.boxes for i in range(row - 1, row + 2)}
                        | {row for row, _, _ in directives(source)})
    for start, middle, stop in zip(headings, headings[1:], [*headings[2:], len(source.lines)]):
        if any(start < row <= middle for row in boundaries):
            continue
        first_indent = len(source.lines[start]) - len(source.lines[start].lstrip(" \t"))
        second_indent = len(source.lines[middle]) - len(source.lines[middle].lstrip(" \t"))
        if first_indent != second_indent:
            continue
        stop = min(next((row for row in boundaries if row > middle), stop), stop)
        if not any(line.strip() and not re.match(r"\s*end(?:module|package|function|task|generate|case)?\b", line)
                   for line in source.code_lines[middle+1:stop]):
            continue
        last = middle - 1
        while last > start and not source.lines[last].strip():
            last -= 1
        if last > start and last != middle - 2 and re.search(r";\s*$|\bend\s*$", source.code_lines[last]):
            flagged.add(middle)
            targets.append((last, middle, "相邻同级功能组之间应留一个空行。"))

    blk_rows = list(blocks(source))
    for prev_blk, next_blk in zip(blk_rows, blk_rows[1:]):
        if any(prev_blk < row < next_blk for row in boundaries):
            continue
        comments = nearest_comments(source, next_blk)
        anchor = comments[0] if comments else next_blk
        if anchor in flagged or anchor <= 0:
            continue
        if source.lines[anchor - 1].strip() and re.search(
            r";\s*$|\bend(?:generate|function|task)?\s*$", source.code_lines[anchor - 1]
        ):
            flagged.add(anchor)
            targets.append((anchor - 1, anchor, "相邻过程块之间应留一个空行。"))
    return targets


def check(source):
    """比较相邻且有代码的同级副标题/标签组及相邻过程块。"""
    for _, target_row, reason in r33_targets(source):
        yield source.line(target_row, reason)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
