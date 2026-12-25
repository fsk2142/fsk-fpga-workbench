# -*- coding: utf-8 -*-
"""用途：检查 R40d parameter/localparam 与 enum 枚举成员须全大写下划线，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import DIRECTIVE, Finding, in_spans, run, sim_only_spans
from fpga_rtl_format_check_placement_v12 import _is_board_rtl


RULE_ID = "R40d"
TITLE = "参数、本地常量与枚举成员须全大写下划线"
CATEGORY = "naming"
COVERAGE = "partial"

ALL_CAPS_RE = re.compile(r"^[A-Z][A-Z0-9_]*$")
BOARD_DEBUG_EXEMPT_RE = re.compile(r"^(?:vio|ila)_", re.I)
PARAM_KW_RE = re.compile(r"\b(?:parameter|localparam)\b")
NEXT_PARAM_RE = re.compile(r"\s*(?:\(\*(?:[^*\r\n]|\*(?!\)))*\*\)\s*)*(?:parameter|localparam)\b")
TYPE_SKIP_RE = re.compile(r"^\s*type\b")
UNPACKED_TAIL_RE = re.compile(r"(?:\s*\[[^\]\r\n]*\])*\s*$")
TAIL_IDENT_RE = re.compile(r"([A-Za-z_]\w*)\s*$")
ENUM_HEAD_RE = re.compile(r"\b(?:typedef\s+)?enum\b[^{;]*\{")
SV_TYPE_KEYWORDS = frozenset({
    "enum", "struct", "union", "packed", "signed", "unsigned",
    "logic", "bit", "reg", "byte", "shortint", "int", "longint",
    "integer", "time", "shortreal", "real", "realtime", "string",
    "type",
})


def _no_vio_spans(source):
    """返回 `ifdef NO_VIO / `ifndef USE_VIO 条件编译区域区间列表。"""
    spans = []
    stack = []
    open_start = None
    for region in source.regions:
        if region.lastgroup != "directive":
            continue
        m = DIRECTIVE.match(region.group(0))
        if not m:
            continue
        name = m.group(1)
        arg = (m.group(2) or "").strip().split()[0] if (m.group(2) or "").strip() else ""
        was_active = any(flag for _, flag in stack)
        if name == "ifdef":
            if arg == "NO_VIO":
                stack.append(("vio_guard", True))
            elif arg == "USE_VIO":
                stack.append(("vio_guard", False))
            else:
                stack.append(("other", False))
        elif name == "ifndef":
            if arg == "USE_VIO":
                stack.append(("vio_guard", True))
            elif arg == "NO_VIO":
                stack.append(("vio_guard", False))
            else:
                stack.append(("other", False))
        elif name == "elsif":
            if stack:
                stack.pop()
                if arg == "NO_VIO":
                    stack.append(("vio_guard", True))
                elif arg == "USE_VIO":
                    stack.append(("vio_guard", False))
                else:
                    stack.append(("other", False))
        elif name == "else":
            if stack:
                kind, flag = stack.pop()
                stack.append((kind, (not flag) if kind == "vio_guard" else False))
        elif name == "endif":
            if stack:
                stack.pop()
        is_active = any(flag for _, flag in stack)
        if not was_active and is_active:
            open_start = region.start()
        elif was_active and not is_active and open_start is not None:
            spans.append((open_start, region.end()))
            open_start = None
    if open_start is not None:
        spans.append((open_start, len(source.code)))
    return spans


def _find_matching_brace(code, open_pos):
    depth = 0
    for i in range(open_pos, len(code)):
        ch = code[i]
        if ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                return i
    return None


def _scan_param_decl_end(code, start):
    """扫描 parameter/localparam 声明体直到顶层 ';', 外层 '#(...)' 的 ')' 或下一条 param 声明逗号。"""
    paren = bracket = brace = 0
    n = len(code)
    i = start
    while i < n:
        ch = code[i]
        if ch == "(":
            paren += 1
        elif ch == ")":
            if paren == 0 and bracket == 0 and brace == 0:
                return i, i + 1
            if paren > 0:
                paren -= 1
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            if bracket > 0:
                bracket -= 1
        elif ch == "{":
            brace += 1
        elif ch == "}":
            if brace > 0:
                brace -= 1
        elif paren == 0 and bracket == 0 and brace == 0:
            if ch == ";":
                return i, i + 1
            if ch == "," and NEXT_PARAM_RE.match(code, i + 1):
                return i, i + 1
        i += 1
    return None, n


def _split_top_level_commas(text, base_offset):
    paren = bracket = brace = 0
    seg_start = 0
    for i, ch in enumerate(text):
        if ch == "(":
            paren += 1
        elif ch == ")":
            if paren > 0:
                paren -= 1
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            if bracket > 0:
                bracket -= 1
        elif ch == "{":
            brace += 1
        elif ch == "}":
            if brace > 0:
                brace -= 1
        elif ch == "," and paren == 0 and bracket == 0 and brace == 0:
            yield base_offset + seg_start, text[seg_start:i]
            seg_start = i + 1
    yield base_offset + seg_start, text[seg_start:]


def _find_top_level_eq(text):
    paren = bracket = brace = 0
    n = len(text)
    for i, ch in enumerate(text):
        if ch == "(":
            paren += 1
        elif ch == ")":
            if paren > 0:
                paren -= 1
        elif ch == "[":
            bracket += 1
        elif ch == "]":
            if bracket > 0:
                bracket -= 1
        elif ch == "{":
            brace += 1
        elif ch == "}":
            if brace > 0:
                brace -= 1
        elif ch == "=" and paren == 0 and bracket == 0 and brace == 0:
            prev_ch = text[i - 1] if i > 0 else ""
            next_ch = text[i + 1] if i + 1 < n else ""
            if prev_ch not in "=!<>~" and next_ch != "=":
                return i
    return -1


def check(source):
    """检查 parameter/localparam 声明与 enum 枚举项是否采用全大写下划线（仅豁免板级工程或 `ifdef NO_VIO 内的 vio_*/ila_*）。"""
    sim_spans = sim_only_spans(source)
    no_vio_spans = _no_vio_spans(source)
    is_board = _is_board_rtl(source)
    code = source.code

    pos = 0
    while True:
        match = PARAM_KW_RE.search(code, pos)
        if not match:
            break
        if in_spans(match.start(), sim_spans):
            pos = match.end()
            continue
        decl_end, next_pos = _scan_param_decl_end(code, match.end())
        if decl_end is None:
            pos = match.end()
            continue
        pos = next_pos
        decl_body = code[match.end():decl_end]
        for seg_offset, seg in _split_top_level_commas(decl_body, match.end()):
            if not seg.strip() or TYPE_SKIP_RE.match(seg):
                continue
            eq_idx = _find_top_level_eq(seg)
            lhs = seg[:eq_idx] if eq_idx != -1 else seg
            lhs_stripped = UNPACKED_TAIL_RE.sub("", lhs)
            m_name = TAIL_IDENT_RE.search(lhs_stripped)
            if not m_name:
                continue
            name = m_name.group(1)
            if name in SV_TYPE_KEYWORDS:
                continue
            name_start = seg_offset + m_name.start(1)
            name_end = seg_offset + m_name.end(1)
            if BOARD_DEBUG_EXEMPT_RE.match(name) and (is_board or in_spans(name_start, no_vio_spans)):
                continue
            if not ALL_CAPS_RE.fullmatch(name):
                yield Finding(
                    name_start,
                    name_end,
                    f"参数/本地常量 `{name}` 必须采用全大写下划线外形（如 `{name.upper()}`）；"
                    "确需沿用外部参数契约请加 `// WAIVE[R40d]:`。",
                )

    for match in ENUM_HEAD_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        open_pos = match.end() - 1
        close_pos = _find_matching_brace(code, open_pos)
        if close_pos is None:
            continue
        body_start = open_pos + 1
        cursor = body_start
        # 按顶层逗号切分枚举成员（跳过赋值表达式中的圆括号/花括号）
        depth = 0
        seg_start = cursor
        for i in range(body_start, close_pos + 1):
            ch = code[i] if i < close_pos else ","
            if ch in "({[":
                depth += 1
            elif ch in ")}]":
                if depth > 0:
                    depth -= 1
            elif ch == "," and depth == 0:
                seg = code[seg_start:i]
                clean_seg = re.sub(r"\(\*[\s\S]*?\*\)", lambda m: " " * len(m.group(0)), seg)
                m_item = re.search(r"\b([A-Za-z_]\w*)", clean_seg)
                if m_item:
                    item_name = m_item.group(1)
                    item_start = seg_start + m_item.start(1)
                    item_end = seg_start + m_item.end(1)
                    if BOARD_DEBUG_EXEMPT_RE.match(item_name) and (
                        is_board or in_spans(item_start, no_vio_spans)
                    ):
                        seg_start = i + 1
                        continue
                    if not ALL_CAPS_RE.fullmatch(item_name):
                        yield Finding(
                            item_start,
                            item_end,
                            f"枚举成员 `{item_name}` 必须采用全大写下划线外形（如 `{item_name.upper()}`）；"
                            "确需沿用外部协议枚举名请加 `// WAIVE[R40d]:`。",
                        )
                seg_start = i + 1


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
