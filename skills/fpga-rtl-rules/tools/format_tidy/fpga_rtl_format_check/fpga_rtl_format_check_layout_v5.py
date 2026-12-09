# -*- coding: utf-8 -*-
"""用途：检查 V5 副标题外形，输出可定位的源码诊断。"""

from fpga_rtl_format_common import run
from fpga_rtl_format_common.layout import SUBTITLE, standalone_comments, subtitle_shape


RULE_ID = "V5"
TITLE = "副标题外形"
CATEGORY = "layout"
COVERAGE = "partial"


def malformed_subtitles(source):
    """返回文件头之外仍使用已废止 //---- 副标题的注释行（含完整与畸形写法；十大 //==== 段框保留豁免）。"""
    for i, value, match in standalone_comments(source):
        if match.start() < source.header_limit or value.startswith("//===="):
            continue
        if SUBTITLE.fullmatch(value) or value.startswith("//----"):
            yield i, {"title": value, "marker": True}, match
        elif shape := subtitle_shape(value):
            yield i, shape, match


def check(source):
    """读取共享源码视图并逐条报告。"""
    for i, _, _ in malformed_subtitles(source):
        yield source.line(
            i,
            "已废止 //---- 副标题格式，请改用 17 个官方缩写标签 // TAG: 中文说明（如 // FSM:、// CTRL:、// DATA:、// RST:、// IO:、// CFG:、// NOTE:）。",
        )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
