# -*- coding: utf-8 -*-
"""用途：检查 V35c 复位 _n 后缀与敏感沿/条件极性一致性，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_common.layout import processes, read_list, scan_statement_end
from fpga_rtl_format_check_construct_v35a import CLK_TAIL_RE, V35_RESET_SIGNAL_RE, _skip_block_header


RULE_ID = "V35c"
TITLE = "复位 _n 后缀与敏感沿及条件极性一致"
CATEGORY = "construct"
COVERAGE = "partial"

LOW_ACT_RE = re.compile(
    r"(?:(?:^|_)(?:[asn]?rst|a?reset)_?ni?(?:_|$)|(?:^|_)nrst(?:_n)?(?:_|$)|_ni?$)",
    re.I,
)
SENS_RE = re.compile(r"^\s*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)\s*)*always(?:_ff)?\s*@\s*\(([^()]+)\)")
EDGE_RE = re.compile(r"\b(posedge|negedge)\s+([A-Za-z_]\w*)")
ANY_IF_HEAD_RE = re.compile(r"(?:(?:unique0?|priority)\s+)?if\s*\(")
FIRST_IF_RE = re.compile(
    r"(?:(?:unique0?|priority)\s+)?if\s*\(\s*(?:"
    r"([!~]?)\s*([A-Za-z_]\w*)"
    r"|([A-Za-z_]\w*)\s*==\s*1'b([01])"
    r"|1'b([01])\s*==\s*([A-Za-z_]\w*)"
    r")\s*\)"
)
RESET_ATOM_RE = re.compile(
    r"^\s*(?:"
    r"([!~]?)\s*([A-Za-z_]\w*)"
    r"|([A-Za-z_]\w*)\s*==\s*1'b([01])"
    r"|1'b([01])\s*==\s*([A-Za-z_]\w*)"
    r")\s*$"
)
COMPOUND_OP_RE = re.compile(r"&&|\|\|")
NBA_RE = re.compile(r"\b([A-Za-z_]\w*)(?:\s*\[[^\]\r\n]+\])*\s*<=\s*([^;]+);")
_CONST_ATOM = r"(?:'[01xXzZ]|\d+(?:'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+)?|(?:[A-Za-z_]\w*::)?[A-Z][A-Z0-9_]*)"
_CONST_VAL_RE = re.compile(
    rf"^(?:{_CONST_ATOM}"
    rf"|\{{\s*[^{{}}\r\n]+\s*\{{\s*{_CONST_ATOM}\s*\}}\s*\}}"
    rf"|(?:\d+|[A-Za-z_]\w*)\s*'\s*\(\s*{_CONST_ATOM}\s*\))$"
)


def _branch_is_const_reset(text):
    nbas = NBA_RE.findall(text)
    if not nbas:
        return False
    for _, raw_rhs in nbas:
        rhs = " ".join(raw_rhs.split())
        if not _CONST_VAL_RE.fullmatch(rhs):
            return False
    return True


def _parse_reset_if(m_if):
    if m_if.group(2) is not None:
        return m_if.group(2), bool(m_if.group(1))
    if m_if.group(3) is not None:
        return m_if.group(3), m_if.group(4) == "0"
    return m_if.group(6), m_if.group(5) == "0"


def _strip_outer_parens(expr):
    s = expr.strip()
    while s.startswith("(") and s.endswith(")"):
        depth = 0
        balanced = True
        for idx, ch in enumerate(s):
            if ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
                if depth == 0 and idx < len(s) - 1:
                    balanced = False
                    break
        if balanced and depth == 0:
            s = s[1:-1].strip()
        else:
            break
    return s


def _check_compound_reset_cond(cond_text, span_start, span_end, then_text, is_elif=False):
    """检查纯常量复位分支的复合条件（&&/||）中复位信号项的极性是否反写。"""
    if not COMPOUND_OP_RE.search(cond_text) or not _branch_is_const_reset(then_text):
        return
    seen = set()
    for part in COMPOUND_OP_RE.split(cond_text):
        atom = _strip_outer_parens(part)
        m_atom = RESET_ATOM_RE.match(atom)
        if not m_atom:
            continue
        sig, active_low = _parse_reset_if(m_atom)
        if sig in seen or CLK_TAIL_RE.search(sig) or not V35_RESET_SIGNAL_RE.fullmatch(sig):
            continue
        seen.add(sig)
        is_low = bool(LOW_ACT_RE.search(sig))
        prefix = "`else if` 复合复位条件" if is_elif else "复合复位条件"
        if is_low and not active_low:
            yield Finding(
                span_start,
                span_end,
                f"低有效复位信号 `{sig}` 在{prefix}中写成正逻辑（缺少 `!`）；"
                f"请改为 `!{sig}` 或核对复位极性（特殊情况可 `// WAIVE[V35c]:`）。",
            )
        elif not is_low and active_low:
            yield Finding(
                span_start,
                span_end,
                f"高有效复位信号 `{sig}` 在{prefix}中写成负逻辑；"
                f"请改为 `{sig}` 或将信号重命名为 `{sig}_n`（特殊情况可 `// WAIVE[V35c]:`）。",
            )


def check(source):
    """检查时序块中低有效复位(*_n/*_ni/nrst)与高有效复位(*_rst)的敏感沿与复位分支极性是否反写。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    for opening, end in processes(source):
        if end is None or in_spans(opening.start(), sim_spans):
            continue
        head = code[opening.start():min(end, opening.start() + 240)]
        sm = SENS_RE.match(head)
        if not sm:
            continue
        edges = EDGE_RE.findall(sm.group(1))
        if not edges:
            continue
        async_rst_sigs = set()
        if len(edges) >= 2:
            for edge, sig in edges:
                if CLK_TAIL_RE.search(sig) or not V35_RESET_SIGNAL_RE.fullmatch(sig):
                    continue
                async_rst_sigs.add(sig)
                is_low = bool(LOW_ACT_RE.search(sig))
                if is_low and edge == "posedge":
                    yield Finding(
                        opening.start(),
                        opening.start() + sm.end(),
                        f"低有效复位信号 `{sig}` 使用了 `posedge` 敏感沿，极性与低有效命名矛盾；"
                        f"请改为 `negedge {sig}` 或确认其为高有效后调整命名（特殊情况可 `// WAIVE[V35c]:`）。",
                    )
                elif not is_low and edge == "negedge":
                    yield Finding(
                        opening.start(),
                        opening.start() + sm.end(),
                        f"高有效复位信号 `{sig}` 使用了 `negedge` 敏感沿，极性与命名矛盾；"
                        f"请改为 `posedge {sig}` 或补充 `_n` 后缀表明低有效（特殊情况可 `// WAIVE[V35c]:`）。",
                    )

        body_start = opening.start() + sm.end()
        if_pos = _skip_block_header(code, body_start, end)
        m_any_if = ANY_IF_HEAD_RE.match(code, if_pos, end)
        if not m_any_if:
            continue
        cond_close, _ = read_list(code, m_any_if.end() - 1)
        if cond_close is None or cond_close >= end:
            continue
        then_end = scan_statement_end(code, cond_close + 1, end)
        if then_end is None:
            continue

        m_if = FIRST_IF_RE.match(code, if_pos, cond_close + 1)
        if m_if and m_if.end() == cond_close + 1:
            sig, active_low_branch = _parse_reset_if(m_if)
            if not CLK_TAIL_RE.search(sig) and V35_RESET_SIGNAL_RE.fullmatch(sig):
                else_text = None
                then_text = code[cond_close + 1:then_end]
                m_else = re.match(r"\s*else\b", code[then_end:end])
                if m_else:
                    else_start = then_end + m_else.end()
                    if not re.match(r"\s*if\b", code[else_start:end]):
                        else_end = scan_statement_end(code, else_start, end)
                        if else_end is not None:
                            else_text = code[else_start:else_end]

                then_const = _branch_is_const_reset(then_text) if then_text else False
                else_const = _branch_is_const_reset(else_text) if else_text else False
                skip_first = False
                ambiguous_both_const = False
                if else_text is not None and (not then_const) and else_const:
                    reset_active_low = not active_low_branch
                    in_else = True
                elif else_text is None and (not then_const) and sig not in async_rst_sigs:
                    skip_first = True
                    reset_active_low = active_low_branch
                    in_else = False
                else:
                    reset_active_low = active_low_branch
                    in_else = False
                    if else_text is not None and then_const and else_const and sig not in async_rst_sigs:
                        ambiguous_both_const = True

                if not skip_first:
                    is_low = bool(LOW_ACT_RE.search(sig))
                    if is_low and not reset_active_low:
                        if ambiguous_both_const:
                            yield Finding(
                                m_if.start(),
                                m_if.end(),
                                f"同步复位 `{sig}` 的 `then`/`else` 均为常量赋值，若复位位于 `else` 分支请核对极性与顺序（建议复位分支优先写法 `if (!{sig})`）。",
                                "review",
                                None,
                            )
                        else:
                            branch_note = "复位位于 `else` 分支但 `if` 条件极性反写" if in_else else f"复位分支写成正逻辑 `{m_if.group(0)}`（缺少 `!`）"
                            suggest = f"if ({sig})" if in_else else f"if (!{sig})"
                            yield Finding(
                                m_if.start(),
                                m_if.end(),
                                f"低有效复位信号 `{sig}` 的{branch_note}；"
                                f"请改为 `{suggest}` 或核对复位极性（特殊情况可 `// WAIVE[V35c]:`）。",
                            )
                    elif not is_low and reset_active_low:
                        if ambiguous_both_const:
                            yield Finding(
                                m_if.start(),
                                m_if.end(),
                                f"同步复位 `{sig}` 的 `then`/`else` 均为常量赋值，若复位位于 `else` 分支请核对极性与顺序（建议复位分支优先写法 `if ({sig})`）。",
                                "review",
                                None,
                            )
                        else:
                            branch_note = "复位位于 `else` 分支但 `if` 条件极性反写" if in_else else f"复位分支写成负逻辑 `{m_if.group(0)}`"
                            suggest = f"if (!{sig})" if in_else else f"if ({sig})"
                            yield Finding(
                                m_if.start(),
                                m_if.end(),
                                f"高有效复位信号 `{sig}` 的{branch_note}；"
                                f"请改为 `{suggest}` 或将信号重命名为 `{sig}_n`（特殊情况可 `// WAIVE[V35c]:`）。",
                            )
        else:
            yield from _check_compound_reset_cond(
                code[m_any_if.end():cond_close],
                if_pos,
                cond_close + 1,
                code[cond_close + 1:then_end],
                is_elif=False,
            )

        # 继续扫描链式 else if 中的常量复位分支极性
        cur_end = then_end
        while cur_end < end:
            m_else_kw = re.match(r"\s*else\b", code[cur_end:end])
            if not m_else_kw:
                break
            after_else = cur_end + m_else_kw.end()
            while after_else < end and code[after_else] in " \t\r\n":
                after_else += 1
            m_elif_head = ANY_IF_HEAD_RE.match(code, after_else, end)
            if not m_elif_head:
                break
            elif_close, _ = read_list(code, m_elif_head.end() - 1)
            if elif_close is None or elif_close >= end:
                break
            elif_end = scan_statement_end(code, elif_close + 1, end)
            if elif_end is None:
                break
            m_elif = FIRST_IF_RE.match(code, after_else, elif_close + 1)
            if m_elif and m_elif.end() == elif_close + 1:
                esig, e_active_low = _parse_reset_if(m_elif)
                if (
                    not CLK_TAIL_RE.search(esig)
                    and V35_RESET_SIGNAL_RE.fullmatch(esig)
                    and _branch_is_const_reset(code[elif_close + 1:elif_end])
                ):
                    e_is_low = bool(LOW_ACT_RE.search(esig))
                    if e_is_low and not e_active_low:
                        yield Finding(
                            m_elif.start(),
                            m_elif.end(),
                            f"低有效复位信号 `{esig}` 的 `else if` 复位分支写成正逻辑 `{m_elif.group(0)}`（缺少 `!`）；"
                            f"请改为 `if (!{esig})` 或核对复位极性（特殊情况可 `// WAIVE[V35c]:`）。",
                        )
                    elif not e_is_low and e_active_low:
                        yield Finding(
                            m_elif.start(),
                            m_elif.end(),
                            f"高有效复位信号 `{esig}` 的 `else if` 复位分支写成负逻辑 `{m_elif.group(0)}`；"
                            f"请改为 `if ({esig})` 或将信号重命名为 `{esig}_n`（特殊情况可 `// WAIVE[V35c]:`）。",
                        )
            else:
                yield from _check_compound_reset_cond(
                    code[m_elif_head.end():elif_close],
                    after_else,
                    elif_close + 1,
                    code[elif_close + 1:elif_end],
                    is_elif=True,
                )
            cur_end = elif_end


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
