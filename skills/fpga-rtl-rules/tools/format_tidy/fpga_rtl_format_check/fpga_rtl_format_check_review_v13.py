# -*- coding: utf-8 -*-
"""用途：检查 V13 断言注释，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import ASSERTION_FIELD, nearest_comments


RULE_ID = "V13"
TITLE = "断言注释"
CATEGORY = "review"
COVERAGE = "partial"


def check(source):
    """检查紧贴断言的 // ASSERT: <中文说明> 注释和对齐续行。"""
    continuation = re.compile(r"^[ \t]*//[ \t]*(\S.*)$")
    for match in re.finditer(r"^[ \t]*(?:\w+[ \t]*:[ \t]*)?assert[ \t]*(?:property\b|\()", source.code, re.M):
        row = source.point(match.start())["line"] - 1
        found_assert = False
        text_column = None
        for i in nearest_comments(source, row):
            line = source.lines[i].rstrip("\r\n")
            if found_assert and line.strip() == "//":
                break
            item = ASSERTION_FIELD.match(line)
            if item:
                found_assert = True
                text_column = len(line[:item.start(2)].expandtabs(4))
            elif text_column is not None and (extra := continuation.match(line)):
                actual = len(line[:extra.start(1)].expandtabs(4))
                if actual != text_column:
                    yield source.line(i, f"断言说明续行应与正文对齐到第 {text_column+1} 列。")
        if not found_assert:
            yield source.line(row, "断言上方须使用 // ASSERT: <中文说明> 说明意图，可对齐续行。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
