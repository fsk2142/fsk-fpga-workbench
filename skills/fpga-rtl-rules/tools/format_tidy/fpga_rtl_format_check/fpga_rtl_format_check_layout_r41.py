# -*- coding: utf-8 -*-
"""用途：检查 R41 行内列表的逗号间隔，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_check_layout_r34 import targets as r34_targets


RULE_ID = "R41"
TITLE = "行内列表的逗号间隔"
CATEGORY = "layout"
COVERAGE = "partial"


def check(source):
    """只报告分隔符的确切缺空格或前置空格。"""
    r34_commas = {
        source.starts[row] + sep_idx
        for row, sep_ch, sep_idx, *_ in r34_targets(source)
        if sep_ch == ","
    }
    for comma in re.finditer(",", source.code):
        pos = comma.start()
        if pos in r34_commas:
            continue
        row = source.point(pos)["line"] - 1
        before = source.text[source.starts[row]:pos]
        after = source.text[pos+1:source.starts[row]+len(source.lines[row])]
        if not before.rstrip() or before.rstrip().split()[-1].startswith("\\") or "\x60" in source.code_lines[row]:
            continue
        if any(region.lastgroup in {"comment", "directive"} and region.end() == pos
               for region in source.regions):
            continue
        left = pos - (len(before) - len(before.rstrip(" \t")))
        if left != pos or (after.strip() and not after[0].isspace()):
            yield Finding(left, pos+1, "普通同行列表的逗号贴前项，后留一空格。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
