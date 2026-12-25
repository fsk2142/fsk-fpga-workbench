# -*- coding: utf-8 -*-
"""用途：修正 R44 SystemVerilog 类型/位宽转换表达式的多余空白。"""

import re

from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R44"
TITLE = "SystemVerilog 转换表达式"
CATEGORY = "layout"

_BAD_CAST_RE = re.compile(r"\b(\d+|\w+)(?:[ \t]+'[ \t]*\(|'[ \t]+\()")


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None or not source.sv:
        return raw
    edits = [
        (m.start(), m.end(), f"{m.group(1)}'(")
        for m in _BAD_CAST_RE.finditer(source.code)
    ]
    return apply_edits(source, edits) if edits else raw
