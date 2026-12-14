# -*- coding: utf-8 -*-
"""用途：检查 V12 信号段归属，输出可定位的源码诊断。"""

import re

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import indentation, section_groups, wrong_section


RULE_ID = "V12"
TITLE = "信号段归属"
CATEGORY = "placement"
COVERAGE = "partial"


BOARD_DEBUG_DECL = re.compile(
    r"^[ \t]*(?:(?:input|output|inout)[ \t]+)?(?:wire|logic|reg|bit|localparam)\b[^\r\n;]*\b((?:vio|ila)_[A-Za-z0-9_]+)\b"
)


def _is_board_rtl(source):
    if source.path is None:
        return False
    parts = [p.lower() for p in source.path.parts]
    return "board" in parts or any(p.endswith("_prj") for p in parts)


def check(source):
    """检查段框内已确认属于模块直属作用域的本地参数，以及 vio_/ila_ 板级专用前缀约束。"""
    is_board = _is_board_rtl(source)
    yield from wrong_section(source, r"(?:logic|wire|reg|bit)\b", {"Registers"}, "普通信号声明的段归属需核对。")
    if not is_board:
        for row, line in enumerate(source.code_lines):
            if m := BOARD_DEBUG_DECL.match(line):
                base = source.starts[row]
                yield Finding(
                    base + m.start(1),
                    base + m.end(1),
                    f"信号 {m.group(1)} 使用了板级调试专用前缀 vio_/ila_，禁止在普通 IP 模块中使用。",
                )
    if not re.search(r"^[ \t]*localparam\b", source.code, re.M):
        return
    direct = set()
    for _ in indentation(source, direct):
        pass
    for _, stop, boxes in section_groups(source):
        for (start, section), (end, _) in zip(boxes, [*boxes[1:], (stop, "")]):
            if section == "Local Parameters":
                continue
            for row in range(start + 2, end):
                if row in direct and (item := re.match(r"[ \t]*(localparam)\b", source.code_lines[row])):
                    if is_board and BOARD_DEBUG_DECL.match(source.code_lines[row]):
                        continue
                    base = source.starts[row]
                    yield Finding(
                        base + item.start(1),
                        base + item.end(1),
                        f"模块直属 localparam 应位于 Local Parameters 段，当前位于 {section}。",
                    )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
