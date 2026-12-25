# -*- coding: utf-8 -*-
"""用途：检查 R40b 模块例化名须带 u_ 前缀，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_common.layout import instances, read_list


RULE_ID = "R40b"
TITLE = "模块例化名须带 u_ 前缀"
CATEGORY = "naming"
COVERAGE = "full"

INST_PREFIX_RE = re.compile(r"^u\d*_")
INST_NAME_RE = re.compile(r"([A-Za-z_]\w*)(?:\s*\[[^\]\r\n]*\])*\s*$")
MACRO_INST_RE = re.compile(
    r"^[ \t]*\x60[A-Za-z_]\w*[ \t]+(?:(#)[ \t]*|([A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\])*[ \t]*)\(",
    re.M,
)
GATE_PRIM_INST_RE = re.compile(
    r"^[ \t]*(?:and|or|not|xor|xnor|nand|nor|buf|bufif0|bufif1|notif0|notif1|tran|cmos)\b"
    r"[ \t]+(?:#[ \t]*(?:\([^()\r\n]*\)|\d+)[ \t]+)?([A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\])*[ \t]*\(",
    re.M,
)
_DET_ATTR = r"\(\*(?:[^*\r\n]|\*(?!\)))*\*\)"
PREFIXED_INST_RE = re.compile(
    rf"^[ \t]*(?:"
    rf"(?:{_DET_ATTR}[ \t]*)+"
    rf"|(?:(?:generate|end)[ \t]+)?(?:else[ \t]+)?(?:if|for)[ \t]*\([^()\r\n]*\)[ \t]+"
    rf"|(?:end[ \t]+)?else[ \t]+"
    rf")(?:{_DET_ATTR}[ \t]*)*"
    r"(\x60?[A-Za-z_]\w*)[ \t]+(?:(#)[ \t]*|([A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\])*[ \t]*)\(",
    re.M,
)
NON_MODULE_TYPES = frozenset({
    "module", "interface", "program", "function", "task", "property", "sequence",
    "modport", "checker", "primitive", "covergroup", "clocking", "package",
    "class", "extern", "typedef", "return", "assert", "assume", "cover", "restrict",
    "else", "begin", "end", "if", "case", "casez", "casex", "for", "foreach",
    "while", "repeat", "with", "always", "always_ff", "always_comb", "always_latch",
    "assign", "initial", "final", "parameter", "localparam", "logic", "wire", "reg",
    "bit", "int", "integer", "byte", "shortint", "longint", "genvar", "input",
    "output", "inout", "var", "const", "static", "automatic",
})


def _iter_named_chain(code, start, first_name, first_span, first_open):
    closing, _ = read_list(code, first_open)
    if closing is None:
        return
    chain = [(first_name, first_span[0], first_span[1])]
    cur_close = closing
    while m_comma := re.match(
        r"[ \t\r\n]*,[ \t\r\n]*([A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\])*[ \t]*\(",
        code[cur_close + 1:],
    ):
        next_open = cur_close + m_comma.end()
        next_close, _ = read_list(code, next_open)
        if next_close is None:
            return
        chain.append((
            m_comma.group(1),
            cur_close + 1 + m_comma.start(1),
            cur_close + 1 + m_comma.end(1),
        ))
        cur_close = next_close
    if re.match(r"[ \t\r\n]*;", code[cur_close + 1:]):
        for name, n_start, n_end in chain:
            yield start, name, n_start, n_end


def _iter_macro_instances(code):
    for match in MACRO_INST_RE.finditer(code):
        opening = match.end() - 1
        if match.group(1):
            closing, _ = read_list(code, opening)
            if closing is None:
                continue
            inst = re.match(
                r"[ \t\r\n]*([A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\])*[ \t]*\(",
                code[closing + 1:],
            )
            if not inst:
                continue
            yield from _iter_named_chain(
                code,
                match.start(),
                inst.group(1),
                (closing + 1 + inst.start(1), closing + 1 + inst.end(1)),
                closing + inst.end(),
            )
        else:
            yield from _iter_named_chain(
                code, match.start(), match.group(2), match.span(2), opening
            )


def _iter_gate_primitive_instances(code):
    for match in GATE_PRIM_INST_RE.finditer(code):
        yield from _iter_named_chain(
            code, match.start(), match.group(1), match.span(1), match.end() - 1
        )


def _iter_prefixed_instances(code):
    """识别同行属性 `(* ... *)` 或单行 generate 控制前缀后的例化（含参数化与逗号链）。"""
    for match in PREFIXED_INST_RE.finditer(code):
        mod_type = match.group(1)
        if mod_type in NON_MODULE_TYPES:
            continue
        opening = match.end() - 1
        if match.group(2):
            closing, _ = read_list(code, opening)
            if closing is None:
                continue
            inst = re.match(
                r"[ \t\r\n]*([A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]+\])*[ \t]*\(",
                code[closing + 1:],
            )
            if not inst:
                continue
            yield from _iter_named_chain(
                code,
                match.start(),
                inst.group(1),
                (closing + 1 + inst.start(1), closing + 1 + inst.end(1)),
                closing + inst.end(),
            )
        else:
            yield from _iter_named_chain(
                code, match.start(), match.group(3), match.span(3), opening
            )


def check(source):
    """检查所有可综合 RTL 模块/原语/宏例化名是否以 u_（或 u0_/u1_ 等编号形式）开头。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    seen_spans = set()
    for inst_start, panels in instances(source):
        if in_spans(inst_start, sim_spans):
            continue
        if not panels:
            continue
        port_open = panels[-1][0]
        search_from = panels[-2][1] + 1 if len(panels) >= 2 else inst_start
        m_name = INST_NAME_RE.search(code, search_from, port_open)
        if not m_name:
            continue
        span = m_name.span(1)
        if span in seen_spans:
            continue
        seen_spans.add(span)
        name = m_name.group(1)
        if not INST_PREFIX_RE.match(name):
            yield Finding(
                *span,
                f"模块例化名 `{name}` 必须使用 `u_` 前缀（如 `u_{name}`，同类多实例允许 `u0_`/`u1_`）；"
                "确需保留外部绑定路径请加 `// WAIVE[R40b]:`。",
            )
    for inst_start, name, name_start, name_end in (
        *_iter_macro_instances(code),
        *_iter_gate_primitive_instances(code),
        *_iter_prefixed_instances(code),
    ):
        if in_spans(inst_start, sim_spans):
            continue
        span = (name_start, name_end)
        if span in seen_spans:
            continue
        seen_spans.add(span)
        if not INST_PREFIX_RE.match(name):
            yield Finding(
                name_start,
                name_end,
                f"模块例化名 `{name}` 必须使用 `u_` 前缀（如 `u_{name}`，同类多实例允许 `u0_`/`u1_`）；"
                "确需保留外部绑定路径请加 `// WAIVE[R40b]:`。",
            )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
