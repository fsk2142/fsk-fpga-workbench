# -*- coding: utf-8 -*-
"""用途：检查 V35b 同一时序块禁止同时挂多个异步复位或置位事件（AMD RST-4），输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_common.layout import processes


RULE_ID = "V35b"
TITLE = "同一时序块禁止同时挂多个异步复位或置位事件"
CATEGORY = "construct"
COVERAGE = "full"

SENS_RE = re.compile(r"^\s*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)\s*)*always(?:_ff)?\s*@\s*\(([^()]+)\)")
EDGE_EVENT_RE = re.compile(r"\b(?:posedge|negedge)\s+([A-Za-z_]\w*)")
CLK_TAIL_RE = re.compile(r"(?:^|_)(?:a?clk|clock)(?:_\d+[a-z]*)?$", re.I)


def check(source):
    """拦截 always_ff / always 敏感表中包含 >= 3 个边沿事件（即 1 个时钟 + >= 2 个异步复位/置位）。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    for opening, end in processes(source):
        if end is None or in_spans(opening.start(), sim_spans):
            continue
        head = code[opening.start():min(end, opening.start() + 240)]
        sm = SENS_RE.match(head)
        if not sm:
            continue
        events = EDGE_EVENT_RE.findall(sm.group(1))
        if len(events) >= 3:
            non_clk = [sig for sig in events if not CLK_TAIL_RE.search(sig)]
            extras = ", ".join(non_clk if len(non_clk) >= 2 else events)
            yield Finding(
                opening.start(),
                opening.start() + sm.end(),
                f"时序过程敏感表同时挂接多个异步控制事件（{extras}，AMD RST-4）；"
                "AMD FPGA 触发器不原生支持同 FF 独立异步置位与复位，易综合出锁存器或额外门控延迟，"
                "请改用单异步复位 + 同步置位/清零，确需保留请加 `// WAIVE[V35b]:` 说明。",
            )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
