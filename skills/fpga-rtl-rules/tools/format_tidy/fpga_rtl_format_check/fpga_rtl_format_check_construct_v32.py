# -*- coding: utf-8 -*-
"""用途：检查 V32 禁手工组合门控时钟与同模块混用同一时钟正负沿，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V32"
TITLE = "禁手工组合门控时钟与同模块混用正负沿"
CATEGORY = "construct"
COVERAGE = "partial"

ASSIGN_STMT_RE = re.compile(r"\bassign\s+([A-Za-z_]\w*)\s*=\s*([^;]+);")
CLK_NON_CLOCK_SUFFIX = re.compile(
    r"_(?:en|ce|cnt|count|div|div_cnt|sel|r|d|sync|meta|ok|vld|valid|ready|req|ack|err|rst|rst_n|"
    r"flag|pulse|tick|edge|rise|fall|det|lock|locked|period|freq|khz|mhz|hz|cfg|stat|status|"
    r"state|mode|mask|phase|delay|cnt_r|cnt_d|q|val|value|ratio|rate|limit|max|min|th|thresh|"
    r"step|half|cyc|cycles|num|idx|width|w)$",
    re.I,
)
CLK_NAME_RE = re.compile(r"(?:^|_)clk(?:_[a-z0-9]+)?$", re.I)
COMB_GATE_OP_RE = re.compile(r"[&|^?]")
ALWAYS_SENS_RE = re.compile(r"\balways(?:_ff)?\s*@\s*\(\s*(posedge|negedge)\s+([A-Za-z_]\w*)")
ENDMODULE_RE = re.compile(r"\bendmodule\b")


def _is_clock_net_name(name):
    if CLK_NON_CLOCK_SUFFIX.search(name):
        return False
    return bool(CLK_NAME_RE.search(name))


def check(source):
    """检查手工组合门控/切换时钟 assign，以及同一模块内对同一时钟同时使用 posedge 和 negedge。"""
    sim_spans = sim_only_spans(source)
    code = source.code

    for match in ASSIGN_STMT_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        lhs = match.group(1)
        rhs = match.group(2)
        if _is_clock_net_name(lhs) and COMB_GATE_OP_RE.search(rhs):
            yield Finding(
                match.start(),
                match.end(),
                f"禁止用组合逻辑对时钟信号 `{lhs}` 做手工门控/切换（会产生毛刺、时钟偏斜与保持时间违例 TIMING-14）；"
                "请改用触发器 CE 使能或例化 BUFGCE/BUFGMUX 原语，若非时钟网络请调整命名或 `// WAIVE[V32]:`。",
            )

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
                    "双沿 I/O 请隔离例化 IDDR/ODDR，确需半周期路径请加 `// WAIVE[V32]:` 说明。",
                )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
