# -*- coding: utf-8 -*-
"""用途：检查 V20a 声明初始化需核对例外，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import SUBLIKE, attribute_layout, standalone_comments


RULE_ID = "V20a"
TITLE = "声明初始化需核对例外"
CATEGORY = "construct"
COVERAGE = "partial"

INITIALIZER = re.compile(r"^[ \t]*(logic|reg|wire|bit)[ \t]+(?:\[[^\r\n\]]+\][ \t]*)?\w+[ \t]*(=)(?!=)")
EXEMPTION = re.compile(r"//[ \t]*DECL_INIT_EXEMPT\b[ \t]*(?::[ \t]*(.*))?")
PLACEHOLDER = re.compile(r"(?:todo|tbd|n/?a|无|待补|待确认|同上)[\s.!。！…]*", re.I)


def check(source):
    """检查声明处初值赋值，仅对紧邻 DECL_INIT_EXEMPT 标记的非 wire 变量放行。"""
    comments = {row: comment for row, comment, _ in standalone_comments(source)}
    _code, lines, attached = attribute_layout(source)
    attribute_rows = {
        row
        for target, attributes in attached.items() if INITIALIZER.match(lines[target])
        for attribute in attributes
        for row in range(
            source.point(attribute.start())["line"] - 1,
            source.point(attribute.end() - 1)["line"],
        )
        if not lines[row].strip()
    }
    reason = ""
    marker_line = 0
    in_group = False
    for row, line in enumerate(lines):
        comment = comments.get(row, "")
        marker = EXEMPTION.match(comment)
        if marker:
            reason = (marker[1] or "").strip()
            if not any(char.isalnum() for char in reason) or PLACEHOLDER.fullmatch(reason):
                reason = ""
            marker_line = row + 1
            in_group = False
            continue
        if row in attribute_rows:
            continue
        if reason and not in_group and comment and not comment.startswith("//====") and not SUBLIKE.match(comment):
            continuation = comment[2:].strip()
            if continuation:
                reason += " " + continuation
            continue
        initializer = INITIALIZER.match(line)
        if initializer:
            start = source.starts[row] + initializer.start(2)
            if reason and initializer[1] != "wire":
                yield Finding(
                    start,
                    start + 1,
                    f"允许保留声明初值。第 {marker_line} 行例外理由：{reason}",
                    "info",
                    None,
                )
                in_group = True
            else:
                reason = ""
                yield Finding(start, start + 1, "声明中的赋值需核对类型及项目例外。", "review", None)
        else:
            reason = ""


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
