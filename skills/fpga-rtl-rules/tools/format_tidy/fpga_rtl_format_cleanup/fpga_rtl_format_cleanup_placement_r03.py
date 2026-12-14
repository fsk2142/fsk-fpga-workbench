# -*- coding: utf-8 -*-
"""将清楚可辨的文件头间隔、首指令间隔及 Interface 段框间隔迁移到 R03。"""

import re

from fpga_rtl_format_check_placement_r03 import BORDER, DESCRIPTION_SEPARATOR, module_description
from fpga_rtl_format_common.layout import HEADER, field_lines, file_header_frame, prologue
from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "R03"
TITLE = "整理可识别的文件头、首指令及 Interface 段框间隔"
CATEGORY = "placement"
EXPLICIT_ONLY = True


def fix(raw, ext=".sv"):
    source = Source(raw, ext)
    if source.encoding_error is not None or not source.eligible or source.fragment:
        return raw
    prologue_lines = prologue(source)
    if not prologue_lines:
        return raw

    edits = []
    if [name for _, name, _ in prologue_lines] == ["resetall", "timescale", "default_nettype"]:
        first = prologue_lines[0][0]
        fields = field_lines(source)
        start, end = file_header_frame(source, fields)
        if (tuple(name for _, name, _ in fields) == HEADER and start is not None and end is not None and end < first
                and not any(source.lines[i].rstrip("\r\n") != BORDER for i in (start, end))):
            description = module_description(source, end, first)
            text = ""
            if description:
                begin, last, separator = description
                newline = re.search(r"(?:\r\n|\n|\r)$", source.lines[separator if separator is not None else last])
                if newline is not None:
                    text = source.text[source.starts[begin]:source.starts[last + 1]] + BORDER + newline[0]
                    if source.text[source.starts[end + 1]:source.starts[first]] != text:
                        edits.append((source.starts[end + 1], source.starts[first], text))
            else:
                between = source.text[source.starts[end + 1]:source.starts[first]].strip()
                if (not between or DESCRIPTION_SEPARATOR.fullmatch(between)) and source.starts[end + 1] != source.starts[first]:
                    edits.append((source.starts[end + 1], source.starts[first], ""))

    for a, b in zip(prologue_lines, prologue_lines[1:]):
        if a[1] in {"resetall", "timescale"} and b[1] in {"timescale", "default_nettype"} and b[0] - a[0] > 1:
            if all(not row.strip() for row in source.lines[a[0] + 1:b[0]]):
                edits.append((source.starts[a[0] + 1], source.starts[b[0]], ""))

    last = prologue_lines[-1][0]
    if source.units:
        entry = source.point(source.units[0].start(1))["line"] - 1
        pre_iface = [row for row, label in source.boxes if last < row < entry and label == "Interface"]
        target_line = pre_iface[0] - 1 if pre_iface else entry
        if target_line > last:
            gap = source.lines[last + 1:target_line]
            if all(not row.strip() for row in gap) and len(gap) != 1:
                eol = source.lines[last][len(source.lines[last].rstrip("\r\n")):] or "\n"
                edits.append((source.starts[last + 1], source.starts[target_line], eol))

    return apply_edits(source, edits) if edits else raw
