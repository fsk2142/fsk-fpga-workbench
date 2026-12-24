# -*- coding: utf-8 -*-
"""用途：检查 V16a 普通排版禁止使用制表符，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V16a"
TITLE = "普通排版禁止使用制表符"
CATEGORY = "layout"
COVERAGE = "partial"

TOOL_COMMENT = re.compile(
    r"//[ \t]*(?:synthesis|synopsys|verilator|pragma|cadence|altera|xilinx|vivado|lint|translate_(?:on|off))\b",
    re.I,
)


def _is_protected(source, pos):
    return any(
        (region.lastgroup == "escaped" and region.end() == pos)
        or (
            region.start() <= pos < region.end()
            and (
                region.lastgroup in {"string", "directive"}
                or region[0].startswith("/*")
                or TOOL_COMMENT.match(region[0])
            )
        )
        for region in source.regions
    )


def check(source):
    """检查普通代码与普通单行注释中的制表符（行尾空白归 V16b 处理）。"""
    for i, line in enumerate(source.lines):
        raw = line.rstrip("\r\n")
        tail = re.search(r"[ \t]+$", raw)
        start = source.starts[i]
        for hit in re.finditer(r"\t", raw):
            if tail and hit.start() >= tail.start():
                continue
            pos = start + hit.start()
            if _is_protected(source, pos):
                continue
            yield Finding(pos, pos + 1, "普通排版应使用空格，发现制表符。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
