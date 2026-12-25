# -*- coding: utf-8 -*-
"""用途：检查 V35a 同模块禁止对同一复位信号混用同步与异步复位（AMD RST-1），输出可定位的源码诊断。"""

from collections import defaultdict
import re

from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_common.layout import processes
from fpga_rtl_format_check_construct_v24 import NON_RESET_SUFFIX, RESET_SIGNAL_RE


RULE_ID = "V35a"
TITLE = "同模块禁止对同一复位信号混用同步与异步复位"
CATEGORY = "construct"
COVERAGE = "partial"

V35_RESET_SIGNAL_RE = re.compile(
    rf"^(?!(?:ev|pkt|rx|tx)_)(?:[A-Za-z0-9_]*_)?(?:[asn]?rst|a?reset)"
    rf"(?!(?:_{NON_RESET_SUFFIX}(?:_[A-Za-z0-9_]*)?|_rel[A-Za-z0-9_]*)\b)\w*$",
    re.I,
)
CLK_TAIL_RE = re.compile(r"(?:^|_)(?:a?clk|clock)(?:_\d+[a-z]*)?$", re.I)
PREFIX_RE = re.compile(r"\s*(?:begin(?:\s*:\s*[A-Za-z_]\w*)?\s*)?")
ATTR_HEAD_RE = re.compile(r"\(\*[\s\S]*?\*\)")
_STMT_KW_NOT_TYPE = (
    r"if|else|case|casez|casex|for|foreach|while|repeat|forever|return|assign|"
    r"begin|end|unique|unique0|priority|assert|assume|cover|restrict|disable|wait"
)
LOCAL_DECL_HEAD_RE = re.compile(
    r"(?:(?:automatic|static|const|var)\s+)*"
    r"(?:"
    r"(?:logic|reg|bit|int|integer|byte|shortint|longint|real|shortreal|realtime|time|string|localparam)\b[^;]*;"
    r"|(?!(?:" + _STMT_KW_NOT_TYPE + r")\b)[A-Za-z_]\w*(?:::[A-Za-z_]\w*)*\s+"
    r"(?:\[[^\]\r\n]+\]\s*)*[A-Za-z_]\w*\s*(?:\[[^\]\r\n]+\]\s*)*(?:=(?!=)[^;]*)?;"
    r")"
)
SENS_RE = re.compile(r"^\s*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)\s*)*always(?:_ff)?\s*@\s*\(([^()]+)\)")
EDGE_EVENT_RE = re.compile(r"\b(?:posedge|negedge)\s+([A-Za-z_]\w*)")
FIRST_IF_RE = re.compile(
    r"(?:(?:unique0?|priority)\s+)?if\s*\(\s*(?:"
    r"[!~]?\s*([A-Za-z_]\w*)"
    r"|([A-Za-z_]\w*)\s*==\s*1'b[01]"
    r"|1'b[01]\s*==\s*([A-Za-z_]\w*)"
    r")\s*\)"
)
ENDMODULE_RE = re.compile(r"\bendmodule\b")


def _skip_block_header(code, pos, end):
    """跳过 begin[:label]、块首 (* ... *) 属性及局部变量声明，定位到首条可执行语句。"""
    m_prefix = PREFIX_RE.match(code, pos, end)
    cur = m_prefix.end() if m_prefix else pos
    while cur < end:
        while cur < end and code[cur] in " \t\r\n":
            cur += 1
        if cur >= end:
            break
        if m_attr := ATTR_HEAD_RE.match(code, cur, end):
            cur = m_attr.end()
            continue
        if m_decl := LOCAL_DECL_HEAD_RE.match(code, cur, end):
            cur = m_decl.end()
            continue
        break
    return cur
