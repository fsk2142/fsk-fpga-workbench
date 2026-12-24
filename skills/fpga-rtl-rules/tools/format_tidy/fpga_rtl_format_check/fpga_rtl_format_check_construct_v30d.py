# -*- coding: utf-8 -*-
"""用途：检查 V30d 可综合 RTL 禁止非豁免 initial 块，输出可定位的源码诊断。"""

from bisect import bisect_right
import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V30d"
TITLE = "可综合 RTL 禁止非豁免 initial 块"
CATEGORY = "construct"
COVERAGE = "partial"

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
    """拦截可综合区域中非 ROM/非豁免的 initial 块。"""
    sim_spans = sim_only_spans(source)
    for match in INITIAL_RE.finditer(source.code):
        if in_spans(match.start(), sim_spans) or _initial_is_exempt(source, match):
            continue
        yield Finding(
            *match.span(),
            "可综合 RTL 禁止使用非 ROM 初始化的 `initial` 块（运行期热复位不会重新执行）；"
            "请改用正式复位逻辑，或移入 `ifndef SYNTHESIS / `ifdef SIM_INIT_X（RAM 初始化需使用 $readmemh/$readmemb 或 `// DECL_INIT_EXEMPT:`）。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
