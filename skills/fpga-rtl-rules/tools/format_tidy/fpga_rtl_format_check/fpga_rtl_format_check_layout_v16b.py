# -*- coding: utf-8 -*-
"""用途：检查 V16b 禁止多余行尾空白，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V16b"
TITLE = "禁止多余行尾空白"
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
    """检查各行末尾的多余空格或制表符。"""
    for i, line in enumerate(source.lines):
        raw = line.rstrip("\r\n")
        tail = re.search(r"[ \t]+$", raw)
        if not tail:
            continue
        start = source.starts[i]
        pos = start + tail.start()
        if raw[:tail.start()].endswith("\\") or _is_protected(source, pos):
            yield source.uncertain("行尾空白处于词法保护区。", pos)
        else:
            yield Finding(pos, start + tail.end(), "发现多余行尾空白。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
