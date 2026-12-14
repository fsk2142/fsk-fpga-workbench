# -*- coding: utf-8 -*-
"""用途：检查 R59 跨行普通赋值的续行基准，输出可定位的源码诊断。

**本模块同时是"续行该落在哪一列"的唯一计算处。** 检查器、R63 的豁免判定、
以及修改器 `fix("R59")` 都调这里的 `targets()` —— 三处若各写一套判据，
"改完复核"就变成自己给自己判卷。

期望列的算法（全部由源码本身算出，不需要理解语义）：

    网格下限 = 基准列（从行首到 `=` 的字符数）向上取整到 4 的倍数

续行运算符（`?` `:` `&&` `||`）的前导空格只要**落在四空格网格上、且不小于该下限**即合规。
「层级越深越靠右、每深一级 +4」由此自然成立：下限是这一层的起点，往右按 4 递增。

2026-11-26 之前用的是「基准列 + 4 × 三目嵌套层 / 括号层数」这种绝对公式，
它会把「括号已跨行」和「运算符与基准列齐平」这两类正确写法各判错一次 ——
全库 218 条续行里误报 7 条，而这 7 条按上面两条判据全部成立。

R63 让出本模块管辖的行。普通分组圆括号后的直接换行由本规则报告。
函数调用括号内的参数续行由 R63 按四空格网格检查。
"""

import re
from bisect import bisect_right

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import ceil_tab_stop, next_tab_stop


RULE_ID = "R59"
TITLE = "跨行普通赋值的续行基准"
CATEGORY = "layout"
COVERAGE = "partial"

ASSIGN = re.compile(
    r"^[ \t]*assign[ \t]+(?:[A-Za-z_]\w*(?:[ \t]*\[[^\r\n\]]+\]|\.\w+)*|\{[^{};\r\n]+\})[ \t]*(=)(?!=)([^;\x60]*);",
    re.M,
)
PROC_ASSIGN = re.compile(
    r"^[ \t]*(?P<lhs>(?:[A-Za-z_]\w*(?:[ \t]*\[[^\r\n\]]+\]|\.\w+)*|\{[^{};\r\n]+\}))[ \t]*(?P<op><=|=(?!=))(?P<rhs>[^;\x60]*);",
    re.M,
)
CASE_ITEM_ASSIGN = re.compile(
    r"^[ \t]*(?P<label>[^\r\n;:?]+?):[ \t]+(?P<lhs>(?:[A-Za-z_]\w*(?:[ \t]*\[[^\r\n\]]+\]|\.\w+)*|\{[^{};\r\n]+\}))[ \t]*(?P<op><=|=(?!=))(?P<rhs>[^;\x60]*);",
    re.M,
)
NON_ASSIGN_KEYWORDS = frozenset({
    "if", "else", "for", "while", "case", "casex", "casez", "default", "return",
    "assert", "assume", "cover", "property", "sequence", "localparam", "parameter",
    "logic", "wire", "reg", "bit", "int", "integer", "byte", "shortint", "longint",
    "real", "time", "genvar", "typedef", "const", "var", "struct", "enum", "union",
    "input", "output", "inout", "automatic", "static", "signed", "unsigned",
    "assign", "function", "task", "begin", "end", "disable", "force", "release",
})
OPERATORS = re.compile(r"(?:[0-9][0-9_]*)?'[sS]?[bBoOdDhH][ \t]*[0-9a-fA-FxXzZ?_]+|::|&&|\|\||[(){}\[\]?:,]")


def _always_spans(source):
    """返回所有 always* 过程块的 (body_start, end_pos) 字符区间列表。"""
    spans = []
    for opening in re.finditer(r"^[ \t]*(always(?:_ff|_comb|_latch)?)\b[^;\r\n]*?\bbegin\b", source.code, re.M):
        depth = 1
        end_pos = None
        for token in re.finditer(r"\b(?:begin|end|endmodule|always(?:_ff|_comb|_latch)?)\b", source.code[opening.end():]):
            if token[0] not in {"begin", "end"}:
                break
            depth += 1 if token[0] == "begin" else -1
            if depth == 0:
                end_pos = opening.end() + token.start()
                break
        if end_pos is not None:
            spans.append((opening.end(), end_pos))
    return spans


