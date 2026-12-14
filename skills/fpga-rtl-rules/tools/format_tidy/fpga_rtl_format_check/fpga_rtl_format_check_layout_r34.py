# -*- coding: utf-8 -*-
"""用途：检查 R34 case 项标签、分隔符与同行语句的四空格制表位对齐。"""

import re
from collections import Counter

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import next_tab_stop, read_list


RULE_ID = "R34"
TITLE = "case 项标签与分隔冒号"
CATEGORY = "layout"
COVERAGE = "partial"

BASED_LITERAL = re.compile(r"(?:[0-9][0-9_]*)?'[sS]?[bBoOdDhH][ \t]*[0-9a-fA-FxXzZ?_]+")
BLOCK_KW = re.compile(r"\b(?:begin|end)\b")
CASE_TOKEN = re.compile(r"\b(?:case[xz]?\s*\(|endcase\b)")
CASE_BODY_ASSIGN = re.compile(
    r"^(?P<lhs>(?:[A-Za-z_]\w*(?:[ \t]*\[[^\r\n\]]+\]|\.\w+)*|\{[^{};\r\n]+\}))([ \t]*)(?P<op><=|=(?!=))([ \t]*)"
)
CASE_NON_LHS = frozenset({
    "if", "else", "for", "while", "case", "casex", "casez", "unique", "priority",
    "begin", "end", "default", "return", "assert", "assume", "cover",
})


def _case_ranges(code):
    """返回所有 case/casex/casez ... endcase 的 (opening, body_start, body_end)。"""
    stack = []
    for item in CASE_TOKEN.finditer(code):
        if item[0] == "endcase":
            if stack:
                opening, body_start = stack.pop()
                yield opening, body_start, item.start()
        else:
            close, _ = read_list(code, item.end() - 1)
            if close is not None:
                stack.append((item.start(), close + 1))


def _strip_literals_spans(text):
    """返回字面量区间集合用于跳过。"""
    return [(m.start(), m.end()) for m in BASED_LITERAL.finditer(text)]


def _in_spans(idx, spans):
    for a, b in spans:
        if a <= idx < b:
            return True
    return False


