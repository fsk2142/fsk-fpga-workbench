# -*- coding: utf-8 -*-
"""用途：检查 R40c generate 生成块名须带 g_ 前缀，输出可定位的源码诊断。"""

from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_common.layout import generate_branches


RULE_ID = "R40c"
TITLE = "generate 生成块名须带 g_ 前缀"
CATEGORY = "naming"
COVERAGE = "partial"


def check(source):
    """检查显式/隐式 generate 的 if/else/for/case 分支块标签是否使用 g_ 前缀。"""
    sim_spans = sim_only_spans(source)
    for _, b_span, label, l_span, uncertain_pos in generate_branches(source):
        if uncertain_pos is not None or b_span is None or label is None:
            continue
        if in_spans(b_span[0], sim_spans):
            continue
        if not label.startswith("g_"):
            yield Finding(
                *l_span,
                f"generate 生成块名 `{label}` 必须使用 `g_` 前缀（建议改为 `g_{label}`）；"
                "确需保留旧层次路径请加 `// WAIVE[R40c]:`。",
            )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
