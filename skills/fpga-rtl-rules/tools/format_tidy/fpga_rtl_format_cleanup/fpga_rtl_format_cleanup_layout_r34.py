# -*- coding: utf-8 -*-
"""用途：将 R34 判定的 case 项分隔符与同行语句对齐到四空格制表位。"""

from fpga_rtl_format_check_layout_r34 import case_assign_targets, targets
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R34"
TITLE = "case 项标签与分隔冒号对齐"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw

    edits = []
    for row, sep_ch, sep_idx, lhs_len, sep_col, body_col, has_body, target_sep, target_body in targets(source):
        line_start = source.starts[row]
        line = source.lines[row]
        line_no_eol = line.rstrip("\r\n")

        ws_before = sep_idx
        while ws_before > 0 and line[ws_before - 1] in (" ", "\t"):
            ws_before -= 1

        if sep_ch == ":":
            if has_body:
                if sep_col != target_sep or body_col != target_body:
                    ws_after = sep_idx + 1
                    while ws_after < len(line_no_eol) and line[ws_after] in (" ", "\t"):
                        ws_after += 1
                    gap_before = " " * (target_sep - lhs_len)
                    gap_after = " " * (target_body - target_sep - 1)
                    edits.append((line_start + ws_before, line_start + ws_after, gap_before + ":" + gap_after))
            else:
                if line[sep_idx + 1:len(line_no_eol)].strip() == "" and (
                    sep_col != target_sep or len(line_no_eol) > sep_idx + 1
                ):
                    edits.append((line_start + ws_before, line_start + len(line_no_eol), " " * (target_sep - lhs_len) + ":"))
        else:
            if sep_col != target_sep:
                edits.append((line_start + ws_before, line_start + sep_idx + 1, " " * (target_sep - lhs_len) + ","))

    if edits:
        source = Source(apply_edits(source, edits), ext)

    assign_edits = []
    for row, lhs_end_idx, op_idx, op_end_idx, rhs_idx, op_text, cur_lhs_end, cur_op_col, cur_rhs_col, has_rhs, target_eq, target_rhs in case_assign_targets(source):
        line_start = source.starts[row]
        if has_rhs:
            if cur_op_col != target_eq or cur_rhs_col != target_rhs:
                gap_before = " " * max(1, target_eq - cur_lhs_end)
                gap_after = " " * max(1, target_rhs - target_eq - len(op_text))
                assign_edits.append((line_start + lhs_end_idx, line_start + rhs_idx, gap_before + op_text + gap_after))
        elif cur_op_col != target_eq:
            gap_before = " " * max(1, target_eq - cur_lhs_end)
            assign_edits.append((line_start + lhs_end_idx, line_start + op_end_idx, gap_before + op_text))

    return apply_edits(source, assign_edits) if assign_edits else source.raw
