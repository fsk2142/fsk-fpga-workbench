# -*- coding: utf-8 -*-
"""用途：检查 R09 命名例化连接，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import instance_lists


RULE_ID = "R09"
TITLE = "命名例化连接"
CATEGORY = "construct"
COVERAGE = "partial"


def check(source):
    """读取共享源码视图并逐条报告。"""
    for _,_,kind,items in instance_lists(source):
        for a,b in items:
            code=source.code[a:b].strip()
            if code == ".*":
                yield Finding(a, b, "禁止在自有 RTL 例化中使用 `.*` 隐式通配端口连接，请显式逐端口命名连接。")
            elif code and not re.match(r"\.\s*\w+\s*\(",code):
                yield Finding(a,b,"禁止位置式或隐式简写端口连接，请显式逐端口写为 `.port(sig)`。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
