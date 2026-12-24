# -*- coding: utf-8 -*-
"""用途：按 V16a 检查器确认的区间将普通排版制表符替换为 4 空格网格。"""

from fpga_rtl_format_check_layout_v16a import check
from fpga_rtl_format_check_layout_v25 import display_width
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "V16a"
TITLE = "Tab 换 4 空格"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    edits = []
    for item in check(source):
        if item.level != "serious":
            continue
        if source.text[item.start:item.end] == "\t":
            start = source.starts[source.point(item.start)["line"] - 1]
            replacement = " " * (4 - display_width(source.text[start:item.start]) % 4)
            edits.append((item.start, item.end, replacement))
    return apply_edits(source, edits)
