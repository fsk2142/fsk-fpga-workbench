# -*- coding: utf-8 -*-
"""用途：检查 V34 禁止将裸十进制字面量直接做位宽强转 W'(1)（隐式 bit signed 混算），输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V34"
TITLE = "位宽强转禁止裸十进制字面量"
CATEGORY = "construct"
COVERAGE = "full"

SIZE_CAST_BARE_DEC_RE = re.compile(r"\b([A-Za-z_]\w*)\s*'\s*\(\s*(\d+)\s*\)")
TYPE_CAST_NAMES = frozenset({
    "signed", "unsigned", "int", "integer", "shortint", "longint", "byte",
    "logic", "bit", "reg", "real", "shortreal", "realtime", "time", "string",
})


def check(source):
    """拦截 W'(1) / W'(0) 等把裸十进制 int（bit signed）直接做位宽强转的写法。"""
    if not source.sv:
        return
    sim_spans = sim_only_spans(source)
    code = source.code
    for match in SIZE_CAST_BARE_DEC_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        width_expr = match.group(1)
        val = match.group(2)
        if width_expr in TYPE_CAST_NAMES or width_expr.endswith("_t"):
            continue
        suggested = f"{width_expr}'(1'b0)" if val == "0" else (f"{width_expr}'(1'b1)" if val == "1" else f"{width_expr}'('d{val})")
        yield Finding(
            *match.span(),
            f"位宽强转 `{width_expr}'({val})` 中的裸十进制字面量 `{val}` 在 IEEE 1800 中为 `bit signed`，"
            f"与无符号 `logic` 混算会触发 `-Warith-op-mismatch`；请改写为无符号定基写法如 `{suggested}`"
            "（若确需有符号常数，请显式标注 `signed'(...)` 或用 `// WAIVE[V34]:` 说明）。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
