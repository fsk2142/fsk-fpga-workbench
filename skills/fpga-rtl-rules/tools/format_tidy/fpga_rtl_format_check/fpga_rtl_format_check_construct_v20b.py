# -*- coding: utf-8 -*-
"""用途：检查 V20b 源码中的层次引用路径，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import attribute_layout


RULE_ID = "V20b"
TITLE = "源码中禁止层次引用路径"
CATEGORY = "construct"
COVERAGE = "partial"

HIERARCHY = re.compile(r"\b(?:u|g)_\w+\.\w+")


def check(source):
    """检查可综合 RTL 中疑似跨实例/生成块的层次引用路径。"""
    code, _lines, _attached = attribute_layout(source)
    for match in HIERARCHY.finditer(code):
        yield Finding(*match.span(), "可能的层次路径需核对绑定及项目例外。", "review", None)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
