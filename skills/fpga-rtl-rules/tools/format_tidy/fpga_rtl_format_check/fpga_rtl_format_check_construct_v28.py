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


def _is_expr_continuation(prefix, open_idx):
    """判断深度 0 的左括号前是否属于同一表达式续写（如 `:`、`=`、运算符或类型转换 `int'(`）。"""
    j = open_idx - 1
    while j >= 0 and prefix[j] in " \t\r\n":
        j -= 1
    if j >= 0 and prefix[open_idx] == "(" and prefix[j] == "'":
        j -= 1
        while j >= 0 and (prefix[j].isalnum() or prefix[j] in "_$:"):
            j -= 1
        while j >= 0 and prefix[j] in " \t\r\n":
            j -= 1
    return j >= 0 and prefix[j] in "?:=+-*/%&|^~!<>,([{"


def _clause_bounds(code, match_start, match_end):
    """定位当前声明/端口子句边界：前向遇 `;`/同层 `,`/未配对右括号截断，后向遇 `;`/声明关键字/同层 `,`/非表达式续写的未配对左括号截断。"""
    window_start = max(0, match_start - 300)
    prefix = code[window_start:match_start]
    starts = [m.start() for m in CLAUSE_START.finditer(prefix)]
    depth = 0
    for idx in range(len(prefix) - 1, -1, -1):
        ch = prefix[idx]
        if ch in ")]}":
            depth += 1
        elif ch in "([{":
            if depth > 0:
                depth -= 1
            elif not _is_expr_continuation(prefix, idx):
                starts.append(idx + 1)
                break
        elif ch == "," and depth == 0:
            starts.append(idx + 1)
            break
    clause_start = window_start + max(starts) if starts else window_start

    limit = min(len(code), match_end + 300)
    depth = 0
    clause_end = limit
    for idx in range(match_end, limit):
        ch = code[idx]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth > 0:
                depth -= 1
            else:
                clause_end = idx
                break
        elif ch == ";" or (ch == "," and depth == 0):
            clause_end = idx
            break
    return clause_start, clause_end


def check(source):
    """检查 $clog2(PARAM) 是否存在参数为 1 时退化为 0 宽度的风险。"""
    code = source.code
    for match in CLOG2_CALL.finditer(code):
        if PLUS_CONST.match(code, match.end()):
            continue
        arg = match.group(1)
        clause_start, clause_end = _clause_bounds(code, match.start(), match.end())
        clause = code[clause_start:clause_end]
        esc = re.escape(arg)
        guard_pat = (
            rf"\b{esc}\s*(?:<=|<|==|>=|>)\s*[12]\b"
            rf"|\b[12]\s*(?:>=|>|==|<=|<)\s*{esc}\b"
            rf"|\$clog2\s*\(\s*{esc}\s*\)\s*(?:>\s*0|>=\s*1|!=\s*0|==\s*0|<=\s*0)\b"
            rf"|\b(?:0\s*(?:<|!=|==|>=)|1\s*<=)\s*\$clog2\s*\(\s*{esc}\s*\)"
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
