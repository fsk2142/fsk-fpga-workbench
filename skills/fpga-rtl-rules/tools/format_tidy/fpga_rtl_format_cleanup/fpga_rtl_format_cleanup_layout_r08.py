# -*- coding: utf-8 -*-
"""用途：将 R08 判定的成组 assign 等号与右侧表达式对齐到四空格制表位。"""

from itertools import chain

from fpga_rtl_format_check_layout_r08 import assign_targets, param_targets
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R08"
TITLE = "等号列与右侧制表位对齐"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw

    edits = []
    for eq_pos, ws_before_start, lhs_len, eq_col, rhs_ws_end, rhs_col, has_same_line_rhs, target_eq, target_rhs in chain(assign_targets(source), param_targets(source)):
        edit = None
        if has_same_line_rhs:
            if eq_col != target_eq or rhs_col != target_rhs:
                edit = (
                    ws_before_start,
                    rhs_ws_end,
                    " " * (target_eq - lhs_len) + "=" + " " * (target_rhs - target_eq - 1),
                )
        elif eq_col != target_eq:
            edit = (
                ws_before_start,
                eq_pos + 1,
                " " * (target_eq - lhs_len) + "=",
            )
        if edit is None:
            continue
        row = source.point(eq_pos)["line"] - 1
        base = source.starts[row]
        code_line = source.code_lines[row].rstrip("\r\n")
        code_len = len(code_line.rstrip(" \t").expandtabs(4))
        rel_s = edit[0] - base
        rel_e = edit[1] - base
        new_code_line = code_line[:rel_s] + edit[2] + code_line[rel_e:]
        new_len = len(new_code_line.rstrip(" \t").expandtabs(4))
        if new_len > 128 and (new_len > code_len or code_len <= 128):
            continue
        edits.append(edit)

    return apply_edits(source, edits) if edits else raw
