# -*- coding: utf-8 -*-
"""用途：检查 V27 跨时钟域同步寄存器 ASYNC_REG 属性标注，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V27"
TITLE = "跨时钟域同步寄存器标注 ASYNC_REG"
CATEGORY = "construct"
COVERAGE = "partial"

DECL_HEAD = re.compile(
    r"^\s*(?:\(\*[^*]*\*\)\s*)*(?:logic|reg|bit|(?:[A-Za-z_]\w*::)*[A-Za-z_]\w*_t)\b"
    r"(?:\s+(?:signed|unsigned)\b)*"
    r"(?:(?:\s*\[[^\]]*\])+\s*|\s+)"
)
SYNC_NAME = re.compile(r"^([A-Za-z_]\w*_(?:meta|sync)(?:_ff)?[0-9]*)\b")
ASYNC_ATTR = re.compile(r"\(\*[\s\S]*?\bASYNC_REG\s*=\s*\"TRUE\"[\s\S]*?\*\)", re.I)


def _strip_line_comment(text):
    idx = text.find("//")
    return text[:idx] if idx != -1 else text


def _has_preceding_async_attr(lines, row):
    """检查声明前紧邻的属性块（允许中间夹空行或 // 注释行，支持跨行属性）。"""
    idx = row - 1
    while idx >= 0:
        stripped = lines[idx].strip()
        if not stripped or stripped.startswith("//"):
            idx -= 1
            continue
        break
    if idx < 0:
        return False
    end_raw = _strip_line_comment(lines[idx]).rstrip()
    if not end_raw.endswith("*)"):
        return False
    block = [end_raw]
    while idx >= 0 and "(*" not in block[0]:
        idx -= 1
        if idx >= 0:
            block.insert(0, _strip_line_comment(lines[idx]))
    return bool(ASYNC_ATTR.search("\n".join(block)))


def _iter_sync_names(line, body_start):
    """从声明体中逐一提取逗号分隔的同步寄存器名（忽略初值表达式）。"""
    semi = line.find(";", body_start)
    if semi == -1:
        return
    body = line[body_start:semi]
    depth = 0
    item_start = 0
    for i, ch in enumerate(body + ","):
        if ch in "([{":
            depth += 1
        elif ch in ")]}" and depth > 0:
            depth -= 1
        elif ch == "," and depth == 0:
            chunk = body[item_start:i]
            lead = len(chunk) - len(chunk.lstrip(" \t"))
            m = SYNC_NAME.match(chunk[lead:])
            if m:
                abs_start = body_start + item_start + lead
                yield m.group(1), abs_start, abs_start + len(m.group(1))
            item_start = i + 1


def check(source):
    """检查以 _meta/_sync 结尾的寄存器声明是否标注 (* ASYNC_REG = "TRUE" *)。"""
    for row, line in enumerate(source.code_lines):
        head = DECL_HEAD.match(line)
        if not head:
            continue
        names = list(_iter_sync_names(line, head.end()))
        if not names:
            continue
        cur_raw = _strip_line_comment(source.lines[row])
        if ASYNC_ATTR.search(cur_raw) or _has_preceding_async_attr(source.lines, row):
            continue
        for name, rel_start, rel_end in names:
            start = source.starts[row] + rel_start
            end = source.starts[row] + rel_end
            yield Finding(
                start,
                end,
                f"同步寄存器 {name} 应标注 (* ASYNC_REG = \"TRUE\" *)；若非跨时钟域寄存器可用 // WAIVE[V27]: 说明。",
            )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
