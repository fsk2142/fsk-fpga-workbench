# -*- coding: utf-8 -*-
"""用途：检查 V6 正文前缀，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import standalone_comments


RULE_ID = "V6"
TITLE = "正文前缀"
CATEGORY = "layout"
COVERAGE = "partial"


def check(source):
    """读取共享源码视图并逐条报告。"""
    for match in source.comments:
        if match[0].startswith("/*"):
            yield Finding(*match.span(), "RTL 正文禁止使用 /* ... */ 块注释，请改用 // 单行注释。")
    for i, value, _ in standalone_comments(source):
        if re.match(r"//[^ /\t=\-]", value):
            yield source.line(i, "普通说明的 // 后需要一个分隔空格。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
