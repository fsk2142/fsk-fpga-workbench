# -*- coding: utf-8 -*-
"""用途：检查 V18 单行与折行，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V18"
TITLE = "单行与折行"
CATEGORY = "layout"
COVERAGE = "partial"

EXPRESSION_TOKENS = re.compile(
    r"(?:[0-9][0-9_]*)?'[sS]?[bBoOdDhH][ \t]*[0-9a-fA-FxXzZ?_]+|[()\[\]{},?]"
)


def has_multiway_selection(expression):
    """区分顶层三目（按 R59 强制分行）、嵌套三目选择与同一调用或拼接里的独立三目。"""
    depth = 0
    choice_depth = None
    for match in EXPRESSION_TOKENS.finditer(expression):
        token = match[0]
        if token in {"(", "[", "{"}:
            depth += 1
        elif token == "?":
            if depth == 0 or choice_depth is not None:
                return True
            choice_depth = depth
        elif token in {")", "]", "}", ","}:
            if choice_depth == depth:
                choice_depth = None
            if token != ",":
                depth -= 1
    return False


def check(source):
    """读取共享源码视图并逐条报告。"""
    for m in re.finditer(r"^[ \t]*assign\b([^;\r\n]*)\r?\n([^;]+);",source.code,re.M):
        if any(c.start()<m.end() and c.end()>m.start() for c in source.regions):
            continue
        if has_multiway_selection(m[0]):
            continue
        joined=" ".join(x.strip() for x in m[0].splitlines())
        if len(joined)+len(m[0])-len(m[0].lstrip(" \t"))<=128:
            yield Finding(*m.span(),"普通跨行连续赋值可合并到 128 列以内。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
