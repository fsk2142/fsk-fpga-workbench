# -*- coding: utf-8 -*-
"""用途：检查 V9 过程块复位策略隔离（严禁同一 always_ff 混写有复位控制与无复位数据），输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import processes, read_list, scan_statement_end, writes


RULE_ID = "V9"
TITLE = "过程块复位策略隔离"
CATEGORY = "construct"
COVERAGE = "partial"

_CLOCKED_ALWAYS_RE = re.compile(r"\balways\s*@\s*\(\s*(?:posedge|negedge)\b")
_ASYNC_EDGE_RE = re.compile(r"\bor\s+(?:posedge|negedge)\s+([A-Za-z_]\w*)")
_RESET_SIG_RE = re.compile(
    r"\b(?:[a-z0-9]+_)*(?:rst|rst_n|rstn|reset|reset_n|resetn|arst|arst_n|"
    r"areset|areset_n|aresetn|srst|srst_n|nrst|nrst_n)\b",
    re.I,
)
_LABEL_PREFIX_RE = re.compile(r"(?:\s*:\s*[A-Za-z_]\w*)?\s*")
_ATTR_PREFIX_RE = re.compile(r"(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)\s*)*")
_TOP_IF_RE = re.compile(r"(?:(?:unique0?|priority)\s+)?if\s*\(")


_LOW_RST_SIG_RE = re.compile(
    r"\b(?:[a-z0-9]+_)*(?:rst_n|rstn|reset_n|resetn|arst_n|areset_n|aresetn|srst_n|nrst|nrst_n)\b",
    re.I,
)
_NEGATED_LOW_RST_RE = re.compile(
    r"(?:[!~]\s*(?:[a-z0-9]+_)*(?:rst_n|rstn|reset_n|resetn|arst_n|areset_n|aresetn|srst_n|nrst|nrst_n)\b"
    r"|\b(?:[a-z0-9]+_)*(?:rst_n|rstn|reset_n|resetn|arst_n|areset_n|aresetn|srst_n|nrst|nrst_n)\s*==\s*(?:'0|1'b0|0)\b)",
    re.I,
)
_NEGATED_HIGH_RST_RE = re.compile(
    r"(?:[!~]\s*(?:[a-z0-9]+_)*(?:rst|reset|arst|areset|srst)\b"
    r"|\b(?:[a-z0-9]+_)*(?:rst|reset|arst|areset|srst)\s*==\s*(?:'0|1'b0|0)\b)",
    re.I,
)
_ELSE_RE = re.compile(r"\s*else\b")


def _is_inverted_reset_cond(cond):
    """判断复位条件是否写成“非复位在前、复位在 else”（如 if (i_rst_n) ... else ...）。"""
    if _LOW_RST_SIG_RE.search(cond):
        return not bool(_NEGATED_LOW_RST_RE.search(cond))
    if _RESET_SIG_RE.search(cond):
        return bool(_NEGATED_HIGH_RST_RE.search(cond))
    return False


def _find_reset_branch_span(code, opening, end):
    """若时钟块顶层为复位条件 if 分支，返回真正的复位分支语句区间 (rst_start, rst_end)。"""
    pos = opening.end()
    if m_lbl := _LABEL_PREFIX_RE.match(code, pos, end):
        pos = m_lbl.end()
    if m_attr := _ATTR_PREFIX_RE.match(code, pos, end):
        pos = m_attr.end()
    m_if = _TOP_IF_RE.match(code, pos, end)
    if not m_if:
        return None
    close, _ = read_list(code, m_if.end() - 1)
    if close is None or close >= end:
        return None
    cond = code[m_if.end():close]
    async_sigs = {m.group(1) for m in _ASYNC_EDGE_RE.finditer(opening[0])}
    is_reset_cond = bool(_RESET_SIG_RE.search(cond)) or any(
        re.search(rf"\b{re.escape(sig)}\b", cond) for sig in async_sigs
    )
    if not is_reset_cond:
        return None
    then_start = close + 1
    then_end = scan_statement_end(code, then_start, end)
    if then_end is None or then_end > end:
        return None
    if _is_inverted_reset_cond(cond):
        m_else = _ELSE_RE.match(code, then_end, end)
        if m_else:
            else_start = m_else.end()
            else_end = scan_statement_end(code, else_start, end)
            if else_end is not None and else_end <= end:
                return else_start, else_end
    return then_start, then_end


def check(source):
    """允许同事务/同复位策略寄存器共享 always_ff；严禁混写有复位与无复位寄存器。"""
    code = source.code
    for opening, end in processes(source):
        is_clocked = opening[1] == "always_ff" or bool(_CLOCKED_ALWAYS_RE.search(opening[0]))
        if not is_clocked:
            continue
        if end is None:
            yield source.uncertain("过程跨条件区或块无法配对，需要语法分析。", opening.start())
            continue
        rst_span = _find_reset_branch_span(code, opening, end)
        if rst_span is None:
            continue
        rst_start, rst_end = rst_span
        reset_targets = {}
        active_targets = {}
        for name, op, start, stop, local in writes(source, opening, end):
            if local or op != "<=":
                continue
            if rst_start <= start < rst_end:
                reset_targets.setdefault(name, (start, stop))
            else:
                active_targets.setdefault(name, (start, stop))
        if not reset_targets or not active_targets:
            continue
        unreset_only = {k: v for k, v in active_targets.items() if k not in reset_targets}
        if not unreset_only:
            continue
        first_span = next(iter(unreset_only.values()))
        line = source.point(opening.start())["line"]
        rst_list = "、".join(reset_targets.keys())
        unrst_list = "、".join(unreset_only.keys())
        yield Finding(
            first_span[0],
            first_span[1],
            f"第 {line} 行的 {opening[1]} 混写了有复位寄存器（{rst_list}）与无复位寄存器（{unrst_list}），"
            "会造成控制集污染与复位扇出恶化；请拆分为独立的带复位控制块与无复位数据块。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