def _iter_assignments(source):
    """统一产出 (is_assign, stmt_start, op_end, rhs_start, rhs_end, stmt_end)。"""
    for assignment in ASSIGN.finditer(source.code):
        yield (
            True,
            assignment.start(),
            assignment.end(1),
            assignment.start(2),
            assignment.end(2),
            assignment.end(),
        )
    for span_start, span_end in _always_spans(source):
        for assignment in PROC_ASSIGN.finditer(source.code, span_start, span_end):
            lhs = assignment.group("lhs").lstrip()
            if not lhs.startswith("{"):
                head = re.match(r"[A-Za-z_]\w*", lhs)
                if head and head[0] in NON_ASSIGN_KEYWORDS:
                    continue
            yield (
                False,
                assignment.start(),
                assignment.end("op"),
                assignment.start("rhs"),
                assignment.end("rhs"),
                assignment.end(),
            )
        for assignment in CASE_ITEM_ASSIGN.finditer(source.code, span_start, span_end):
            if "\n" not in assignment.group("rhs") and "\r" not in assignment.group("rhs"):
                continue
            label = assignment.group("label").strip()
            if not label or label.startswith((":", "?", "&&", "||")):
                continue
            lhs = assignment.group("lhs").lstrip()
            if not lhs.startswith("{"):
                head = re.match(r"[A-Za-z_]\w*", lhs)
                if head and head[0] in NON_ASSIGN_KEYWORDS:
                    continue
            yield (
                False,
                assignment.start(),
                assignment.end("op"),
                assignment.start("rhs"),
                assignment.end("rhs"),
                assignment.end(),
            )


