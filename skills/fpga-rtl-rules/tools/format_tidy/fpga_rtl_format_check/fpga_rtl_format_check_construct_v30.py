# -*- coding: utf-8 -*-
"""用途：检查 V30 可综合 RTL 禁仿真延时、非豁免 initial、force/release 与四态全等，输出可定位的源码诊断。"""

from bisect import bisect_right
import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V30"
TITLE = "可综合 RTL 禁仿真语句与四态全等"
CATEGORY = "construct"
COVERAGE = "partial"

NUM_DELAY_RE = re.compile(r"(?<!#)#\s*\d+(?:\.\d+)?(?:\s*(?:fs|ps|ns|us|ms|s)\b)?")
ASSIGN_DELAY_RE = re.compile(r"(?:<=|=)[ \t]*(#\s*(?:\([^()\r\n]*\)|[A-Za-z_]\w*))")
CASE_EQ_RE = re.compile(r"===|!==")
FORCE_REL_RE = re.compile(r"\b(?:force|release)\b")
INITIAL_RE = re.compile(r"\binitial\b")
READMEM_RE = re.compile(r"\$readmem[bh]\b")
DECL_INIT_EXEMPT_RE = re.compile(r"//[ \t]*DECL_INIT_EXEMPT:")


def _initial_is_exempt(source, match):
    """检查 initial 块是否为 $readmemh/$readmemb 初始化或带 DECL_INIT_EXEMPT 标注。"""
    row = bisect_right(source.starts, match.start()) - 1
    prev_lines = source.lines[max(0, row - 3):row]
    if any(DECL_INIT_EXEMPT_RE.search(ln) for ln in prev_lines):
        return True
    tail = source.code[match.end():min(len(source.code), match.end() + 400)]
    end_idx = tail.find("end")
    window = tail[:end_idx + 3] if end_idx != -1 else tail
    return bool(READMEM_RE.search(window))


def check(source):
    """拦截可综合区域中的 #delay、非豁免 initial、force/release 与 ===/!==。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    seen_spans = set()

    for match in NUM_DELAY_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        seen_spans.add(match.span())
        yield Finding(
            *match.span(),
            f"可综合 RTL 禁止书写仿真延时 `{match.group(0).strip()}`（综合器会直接忽略，造成前后仿真时序分歧）；"
            "请删除延时或移入 `ifndef SYNTHESIS 块。",
        )

    for match in ASSIGN_DELAY_RE.finditer(code):
        span = match.span(1)
        if in_spans(span[0], sim_spans) or any(a <= span[0] < b for a, b in seen_spans):
            continue
        yield Finding(
            *span,
            f"可综合 RTL 赋值禁止书写仿真延时 `{match.group(1).strip()}`；请删除延时或移入 `ifndef SYNTHESIS 块。",
        )

    for match in CASE_EQ_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        yield Finding(
            *match.span(),
            f"可综合 RTL 禁止使用四态全等运算符 `{match.group(0)}`（综合器会静默降级为 ==/!=，引发仿真与硬件分歧）；"
            "请改用 ==/!=，四态 X/Z 断言请放入 `ifndef SYNTHESIS 块。",
        )

    for match in FORCE_REL_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        yield Finding(
            *match.span(),
            f"可综合 RTL 禁止使用仿真激励关键字 `{match.group(0)}`；请移入测试平台或 `ifndef SYNTHESIS 块。",
        )

    for match in INITIAL_RE.finditer(code):
        if in_spans(match.start(), sim_spans) or _initial_is_exempt(source, match):
            continue
        yield Finding(
            *match.span(),
            "可综合 RTL 禁止使用非 ROM 初始化的 `initial` 块（运行期热复位不会重新执行）；"
            "请改用正式复位逻辑，或移入 `ifndef SYNTHESIS / `ifdef SIM_INIT_X（RAM 初始化需使用 $readmemh/$readmemb 或 `// DECL_INIT_EXEMPT:`）。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
