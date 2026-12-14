# -*- coding: utf-8 -*-
"""用途：检查 R08 等号列，输出可定位的源码诊断。"""

import re
from collections import Counter

from fpga_rtl_format_common import Finding, INLINE_WAIVER, run
from fpga_rtl_format_common.layout import next_tab_stop
from fpga_rtl_format_check_layout_r59 import ASSIGN


RULE_ID = "R08"
TITLE = "等号列"
CATEGORY = "layout"
COVERAGE = "partial"


PARAM_LINE = re.compile(r"^[ \t]*(?:parameter|localparam)\b")
BASED_LITERAL = re.compile(r"(?:[0-9][0-9_]*)?'[sS]?[bBoOdDhH][ \t]*[0-9a-fA-FxXzZ?_]+")


def _find_top_level_eq(line_no_eol):
    """返回行内括号深度为 0 的普通赋值 '=' 索引，跳过 ==/!=/>=/<= 与字面量。"""
    spans = [(m.start(), m.end()) for m in BASED_LITERAL.finditer(line_no_eol)]
    depth = 0
    n = len(line_no_eol)
    for i, ch in enumerate(line_no_eol):
        if any(a <= i < b for a, b in spans):
            continue
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "=" and depth == 0:
            prev = line_no_eol[i - 1] if i > 0 else ""
            nxt = line_no_eol[i + 1] if i + 1 < n else ""
            if prev not in "<>=!" and nxt != "=":
                return i
    return None


def _emit_group_targets(groups):
    for g in groups:
        max_lhs = max(item[2] for item in g)
        target_eq = next_tab_stop(max_lhs)
        target_rhs = next_tab_stop(target_eq)
        for eq_pos, ws_before_start, lhs_len, eq_col, rhs_ws_end, rhs_col, has_same_line_rhs in g:
            yield (eq_pos, ws_before_start, lhs_len, eq_col, rhs_ws_end, rhs_col,
                   has_same_line_rhs, target_eq, target_rhs)


def _is_group_bridge(between):
    """相邻语句间无空行、仅隔 // WAIVE[...] 行时仍视为同一组。"""
    mid_lines = between.replace("\r\n", "\n").replace("\r", "\n").split("\n")[1:-1]
    return all(INLINE_WAIVER.match(ln.lstrip(" \t")) for ln in mid_lines)


def assign_targets(source):
    """产出单个或成组 assign 的对齐目标 (eq_pos, ws_before_start, lhs_len, eq_col, rhs_ws_end, rhs_col, has_same_line_rhs, target_eq, target_rhs)。"""
    groups = []
    group = []
    previous_end = 0
    previous_indent = None
    for assignment in ASSIGN.finditer(source.code):
        start, end = assignment.span()
        before = source.text[start:assignment.start(1)]
        indent = len(before) - len(before.lstrip(" \t"))
        if previous_indent is not None and (not _is_group_bridge(source.text[previous_end:start]) or indent != previous_indent):
            if group:
                groups.append(group)
            group = []
        lhs_no_ws = before.rstrip(" \t")
        eq_pos = assignment.start(1)
        eq_row = source.point(eq_pos)["line"] - 1
        line_no_eol = source.code_lines[eq_row].rstrip("\r\n")
        raw_no_eol = source.lines[eq_row].rstrip("\r\n")
        eq_idx = eq_pos - source.starts[eq_row]
        tail_code = line_no_eol[eq_idx + 1:]
        tail_raw = raw_no_eol[eq_idx + 1:]
        tail_stripped = tail_raw.lstrip(" \t")
        has_same_line_rhs = bool(tail_code.strip()) or (bool(tail_stripped) and not tail_stripped.startswith(("//", "/*")))
        ws_len = len(tail_raw) - len(tail_stripped)
        rhs_ws_end = eq_pos + 1 + ws_len
        rhs_col = len(raw_no_eol[:eq_idx + 1 + ws_len].expandtabs(4)) if has_same_line_rhs else None
        group.append((
            eq_pos,
            start + len(lhs_no_ws),
            len(lhs_no_ws.expandtabs(4)),
            len(before.expandtabs(4)),
            rhs_ws_end,
            rhs_col,
            has_same_line_rhs,
        ))
        previous_end = end
        previous_indent = indent
    if group:
        groups.append(group)

    yield from _emit_group_targets(groups)


