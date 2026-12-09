# -*- coding: utf-8 -*-
"""用途：检查 R19 断言间隔，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import ASSERTION_FIELD


RULE_ID = "R19"
TITLE = "断言间隔"
CATEGORY = "placement"
COVERAGE = "partial"


def check(source):
    """读取共享源码视图并逐条报告。"""
    previous=None
    for i,line in enumerate(source.lines):
        field = ASSERTION_FIELD.match(line)
        if not field:
            continue
        if previous is not None and i>previous+3 and source.code_lines[i-1].strip().endswith(";") and not source.lines[i-1].lstrip().startswith("localparam"):
            if re.search(r"\bassert\b","".join(source.code_lines[previous:i])):
                yield source.line(i,"相邻断言组之间应留一个空行。")
        previous=i


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
