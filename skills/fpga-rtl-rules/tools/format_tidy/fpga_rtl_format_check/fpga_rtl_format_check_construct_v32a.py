# -*- coding: utf-8 -*-
"""用途：检查 V32a 禁止手工组合逻辑门控或切换时钟，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_common.layout import processes, read_list, scan_statement_end


RULE_ID = "V32a"
TITLE = "禁止手工组合逻辑门控或切换时钟"
CATEGORY = "construct"
COVERAGE = "partial"

ASSIGN_STMT_RE = re.compile(r"\bassign\s+([A-Za-z_]\w*)\s*=\s*([^;]+);")
COMB_PROC_RE = re.compile(r"^\s*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)\s*)*always(?:_comb\b|\s*@\s*(?:\*|\(\s*\*\s*\)))")
BLOCKING_ASSIGN_RE = re.compile(r"(?:^|[;\s])([A-Za-z_]\w*)[ \t]*=(?!=)")
COND_STMT_RE = re.compile(r"(?:(?:unique0?|priority)\s+)?(?:if\s*\(|case[xz]?\b)")
LOOP_HEAD_RE = re.compile(r"(?:(?:for|foreach|while|repeat)\s*\(|forever\b)")
BEGIN_HEAD_RE = re.compile(r"begin(?:\s*:\s*[A-Za-z_]\w*)?\b")
END_HEAD_RE = re.compile(r"end\b")
BLK_LABEL_RE = re.compile(r"\s*:\s*[A-Za-z_]\w*")
CLK_NON_CLOCK_SUFFIX = re.compile(
    r"_(?:en|ce|cnt|count|div|div_cnt|sel|r|d|sync|meta|ok|vld|valid|ready|req|ack|err|rst|rst_n|"
    r"flag|pulse|tick|edge|rise|fall|det|lock|locked|active|period|freq|khz|mhz|hz|cfg|stat|status|"
    r"state|mode|mask|phase|delay|cnt_r|cnt_d|q|val|value|ratio|rate|limit|max|min|th|thresh|"
    r"step|half|cyc|cycles|num|idx|width|w)$",
    re.I,
)
CLK_NAME_RE = re.compile(r"(?:^|_)clk(?:_[a-z0-9]+)?$", re.I)
COMB_GATE_OP_RE = re.compile(r"[&|^?~]|!(?!=)")


def _is_clock_net_name(name):
    if CLK_NON_CLOCK_SUFFIX.search(name):
        return False
    return bool(CLK_NAME_RE.search(name))


def _conditional_spans(code, start, end):
    """收集组合过程内顶层及循环体内的 if/case 语句区间，避免误伤无关前置分支后的无条件直通。"""
    spans = []
    pos = start
    if m_lbl := BLK_LABEL_RE.match(code, pos, end):
        pos = m_lbl.end()
    while pos < end:
        while pos < end and code[pos] in " \t\r\n;":
            pos += 1
        if pos >= end:
            break
        if COND_STMT_RE.match(code, pos, end):
            stmt_end = scan_statement_end(code, pos, end)
            if stmt_end is None:
                spans.append((pos, end))
                break
            spans.append((pos, stmt_end))
            pos = stmt_end
        elif m_loop := LOOP_HEAD_RE.match(code, pos, end):
            if m_loop.group(0).endswith("("):
                close, _ = read_list(code, m_loop.end() - 1, allow_semicolon=True)
                if close is None or close >= end:
                    break
                pos = close + 1
            else:
                pos = m_loop.end()
        elif m_blk := BEGIN_HEAD_RE.match(code, pos, end):
            pos = m_blk.end()
        elif m_end := END_HEAD_RE.match(code, pos, end):
            pos = m_end.end()
        else:
            stmt_end = scan_statement_end(code, pos, end)
            if stmt_end is None or stmt_end <= pos:
                break
            pos = stmt_end
    return spans


def check(source):
    """检查手工组合逻辑门控/反相/切换时钟的连续赋值与组合过程赋值（AMD CLK-1/2）。"""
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
                f"禁止用组合逻辑对时钟信号 `{lhs}` 做手工门控/反相/切换（会产生毛刺、时钟偏斜与保持时间违例 TIMING-14）；"
                "请改用触发器 CE 使能或例化 BUFGCE/BUFGMUX 原语，若非时钟网络请调整命名或 `// WAIVE[V32a]:`。",
            )

    for opening, end in processes(source):
        if end is None or in_spans(opening.start(), sim_spans):
            continue
        head = code[opening.start():min(end, opening.start() + 60)]
        if not COMB_PROC_RE.match(head):
            continue
        cond_spans = _conditional_spans(code, opening.end(), end)
        reported_lhs = set()
        for match in BLOCKING_ASSIGN_RE.finditer(code, opening.end(), end):
            if in_spans(match.start(1), sim_spans):
                continue
            lhs = match.group(1)
            if not _is_clock_net_name(lhs) or lhs in reported_lhs:
                continue
            semi = code.find(";", match.end(), end)
            if semi == -1:
                continue
            rhs = code[match.end():semi]
            if COMB_GATE_OP_RE.search(rhs):
                reported_lhs.add(lhs)
                yield Finding(
                    match.start(1),
                    semi + 1,
                    f"禁止在组合过程中对时钟信号 `{lhs}` 做手工门控/反相/切换（AMD CLK-1/2，TIMING-14）；"
                    "请改用触发器 CE 使能或例化 BUFGCE/BUFGMUX 原语，若非时钟网络请调整命名或 `// WAIVE[V32a]:`。",
                )
            elif any(a <= match.start(1) < b for a, b in cond_spans):
                reported_lhs.add(lhs)
                yield Finding(
                    match.start(1),
                    semi + 1,
                    f"禁止在组合过程条件分支中对时钟信号 `{lhs}` 做手工门控/切换（AMD CLK-1/2，TIMING-14）；"
                    "请改用触发器 CE 使能或例化 BUFGCE/BUFGMUX 原语，若非时钟网络请调整命名或 `// WAIVE[V32a]:`。",
                )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
