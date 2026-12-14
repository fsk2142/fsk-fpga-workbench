# -*- coding: utf-8 -*-
"""用途：机械修正模块声明与参数化例化的 '# (' 单空格留白。"""

from fpga_rtl_format_check_layout_r26 import HASH_OPEN
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R26"
TITLE = "参数覆盖与端口连接分表"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    for match in HASH_OPEN.finditer(source.code):
        if match[1] != " ":
            edits.append((match.start(1), match.end(1), " "))
    return apply_edits(source, edits) if edits else raw