NBA_RE = re.compile(r"\b([A-Za-z_]\w*)(?:\s*\[[^\]\r\n]+\])*\s*<=\s*([^;]+);")
CONST_VAL_RE = re.compile(
    r"^(?:'[01xXzZ]|\d+(?:'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+)?|\{\s*[^{}\r\n]+\s*\{\s*(?:'[01]|\d+'[bBdDhH][01]+)\s*\}\s*\})$"
)


def _is_reset_bridge_block(body_text):
    """识别标准的异步置位/同步释放复位同步桥或复位发射寄存器块。"""
    nbas = NBA_RE.findall(body_text)
    if not nbas:
        return False
    targets = {lhs for lhs, _ in nbas}
    if not all(V35_RESET_SIGNAL_RE.fullmatch(t) for t in targets):
        return False
    for lhs, raw_rhs in nbas:
        rhs = " ".join(raw_rhs.split())
        if CONST_VAL_RE.fullmatch(rhs):
            continue
        if rhs.startswith("{") and rhs.endswith("}"):
            parts = [p.strip() for p in rhs[1:-1].split(",")]
            esc = re.escape(lhs)
            if len(parts) == 2 and any(
                re.fullmatch(rf"{esc}\s*\[[^\]\r\n]+\]", p) for p in parts
            ) and any(CONST_VAL_RE.fullmatch(p) for p in parts):
                continue
        return False
    return True


def _unit_ranges(source):
    code = source.code
    units = list(source.units)
    end_positions = [m.end() for m in ENDMODULE_RE.finditer(code)]
    ranges = []
    for idx, unit in enumerate(units):
        start = unit.start()
        next_start = units[idx + 1].start() if idx + 1 < len(units) else len(code)
        end = next((ep for ep in end_positions if start < ep <= next_start), next_start)
        ranges.append((start, end))
    return ranges or [(0, len(code))]


def check(source):
    """检查同一模块内对同一复位信号既在敏感表中异步使用、又在纯时钟边沿块中同步使用。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    all_procs = list(processes(source))

    for u_start, u_end in _unit_ranges(source):
        async_uses = defaultdict(list)
        sync_uses = defaultdict(list)
        for opening, end in all_procs:
            if end is None or not (u_start <= opening.start() < u_end):
                continue
            if in_spans(opening.start(), sim_spans):
                continue
            head = code[opening.start():min(end, opening.start() + 240)]
            sm = SENS_RE.match(head)
            if not sm:
                continue
            events = EDGE_EVENT_RE.findall(sm.group(1))
            if not events:
                continue
            if len(events) >= 2:
                body_text = code[opening.start() + sm.end():end]
                if len(events) == 2 and _is_reset_bridge_block(body_text):
                    continue
                for sig in events:
                    if not CLK_TAIL_RE.search(sig) and V35_RESET_SIGNAL_RE.fullmatch(sig):
                        async_uses[sig].append((opening.start(), opening.start() + sm.end()))
            else:
                body_start = opening.start() + sm.end()
                if_pos = _skip_block_header(code, body_start, end)
                first_if = FIRST_IF_RE.match(code, if_pos, end)
                if first_if:
                    sig = first_if.group(1) or first_if.group(2) or first_if.group(3)
                    if sig and not CLK_TAIL_RE.search(sig) and V35_RESET_SIGNAL_RE.fullmatch(sig):
                        sync_uses[sig].append((opening.start(), opening.start() + sm.end()))

        for sig in sorted(set(async_uses) & set(sync_uses)):
            # 标记所有后出现冲突或少数派风格，确保违规块明确可定位
            targets = sync_uses[sig] if len(sync_uses[sig]) <= len(async_uses[sig]) else async_uses[sig]
            for start, stop in targets:
                yield Finding(
                    start,
                    stop,
                    f"同一模块内对复位信号 `{sig}` 混用同步复位与异步复位（AMD RST-1，易造成控制集分裂与复位释放时序分歧）；"
                    "请统一为同步复位或异步复位，确需混用请加 `// WAIVE[V35a]:` 说明。",
                )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