def targets(source, opening_breaks=None, grouped=None, bases=None, exact=None,
            inline_questions=None, inline_colons=None, op_rhs_gaps=None, lead_gaps=None):
    """返回 {行号(0 基): 期望前导空格数}，覆盖本规则管辖的全部续行。

    键是「续行开头那个记号所在的行」；值为该行应当的前导空格数。
    同一行被算两次且结果不同时不收录 —— 结构过于复杂的不猜。

    `bases`（可选 dict）会收 {行号: 等号所在列}。
    `exact`（可选 dict）会收 {行号: 精确期望列}，用于三目运算符的同级对齐与二级 +4 检查。
    `inline_questions`（可选 list）会收 `(row, token_start, actual_col, target_col)`，
    用于检查同级平铺三目链中行内 `?` 是否对齐到同一列。
    `inline_colons`（可选 list）会收 `(row, token_start, expected_col)`，
    用于检查未独立起行的顶层三目 `:`。
    `op_rhs_gaps`（可选 list）会收 `(row, op_end, rhs_start, op_end_col, actual_rhs_col, target_rhs)`。
    `lead_gaps`（可选 list）会收 `(row, tok_start, expr_start, op_ch, expected_lead, actual_expr_col, target_expr_col)`。
    """
    directives = [region.start() for region in source.regions
                  if region.lastgroup == "directive"]
    found = {}
    clash = set()

    def record(row, expected):
        if row in found and found[row] != expected:
            clash.add(row)
        found[row] = expected

    for is_assign, stmt_start, op_end, rhs_start, rhs_end, stmt_end in _iter_assignments(source):
        directive = bisect_right(directives, stmt_start)
        if directive < len(directives) and directives[directive] < stmt_end:
            continue
        op_start = op_end - 2 if op_end >= 2 and source.code[op_end - 2:op_end] == "<=" else op_end - 1
        first_row = source.point(op_start)["line"] - 1
        base_column = len(source.code[source.starts[first_row]:op_start].expandtabs(4))
        delimiters = []
        delimiter_rows = []
        ternaries = []
        ternary_leads = []
        inline_q = []
        inline_c = []
        logical_leads = []
        gaps = []
        for token in OPERATORS.finditer(source.code, rhs_start, rhs_end):
            symbol = token[0]
            if symbol == "," and not delimiters:
                # 同语句带多个连续赋值时，每项有各自的等号列。
                ternary_leads.clear()
                inline_q.clear()
                inline_c.clear()
                logical_leads.clear()
                gaps.clear()
                break
            if symbol in {"(", "[", "{"}:
                preceding = source.code[rhs_start:token.start()].rstrip()[-1:]
                delimiter = "调用" if symbol == "(" and re.fullmatch(r"[\w$.'\])]", preceding) else symbol
                delimiters.append(delimiter)
                delimiter_rows.append(source.point(token.start())["line"] - 1)
                if is_assign and opening_breaks is not None and symbol == "(" and all(item == "(" for item in delimiters):
                    row = source.point(token.start())["line"] - 1
                    next_row = row + 1
                    if (next_row < len(source.lines)
                        and not source.text[token.end():source.starts[next_row]].strip()
                        and source.starts[next_row] < rhs_end):
                        operand = re.match(r"[ \t]*([(!~A-Za-z_$0-9])", source.code_lines[next_row])
                        if operand and not source.lines[next_row][:operand.start(1)].strip():
                            gaps.append((token.end(), source.starts[next_row] + operand.start(1)))
            elif symbol in {")", "]", "}", ","}:
                depth = len(delimiters)
                while ternaries and ternaries[-1][0] >= depth:
                    ternaries.pop()
                if symbol != "," and delimiters:
                    delimiters.pop()
                    delimiter_rows.pop()
            elif "[" not in delimiters and "{" not in delimiters:
                depth = len(delimiters)
                if symbol == "?":
                    row_here = source.point(token.start())["line"] - 1
                    is_leading = row_here > first_row and not source.text[source.starts[row_here]:token.start()].strip()
                    if not depth or ternaries or is_leading:
                        if ternaries:
                            parent_depth, false_branch, parent_level = ternaries[-1]
                            # 假分支链（含括号包裹的假分支三目）保持同层，真分支内嵌三目才 +1 层。
                            level = parent_level + (0 if false_branch else 1)
                        else:
                            level = depth
                        if is_leading:
                            ternary_leads.append((row_here, token.start(), level))
                        elif depth == 0 and level == 0:
                            q_col = len(source.code[source.starts[row_here]:token.start()].expandtabs(4))
                            inline_q.append((row_here, token.start(), q_col))
                        ternaries.append((depth, False, level))
                elif symbol == ":":
                    while ternaries and ternaries[-1][:2] == (depth, True):
                        ternaries.pop()
                    if ternaries and ternaries[-1][:2] == (depth, False):
                        level = ternaries[-1][2]
                        ternaries[-1] = (depth, True, level)
                        row_here = source.point(token.start())["line"] - 1
                        is_leading = row_here > first_row and not source.text[source.starts[row_here]:token.start()].strip()
                        if is_leading:
                            ternary_leads.append((row_here, token.start(), level))
                        elif depth == 0:
                            inline_c.append((row_here, token.start(), level))
                elif all(item == "(" for item in delimiters) and symbol in {"&&", "||"}:
                    row_here = source.point(token.start())["line"] - 1
                    if row_here > first_row and not source.text[source.starts[row_here]:token.start()].strip():
                        logical_leads.append((row_here, token.start(), symbol, len(delimiters)))

        if opening_breaks is not None:
            opening_breaks.extend(gaps)
        floor = ceil_tab_stop(base_column)
        # 确定同级三目基准列 anchor0（严格落在 4 空格制表位）：
        # 不移动 always 内的 <= / =，仅将 `:` 与续行 `?` 吸附到最近的 4 空格制表位 floor >= eq_col；
        # 若首个 0 级 `?` 自成续行，允许它在 floor 或 floor+4 并作为锚点。
        first_q_row = next((r for r, _, lvl in ternary_leads if lvl == 0 and source.code_lines[r].lstrip().startswith("?")), None)
        if first_q_row is not None:
            q_actual = len(source.code_lines[first_q_row]) - len(source.code_lines[first_q_row].lstrip(" "))
            anchor0 = q_actual if q_actual in {floor, floor + 4} else floor
        else:
            anchor0 = floor

        if ternary_leads:
            for row, tok_start, level in ternary_leads:
                expected = anchor0 + level * 4
                record(row, expected)
                if exact is not None:
                    exact[row] = expected
                if bases is not None:
                    bases[row] = base_column
                if lead_gaps is not None:
                    line_no_eol = source.code_lines[row].rstrip("\r\n")
                    tok_idx = tok_start - source.starts[row]
                    op_str = line_no_eol[tok_idx]
                    tail = line_no_eol[tok_idx + 1:]
                    tail_stripped = tail.lstrip(" \t")
                    if tail_stripped:
                        ws_len = len(tail) - len(tail_stripped)
                        actual_expr_col = len(line_no_eol[:tok_idx + 1 + ws_len].expandtabs(4))
                        target_expr_col = next_tab_stop(expected)
                        if actual_expr_col != target_expr_col:
                            lead_gaps.append((
                                row,
                                tok_start,
                                tok_start + 1 + ws_len,
                                op_str,
                                expected,
                                actual_expr_col,
                                target_expr_col,
                            ))
        if op_rhs_gaps is not None and (ternary_leads or inline_c or logical_leads):
            line_no_eol = source.code_lines[first_row].rstrip("\r\n")
            op_end_idx = op_end - source.starts[first_row]
            tail = line_no_eol[op_end_idx:]
            tail_stripped = tail.lstrip(" \t")
            if tail_stripped:
                op_end_col = len(line_no_eol[:op_end_idx].expandtabs(4))
                ws_len = len(tail) - len(tail_stripped)
                actual_rhs_col = len(line_no_eol[:op_end_idx + ws_len].expandtabs(4))
                target_rhs = next_tab_stop(max(op_end_col, floor))
                if actual_rhs_col != target_rhs:
                    op_rhs_gaps.append((
                        first_row,
                        op_end,
                        op_end + ws_len,
                        op_end_col,
                        actual_rhs_col,
                        target_rhs,
                    ))
        if inline_colons is not None:
            for row_here, tok_start, level in inline_c:
                inline_colons.append((row_here, tok_start, anchor0 + level * 4))
        for row, tok_start, op_str, depth in logical_leads:
            line_no_eol = source.code_lines[row].rstrip("\r\n")
            tok_idx = tok_start - source.starts[row]
            expected = floor + depth * 4
            record(row, expected)
            if exact is not None:
                exact[row] = expected
            if bases is not None:
                bases[row] = base_column
            if lead_gaps is not None:
                op_len = len(op_str)
                tail = line_no_eol[tok_idx + op_len:]
                tail_stripped = tail.lstrip(" \t")
                if tail_stripped:
                    ws_len = len(tail) - len(tail_stripped)
                    actual_expr_col = len(line_no_eol[:tok_idx + op_len + ws_len].expandtabs(4))
                    target_expr_col = next_tab_stop(expected + op_len)
                    if actual_expr_col != target_expr_col:
                        lead_gaps.append((
                            row,
                            tok_start,
                            tok_start + op_len + ws_len,
                            op_str,
                            expected,
                            actual_expr_col,
                            target_expr_col,
                        ))
        if inline_questions is not None and len(inline_q) >= 2:
            cols = {col for _, _, col in inline_q}
            if len(cols) > 1:
                target_q = max(cols)
                fits = all(
                    len(source.lines[r].rstrip("\r\n").expandtabs(4)) + (target_q - c) <= 128
                    for r, _, c in inline_q
                )
                if fits:
                    for r, tok_start, c in inline_q:
                        if c != target_q:
                            inline_questions.append((r, tok_start, c, target_q))

    for row in clash:
        found.pop(row, None)
    return found


