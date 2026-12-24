# -*- coding: utf-8 -*-
"""用途：检查 V30b 可综合 RTL 禁止四态全等运算符，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V30b"
TITLE = "可综合 RTL 禁止四态全等运算符"
CATEGORY = "construct"
COVERAGE = "full"

CASE_EQ_RE = re.compile(r"===|!==")


def check(source):
    """拦截可综合区域中的 === 与 !== 运算符。"""
    sim_spans = sim_only_spans(source)
    for match in CASE_EQ_RE.finditer(source.code):
        if in_spans(match.start(), sim_spans):
            continue
        yield Finding(
            *match.span(),
            f"可综合 RTL 禁止使用四态全等运算符 `{match.group(0)}`（综合器会静默降级为 ==/!=，引发仿真与硬件分歧）；"
            "请改用 ==/!=，四态 X/Z 断言请放入 `ifndef SYNTHESIS 块。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