def _find_top_level_colon(code_line):
    """返回行内顶层（括号深度 0）case 分隔冒号索引，跳过 ::、+:、-: 与字面量。"""
    spans = _strip_literals_spans(code_line)
    depth = 0
    n = len(code_line)
    i = 0
    while i < n:
        if _in_spans(i, spans):
            i += 1
            continue
        ch = code_line[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == ":" and depth == 0:
            prev = code_line[i - 1] if i > 0 else ""
            nxt = code_line[i + 1] if i + 1 < n else ""
            if prev in {":", "+", "-"} or nxt == ":":
                i += 2 if nxt == ":" else 1
                continue
            return i
        i += 1
    return None


def _find_trailing_comma(code_line):
    """若行尾为顶层（括号深度 0）逗号则返回其索引，否则返回 None。"""
    stripped = code_line.rstrip(" \t")
    if not stripped.endswith(","):
        return None
    spans = _strip_literals_spans(stripped)
    depth = 0
    limit = len(stripped) - 1
    for i in range(limit):
        if _in_spans(i, spans):
            continue
        ch = stripped[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
    return limit if depth == 0 else None


def _has_top_level_semicolon(text):
    spans = _strip_literals_spans(text)
    depth = 0
    for i, ch in enumerate(text):
        if _in_spans(i, spans):
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == ";" and depth == 0:
            return True
    return False


def _case_items(source, body_start, body_end, inner_ranges):
    """提取单个 case 块内的直接项 (row, sep_ch, sep_idx, lhs_len, sep_col, body_col, has_body)。"""
    start_row = source.point(body_start)["line"] - 1
    end_row = source.point(body_end)["line"] - 1
    items = []
    begin_depth = 0
    in_stmt = False

    for row in range(start_row, end_row + 1):
        row_start = source.starts[row]
        if any(a <= row_start < b for a, b in inner_ranges):
            continue
        code_line = source.code_lines[row].rstrip("\r\n")
        if row == start_row:
            tail = source.code[body_start:row_start + len(code_line)]
            if not tail.strip():
                continue
        if row == end_row:
            head = source.code[row_start:body_end]
            if not head.strip():
                continue
        if not code_line.strip() or code_line.lstrip().startswith("`"):
            continue

        if begin_depth > 0:
            for kw in BLOCK_KW.finditer(code_line):
                if kw[0] == "begin":
                    begin_depth += 1
                elif begin_depth > 0:
                    begin_depth -= 1
            continue

        if in_stmt:
            for kw in BLOCK_KW.finditer(code_line):
                if kw[0] == "begin":
                    begin_depth += 1
                elif begin_depth > 0:
                    begin_depth -= 1
            if begin_depth > 0 or _has_top_level_semicolon(code_line):
                in_stmt = False
            continue

        sep_idx = _find_top_level_colon(code_line)
        if sep_idx is not None:
            lhs = code_line[:sep_idx].rstrip(" \t")
            lhs_len = len(lhs.expandtabs(4))
            sep_col = len(code_line[:sep_idx].expandtabs(4))
            rhs_raw = code_line[sep_idx + 1:]
            rhs_stripped = rhs_raw.lstrip(" \t")
            has_body = bool(rhs_stripped)
            body_col = (
                len(code_line[:sep_idx + 1 + (len(rhs_raw) - len(rhs_stripped))].expandtabs(4))
                if has_body else None
            )
            items.append((row, ":", sep_idx, lhs_len, sep_col, body_col, has_body))
            for kw in BLOCK_KW.finditer(rhs_stripped):
                if kw[0] == "begin":
                    begin_depth += 1
                elif begin_depth > 0:
                    begin_depth -= 1
            if begin_depth == 0 and (not rhs_stripped or not _has_top_level_semicolon(rhs_stripped)):
                in_stmt = True
            continue

        comma_idx = _find_trailing_comma(code_line)
        if comma_idx is not None:
            lhs = code_line[:comma_idx].rstrip(" \t")
            lhs_len = len(lhs.expandtabs(4))
            sep_col = len(code_line[:comma_idx].expandtabs(4))
            items.append((row, ",", comma_idx, lhs_len, sep_col, None, False))

    return items


def targets(source):
    """产出 case 项的对齐目标 (row, sep_ch, sep_idx, lhs_len, sep_col, body_col, has_body, target_sep, target_body)。"""
    ranges = list(_case_ranges(source.code))
    for idx, (opening, body_start, body_end) in enumerate(ranges):
        inner = [(s, e) for j, (s, _, e) in enumerate(ranges) if j != idx and opening < s and e < body_end]
        items = _case_items(source, body_start, body_end, inner)
        if not items:
            continue
        max_lhs = max(it[3] for it in items)
        min_grid = next_tab_stop(max_lhs)
        columns = Counter(it[4] for it in items)
        target_sep = min(
            (c for c in columns if c >= min_grid and c % 4 == 0),
            key=lambda c: (-columns[c], c),
            default=min_grid,
        )
        target_body = next_tab_stop(target_sep)
        for it in items:
            yield (*it, target_sep, target_body)


def case_assign_targets(source):
    """产出 case 块内同行赋值语句的 '=' / '<=' 与右侧表达式 4 空格制表位目标。"""
    ranges = list(_case_ranges(source.code))
    for idx, (opening, body_start, body_end) in enumerate(ranges):
        inner = [(s, e) for j, (s, _, e) in enumerate(ranges) if j != idx and opening < s and e < body_end]
        items = _case_items(source, body_start, body_end, inner)
        if not items:
            continue
        max_lhs_lbl = max(it[3] for it in items)
        min_grid = ((max_lhs_lbl // 4) + 1) * 4
        columns = Counter(it[4] for it in items)
        target_sep = min(
            (c for c in columns if c >= min_grid and c % 4 == 0),
            key=lambda c: (-columns[c], c),
            default=min_grid,
        )
        target_body = ((target_sep // 4) + 1) * 4

        assign_rows = []
        for row, sep_ch, sep_idx, _lhs_len, _sep_col, body_col, has_body in items:
            if sep_ch != ":" or not has_body:
                continue
            code_line = source.code_lines[row].rstrip("\r\n")
            raw_line = source.lines[row].rstrip("\r\n")
            rhs_raw = code_line[sep_idx + 1:]
            lead_ws = len(rhs_raw) - len(rhs_raw.lstrip(" \t"))
            body_idx = sep_idx + 1 + lead_ws
            m = CASE_BODY_ASSIGN.match(code_line[body_idx:])
            if not m:
                continue
            lhs_text = m.group("lhs")
            if not lhs_text.startswith("{"):
                head = re.match(r"[A-Za-z_]\w*", lhs_text)
                if head and head[0] in CASE_NON_LHS:
                    continue
            op_text = m.group("op")
            lhs_end_idx = body_idx + m.end("lhs")
            op_idx = body_idx + m.start("op")
            op_end_idx = body_idx + m.end("op")
            tail_raw = raw_line[op_end_idx:]
            tail_stripped = tail_raw.lstrip(" \t")
            has_rhs = bool(code_line[op_end_idx:].strip()) or (bool(tail_stripped) and not tail_stripped.startswith(("//", "/*")))
            ws_after_op = len(tail_raw) - len(tail_stripped)
            rhs_idx = op_end_idx + ws_after_op
            cur_lhs_end_col = len(code_line[:lhs_end_idx].expandtabs(4))
            cur_op_col = len(code_line[:op_idx].expandtabs(4))
            cur_rhs_col = len(raw_line[:rhs_idx].expandtabs(4)) if has_rhs else None
            # Expected LHS end once body is at target_body
            proj_lhs_end = target_body + len(lhs_text.expandtabs(4))
            assign_rows.append((
                row, lhs_end_idx, op_idx, op_end_idx, rhs_idx, op_text,
                cur_lhs_end_col, cur_op_col, cur_rhs_col, has_rhs, proj_lhs_end,
            ))
        if not assign_rows:
            continue
        max_proj_lhs = max(r[10] for r in assign_rows)
        target_eq = next_tab_stop(max_proj_lhs)
        for row, lhs_end_idx, op_idx, op_end_idx, rhs_idx, op_text, cur_lhs_end, cur_op_col, cur_rhs_col, has_rhs, _ in assign_rows:
            target_rhs = next_tab_stop(target_eq + len(op_text))
            yield (
                row, lhs_end_idx, op_idx, op_end_idx, rhs_idx, op_text,
                cur_lhs_end, cur_op_col, cur_rhs_col, has_rhs, target_eq, target_rhs,
            )


def check(source):
    """检查每个 case 块内的分隔符、同行语句及赋值运算符是否对齐到连续的四空格制表位。"""
    for row, sep_ch, sep_idx, _lhs_len, sep_col, body_col, has_body, target_sep, target_body in targets(source):
        line_start = source.starts[row]
        if sep_col != target_sep:
            yield Finding(
                line_start + sep_idx,
                line_start + sep_idx + 1,
                f"case 项分隔符 '{sep_ch}' 应对齐到 4 空格制表位（第 {target_sep + 1} 列），实际为第 {sep_col + 1} 列。",
            )
        elif sep_ch == ":" and has_body and body_col != target_body:
            yield Finding(
                line_start + sep_idx,
                line_start + sep_idx + 1,
                f"case 项冒号后的同行语句/begin 应对齐到下一个 4 空格制表位（第 {target_body + 1} 列），实际为第 {body_col + 1} 列。",
            )
    for row, _lhs_end_idx, op_idx, op_end_idx, rhs_idx, op_text, _cur_lhs_end, cur_op_col, cur_rhs_col, has_rhs, target_eq, target_rhs in case_assign_targets(source):
        line_start = source.starts[row]
        if cur_op_col != target_eq:
            yield Finding(
                line_start + op_idx,
                line_start + op_end_idx,
                f"case 项赋值运算符 '{op_text}' 应对齐到 4 空格制表位（第 {target_eq + 1} 列），实际为第 {cur_op_col + 1} 列。",
            )
        elif has_rhs and cur_rhs_col != target_rhs:
            yield Finding(
                line_start + op_idx,
                line_start + rhs_idx,
                f"case 项赋值右侧表达式应对齐到下一个 4 空格制表位（第 {target_rhs + 1} 列），实际为第 {cur_rhs_col + 1} 列。",
            )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
