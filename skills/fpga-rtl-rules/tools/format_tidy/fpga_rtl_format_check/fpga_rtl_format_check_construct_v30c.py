# -*- coding: utf-8 -*-
"""用途：检查 V30c 可综合 RTL 禁止 force 与 release，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V30c"
TITLE = "可综合 RTL 禁止 force 与 release"
CATEGORY = "construct"
COVERAGE = "full"

FORCE_REL_RE = re.compile(r"\b(?:force|release)\b")


def check(source):
    """拦截可综合区域中的 force 与 release 仿真激励关键字。"""
    sim_spans = sim_only_spans(source)
    for match in FORCE_REL_RE.finditer(source.code):
        if in_spans(match.start(), sim_spans):
            continue
        yield Finding(
            *match.span(),
            f"可综合 RTL 禁止使用仿真激励关键字 `{match.group(0)}`；请移入测试平台或 `ifndef SYNTHESIS 块。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
