# -*- coding: utf-8 -*-
"""用途：检查 V33 可综合数据通路禁非常量运行时除法与取模，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V33"
TITLE = "可综合数据通路禁非常量运行时除法与取模"
CATEGORY = "construct"
COVERAGE = "partial"

DIV_MOD_RE = re.compile(r"(?<![/*])([/%])(?![/*=])")
PARAM_DECL_RE = re.compile(r"\b(?:parameter|localparam|genvar|typedef)\b[^;]*;", re.S)
GEN_COND_RE = re.compile(r"\b(?:if|for)\s*\([^;{}]*\)\s*begin\s*:\s*g_", re.S)
CONST_DIVISOR_RE = re.compile(
    r"^[ \t]*(?:"
    r"\d+(?:'[bBoOdDhH][0-9a-fA-F_]+)?"
    r"|[A-Z][A-Z0-9_]*"
    r"|\(\s*(?:\d+(?:'[bBoOdDhH][0-9a-fA-F_]+)?|[A-Z][A-Z0-9_]*)(?:\s*[+\-*<>|&^]+\s*(?:\d+(?:'[bBoOdDhH][0-9a-fA-F_]+)?|[A-Z][A-Z0-9_]*))*\s*\)"
    r")(?![A-Za-z0-9_\[\.])"
)
SIGNAL_DIVISOR_RE = re.compile(r"^[ \t]*(?:\(\s*)?([a-z][A-Za-z0-9_]*)")
SYSTEM_CALL_RE = re.compile(r"\$[a-zA-Z_]\w*\s*\([^;]*$")


def _const_context_spans(code):
    spans = [(m.start(), m.end()) for m in PARAM_DECL_RE.finditer(code)]
    spans.extend((m.start(), m.end()) for m in GEN_COND_RE.finditer(code))
    return spans


def check(source):
    """拦截可综合语句中除数为运行期非常量信号的 / 与 % 运算（放行常量/参数除数如 / 2、% 10、/ 50）。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    const_spans = _const_context_spans(code)

    for match in DIV_MOD_RE.finditer(code):
        pos = match.start(1)
        if in_spans(pos, sim_spans) or in_spans(pos, const_spans):
            continue
        # Skip system task format strings or calls like $display/$error (strings are masked, guard $call args too)
        prefix = code[max(0, pos - 120):pos]
        if SYSTEM_CALL_RE.search(prefix):
            continue
        rhs = code[match.end(1):min(len(code), match.end(1) + 80)]
        if CONST_DIVISOR_RE.match(rhs):
            continue
        sig_m = SIGNAL_DIVISOR_RE.match(rhs)
        if not sig_m:
            continue
        op = match.group(1)
        div_name = sig_m.group(1)
        yield Finding(
            match.start(1),
            match.end(1),
            f"可综合 RTL 禁止对运行期非常量除数 `{div_name}` 使用 `{op}` 运算符（单拍综合极易展开出数十级组合逻辑导致时序崩溃）；"
            "请改用多拍流水除法器、牛顿迭代倒数或常量定标乘移位，低频非关键路径请用 `// WAIVE[V33]:` 说明。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
