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


def _find_ternary_splits(clause):
    """返回子句内全部三目表达式 (q_idx, colon_idx, depth)（按括号嵌套准确配对 ? 与 :）。"""
    stack = []
    pairs = []
    depth = 0
    for idx, ch in enumerate(clause):
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            depth = max(0, depth - 1)
        elif ch == "?":
            stack.append((idx, depth))
        elif ch == ":" and stack and stack[-1][1] == depth:
            q_idx, q_depth = stack.pop()
            pairs.append((q_idx, idx, q_depth))
    return pairs


def _cond_for_ternary(clause, q_idx):
    """截取三目运算符 `?` 左侧所属条件片段（截断于同层 `=`、`:`、`?`、`,` 或未配对左括号）。"""
    depth = 0
    start = 0
    for idx in range(q_idx - 1, -1, -1):
        ch = clause[idx]
        if ch in ")]}":
            depth += 1
        elif ch in "([{":
            if depth > 0:
                depth -= 1
            else:
                start = idx + 1
                break
        elif depth == 0 and ch in "?:=,;":
            if ch == "=" and idx > 0 and clause[idx - 1] in "<>=!":
                continue
            if ch == "=" and idx + 1 < q_idx and clause[idx + 1] == "=":
                continue
            start = idx + 1
            break
    return clause[start:q_idx]


def _match_int_cmp(cond, arg):
    """提取 cond 中与参数 arg 相关的所有整数比较 (op_on_arg, k)，归一化为 arg <op> k。"""
    esc = re.escape(arg)
    flip = {"<": ">", "<=": ">=", ">": "<", ">=": "<=", "==": "==", "!=": "!="}
    results = []
    for m in re.finditer(rf"\b{esc}\s*(<=|>=|==|!=|<|>)\s*(\d+)\b", cond):
        results.append((m.group(1), int(m.group(2))))
    for m in re.finditer(rf"\b(\d+)\s*(<=|>=|==|!=|<|>)\s*{esc}\b", cond):
        results.append((flip[m.group(2)], int(m.group(1))))
    return results


def _is_false_branch_guard(cond, arg):
    """判断 cond 是否在 arg==1 时必为真（从而 cond ? 1 : $clog2(arg) 能保护 arg<=1 落入真分支）。"""
    esc = re.escape(arg)
    if re.search(
        rf"\$clog2\s*\(\s*{esc}\s*\)\s*(?:==|<=)\s*0\b"
        rf"|\b0\s*(?:==|>=)\s*\$clog2\s*\(\s*{esc}\s*\)",
        cond,
    ):
        return True
    for op, k in _match_int_cmp(cond, arg):
        if op == "<=" and k >= 1:
            return True
        if op == "<" and k >= 2:
            return True
        if op == "==" and k == 1:
            return True
    return False


def _is_true_branch_guard(cond, arg):
    """判断 cond 是否仅在 arg>=2 时成立（从而 cond ? $clog2(arg) : 1 在 arg<=1 时必走假分支）。"""
    esc = re.escape(arg)
    if re.search(
        rf"\$clog2\s*\(\s*{esc}\s*\)\s*(?:>\s*0|>=\s*1|!=\s*0)\b"
        rf"|\b(?:0\s*(?:<|!=)|1\s*<=)\s*\$clog2\s*\(\s*{esc}\s*\)",
        cond,
    ):
        return True
    for op, k in _match_int_cmp(cond, arg):
        if op == ">" and k >= 1:
            return True
        if op == ">=" and k >= 2:
            return True
    return False


def _has_valid_clog2_guard(clause, rel_start, rel_end, arg):
    """按三目真/假分支方向及整数区间核对 $clog2(arg) 是否真正在 arg <= 1 时被保护。"""
    pairs = _find_ternary_splits(clause)
    if pairs:
        # 情况 1：$clog2(arg) 位于某个三目条件的判别式自身，例如 ($clog2(N) > 0) ? $clog2(N) : 1
        for q_idx, _c_idx, _d in pairs:
            cond_start = q_idx - len(_cond_for_ternary(clause, q_idx))
            if cond_start <= rel_start and rel_end <= q_idx:
                cond = clause[cond_start:q_idx]
                if _is_true_branch_guard(cond, arg) or _is_false_branch_guard(cond, arg):
                    return True
        # 情况 2：$clog2(arg) 位于真分支或假分支，按所在分支核对对应方向守卫
        enclosing = []
        for q_idx, c_idx, _d in pairs:
            if q_idx < rel_start < c_idx:
                enclosing.append((c_idx - q_idx, "true", q_idx))
            elif rel_start > c_idx:
                enclosing.append((rel_start - c_idx, "false", q_idx))
        for _dist, branch, q_idx in sorted(enclosing, key=lambda item: item[0]):
            cond = _cond_for_ternary(clause, q_idx)
            if branch == "true" and _is_true_branch_guard(cond, arg):
                return True
            if branch == "false" and _is_false_branch_guard(cond, arg):
                return True
        return False
    # 非三目子句（如 generate if (DEPTH > 1) 同句）仅接受 arg >= 2 / arg > 1 方向
    return _is_true_branch_guard(clause, arg)


def check(source):
    """检查 $clog2(PARAM) 是否存在参数为 1 时退化为 0 宽度的风险。"""
    code = source.code
    for match in CLOG2_CALL.finditer(code):
        if PLUS_CONST.match(code, match.end()):
            continue
        arg = match.group(1)
        clause_start, clause_end = _clause_bounds(code, match.start(), match.end())
        clause = code[clause_start:clause_end]
        if _has_valid_clog2_guard(
            clause, match.start() - clause_start, match.end() - clause_start, arg
        ):
            continue
        yield Finding(
            *match.span(),
            f"$clog2({arg}) 在参数为 1 时返回 0，建议加边界保护 ({arg} <= 1) ? 1 : $clog2({arg})；"
            "若参数下界已保证 >= 2 可用 // WAIVE[V28]: 说明。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
