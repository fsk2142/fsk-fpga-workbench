# -*- coding: utf-8 -*-
"""用途：检查 V10d 标题下说明长度，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import ASSERTION_FIELD, is_tag_heading, standalone_comments
from fpga_rtl_format_check_layout_v25 import LIMIT


RULE_ID = "V10d"
TITLE = "标题下说明长度"
CATEGORY = "layout"
COVERAGE = "partial"
PROSE_MAX = 640 // LIMIT


def check(source):
    """读取共享源码视图并逐条报告。"""
    for i, value, _ in standalone_comments(source):
        if is_tag_heading(value):
            j=i+1
            while j<len(source.lines) and re.match(r"\s*// \S",source.lines[j]) and not ASSERTION_FIELD.match(source.lines[j]) and not is_tag_heading(source.lines[j]):
                j+=1
            if j-i-1 > PROSE_MAX:
                yield source.line(i + PROSE_MAX + 1, f"标签注释的连续说明超过 {PROSE_MAX} 行。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
