# -*- coding: utf-8 -*-
"""用途：检查 V32b 同一模块禁止混用同一时钟正负沿，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V32b"
TITLE = "同一模块禁止混用同一时钟正负沿"
CATEGORY = "construct"
COVERAGE = "partial"

ALWAYS_SENS_RE = re.compile(r"\balways(?:_ff)?\s*@\s*\(\s*(posedge|negedge)\s+([A-Za-z_]\w*)")
ENDMODULE_RE = re.compile(r"\bendmodule\b")


def check(source):
    """检查同一模块内对同一时钟同时使用 posedge 和 negedge。"""
    sim_spans = sim_only_spans(source)
    code = source.code

    units = list(source.units)
    end_positions = [m.end() for m in ENDMODULE_RE.finditer(code)]
    unit_ranges = []
    for idx, unit in enumerate(units):
        start = unit.start()
        next_start = units[idx + 1].start() if idx + 1 < len(units) else len(code)
        end = next((ep for ep in end_positions if start < ep <= next_start), next_start)
        unit_ranges.append((start, end))
    if not unit_ranges:
        unit_ranges = [(0, len(code))]

    for u_start, u_end in unit_ranges:
        pos_clks = set()
        neg_events = []
        for match in ALWAYS_SENS_RE.finditer(code, u_start, u_end):
            if in_spans(match.start(), sim_spans):
                continue
            edge, sig = match.group(1), match.group(2)
            if edge == "posedge":
                pos_clks.add(sig)
            else:
                neg_events.append((sig, match.span()))
        for sig, span in neg_events:
            if sig in pos_clks:
                yield Finding(
                    *span,
                    f"同一模块内对时钟 `{sig}` 混用 `posedge` 与 `negedge`（可用周期减半且对占空比敏感，Vivado CLOCK-1）；"
                    "双沿 I/O 请隔离例化 IDDR/ODDR，确需半周期路径请加 `// WAIVE[V32b]:` 说明。",
                )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
