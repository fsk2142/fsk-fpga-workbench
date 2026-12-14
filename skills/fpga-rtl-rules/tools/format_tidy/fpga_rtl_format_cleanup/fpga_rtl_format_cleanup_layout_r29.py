# -*- coding: utf-8 -*-
"""用途：机械修正 typedef enum 头部、闭合类型名及枚举成员等号列的 4 空格制表位对齐。"""

import re
from fpga_rtl_format_check_layout_r29 import enum_member_eq_targets
from fpga_rtl_format_common.layout import read_list
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R29"
TITLE = "枚举成员逐行排列与等号制表位对齐"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None or not source.sv:
        return raw

    edits = []
    # 1) Fix typedef enum header fields and closing '} name;'
    rows = len(source.code_lines)
    for i, raw_line in enumerate(source.code_lines):
        line = raw_line.rstrip("\r\n")
        head = re.match(r"^[ \t]*typedef[ \t]+enum\b", line)
        if not head or not line.rstrip().endswith("{"):
            continue
        base = source.starts[i]
        opening = line.rfind("{")
        last = head.end()
        target = len(line[:last].expandtabs(4))
        while last <= opening:
            field = re.search(r"\S", line[last:opening + 1])
            if field is None:
                break
            start = last + field.start()
            if line[start] == "[":
                end, _ = read_list(line, start)
                if end is None:
                    break
                end += 1
            else:
                token = re.match(r"[\w:$]+|\{", line[start:])
                if not token:
                    break
                end = start + token.end()
            expected = (target // 4 + 1) * 4
            actual = len(line[:start].expandtabs(4))
            if actual != expected:
                edits.append((base + last, base + start, " " * (expected - target)))
            target = expected + len(line[start:end])
            last = end
        # Closing '} type_name;'
        for j in range(i + 1, rows):
            cur = source.code_lines[j].rstrip("\r\n")
            close_m = re.match(r"^([ \t]*\})([ \t]*)([A-Za-z_]\w*)[ \t]*;", cur)
            if close_m:
                c_base = source.starts[j]
                brace_end = len(close_m[1].expandtabs(4))
                exp_name = (brace_end // 4 + 1) * 4
                act_name = len(cur[:close_m.start(3)].expandtabs(4))
                if act_name != exp_name:
                    edits.append((c_base + close_m.end(1), c_base + close_m.start(3), " " * (exp_name - brace_end)))
                break
            if "}" in cur:
                break

    # 2) Fix enum member '=' and value tab stops
    for eq_pos, ws_before_start, lhs_len, eq_col, rhs_ws_end, rhs_col, target_eq, target_rhs in enum_member_eq_targets(source):
        if eq_col != target_eq or rhs_col != target_rhs:
            edits.append((
                ws_before_start,
                rhs_ws_end,
                " " * (target_eq - lhs_len) + "=" + " " * (target_rhs - target_eq - 1),
            ))

    return apply_edits(source, edits) if edits else raw
