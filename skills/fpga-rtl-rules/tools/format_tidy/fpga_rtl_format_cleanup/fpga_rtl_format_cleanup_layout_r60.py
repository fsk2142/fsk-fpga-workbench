# -*- coding: utf-8 -*-
"""用途：修正 R60 系统函数调用名与左括号间的多余空白。"""

import re

from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R60"
TITLE = "普通调用名称与括号相邻"
CATEGORY = "layout"

_BAD_SYSCALL_RE = re.compile(
    r"(\$(?:clog2|signed|unsigned|isunknown|onehot0?|stable|rose|fell))[ \t]+(?=\()"
)


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = [(m.end(1), m.end(), "") for m in _BAD_SYSCALL_RE.finditer(source.code)]
    return apply_edits(source, edits) if edits else raw
