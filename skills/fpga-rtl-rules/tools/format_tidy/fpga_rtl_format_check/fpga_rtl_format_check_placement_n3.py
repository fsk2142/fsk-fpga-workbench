# -*- coding: utf-8 -*-
"""用途：检查 N3 段序，输出可定位的源码诊断。"""

from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import prologue, section_groups, section_orders


RULE_ID = "N3"
TITLE = "段序"
CATEGORY = "placement"
COVERAGE = "partial"
COMPLETE_UNIT = True


def check(source):
    """读取共享源码视图并逐条报告。"""
    orders = section_orders(source)
    pro = prologue(source)
    last_pro = pro[-1][0] if pro else -1
    for idx_unit, (start, _, boxes) in enumerate(section_groups(source)):
        order = orders[start]
        last = -1
        seen = set()
        for line, name in boxes:
            if name == "Interface":
                if idx_unit == 0 and last_pro >= 0 and line < last_pro:
                    yield source.line(line, "Interface 段框须位于 `default_nettype none 等文件首指令之后、module 声明正上方。")
                elif line > start:
                    yield source.line(line, "Interface 段框须位于 module 声明正上方。")
                elif line + 2 < start:
                    between = source.lines[line + 2 : start]
                    if any(ln.strip() and not ln.strip().startswith("(*") for ln in between):
                        yield source.line(line, "Interface 段框须紧接 module 声明正上方，中间不得夹杂注释或语句。")
            if name in order and name not in seen:
                idx = order.index(name)
                if idx < last:
                    yield source.line(line, f"段框 {name} 出现顺序不符。")
                last = max(last, idx)
                seen.add(name)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
