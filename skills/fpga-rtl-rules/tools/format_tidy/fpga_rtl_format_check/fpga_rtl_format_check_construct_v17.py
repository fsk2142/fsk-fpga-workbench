# -*- coding: utf-8 -*-
"""用途：检查 V17 抑制类注释，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V17"
TITLE = "抑制类注释"
CATEGORY = "construct"
COVERAGE = "partial"


def check(source):
    """读取共享源码视图并逐条报告。"""
    for match in source.comments:
        if re.match(r"(?:/\*|//)\s*(?:verilator\s+lint_(?:off|on)\b|coverage\s+(?:off|on)\b)", match[0], re.I):
            yield Finding(*match.span(), "发现工程规则限制的工具抑制注释。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
