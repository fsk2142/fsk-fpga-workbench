# -*- coding: utf-8 -*-
"""用途：检查 R03 文件首间隔，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import field_lines, file_header_frame, prologue, standalone_comments


RULE_ID = "R03"
TITLE = "文件首间隔"
CATEGORY = "placement"
COVERAGE = "partial"
COMPLETE_UNIT = True

BORDER = "//" + "=" * 82 + "//"
DESCRIPTION_SEPARATOR = re.compile(r"//=+(?://)?[ \t]*")
TOOL_COMMENT = re.compile(r"^//\s*(?:pragma\b|synthesis\b|synopsys\b|verilator\b|cadence\b|"
                          r"translate_(?:on|off)\b|fmt\s*:)", re.I)


def module_description(source, header_end, first):
    """识别元数据末框线和首指令之间的独立中文说明及可选的结束线。"""
    rows = [i for i in range(header_end + 1, first) if source.lines[i].strip()]
    if not rows:
        return None
    comments = {row: text for row, text, _ in standalone_comments(source)
                if header_end < row < first}
    separator = rows.pop() if DESCRIPTION_SEPARATOR.fullmatch(comments.get(rows[-1], "")) else None
    if (not rows or any(i not in comments or comments[i].startswith("//====") or TOOL_COMMENT.match(comments[i])
                        for i in rows)
            or not any(re.search(r"[\u3400-\u9fff]", comments[i]) for i in rows)):
        return None
    return rows[0], rows[-1], separator


def check(source):
    """读取共享源码视图并逐条报告。"""
    rows = prologue(source)
    if not rows:
        return
    first = rows[0][0]
    if first and not source.lines[first-1].strip():
        yield source.line(first-1, "模块说明结束线或无说明时的头框须紧接首条指令。")
    fields = field_lines(source)
    start, end = file_header_frame(source, fields)
    if start is not None and end is not None and end < first:
        description = module_description(source, end, first)
        if description:
            begin, last, separator = description
            if begin != end + 1:
                yield source.line(end + 1, "文件头末框线须紧接模块说明。")
            if separator is None or source.lines[separator].rstrip("\r\n") != BORDER:
                yield source.line(separator if separator is not None else last + 1,
                                  "模块说明后须单独使用 86 列的结束线。")
            elif separator != last + 1:
                yield source.line(last + 1, "模块说明末行须紧接说明结束线。")
        elif DESCRIPTION_SEPARATOR.fullmatch(source.text[source.starts[end + 1]:source.starts[first]].strip()):
            yield source.line(end + 1, "无模块说明时，八字段末框线须紧接首条指令。")
    for a, b in zip(rows, rows[1:]):
        if a[1] in {"resetall", "timescale"} and b[1] in {"timescale", "default_nettype"} and b[0]-a[0]>1:
            if all(not row.strip() for row in source.lines[a[0]+1:b[0]]):
                yield source.line(a[0]+1, "相邻文件首指令之间不留空行。")
    last = rows[-1][0]
    if source.units:
        entry = source.point(source.units[0].start(1))["line"] - 1
        pre_iface = [row for row, label in source.boxes if last < row < entry and label == "Interface"]
        target_line = pre_iface[0] - 1 if pre_iface else entry
        gap = source.lines[last + 1 : target_line]
        if pre_iface:
            if len(gap) != 1 or any(row.strip() for row in gap):
                yield source.line(target_line, "最后一条文件首指令到 Interface 段框之间应且仅应留一个空行。")
        elif all(not row.strip() for row in gap) and len(gap) != 1:
            yield source.line(target_line, "最后一条文件首指令到编译单元应留一个空行。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
