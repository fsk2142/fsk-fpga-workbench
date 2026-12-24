# -*- coding: utf-8 -*-
"""用途：按 V34 检查器确认的未豁免区间，将 W'(0)/W'(1)/W'(N) 改写为定基无符号字面量。"""

from fpga_rtl_format_check_construct_v34 import SIZE_CAST_BARE_DEC_RE, check
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "V34"
TITLE = "位宽强转裸十进制改定基无符号字面量"
CATEGORY = "construct"
EXPLICIT_ONLY = True
ALLOW_TOKEN_REWRITE = True


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if not source.sv or source.encoding_error is not None:
        return raw
    waivers = source.inline_waivers()
    edits = []
    for item in check(source):
        if item.level != "serious":
            continue
        row = source.point(item.start)["line"] - 1
        if (row, RULE_ID) in waivers:
            continue
        snippet = source.text[item.start:item.end]
        match = SIZE_CAST_BARE_DEC_RE.fullmatch(snippet)
        if not match:
            continue
        width_expr, val = match.group(1), match.group(2)
        if val == "0":
            replacement = f"{width_expr}'(1'b0)"
        elif val == "1":
            replacement = f"{width_expr}'(1'b1)"
        else:
            replacement = f"{width_expr}'('d{val})"
        edits.append((item.start, item.end, replacement))
    return apply_edits(source, edits)
