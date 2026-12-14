# -*- coding: utf-8 -*-
"""用途：机械修正单行边沿事件控制为 @( posedge clk ) 形式。"""

import re
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R24"
TITLE = "边沿事件控制的写法"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    for match in re.finditer(r"\balways(?:_ff)?[ \t]+@([ \t]*)\(([ \t]*)(?:pos|neg)edge\b[^\r\n()]*?([ \t]*)\)", source.code):
        if match[1] or match[2] != " " or match[3] != " ":
            inner = source.text[match.end(2):match.start(3)]
            edits.append((match.start(1), match.end(), f"( {inner} )"))
    return apply_edits(source, edits) if edits else raw
