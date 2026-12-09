# -*- coding: utf-8 -*-
"""用途：检查 V10b 悬空副标题，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import is_tag_heading, standalone_comments


RULE_ID = "V10b"
TITLE = "悬空副标题"
CATEGORY = "placement"
COVERAGE = "partial"
SCOPE_EXIT = re.compile(r"\s*end(?:module|package|interface|generate|function|task|case|property|sequence|class)?\b")
UNIT_EXIT = re.compile(r"\s*end(?:module|package|interface)\b")
MACRO = re.compile(r"[A-Za-z_][\w$]*", re.ASCII)
LOCALPARAM = re.compile(r"\s*localparam\b")


def single_branch_ends(preprocessor):
    """定位无替代分支、语法完整的 ifdef/ifndef 区间。"""
    pending = []
    ends = {}
    for row, (name, value) in preprocessor.items():
        if name in {"ifdef", "ifndef"}:
            pending.append(row if MACRO.fullmatch(value) else None)
        elif name in {"else", "elsif"} and pending:
            pending[-1] = None
        elif name == "endif" and pending:
            start = pending.pop()
            if start is not None and not value:
                ends[start] = row
    return ends


def check(source):
    """读取共享源码视图并逐条报告。"""
    comments = {i: value for i, value, match in standalone_comments(source)
                if match.start() >= source.header_limit}
    titles = {i for i, value in comments.items() if is_tag_heading(value)}
    frames = {i for i, value in comments.items() if value.startswith("//====")}
    code = source.code_lines

    def next_boundary(i):
        while i < len(code) and i not in titles and i not in frames and not code[i].strip():
            i += 1
        return i

    def has_code(i):
        return i < len(code) and i not in titles and i not in frames and not SCOPE_EXIT.match(code[i])

    for i in sorted(titles):
        target = next_boundary(i + 1)
        while target in titles:
            target = next_boundary(target + 1)
        if not has_code(target):
            yield source.line(i, "标签说明没有可定位的后续代码。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
