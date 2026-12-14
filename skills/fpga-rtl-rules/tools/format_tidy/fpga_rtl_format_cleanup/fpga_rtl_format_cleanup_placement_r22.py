# -*- coding: utf-8 -*-
"""用途：机械删除段框末线与正文之间的多余空行。"""

from fpga_rtl_format_common.layout import section_groups
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R22"
TITLE = "框后间隔"
CATEGORY = "placement"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    seen = set()
    for _, _, boxes in section_groups(source):
        for line, _ in boxes:
            if line + 2 < len(source.lines) and not source.lines[line + 2].strip():
                end_blank = line + 2
                while end_blank < len(source.lines) and not source.lines[end_blank].strip():
                    end_blank += 1
                span = (source.starts[line + 2], source.starts[end_blank])
                if span not in seen:
                    seen.add(span)
                    edits.append((*span, ""))
    return apply_edits(source, edits) if edits else raw
