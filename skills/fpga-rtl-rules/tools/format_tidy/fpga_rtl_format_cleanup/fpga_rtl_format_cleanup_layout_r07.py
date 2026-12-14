# -*- coding: utf-8 -*-
"""用途：机械修正同一例化端口连接的左括号与右括号 4 空格制表位对齐。"""

from fpga_rtl_format_check_layout_r07 import instance_targets
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R07"
TITLE = "实例端口列对齐"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw

    edits = []
    for name_end_pos, left, right, name_end_col, value, left_column, right_column in instance_targets(source):
        if source.text[name_end_pos:left].strip(" \t") or "//" in value or "/*" in value:
            continue
        actual_left = source.point(left)["column"] - 1
        actual_right = source.point(right)["column"] - 1
        if actual_left == left_column and actual_right == right_column:
            continue
        if value:
            gap_right = right_column - (left_column + 2 + len(value))
            if gap_right < 1:
                continue
            replacement = " " * (left_column - name_end_col) + "( " + value + " " * gap_right + ")"
        else:
            gap_right = right_column - (left_column + 1)
            if gap_right < 0:
                continue
            replacement = " " * (left_column - name_end_col) + "(" + " " * gap_right + ")"
        edits.append((name_end_pos, right + 1, replacement))

    return apply_edits(source, edits) if edits else raw
