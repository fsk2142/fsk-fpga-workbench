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
    edits = []
    bases = {}
    exact = {}
    inline_questions = []
    for row, expected in targets(source, None, None, bases, exact, inline_questions).items():
        expected = exact.get(row, bases.get(row, expected))
        code = source.code_lines[row]
        prefix = re.match(r"[ \t]*", source.lines[row])[0]
        if code.startswith(prefix) and code[len(prefix):].strip() and not code[len(prefix)].isspace():
            start = source.starts[row]
            edits.append((start, start + len(prefix), " " * expected))
    if edits:
        source = Source(apply_edits(source, edits), ext)
    inline_questions = []
    targets(source, None, None, None, None, inline_questions)
    q_edits = []
    for _row, tok_start, actual_col, target_q in inline_questions:
        if target_q > actual_col:
            q_edits.append((tok_start, tok_start, " " * (target_q - actual_col)))
    return apply_edits(source, q_edits) if q_edits else source.raw

