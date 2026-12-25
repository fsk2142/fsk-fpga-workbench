# -*- coding: utf-8 -*-
"""用途：检查 V34 禁止将裸十进制字面量直接做位宽强转 W'(1)（隐式 bit signed 混算），输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V34"
TITLE = "位宽强转禁止裸十进制字面量"
CATEGORY = "construct"
COVERAGE = "full"

SIZE_CAST_BARE_DEC_RE = re.compile(r"\b([A-Za-z_]\w*|[1-9]\d*)\s*'\s*\(\s*(\d+)\s*\)")
TYPEDEF_START_RE = re.compile(r"\btypedef\b")
IDENT_RE = re.compile(r"\b([A-Za-z_]\w*)\b")
TYPE_CAST_NAMES = frozenset({
    "signed", "unsigned", "int", "integer", "shortint", "longint", "byte",
    "logic", "bit", "reg", "real", "shortreal", "realtime", "time", "string",
})


def _collect_typedef_names(code):
    """收集同文件通过 typedef 定义的用户类型别名（兼容非 _t 结尾别名，避免误判为位宽强转）。"""
    names = set()
    length = len(code)
    for match in TYPEDEF_START_RE.finditer(code):
        depth = 0
        end = -1
        for idx in range(match.end(), length):
            ch = code[idx]
            if ch in "{([":
                depth += 1
            elif ch in "})]":
                depth = max(0, depth - 1)
            elif ch == ";" and depth == 0:
                end = idx
                break
        if end == -1:
            continue
        # 去掉花括号体与尾随 unpacked 维度，取分号前最后一个标识符作为类型别名
        body = code[match.end():end]
        out = []
        depth = 0
        for ch in body:
            if ch == "{":
                depth += 1
                out.append(" ")
            elif ch == "}":
                depth = max(0, depth - 1)
                out.append(" ")
            elif depth == 0:
                out.append(ch)
        flat = re.sub(r"\[[^\]]*\]", " ", "".join(out))
        idents = IDENT_RE.findall(flat)
        if idents:
            names.add(idents[-1])
    return names


def check(source):
    """拦截 W'(1) / W'(0) 等把裸十进制 int（bit signed）直接做位宽强转的写法。"""
    if not source.sv:
        return
    sim_spans = sim_only_spans(source)
    code = source.code
    typedef_names = _collect_typedef_names(code)
    for match in SIZE_CAST_BARE_DEC_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        width_expr = match.group(1)
        val = match.group(2)
        if width_expr in TYPE_CAST_NAMES or width_expr.endswith("_t") or width_expr in typedef_names:
            continue
        suggested = f"{width_expr}'(1'b0)" if val == "0" else (f"{width_expr}'(1'b1)" if val == "1" else f"{width_expr}'('d{val})")
        yield Finding(
            match.start(),
            match.end(),
            f"位宽强转 `{width_expr}'({val})` 中的裸十进制字面量 `{val}` 在 IEEE 1800 中为 `bit signed`，"
            f"与无符号 `logic` 混算会触发 `-Warith-op-mismatch`；请改写为无符号定基写法如 `{suggested}`"
            "（若确需有符号常数，请显式标注 `signed'(...)` 或用 `// WAIVE[V34]:` 说明）。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
