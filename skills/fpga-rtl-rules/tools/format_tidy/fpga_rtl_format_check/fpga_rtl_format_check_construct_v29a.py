# -*- coding: utf-8 -*-
"""用途：检查 V29a 可综合 RTL 禁止使用 casex，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V29a"
TITLE = "可综合 RTL 禁止使用 casex"
CATEGORY = "construct"
COVERAGE = "full"

CASEX_RE = re.compile(r"\bcasex\b")


def check(source):
    """拦截可综合 RTL 中的 casex。"""
    sim_spans = sim_only_spans(source)
    for match in CASEX_RE.finditer(source.code):
        if in_spans(match.start(), sim_spans):
            continue
        yield Finding(
            *match.span(),
            "可综合 RTL 禁止使用 `casex`（会把未知态 X 当通配符掩盖未初始化缺陷）；"
            "需要通配掩码请改用显式位切片、定宽 if-else 或带 default 的 `casez`。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
