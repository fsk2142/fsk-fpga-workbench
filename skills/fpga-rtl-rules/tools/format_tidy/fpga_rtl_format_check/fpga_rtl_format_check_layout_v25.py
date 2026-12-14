# -*- coding: utf-8 -*-
"""用途：检查 V25 普通正文注释是否过早折行。"""

import re
import unicodedata

from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import ASSERTION_FIELD, standalone_comments


RULE_ID = "V25"
TITLE = "注释块不提前折行"
CATEGORY = "layout"
COVERAGE = "partial"

LIMIT = 128
CJK = re.compile(r"[\u3000-\u303f\u3400-\u9fff\uff00-\uffef]")
STRUCTURE = re.compile(
    r"//\s*(?:[=-]{2,}|\d+[.)]\s|[-*]\s|(?:synthesis|synopsys|verilator|pragma|"
    r"cadence|altera|xilinx|vivado|lint|translate_(?:off|on))\b|"
    r"WAIVE\s*\[[^\]]*\]\s*:|fmt\s*:\s*ignore\b|[A-Z][A-Z0-9_]*\s*:)",
    re.I,
)


def display_width(text):
    """中文和全角标点占两列，Tab 使用四列制表位。"""
    width = 0
    for char in text:
        width += 4 - width % 4 if char == "\t" else 2 if unicodedata.east_asian_width(char) in "WF" else 1
    return width


def join_comment_text(left, right):
    """中文行缝直接拼接，其余行缝用一个空格分隔。"""
    if left and right and CJK.fullmatch(left[-1]) and CJK.fullmatch(right[0]):
        return left + right
    return left + " " + right


def paragraphs(source):
    """返回可安全合并的普通正文段与替换内容。"""
    group = []
    comments = list(standalone_comments(source))
    for row, value, match in [*comments, (len(source.lines) + 1, "", None)]:
        if group and (row != group[-1][0] + 1 or not value[2:].strip()
                      or match.start() - source.starts[row] != group[-1][2].start() - source.starts[group[-1][0]]):
            yield from merge_group(source, group)
            group.clear()
        if match is not None and value[2:].strip():
            group.append((row, value, match))


def merge_group(source, group):
    rows = {row for row, _ in source.boxes}
    if any(ASSERTION_FIELD.match(value) for _, value, _ in group):
        yield from assertion_fields(source, group)
        return
    run = []
    for row, value, match in [*group, (len(source.lines), "", None)]:
        if match is not None and match.start() >= source.header_limit and row not in rows and not STRUCTURE.match(value):
            run.append((row, value, match))
            continue
        if len(run) >= 2:
            first, _, opening = run[0]
            _, _, ending = run[-1]
            joined = "// " + run[0][1][2:].strip()
            for _, content, _ in run[1:]:
                joined = join_comment_text(joined, content[2:].strip())
            width = display_width(source.text[source.starts[first]:opening.start()] + joined)
            if width <= LIMIT:
                yield first, opening.start(), ending.end(), joined, len(run), width
        run.clear()


def assertion_fields(source, group):
    """字段只与同列的续行合并，遇到下一字段立即停止。"""
    for index, (row, text, opening) in enumerate(group):
        field = ASSERTION_FIELD.match(text)
        if not field or opening.start() < source.header_limit:
            continue
        joined = text
        ending = opening
        count = 1
        for _, continuation, match in group[index+1:]:
            if (ASSERTION_FIELD.match(continuation) or STRUCTURE.match(continuation)
                    or not continuation.startswith("//" + " " * (field.start(2) - 2))
                    or field.start(2) >= len(continuation)
                    or continuation[field.start(2)].isspace()):
                break
            joined = join_comment_text(joined, continuation[field.start(2):])
            ending = match
            count += 1
        width = display_width(source.text[source.starts[row]:opening.start()] + joined)
        if count > 1 and width <= LIMIT:
            yield row, opening.start(), ending.end(), joined, count, width


def check(source):
    """逐段报告可合并的普通注释。"""
    for row, _, _, _, count, width in paragraphs(source):
        yield source.line(row, f"{count} 行注释合并后仅 {width} 列（上限 {LIMIT}），属于提前折行。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))

