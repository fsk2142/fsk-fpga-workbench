# -*- coding: utf-8 -*-
"""用途：检查 R29 枚举成员逐行排列，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import next_tab_stop, type_declaration_columns


RULE_ID = "R29"
TITLE = "枚举成员逐行排列"
CATEGORY = "layout"
COVERAGE = "partial"

ENUM_HEAD = re.compile(r"^[ \t]*typedef[ \t]+enum\b[^\r\n]*\{[ \t]*$")
ENUM_MEMBER_EQ = re.compile(r"^([ \t]*[A-Za-z_]\w*)([ \t]*)=([ \t]*)([^\r\n,};]+)")


def enum_member_eq_targets(source):
    """产出多行 typedef enum 体内带显式赋值的成员对齐目标。"""
    if not source.sv:
        return
    rows = len(source.code_lines)
    i = 0
    while i < rows:
        line = source.code_lines[i].rstrip("\r\n")
        if not ENUM_HEAD.match(line):
            i += 1
            continue
        group = []
        j = i + 1
        while j < rows:
            cur = source.code_lines[j].rstrip("\r\n")
            if "}" in cur:
                break
            m = ENUM_MEMBER_EQ.match(cur)
            if m:
                raw_cur = source.lines[j].rstrip("\r\n")
                row_start = source.starts[j]
                lhs_end = len(m[1].expandtabs(4))
                eq_idx = m.end(2)
                eq_col = len(cur[:eq_idx].expandtabs(4))
                tail_raw = raw_cur[eq_idx + 1:]
                tail_stripped = tail_raw.lstrip(" \t")
                ws_len = len(tail_raw) - len(tail_stripped)
                rhs_ws_end = row_start + eq_idx + 1 + ws_len
                rhs_col = len(raw_cur[:eq_idx + 1 + ws_len].expandtabs(4))
                group.append((
                    row_start + eq_idx,
                    row_start + m.end(1),
                    lhs_end,
                    eq_col,
                    rhs_ws_end,
                    rhs_col,
                ))
            j += 1
        if group:
            max_lhs = max(item[2] for item in group)
            target_eq = next_tab_stop(max_lhs)
            target_rhs = next_tab_stop(target_eq)
            for eq_pos, ws_before_start, lhs_len, eq_col, rhs_ws_end, rhs_col in group:
                yield eq_pos, ws_before_start, lhs_len, eq_col, rhs_ws_end, rhs_col, target_eq, target_rhs
        i = j + 1


def check(source):
    """读取共享源码视图并逐条报告。"""
    if source.sv:
        yield from type_declaration_columns(source, "enum")
        yield from source.find(r"\benum\b[^{}\r\n]*\{[^{}\r\n]*,[^{}\r\n]*\}", "多个枚举成员应分行排列。")
        for eq_pos, _ws, _lhs, eq_col, rhs_ws_end, rhs_col, target_eq, target_rhs in enum_member_eq_targets(source):
            if eq_col != target_eq:
                yield Finding(
                    eq_pos,
                    eq_pos + 1,
                    f"枚举成员的等号应落在 4 空格制表位（第 {target_eq + 1} 列，最长成员名后补 1–4 空格），实际为第 {eq_col + 1} 列。",
                )
            elif rhs_col != target_rhs:
                yield Finding(
                    eq_pos,
                    rhs_ws_end,
                    f"枚举成员等号后的取值应对齐到下一个 4 空格制表位（第 {target_rhs + 1} 列），实际为第 {rhs_col + 1} 列。",
                )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
