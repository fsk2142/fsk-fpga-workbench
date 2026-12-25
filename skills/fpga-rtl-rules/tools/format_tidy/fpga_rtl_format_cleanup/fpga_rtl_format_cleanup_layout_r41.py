# -*- coding: utf-8 -*-
"""用途：修正 R41 行内列表逗号前后的留白。"""

import re

from fpga_rtl_format_check_layout_r34 import targets as r34_targets
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R41"
TITLE = "行内列表的逗号间隔"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    r34_commas = {
        source.starts[row] + sep_idx
        for row, sep_ch, sep_idx, *_ in r34_targets(source)
        if sep_ch == ","
    }
    edits = []
    for comma in re.finditer(",", source.code):
        pos = comma.start()
        if pos in r34_commas:
            continue
        row = source.point(pos)["line"] - 1
        before = source.text[source.starts[row]:pos]
        after = source.text[pos + 1:source.starts[row] + len(source.lines[row])]
        if not before.rstrip() or before.rstrip().split()[-1].startswith("\\") or "`" in source.code_lines[row]:
            continue
        if any(region.lastgroup in {"comment", "directive"} and region.end() == pos
               for region in source.regions):
            continue
        left = pos - (len(before) - len(before.rstrip(" \t")))
        after_no_eol = after.rstrip("\r\n")
        after_ws = len(after_no_eol) - len(after_no_eol.lstrip(" \t"))
        has_more_on_line = bool(after_no_eol.strip())
        if left != pos or (has_more_on_line and after_ws != 1):
            edits.append((left, pos + 1 + (after_ws if has_more_on_line else 0), ", " if has_more_on_line else ","))
    return apply_edits(source, edits) if edits else raw
