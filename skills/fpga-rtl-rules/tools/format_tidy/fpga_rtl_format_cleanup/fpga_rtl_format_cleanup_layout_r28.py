# -*- coding: utf-8 -*-
"""用途：机械修正定宽范围冒号留白与索引位选运算符留白。"""

import re
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R28"
TITLE = "定宽范围与索引位选的间隔"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    for match in re.finditer(r"\[[ \t]*([\w+-]+)([ \t]+:[ \t]*|:[ \t]+)(\w+)[ \t]*\]", source.code):
        if match[1].endswith(("+", "-")) and not match[2].startswith((" ", "\t")):
            continue
        edits.append((match.start(2), match.end(2), ":"))
    for match in re.finditer(r"\[[^\]\r\n]*?([ \t]*)([+-]:)([ \t]*)[^\]\r\n]*\]", source.code):
        if match[1] != " ":
            edits.append((match.start(1), match.end(1), " "))
        if match[3] != " ":
            edits.append((match.start(3), match.end(3), " "))
    return apply_edits(source, edits) if edits else raw
