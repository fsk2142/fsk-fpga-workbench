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


RULE_ID = "R59"
TITLE = "跨行普通赋值的续行基准"
CATEGORY = "layout"
COVERAGE = "partial"

ASSIGN = re.compile(
    r"^[ \t]*assign[ \t]+[A-Za-z_]\w*(?:[ \t]*\[[^\r\n\]]+\]|\.\w+)*[ \t]*(=)(?!=)([^;\x60]*);",
    re.M,
)
OPERATORS = re.compile(r"(?:[0-9][0-9_]*)?'[sS]?[bBoOdDhH][ \t]*[0-9a-fA-FxXzZ?_]+|::|&&|\|\||[(){}\[\]?:,]")


def targets(source, opening_breaks=None, grouped=None, bases=None, exact=None, inline_questions=None):
    """返回 {行号(0 基): 期望前导空格数}，覆盖本规则管辖的全部续行。

    键是「续行开头那个记号所在的行」；值为该行应当的前导空格数。
    同一行被算两次且结果不同时不收录 —— 结构过于复杂的不猜。

    `bases`（可选 dict）会收 {行号: 等号所在列}。
    `exact`（可选 dict）会收 {行号: 精确期望列}，用于三目运算符的同级对齐与二级 +4 检查。
    `inline_questions`（可选 list）会收 `(row, token_start, actual_col, target_col)`，
    用于检查同级平铺三目链中行内 `?` 是否对齐到同一列。
    """
    directives = [region.start() for region in source.regions
                  if region.lastgroup == "directive"]
    found = {}
    clash = set()

    def record(row, expected):
        if row in found and found[row] != expected:
            clash.add(row)
        found[row] = expected

    for assignment in ASSIGN.finditer(source.code):
        directive = bisect_right(directives, assignment.start())
        if directive < len(directives) and directives[directive] < assignment.end():
            continue
        first_row = source.point(assignment.start(1))["line"] - 1
        base_column = len(source.code[assignment.start():assignment.start(1)].expandtabs(4))
        delimiters = []
        delimiter_rows = []
        ternaries = []
        ternary_leads = []
        inline_q = []
        logical_leads = []
        gaps = []
        for token in OPERATORS.finditer(source.code, assignment.start(2), assignment.end(2)):
            symbol = token[0]
            if symbol == "," and not delimiters:
                # 同语句带多个连续赋值时，每项有各自的等号列。
                candidates.clear()
                gaps.clear()
                break
            if symbol in {"(", "[", "{"}:
                preceding = source.code[assignment.start(2):token.start()].rstrip()[-1:]
                delimiter = "调用" if symbol == "(" and re.fullmatch(r"[\w$.'\])]", preceding) else symbol
                delimiters.append(delimiter)
                delimiter_rows.append(source.point(token.start())["line"] - 1)
                if opening_breaks is not None and symbol == "(" and all(item == "(" for item in delimiters):
                    row = source.point(token.start())["line"] - 1
                    next_row = row + 1
                    if (next_row < len(source.lines)
                        and not source.text[token.end():source.starts[next_row]].strip()
                        and source.starts[next_row] < assignment.end(2)):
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
                if symbol == "?" and (not depth or ternaries):
                    level = 0
                    if ternaries:
                        parent_depth, false_branch, parent_level = ternaries[-1]
                        # 假分支链（含括号包裹的假分支三目）保持同层，真分支内嵌三目才 +1 层。
                        level = parent_level + (0 if false_branch else 1)
                    row_here = source.point(token.start())["line"] - 1
                    is_leading = row_here > first_row and not source.text[source.starts[row_here]:token.start()].strip()
                    if is_leading:
                        ternary_leads.append((row_here, token.start(), level))
                    elif depth == 0 and level == 0:
                        q_col = len(source.code[source.starts[row_here]:token.start()].expandtabs(4))
                        inline_q.append((row_here, token.start(), q_col))
                    if grouped is not None and depth and delimiter_rows and delimiter_rows[-1] > first_row:
                        grouped[row_here] = base_column
                    ternaries.append((depth, False, level))
                elif symbol == ":":
                    while ternaries and ternaries[-1][:2] == (depth, True):
                        ternaries.pop()
                    if ternaries and ternaries[-1][:2] == (depth, False):
                        level = ternaries[-1][2]
                        ternaries[-1] = (depth, True, level)
                        row_here = source.point(token.start())["line"] - 1
                        if row_here > first_row and not source.text[source.starts[row_here]:token.start()].strip():
                            ternary_leads.append((row_here, token.start(), level))
                        if (grouped is not None and depth and delimiter_rows
                                and delimiter_rows[-1] > first_row):
                            grouped[row_here] = base_column
                elif not ternaries and all(item == "(" for item in delimiters) and symbol in {"&&", "||"}:
                    row_here = source.point(token.start())["line"] - 1
                    if row_here > first_row and not source.text[source.starts[row_here]:token.start()].strip():
                        logical_leads.append((row_here, token.start()))

        if opening_breaks is not None:
            opening_breaks.extend(gaps)
        floor = -(-base_column // 4) * 4
        if ternary_leads:
            # 确定同级三目基准列 anchor0：
            # 若首个 0 级 `?` 自成续行（如 `= cond\n ? a : b`），允许它在 base_column / floor / floor+4 并作为锚点；
            # 否则允许 anchor0 为 base_column 或 floor（优先匹配首个 0 级 `:` 的合法写法，避免不必要的抖动）。
            first_q_row = next((r for r, _, lvl in ternary_leads if lvl == 0 and source.code_lines[r].lstrip().startswith("?")), None)
            if first_q_row is not None:
                q_actual = len(source.code_lines[first_q_row]) - len(source.code_lines[first_q_row].lstrip(" "))
                anchor0 = q_actual if q_actual in {base_column, floor, floor + 4} else floor
            else:
                first_c_row = next((r for r, _, lvl in ternary_leads if lvl == 0 and source.code_lines[r].lstrip().startswith(":")), None)
                c_actual = (len(source.code_lines[first_c_row]) - len(source.code_lines[first_c_row].lstrip(" "))) if first_c_row is not None else None
                anchor0 = floor if c_actual == floor else base_column
            for row, _tok_start, level in ternary_leads:
                expected = anchor0 + level * 4
                record(row, expected)
                if exact is not None:
                    exact[row] = expected
                if bases is not None:
                    bases[row] = base_column
        for row, _tok_start in logical_leads:
            record(row, floor)
            if bases is not None:
                bases[row] = base_column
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
    columns = targets(source, opening_breaks, grouped, bases, exact, inline_questions)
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


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
