# -*- coding: utf-8 -*-
"""用途：检查 V6b 注释列，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import blocks, is_tag_heading, nearest_comments, standalone_comments


RULE_ID = "V6b"
TITLE = "注释列"
CATEGORY = "placement"
COVERAGE = "partial"


def check(source):
    """识别显式生成区域中紧贴局部过程块的副标题。"""
    generated = re.compile(r"^[ \t]*generate\b[\s\S]*?^[ \t]*endgenerate\b", re.M)
    regions = [region.span() for region in generated.finditer(source.code)]
    local = {}
    for row in blocks(source):
        offset = source.starts[row]
        if not any(start < offset < end for start, end in regions):
            continue
        for comment in nearest_comments(source, row):
            if is_tag_heading(source.lines[comment].strip()):
                local[comment] = len(source.lines[row]) - len(source.lines[row].lstrip(" \t"))
    for i,value,_ in standalone_comments(source):
        if not is_tag_heading(value):
            continue
        actual = len(source.lines[i]) - len(source.lines[i].lstrip(" \t"))
        if i in local and actual != local[i]:
            yield source.line(i, f"生成块内的标签注释应与所属过程同列，缩进 {local[i]} 空格。")
        elif i not in local and actual:
            yield source.line(i,"缩进的标签注释需核对它属于模块直属组还是局部分支。","review",None)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
