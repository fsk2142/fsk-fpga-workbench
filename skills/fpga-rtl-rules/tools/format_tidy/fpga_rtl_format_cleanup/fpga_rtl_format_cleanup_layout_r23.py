# -*- coding: utf-8 -*-
"""用途：机械修正控制关键字与开括号之间的单空格留白。"""

import re
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R23"
TITLE = "控制关键字与条件括号"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    for match in re.finditer(r"\b(?:if|case[xz]?|for|while|repeat)([ \t]*)\(", source.code):
        if match[1] != " ":
            edits.append((match.start(1), match.end(1), " "))
    return apply_edits(source, edits) if edits else raw
