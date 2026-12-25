# -*- coding: utf-8 -*-
"""用途：修正 R43 成员路径 '.' 与作用域限定 '::' 两侧多余空白。"""

import re

from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R43"
TITLE = "成员和作用域限定写作连续路径"
CATEGORY = "layout"

_BAD_PATH_RE = re.compile(
    r"\b([A-Za-z_]\w*)(?:([ \t]+\.[ \t]*|[ \t]*\.[ \t]+)|([ \t]+::[ \t]*|[ \t]*::[ \t]+))([A-Za-z_]\w*)"
)


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    for m in _BAD_PATH_RE.finditer(source.code):
        sep = "." if m.group(2) is not None else "::"
        edits.append((m.start(), m.end(), f"{m.group(1)}{sep}{m.group(4)}"))
    return apply_edits(source, edits) if edits else raw
