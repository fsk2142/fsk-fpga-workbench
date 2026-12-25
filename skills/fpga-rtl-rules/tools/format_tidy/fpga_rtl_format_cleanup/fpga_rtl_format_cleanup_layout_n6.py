# -*- coding: utf-8 -*-
"""用途：修正 N6 86 列段框形态与右边界对齐。"""

from fpga_rtl_format_common.layout import section_groups
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "N6"
TITLE = "段框形态"
CATEGORY = "layout"


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None:
        return raw
    edits = []
    seen_rows = set()
    for _, _, boxes in section_groups(source):
        for line, name in boxes:
            expected = (
                "//" + "=" * 82 + "//",
                ("//    " + name).ljust(84) + "//",
                "//" + "=" * 82 + "//",
            )
            for row, value in zip(range(line - 1, line + 2), expected):
                if row in seen_rows or row < 0 or row >= len(source.lines):
                    continue
                seen_rows.add(row)
                raw_line = source.lines[row]
                body = raw_line.rstrip("\r\n")
                if body != value:
                    start = source.starts[row]
                    edits.append((start, start + len(body), value))
    return apply_edits(source, edits) if edits else raw
