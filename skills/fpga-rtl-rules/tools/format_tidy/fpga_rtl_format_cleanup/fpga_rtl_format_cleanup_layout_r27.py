# -*- coding: utf-8 -*-
"""用途：机械修正竖排具名连接的括号留白与尾逗号紧贴格式。"""

import re
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R27"
TITLE = "具名连接项的留白和逗号"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    for match in re.finditer(r"^[ \t]*\.([A-Za-z_]\w*)[ \t]*(\()([^\r\n()]*)\)([ \t]*),?", source.code, re.M):
        if match.end(1) == match.start(2):
            edits.append((match.end(1), match.start(2), " "))
        inner = source.text[match.start(3):match.end(3)]
        if inner.strip():
            if not inner[0].isspace():
                edits.append((match.start(3), match.start(3), " "))
            if not inner[-1].isspace():
                edits.append((match.end(3), match.end(3), " "))
        if match[4] and source.text[match.end(4):match.end(4) + 1] == ",":
            edits.append((match.start(4), match.end(4), ""))
    return apply_edits(source, edits) if edits else raw
