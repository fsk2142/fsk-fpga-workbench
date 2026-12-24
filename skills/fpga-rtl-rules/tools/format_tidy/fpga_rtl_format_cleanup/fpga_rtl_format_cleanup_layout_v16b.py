# -*- coding: utf-8 -*-
"""用途：按 V16b 检查器确认的区间删除行尾多余空白。"""

from fpga_rtl_format_check_layout_v16b import check
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "V16b"
TITLE = "删行尾空白"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    edits = [
        (item.start, item.end, "")
        for item in check(source)
        if item.level == "serious"
    ]
    return apply_edits(source, edits)
