# -*- coding: utf-8 -*-
"""用途：检查 V24 复位分支独立，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import pending, processes


RULE_ID = "V24"
TITLE = "复位分支独立"
CATEGORY = "construct"
COVERAGE = "candidate"

NON_RESET_SUFFIX = (
    r"(?:done|en|enable|cnt|count|ok|req|rdy|ready|flag|cyc|wait|busy|ack|"
    r"cfg|mode|mask|state|status|pend|pending|hold|timer|tmo|timeout|cmd|pulse)"
)
RESET_SIGNAL = (
    rf"\b(?!(?:ev|pkt|rx|tx)_)(?:[A-Za-z0-9_]*_)?[asn]?rst"
    rf"(?!(?:_{NON_RESET_SUFFIX}(?:_[A-Za-z0-9_]*)?|_rel[A-Za-z0-9_]*)\b)\w*\b"
)
RESET_SIGNAL_RE = re.compile(RESET_SIGNAL)
PATTERN = rf"\bif\s*\([^\r\n]*{RESET_SIGNAL}[^\r\n]*\|\|"
SEQ_PROC_RE = re.compile(r"^\s*always(?:_ff)?\s*@\s*\(\s*(?:posedge|negedge)\b")
IF_HEADER_RE = re.compile(r"\b(else\s+if|if)\s*\(([^()\r\n]+)\)")


def check(source):
    """检查复位与业务条件同层 || 并列，以及时序过程块内使能分支排在独立复位分支之前（AMD RST-2）。"""
    yield from pending(source, PATTERN, "复位与业务条件是否在同层并列需核对实际绑定。")
    code = source.code
    for opening, end in processes(source):
        if end is None:
            continue
        head = code[opening.start():min(end, opening.start() + 120)]
        if not SEQ_PROC_RE.match(head):
            continue
        prev_was_reset_if = False
        for m in IF_HEADER_RE.finditer(code, opening.end(), end):
            kind = m.group(1)
            cond = m.group(2).strip()
            has_rst = bool(RESET_SIGNAL_RE.search(cond))
            if kind == "if":
                prev_was_reset_if = has_rst
            else:
                # 仅当 else if 为独立复位条件且前驱 if 并非复位分支时提示（避免误报硬复位+软复位链）
                is_sole_reset = bool(re.fullmatch(rf"[!~]?\s*{RESET_SIGNAL}", cond))
                if is_sole_reset and not prev_was_reset_if:
                    yield Finding(
                        m.start(),
                        m.end(),
                        "时序过程中独立复位分支位于非复位 if 之后（enable-before-reset，AMD RST-2）；"
                        "请核对是否应将复位分支提升为最外层首分支。",
                        "review",
                        None,
                    )
                if has_rst:
                    prev_was_reset_if = True


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
