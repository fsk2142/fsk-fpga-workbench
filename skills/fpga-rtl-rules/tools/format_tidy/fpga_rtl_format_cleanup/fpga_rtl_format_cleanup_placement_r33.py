# -*- coding: utf-8 -*-
"""用途：机械规范相邻同级功能组与相邻过程块之间的单一空行。"""

from fpga_rtl_format_check_placement_r33 import r33_targets
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R33"
TITLE = "同级功能组之间留一空行"
CATEGORY = "placement"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    seen = set()
    for prev_row, target_row, _ in r33_targets(source):
        if target_row <= prev_row or target_row >= len(source.lines):
            continue
        span = (source.starts[prev_row + 1], source.starts[target_row])
        if span in seen:
            continue
        seen.add(span)
        eol = source.lines[prev_row][len(source.lines[prev_row].rstrip("\r\n")):] or "\n"
        edits.append((*span, eol))
    return apply_edits(source, edits) if edits else raw
