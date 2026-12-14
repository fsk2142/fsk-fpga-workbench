# -*- coding: utf-8 -*-
"""用途：检查 V10 块前副标题，输出可定位的源码诊断。"""

from fpga_rtl_format_common import COMMENT_TAGS, COMMENT_TAG_RE, run
from fpga_rtl_format_common.layout import blocks, nearest_comments, section_groups


RULE_ID = "V10"
TITLE = "块前副标题"
CATEGORY = "placement"
COVERAGE = "partial"


def _has_functional_comment(text: str) -> bool:
    m = COMMENT_TAG_RE.match(text)
    return bool(m and m.group(1) in COMMENT_TAGS)


def check(source):
    """读取共享源码视图并逐条报告。"""
    for i in blocks(source):
        if not any(_has_functional_comment(source.lines[j].strip()) for j in nearest_comments(source, i)):
            yield source.line(
                i,
                "实际过程块或子程序上方缺少官方标签注释（须使用 17 个标签之一的 // TAG: 中文说明，如 // FSM:、// CTRL:、// DATA:、// RST:）。",
            )
    for _, stop, boxes in section_groups(source):
        for (start, name), (end, _) in zip(boxes, [*boxes[1:], (stop, "")]):
            if name not in {"Combinational Logic", "Registers", "Local Parameters"}:
                continue
            for r in range(start + 2, end - 2):
                if not source.lines[r].strip() and r > start + 2:
                    prev_code = source.code_lines[r - 1].strip()
                    nxt_raw = source.lines[r + 1].lstrip(" \t")
                    nxt_code = source.code_lines[r + 1].lstrip(" \t")
                    if not prev_code.endswith(";") or not nxt_code or nxt_raw.startswith(("//", "`")):
                        continue
                    if name == "Combinational Logic" and nxt_code.startswith("assign "):
                        yield source.line(
                            r + 1,
                            "assign 之间不得留无注释的裸空行：若属同一功能组请删除空行合并对齐；若为独立功能组请补 // TAG: 中文说明。",
                        )
                    elif name in {"Registers", "Local Parameters"} and not nxt_code.startswith("end"):
                        yield source.line(
                            r + 1,
                            f"{name} 节内声明之间不得留无注释的裸空行：若属同一功能组请删除空行；若为独立功能组请补 // TAG: 中文说明。",
                        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
