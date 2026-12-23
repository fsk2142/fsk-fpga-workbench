# -*- coding: utf-8 -*-
"""用途：检查 V29 禁 casex 与 full_case/parallel_case 综合指导注释，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V29"
TITLE = "禁 casex 与综合指导注释"
CATEGORY = "construct"
COVERAGE = "full"

CASEX_RE = re.compile(r"\bcasex\b")
PRAGMA_CASE_RE = re.compile(
    r"(?://|/\*)\s*(?:synopsys|synthesis|pragma)\s+[^\r\n*]*?\b(full_case|parallel_case)\b",
    re.I,
)


def check(source):
    """拦截可综合 RTL 中的 casex 与 synopsys/synthesis full_case/parallel_case 指导注释。"""
    sim_spans = sim_only_spans(source)
    for match in CASEX_RE.finditer(source.code):
        if in_spans(match.start(), sim_spans):
            continue
        yield Finding(
            *match.span(),
            "可综合 RTL 禁止使用 `casex`（会把未知态 X 当通配符掩盖未初始化缺陷）；"
            "需要通配掩码请改用显式位切片、定宽 if-else 或带 default 的 `casez`。",
        )
    for region in source.regions:
        if region.lastgroup != "comment":
            continue
        if in_spans(region.start(), sim_spans):
            continue
        pm = PRAGMA_CASE_RE.search(region.group(0))
        if pm:
            directive = pm.group(1)
            yield Finding(
                region.start() + pm.start(1),
                region.start() + pm.end(1),
                f"禁止使用综合指导注释 `{directive}`（仅影响综合不影响仿真，易导致前后仿真严重分歧）；"
                "请补齐完备 `default` 分支或改写为显式互斥条件。",
            )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
