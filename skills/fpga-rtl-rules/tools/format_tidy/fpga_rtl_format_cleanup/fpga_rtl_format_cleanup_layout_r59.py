# -*- coding: utf-8 -*-
"""用途：将 R59 判定的续行移到期望列。"""

import re

from fpga_rtl_format_check_layout_r59 import targets
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R59"
TITLE = "续行移到语义对齐列"
CATEGORY = "layout"

LOGICAL_OPEN = re.compile(r"([ \t]+)(&&|\|\|)[ \t]+\($")


def fold_opening(source, opening, operand):
    """合并首操作数。合并后超宽时尝试在前置逻辑运算符前折行。"""
    first = source.point(opening)["line"] - 1
    second = source.point(operand)["line"] - 1
    base = source.starts[first]
    left = source.text[base:opening]
    right = source.lines[second][operand-source.starts[second]:].rstrip("\r\n")
    if len((left + " " + right).expandtabs(4)) <= 128:
        return [(opening, operand, " ")]
    operator = LOGICAL_OPEN.search(source.code[base:opening])
    if not operator or len(left[:operator.start()].expandtabs(4)) > 128:
        return []
    tail = left[operator.start(2):] + " " + right
    eol = source.lines[first][len(source.lines[first].rstrip("\r\n")):]
    candidate = apply_edits(source, [(base+operator.start(), operand, eol + left[operator.start(2):] + " ")])
    bases = {}
    column = targets(Source(candidate, source.suffix), None, None, bases).get(first+1)
    # 两族写法都合规，这里固定选「基准列」——与库内多数写法一致，也让结果可复现。
    column = bases.get(first+1, column)
    if column is not None and len((" "*column + tail).expandtabs(4)) <= 128:
        return [(base+operator.start(), operand, eol + " "*column + left[operator.start(2):] + " ")]
    return []


def _split_inline_colons(source, inline_colons):
    """将未独立起行的顶层三目 ':' 拆到新行并对齐到期望列。"""
    edits = []
    for row, tok_start, expected_col in inline_colons:
        line_start = source.starts[row]
        line = source.lines[row]
        eol = line[len(line.rstrip("\r\n")):] or "\n"
        line_end_no_eol = line_start + len(line.rstrip("\r\n"))

        ws_before = tok_start
        while ws_before > line_start and source.text[ws_before - 1] in (" ", "\t"):
            ws_before -= 1

        sep = ":   "
        if source.text[tok_start + 1:line_end_no_eol].strip() == "":
            next_row = row + 1
            if next_row < len(source.lines) and source.code_lines[next_row].strip() != "":
                next_line = source.lines[next_row]
                next_start = source.starts[next_row] + (len(next_line) - len(next_line.lstrip(" \t")))
                edits.append((ws_before, next_start, eol + " " * expected_col + sep))
        elif source.code[tok_start + 1:line_end_no_eol].strip() != "":
            ws_after = tok_start + 1
            while ws_after < line_end_no_eol and source.text[ws_after] in (" ", "\t"):
                ws_after += 1
            edits.append((ws_before, ws_after, eol + " " * expected_col + sep))
    return edits


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    while True:
        opening_breaks = []
        targets(source, opening_breaks)
        for opening, operand in reversed(opening_breaks):
            if patch := fold_opening(source, opening, operand):
                source = Source(apply_edits(source, patch), ext)
                break
        else:
            break

    inline_colons = []
    targets(source, inline_colons=inline_colons)
    if inline_colons:
        colon_edits = _split_inline_colons(source, inline_colons)
        if colon_edits:
            source = Source(apply_edits(source, colon_edits), ext)

    edits = []
    bases = {}
    exact = {}
    inline_questions = []
    op_rhs_gaps = []
    lead_gaps = []
    for row, expected in targets(
        source, None, None, bases, exact, inline_questions, None, op_rhs_gaps, lead_gaps
    ).items():
        expected = exact.get(row, bases.get(row, expected))
        code = source.code_lines[row]
        prefix = re.match(r"[ \t]*", source.lines[row])[0]
        if code.startswith(prefix) and code[len(prefix):].strip() and not code[len(prefix)].isspace():
            start = source.starts[row]
            if prefix != " " * expected:
                edits.append((start, start + len(prefix), " " * expected))
    for _row, op_end, rhs_start, op_end_col, _actual_rhs_col, target_rhs in op_rhs_gaps:
        edits.append((op_end, rhs_start, " " * (target_rhs - op_end_col)))
    for _row, tok_start, expr_start, op_str, expected, _actual_expr_col, target_expr_col in lead_gaps:
        op_len = len(op_str)
        edits.append((tok_start + op_len, expr_start, " " * (target_expr_col - expected - op_len)))
    if edits:
        source = Source(apply_edits(source, edits), ext)
    inline_questions = []
    targets(source, None, None, None, None, inline_questions)
    q_edits = []
    for _row, tok_start, actual_col, target_q in inline_questions:
        if target_q > actual_col:
            q_edits.append((tok_start, tok_start, " " * (target_q - actual_col)))
    return apply_edits(source, q_edits) if q_edits else source.raw

