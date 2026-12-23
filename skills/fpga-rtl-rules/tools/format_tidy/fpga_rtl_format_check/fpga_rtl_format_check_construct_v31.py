# -*- coding: utf-8 -*-
"""用途：检查 V31 可综合 SV function 必须显式声明 automatic，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, in_spans, run, sim_only_spans


RULE_ID = "V31"
TITLE = "可综合 SV 函数显式声明 automatic"
CATEGORY = "construct"
COVERAGE = "full"

FUNC_RE = re.compile(r"\bfunction\b(?:\s+(automatic|static)\b)?")
PREFIX_SKIP_RE = re.compile(r"\b(?:import|export|extern|pure|virtual)\s+(?:\"DPI(?:-C)?\"\s+)?(?:context\s+)?$")


def check(source):
    """在 SystemVerilog 文件中检查可综合 function 是否显式标注 automatic。"""
    if not source.sv:
        return
    sim_spans = sim_only_spans(source)
    code = source.code
    for match in FUNC_RE.finditer(code):
        if in_spans(match.start(), sim_spans):
            continue
        if match.group(1) == "automatic":
            continue
        prefix = code[max(0, match.start() - 80):match.start()]
        if PREFIX_SKIP_RE.search(prefix):
            continue
        yield Finding(
            *match.span(),
            "可综合 SystemVerilog 函数必须显式声明为 `function automatic`（默认 static 生命周期在多调用点并发求值时会共享局部变量引发串扰）；"
            "确需静态行为请用 `// WAIVE[V31]:` 说明。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