def check(source):
    """逐行核对续行的前导列。

    合规判据（2026-11-26，用户口径「一级一个列位、二级比一级靠后一个缩进」）：

        actual ≥ 基准列 且 (actual − 基准列) % 4 == 0      —— 与基准列齐平再逐级 +4
        或 actual ≥ 网格下限 且 actual % 4 == 0            —— 落在四空格网格上

    两族写法在库里都真实存在且都自洽（ethernet 用后者 36/40/44，camera_2d 用前者 22/26）。
    取「或」既放过它们，也仍然挡住「缩到等号左边」和「胡乱缩进」。
    """
    opening_breaks = []
    grouped = {}
    bases = {}
    exact = {}
    inline_questions = []
    inline_colons = []
    op_rhs_gaps = []
    lead_gaps = []
    columns = targets(
        source, opening_breaks, grouped, bases, exact,
        inline_questions, inline_colons, op_rhs_gaps, lead_gaps,
    )
    for opening, operand in opening_breaks:
        yield Finding(opening - 1, operand, "普通表达式的分组左括号后不可直接换行，应在续行逻辑运算符前断行。")
    for row, floor in sorted(columns.items()):
        line = source.code_lines[row]
        if not line.strip():
            continue
        actual = len(line) - len(line.lstrip(" "))
        if row in exact:
            if actual == exact[row]:
                continue
            yield source.line(
                row,
                f"多级三目同级应与基准列齐平、二级嵌套往后缩进 4 空格（期望第 {exact[row] + 1} 列，实际第 {actual + 1} 列）。",
                status="warning", level="serious")
            continue
        base = bases.get(row)
        if base is not None and actual >= base and (actual - base) % 4 == 0:
            continue
        if actual % 4 == 0 and actual >= floor:
            continue
        target = base if base is not None else floor
        yield source.line(
            row,
            f"续行应从第 {target + 1} 列起、按四空格逐级缩进（或落在基准列之后的"
            f"四空格网格上），实际为第 {actual + 1} 列。",
            status="warning", level="serious")
    for _row, tok_start, actual_col, target_q in inline_questions:
        yield Finding(
            tok_start,
            tok_start + 1,
            f"同级三目链中的 '?' 应统一对齐到第 {target_q + 1} 列，当前为第 {actual_col + 1} 列。",
            status="warning", level="serious")
    for _row, tok_start, expected_col in inline_colons:
        yield Finding(
            tok_start,
            tok_start + 1,
            f"顶层三目运算符 ':' 应独立起行并对准 4 空格制表位（期望第 {expected_col + 1} 列）。",
            status="warning", level="serious")
    for _row, op_end, rhs_start, _op_end_col, actual_rhs_col, target_rhs in op_rhs_gaps:
        yield Finding(
            op_end - 1,
            rhs_start,
            f"续行赋值运算符后的右侧表达式应对齐到下一个 4 空格制表位（第 {target_rhs + 1} 列），实际为第 {actual_rhs_col + 1} 列。",
            status="warning", level="serious")
    for row, tok_start, expr_start, op_str, expected, actual_expr_col, target_expr_col in lead_gaps:
        line = source.code_lines[row]
        if len(line) - len(line.lstrip(" ")) == expected:
            yield Finding(
                tok_start,
                expr_start,
                f"续行运算符 '{op_str}' 后的表达式应对齐到下一个 4 空格制表位（第 {target_expr_col + 1} 列），实际为第 {actual_expr_col + 1} 列。",
                status="warning", level="serious")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
