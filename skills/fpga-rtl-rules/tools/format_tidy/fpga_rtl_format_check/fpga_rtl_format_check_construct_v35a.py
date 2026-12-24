# -*- coding: utf-8 -*-
"""用途：检查 V35a 同模块禁止对同一复位信号混用同步与异步复位（AMD RST-1），输出可定位的源码诊断。"""

from collections import defaultdict
import re

from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_common.layout import processes
from fpga_rtl_format_check_construct_v24 import RESET_SIGNAL, RESET_SIGNAL_RE


RULE_ID = "V35a"
TITLE = "同模块禁止对同一复位信号混用同步与异步复位"
CATEGORY = "construct"
COVERAGE = "partial"

SENS_RE = re.compile(r"^\s*always(?:_ff)?\s*@\s*\(([^()\r\n]+)\)")
EDGE_EVENT_RE = re.compile(r"\b(?:posedge|negedge)\s+([A-Za-z_]\w*)")
FIRST_IF_RE = re.compile(r"\bif\s*\(\s*([!~]?\s*[A-Za-z_]\w*)\s*\)")
SOLE_RST_RE = re.compile(rf"^[!~]?\s*({RESET_SIGNAL})$")
ENDMODULE_RE = re.compile(r"\bendmodule\b")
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
    if not all(RESET_SIGNAL_RE.fullmatch(t) for t in targets):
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
            head = code[opening.start():min(end, opening.start() + 160)]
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
                for sig in events[1:]:
                    if RESET_SIGNAL_RE.fullmatch(sig):
                        async_uses[sig].append((opening.start(), opening.start() + sm.end()))
            else:
                first_if = FIRST_IF_RE.search(code, opening.start() + sm.end(), min(end, opening.start() + sm.end() + 120))
                if first_if:
                    rm = SOLE_RST_RE.fullmatch(first_if.group(1).strip())
                    if rm:
                        sync_uses[rm.group(1)].append((opening.start(), opening.start() + sm.end()))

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
