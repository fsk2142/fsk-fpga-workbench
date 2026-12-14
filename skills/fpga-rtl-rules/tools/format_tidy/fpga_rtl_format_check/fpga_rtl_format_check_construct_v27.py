# -*- coding: utf-8 -*-
"""用途：检查 V27 跨时钟域同步寄存器 ASYNC_REG 属性标注，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V27"
TITLE = "跨时钟域同步寄存器标注 ASYNC_REG"
CATEGORY = "construct"
COVERAGE = "partial"

SYNC_DECL = re.compile(
    r"^\s*(?:\(\*[^*]*\*\)\s*)?(?:logic|reg)\b[^\n;]*\b([A-Za-z_]\w*_(?:meta|sync)(?:_ff)?[0-9]*)\s*(?:\[[^\]]*\])?\s*;"
)
ASYNC_ATTR = re.compile(r"\(\*[^*]*\bASYNC_REG\s*=\s*\"TRUE\"[^*]*\*\)", re.I)


def _strip_line_comment(text):
    idx = text.find("//")
    return text[:idx] if idx != -1 else text


def check(source):
    """检查以 _meta/_sync 结尾的寄存器声明是否标注 (* ASYNC_REG = "TRUE" *)。"""
    for row, line in enumerate(source.code_lines):
        match = SYNC_DECL.search(line)
        if not match:
            continue
        cur_raw = _strip_line_comment(source.lines[row])
        if ASYNC_ATTR.search(cur_raw):
            continue
        prev_row = row - 1
        while prev_row >= 0 and not source.lines[prev_row].strip():
            prev_row -= 1
        prev_raw = _strip_line_comment(source.lines[prev_row]) if prev_row >= 0 else ""
        if ASYNC_ATTR.search(prev_raw):
            continue
        name = match.group(1)
        start = source.starts[row] + match.start(1)
        end = source.starts[row] + match.end(1)
        yield Finding(
            start,
            end,
            f"同步寄存器 {name} 应标注 (* ASYNC_REG = \"TRUE\" *)；若非跨时钟域寄存器可用 // WAIVE[V27]: 说明。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
