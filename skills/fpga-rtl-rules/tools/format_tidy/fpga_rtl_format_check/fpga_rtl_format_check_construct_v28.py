# -*- coding: utf-8 -*-
"""用途：检查 V28 $clog2 参数零宽边界保护，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V28"
TITLE = "$clog2 参数零宽边界保护"
CATEGORY = "construct"
COVERAGE = "partial"

CLOG2_CALL = re.compile(r"\$clog2\s*\(\s*([A-Za-z_]\w*)\s*\)")
PLUS_CONST = re.compile(r"\s*\+\s*[1-9]\d*\b")
CLAUSE_START = re.compile(r";|\b(?:localparam|parameter|input|output|inout)\b")


def check(source):
    """检查 $clog2(PARAM) 是否存在参数为 1 时退化为 0 宽度的风险。"""
    code = source.code
    for match in CLOG2_CALL.finditer(code):
        if PLUS_CONST.match(code, match.end()):
            continue
        arg = match.group(1)
        window_start = max(0, match.start() - 300)
        prefix = code[window_start:match.start()]
        starts = [m.start() for m in CLAUSE_START.finditer(prefix)]
        clause_start = window_start + starts[-1] if starts else window_start
        semi = code.find(";", match.end())
        clause_end = min(len(code), semi if semi != -1 else match.end() + 200)
        clause = code[clause_start:clause_end]
        guard_pat = (
            rf"\b{re.escape(arg)}\s*(?:<=|<|==|>=|>)\s*[12]\b"
            rf"|\b[12]\s*(?:>=|>|==|<=|<)\s*{re.escape(arg)}\b"
        )
        if re.search(guard_pat, clause):
            continue
        yield Finding(
            *match.span(),
            f"$clog2({arg}) 在参数为 1 时返回 0，建议加边界保护 ({arg} <= 1) ? 1 : $clog2({arg})；"
            "若参数下界已保证 >= 2 可用 // WAIVE[V28]: 说明。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
