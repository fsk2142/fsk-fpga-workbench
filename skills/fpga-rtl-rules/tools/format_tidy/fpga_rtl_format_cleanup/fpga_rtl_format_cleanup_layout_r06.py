# -*- coding: utf-8 -*-
"""用途：机械修正普通声明与带属性声明的字段列位。"""

from fpga_rtl_format_check_layout_r06 import declaration_targets
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R06"
TITLE = "声明列对齐"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw

    edits = []
    for row, fields in declaration_targets(source):
        if not fields:
            continue
        line = source.code_lines[row].rstrip("\r\n")
        if any(source.lines[row][ws_start:start].strip(" \t") for _, ws_start, start, _, _ in fields):
            continue
        if all(len(line[:start].expandtabs(4)) == expected for _, _, start, _, expected in fields):
            continue

        base = source.starts[row]
        prev_shift = 0
        row_edits = []
        for _, ws_start, start, _end, expected in fields:
            actual_ws_col = len(line[:ws_start].expandtabs(4)) + prev_shift
            gap = expected - actual_ws_col
            if (ws_start == 0 and gap < 0) or (ws_start > 0 and gap < 1):
                row_edits.clear()
                break
            actual_col = len(line[:start].expandtabs(4))
            row_edits.append((base + ws_start, base + start, " " * gap))
            prev_shift = expected - actual_col
        edits.extend(row_edits)

    return apply_edits(source, edits) if edits else raw
