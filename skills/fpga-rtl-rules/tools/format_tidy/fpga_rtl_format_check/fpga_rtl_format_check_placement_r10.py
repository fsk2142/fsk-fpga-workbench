# -*- coding: utf-8 -*-
"""用途：检查 R10 注释与对象相邻，输出可定位的源码诊断。"""

from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import is_tag_heading, standalone_comments


RULE_ID = "R10"
TITLE = "注释与对象相邻"
CATEGORY = "placement"
COVERAGE = "partial"


def check(source):
    """读取共享源码视图并逐条报告。"""
    for i,value,_ in standalone_comments(source):
        if is_tag_heading(value) and i+2<len(source.lines) and not source.lines[i+1].strip() and source.code_lines[i+2].strip():
            yield source.line(i+1,"标签注释与紧邻的代码之间不应插空行。","review",None)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
