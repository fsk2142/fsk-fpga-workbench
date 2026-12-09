# -*- coding: utf-8 -*-
"""用途：检查 V16 Tab 与行尾空白，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run


RULE_ID = "V16"
TITLE = "Tab 与行尾空白"
CATEGORY = "layout"
COVERAGE = "partial"

TOOL_COMMENT = re.compile(r"//[ \t]*(?:synthesis|synopsys|verilator|pragma|cadence|altera|xilinx|vivado|lint|translate_(?:on|off))\b", re.I)


def check(source):
    """读取共享源码视图并逐条报告。"""
    for i, line in enumerate(source.lines):
        raw = line.rstrip("\r\n")
        tail = re.search(r"[ \t]+$", raw)
        start = source.starts[i]
        def protected(pos):
            return any(
                (region.lastgroup == "escaped" and region.end() == pos)
                or (region.start() <= pos < region.end()
                    and (region.lastgroup in {"string", "directive"}
                         or region[0].startswith("/*") or TOOL_COMMENT.match(region[0])))
                for region in source.regions)

        for hit in re.finditer(r"\t", raw):
            if tail and hit.start() >= tail.start():
                continue
            pos = start + hit.start()
            if protected(pos):
                continue
            yield Finding(pos, pos+1, "普通排版应使用空格，发现制表符。")
        if tail:
            pos = start + tail.start()
            if raw[:tail.start()].endswith("\\") or protected(pos):
                yield source.uncertain("行尾空白处于词法保护区。", pos)
            else:
                yield Finding(pos, start + tail.end(), "发现多余行尾空白。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
