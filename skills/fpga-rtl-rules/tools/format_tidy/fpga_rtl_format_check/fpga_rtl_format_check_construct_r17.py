# -*- coding: utf-8 -*-
"""用途：检查 R17 生成块命名，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import generate_branches, processes, scan_statement_end


RULE_ID = "R17"
TITLE = "生成块命名"
CATEGORY = "construct"
COVERAGE = "partial"


def check(source):
    """检查显式/隐式生成区内的条件、循环、else 和 case 分支名称。"""
    located_starts = {opening.start() for opening, stop in processes(source) if stop is not None}
    for m_init in re.finditer(r"(?m)^[ \t]*(?:initial|final)\b", source.code):
        if scan_statement_end(source.code, m_init.end()) is not None:
            located_starts.add(m_init.start())
    uncertain_gen_ranges = []
    for generation in re.finditer(r"(?ms)^[ \t]*generate\b(.*?)^[ \t]*endgenerate\b", source.code):
        body = source.code[generation.start(1):generation.end(1)]
        process_starts = re.finditer(r"(?m)^[ \t]*(?:always(?:_ff|_comb|_latch)?|initial|final)\b", body)
        unknown = next((generation.start(1) + item.start() for item in process_starts
                        if generation.start(1) + item.start() not in located_starts), None)
        if unknown is not None:
            uncertain_gen_ranges.append((generation.start(), generation.end()))
            yield source.uncertain("生成区含边界未定位的过程体，需复核生成块名称。", unknown)

    for in_explicit, b_span, label, _, uncertain_pos in generate_branches(source):
        if uncertain_pos is not None:
            if not any(a <= uncertain_pos < b for a, b in uncertain_gen_ranges):
                yield source.uncertain("生成分支条件的括号无法配对。", uncertain_pos)
            continue
        if b_span is None or any(a <= b_span[0] < b for a, b in uncertain_gen_ranges):
            continue
        if label is None:
            msg = "显式生成分支需要 begin : 名称。" if in_explicit else "生成分支需要 begin : 名称。"
            yield Finding(b_span[0], b_span[1], msg)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