def param_targets(source):
    """产出单个或连续 parameter/localparam 组的对齐目标（同缩进连续行、多行续行与 // WAIVE 桥接、空行/普通注释/指令分隔）。"""
    groups = []
    group = []
    previous_indent = None
    in_param_stmt = False
    for row, raw in enumerate(source.code_lines):
        line_no_eol = raw.rstrip("\r\n")
        if in_param_stmt:
            if not line_no_eol.strip() and not source.lines[row].strip():
                if group:
                    groups.append(group)
                group = []
                previous_indent = None
                in_param_stmt = False
                continue
            stripped = line_no_eol.rstrip()
            if stripped.endswith((";", ",")):
                in_param_stmt = False
            continue
        if group and INLINE_WAIVER.match(source.lines[row].lstrip(" \t")):
            continue
        if line_no_eol.lstrip().startswith("`") or not PARAM_LINE.match(line_no_eol):
            if group:
                groups.append(group)
            group = []
            previous_indent = None
            continue
        eq_idx = _find_top_level_eq(line_no_eol)
        if eq_idx is None:
            if group:
                groups.append(group)
            group = []
            previous_indent = None
            continue
        before = line_no_eol[:eq_idx]
        indent = len(before) - len(before.lstrip(" \t"))
        if previous_indent is not None and indent != previous_indent:
            if group:
                groups.append(group)
            group = []
        lhs_no_ws = before.rstrip(" \t")
        row_start = source.starts[row]
        eq_pos = row_start + eq_idx
        raw_no_eol = source.lines[row].rstrip("\r\n")
        tail_code = line_no_eol[eq_idx + 1:]
        tail_raw = raw_no_eol[eq_idx + 1:]
        tail_stripped = tail_raw.lstrip(" \t")
        has_same_line_rhs = bool(tail_code.strip()) or (bool(tail_stripped) and not tail_stripped.startswith(("//", "/*")))
        ws_len = len(tail_raw) - len(tail_stripped)
        rhs_ws_end = eq_pos + 1 + ws_len
        rhs_col = len(raw_no_eol[:eq_idx + 1 + ws_len].expandtabs(4)) if has_same_line_rhs else None
        group.append((
            eq_pos,
            row_start + len(lhs_no_ws),
            len(lhs_no_ws.expandtabs(4)),
            len(before.expandtabs(4)),
            rhs_ws_end,
            rhs_col,
            has_same_line_rhs,
        ))
        previous_indent = indent
        if not line_no_eol.rstrip().endswith((";", ",")):
            in_param_stmt = True
    if group:
        groups.append(group)

    yield from _emit_group_targets(groups)


def _check_targets(items, kind_label):
    for eq_pos, _ws_before, _lhs_len, eq_col, _rhs_ws_end, rhs_col, has_same_line_rhs, target_eq, target_rhs in items:
        if eq_col != target_eq:
            if eq_col % 4 != 0 or eq_col < target_eq:
                yield Finding(
                    eq_pos,
                    eq_pos + 1,
                    f"{kind_label}的等号应落在 4 空格制表位（第 {target_eq + 1} 列，最长左侧后补 1–4 空格），实际为第 {eq_col + 1} 列。",
                )
            else:
                yield Finding(
                    eq_pos,
                    eq_pos + 1,
                    f"{kind_label}的等号应对齐到第 {target_eq + 1} 列，实际为第 {eq_col + 1} 列。",
                )
        elif has_same_line_rhs and rhs_col != target_rhs:
            yield Finding(
                eq_pos,
                eq_pos + 1,
                f"{kind_label}等号后的右侧表达式应对齐到下一个 4 空格制表位（第 {target_rhs + 1} 列），实际为第 {rhs_col + 1} 列。",
            )


def check(source):
    """按完整赋值语句及参数/常量分组，核对等号列与右侧制表位。"""
    yield from _check_targets(assign_targets(source), "连续赋值组")
    yield from _check_targets(param_targets(source), "参数/常量组")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
