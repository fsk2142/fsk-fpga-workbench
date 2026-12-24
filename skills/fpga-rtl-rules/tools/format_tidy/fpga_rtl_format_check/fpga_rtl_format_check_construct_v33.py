# -*- coding: utf-8 -*-
"""用途：检查 V33 可综合数据通路禁非常量运行时除法与取模，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V33"
TITLE = "可综合数据通路禁非常量运行时除法与取模"
CATEGORY = "construct"
COVERAGE = "partial"

DIV_MOD_RE = re.compile(r"(?<![/*])([/%])(?![/*=])")
PARAM_DECL_RE = re.compile(r"\b(?:parameter|localparam|genvar|typedef)\b[^;]*;", re.S)
GEN_HEADER_RE = re.compile(r"\b(?:if|for)\s*\(")
GEN_BEGIN_RE = re.compile(r"^[ \t\r\n]*begin\s*:\s*g_")
PARAM_NAME_DECL_RE = re.compile(r"\b(?:parameter|localparam|genvar)\b([^;]*);", re.S)
IDENT_RE = re.compile(r"\b([A-Za-z_]\w*)\b")
CONST_DIVISOR_RE = re.compile(
    r"^[ \t]*(?:"
    r"\d+(?:'[bBoOdDhH][0-9a-fA-F_]+)?"
    r"|[A-Z][A-Z0-9_]*"
    r"|\(\s*(?:\d+(?:'[bBoOdDhH][0-9a-fA-F_]+)?|[A-Z][A-Z0-9_]*)(?:\s*[+\-*<>|&^]+\s*(?:\d+(?:'[bBoOdDhH][0-9a-fA-F_]+)?|[A-Z][A-Z0-9_]*))*\s*\)"
    r")(?![A-Za-z0-9_\[\.'])"
)
SIGNAL_DIVISOR_RE = re.compile(r"^[ \t]*(?:\(\s*)?([a-z][A-Za-z0-9_]*)")
WRAP_CAST_DIVISOR_RE = re.compile(r"^(?:\$(?:unsigned|signed)|[A-Za-z0-9_]+\s*')\s*\(")
BASED_LIT_RE = re.compile(r"\d*'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+")
_SKIP_SYS_CALLS = frozenset({
    "$display", "$displayb", "$displayo", "$displayh",
    "$write", "$writeb", "$writeo", "$writeh",
    "$strobe", "$strobeb", "$strobeo", "$strobeh",
    "$monitor", "$fdisplay", "$fwrite", "$fstrobe", "$fmonitor",
    "$sformat", "$sformatf", "$swrite",
    "$info", "$warning", "$error", "$fatal", "$finish", "$stop",
    "$clog2", "$bits", "$size", "$left", "$right", "$high", "$low",
    "$increment", "$dimensions", "$unpacked_dimensions", "$typename",
})


def _balanced_paren_end(code, open_idx):
    depth = 0
    for idx in range(open_idx, len(code)):
        ch = code[idx]
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _const_context_spans(code):
    spans = [(m.start(), m.end()) for m in PARAM_DECL_RE.finditer(code)]
    # 仅放行 generate 条件头（if (...) begin : g_ / for (...) begin : g_），不放行块体内运行期除法
    for match in GEN_HEADER_RE.finditer(code):
        open_idx = match.end() - 1
        close_idx = _balanced_paren_end(code, open_idx)
        if close_idx != -1 and GEN_BEGIN_RE.match(code[close_idx + 1:min(len(code), close_idx + 40)]):
            spans.append((match.start(), close_idx + 1))
    return spans


def _collect_param_names(code):
    names = set()
    for match in PARAM_NAME_DECL_RE.finditer(code):
        body = match.group(1)
        # 拆分顶层逗号列表（跳过括号内的初始化表达式逗号）
        parts = []
        depth = 0
        start = 0
        for idx, ch in enumerate(body):
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(0, depth - 1)
            elif ch == "," and depth == 0:
                parts.append(body[start:idx])
                start = idx + 1
        parts.append(body[start:])
        for part in parts:
            lhs = part.split("=", 1)[0]
            lhs = re.sub(r"\[[^\]]*\]", " ", lhs)
            idents = IDENT_RE.findall(lhs)
            if idents:
                names.add(idents[-1])
    return names


def _inside_skip_system_call(code, pos):
    """按括号深度判断 pos 是否真正位于非综合/编译期系统调用（如 $display/$clog2）实参内。"""
    depth = 0
    limit = max(0, pos - 240)
    idx = pos - 1
    while idx >= limit:
        ch = code[idx]
        if ch == ";":
            return False
        if ch == ")":
            depth += 1
        elif ch == "(":
            if depth > 0:
                depth -= 1
            else:
                j = idx - 1
                while j >= limit and code[j] in " \t\r\n":
                    j -= 1
                end_id = j + 1
                while j >= limit and (code[j].isalnum() or code[j] in "_$"):
                    j -= 1
                callee = code[j + 1:end_id]
                if callee in _SKIP_SYS_CALLS:
                    return True
        idx -= 1
    return False


def _is_const_expr_with_params(rhs, param_names):
    """判断除数是否为本文件声明的 parameter/localparam/genvar 常量（支持小写命名）。"""
    stripped = rhs.lstrip(" \t")
    if not stripped:
        return False
    if stripped[0] == "(":
        close_idx = _balanced_paren_end(stripped, 0)
        if close_idx == -1:
            return False
        inner = stripped[1:close_idx]
        if not re.fullmatch(r"[\s0-9A-Za-z_'+\-*<>|&^]+", inner):
            return False
        idents = IDENT_RE.findall(re.sub(r"\d+'[bBoOdDhH][0-9a-fA-F_]+", " ", inner))
        return bool(idents) and all(ident.isupper() or ident in param_names for ident in idents)
    m = re.match(r"^([A-Za-z_]\w*)(?![A-Za-z0-9_\[\.])", stripped)
    return bool(m and m.group(1) in param_names)


def _extract_signal_divisor(rhs, param_names):
    """提取除数中的非常量信号名，覆盖裸信号、括号包裹与 $unsigned/$signed/位宽强转包裹。"""
    stripped = rhs.lstrip(" \t")
    while stripped.startswith("("):
        close_idx = _balanced_paren_end(stripped, 0)
        if close_idx == -1:
            break
        stripped = stripped[1:close_idx].lstrip(" \t")
    wrap_m = WRAP_CAST_DIVISOR_RE.match(stripped)
    if wrap_m:
        open_idx = wrap_m.end() - 1
        close_idx = _balanced_paren_end(stripped, open_idx)
        inner = stripped[open_idx + 1:close_idx] if close_idx != -1 else stripped[open_idx + 1:]
        cleaned = BASED_LIT_RE.sub(" ", inner)
        for ident in IDENT_RE.findall(cleaned):
            if ident in param_names or ident.isupper():
                continue
            if ident[0].islower() or ident[0] == "_":
                return ident
        return None
    sig_m = SIGNAL_DIVISOR_RE.match(rhs)
    if sig_m:
        return sig_m.group(1)
    return None


def check(source):
    """拦截可综合语句中除数为运行期非常量信号的 / 与 % 运算（放行常量/参数除数如 / 2、% 10、/ 50）。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    const_spans = _const_context_spans(code)
    param_names = _collect_param_names(code)

    for match in DIV_MOD_RE.finditer(code):
        pos = match.start(1)
        if in_spans(pos, sim_spans) or in_spans(pos, const_spans):
            continue
        if _inside_skip_system_call(code, pos):
            continue
        rhs = code[match.end(1):min(len(code), match.end(1) + 80)]
        if CONST_DIVISOR_RE.match(rhs) or _is_const_expr_with_params(rhs, param_names):
            continue
        div_name = _extract_signal_divisor(rhs, param_names)
        if not div_name:
            continue
        op = match.group(1)
        yield Finding(
            match.start(1),
            match.end(1),
            f"可综合 RTL 禁止对运行期非常量除数 `{div_name}` 使用 `{op}` 运算符（单拍综合极易展开出数十级组合逻辑导致时序崩溃）；"
            "请改用多拍流水除法器、牛顿迭代倒数或常量定标乘移位，低频非关键路径请用 `// WAIVE[V33]:` 说明。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
