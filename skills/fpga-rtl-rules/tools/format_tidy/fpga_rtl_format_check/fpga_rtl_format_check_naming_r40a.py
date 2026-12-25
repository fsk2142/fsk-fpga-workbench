# -*- coding: utf-8 -*-
"""用途：检查 R40a typedef 类型名须带 _t 后缀，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "R40a"
TITLE = "typedef 类型名须带 _t 后缀"
CATEGORY = "naming"
COVERAGE = "full"

TYPEDEF_KW_RE = re.compile(r"\btypedef\b")
END_IDENT_RE = re.compile(r"([A-Za-z_]\w*)(?:\s*\[[^\]\r\n]*\])*\s*$")
SV_TYPE_KEYWORDS = frozenset({
    "enum", "struct", "union", "packed", "signed", "unsigned",
    "logic", "bit", "reg", "byte", "shortint", "int", "longint",
    "integer", "time", "shortreal", "real", "realtime", "string",
    "class", "interface", "virtual", "event", "chandle",
})


def _scan_typedef_end(code, start):
    """从 typedef 关键字之后跳过成对花括号/圆括号，定位顶层分号。"""
    brace = 0
    paren = 0
    i = start
    n = len(code)
    while i < n:
        ch = code[i]
        if ch == "{":
            brace += 1
        elif ch == "}":
            if brace > 0:
                brace -= 1
        elif ch == "(":
            paren += 1
        elif ch == ")":
            if paren > 0:
                paren -= 1
        elif ch == ";" and brace == 0 and paren == 0:
            return i
        i += 1
    return None


def check(source):
    """检查所有非仿真期 typedef 声明的类型名是否以 _t 结尾。"""
    sim_spans = sim_only_spans(source)
    code = source.code
    pos = 0
    while True:
        match = TYPEDEF_KW_RE.search(code, pos)
        if not match:
            break
        end = _scan_typedef_end(code, match.end())
        if end is None:
            pos = match.end()
            continue
        pos = end + 1
        if in_spans(match.start(), sim_spans):
            continue
        # 前向声明如 `typedef class foo;` 不适用
        head = code[match.end():end]
        if re.match(r"\s*(?:class|interface|struct|union|enum)\s+[A-Za-z_]\w*\s*$", head):
            continue
        m_name = END_IDENT_RE.search(code, match.end(), end)
        if not m_name:
            continue
        name = m_name.group(1)
        if name in SV_TYPE_KEYWORDS:
            continue
        if not name.endswith("_t"):
            yield Finding(
                *m_name.span(1),
                f"`typedef` 类型名 `{name}` 必须使用 `_t` 后缀（建议改为 `{name}_t`）；"
                "确需沿用外部契约请加 `// WAIVE[R40a]:`。",
            )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
