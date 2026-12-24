# -*- coding: utf-8 -*-
"""用途：检查 V30a 可综合 RTL 禁止仿真延时，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V30a"
TITLE = "可综合 RTL 禁止仿真延时"
CATEGORY = "construct"
COVERAGE = "partial"

NUM_DELAY_RE = re.compile(r"(?<!#)#\s*\d+(?:\.\d+)?(?:\s*(?:fs|ps|ns|us|ms|s)\b)?")
ASSIGN_DELAY_RE = re.compile(r"(?:<=|=)[ \t]*(#\s*(?:\([^()\r\n]*\)|[A-Za-z_]\w*))")


def check(source):
    """拦截可综合区域中的 #delay 与赋值延时。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    seen_spans = set()

    for match in NUM_DELAY_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        seen_spans.add(match.span())
        yield Finding(
            *match.span(),
            f"可综合 RTL 禁止书写仿真延时 `{match.group(0).strip()}`（综合器会直接忽略，造成前后仿真时序分歧）；"
            "请删除延时或移入 `ifndef SYNTHESIS 块。",
        )

    for match in ASSIGN_DELAY_RE.finditer(code):
        span = match.span(1)
        if in_spans(span[0], sim_spans) or any(a <= span[0] < b for a, b in seen_spans):
            continue
        yield Finding(
            *span,
            f"可综合 RTL 赋值禁止书写仿真延时 `{match.group(1).strip()}`；请删除延时或移入 `ifndef SYNTHESIS 块。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
