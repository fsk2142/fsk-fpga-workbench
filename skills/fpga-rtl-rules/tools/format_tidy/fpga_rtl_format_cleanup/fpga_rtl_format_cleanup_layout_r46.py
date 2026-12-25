# -*- coding: utf-8 -*-
"""用途：修正 R46 声明属性 (* ... *) 两端内侧单空格。"""

from fpga_rtl_format_common.layout import attribute_spans
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R46"
TITLE = "声明属性的留白与附着"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    for attribute in attribute_spans(source):
        body = source.text[attribute.start() + 2:attribute.end() - 2]
        if "\n" in body or "\r" in body:
            continue
        inner = body.strip()
        if not inner:
            continue
        if body[:len(body) - len(body.lstrip())] != " " or body[len(body.rstrip()):] != " ":
            edits.append((attribute.start(), attribute.end(), f"(* {inner} *)"))
    return apply_edits(source, edits) if edits else raw
