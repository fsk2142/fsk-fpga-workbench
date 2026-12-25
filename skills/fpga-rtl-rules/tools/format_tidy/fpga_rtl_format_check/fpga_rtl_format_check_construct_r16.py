# -*- coding: utf-8 -*-
"""用途：检查 R16 过程赋值写法，输出可定位的源码诊断。"""

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import processes, writes


RULE_ID = "R16"
TITLE = "过程赋值写法"
CATEGORY = "construct"
COVERAGE = "partial"


def check(source):
    """读取共享源码视图并逐条报告。"""
    for opening, end in processes(source):
        if opening[1] not in {"always_comb","always_ff"}:
            continue
        if end is None:
            yield source.uncertain("过程体无法可靠配对。", opening.start())
            continue
        for name, op, start, stop, local in writes(source, opening, end):
            if opening[1]=="always_comb" and op=="<=":
                yield Finding(stop-2,stop,f"组合过程向 {name} 写入应用阻塞赋值。")
            elif opening[1]=="always_ff" and op=="=" and not local:
                yield Finding(start,stop,f"时序过程 `always_ff` 禁止对非局部信号 `{name}` 使用阻塞赋值 `=`，请改用非阻塞赋值 `<=` 或声明块内局部临时变量。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
