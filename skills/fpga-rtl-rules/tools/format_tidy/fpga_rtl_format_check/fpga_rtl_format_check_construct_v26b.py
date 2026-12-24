# -*- coding: utf-8 -*-
"""用途：检查 V26b 规范注释缩写标签与豁免格式，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import (
    BLOCKING_COMMENT_TAGS,
    COMMENT_TAGS,
    COMMENT_TAG_RE,
    INLINE_WAIVER,
    run,
)
from fpga_rtl_format_common.layout import SUBTITLE, standalone_comments


RULE_ID = "V26b"
TITLE = "规范注释缩写标签与豁免格式"
CATEGORY = "construct"
COVERAGE = "partial"

# 故意放宽冒号前空格：让 // DATA : x 这类格式错也能先被识别为「标签」，
# 再由 COMMENT_TAG_RE 精确匹配并报格式错。不要收紧这里。
UPPER_TAG_RE = re.compile(r"^//[ \t]*([A-Z][A-Z_]{1,15})(?:[ \t]*\[[^\]]*\])?[ \t]*([:：])")


def check(source):
    """检查独立行注释的 17 个官方缩写标签词表、英文冒号单空格格式及 WAIVE 格式。"""
    for i, text, match in standalone_comments(source):
        if match.start() < source.header_limit:
            continue
        if text.startswith("//====") or text.startswith("//----") or SUBTITLE.fullmatch(text):
            continue
        if INLINE_WAIVER.match(text):
            continue
        m_tag = UPPER_TAG_RE.match(text)
        if not m_tag:
            continue
        tag = m_tag.group(1)
        if tag in BLOCKING_COMMENT_TAGS:
            # 阻断标签由 V26a 专门负责，避免重复报错。
            continue
        if tag == "WAIVE":
            yield source.line(
                i,
                "豁免注释须使用标准格式 // WAIVE[RULE_ID]: <具体理由>（含 [RULE_ID]、英文冒号后接单空格与非空理由）。",
            )
        elif tag == "FSK_WAIVE":
            yield source.line(
                i,
                "已废止旧版豁免格式 FSK_WAIVE[...]，请改用标准格式 // WAIVE[RULE_ID]: <具体理由>。",
            )
        elif tag not in COMMENT_TAGS:
            yield source.line(
                i,
                f"未登记的注释缩写标签 '{tag}:'，请使用 17 个官方标签（FSM/CDC/PIPE/MEM/REG/CFG/PROTO/RST/SAFE/CTRL/DATA/IO/INST/TIMING/ASSUME/ASSERT/NOTE）。",
            )
        elif not COMMENT_TAG_RE.match(text):
            yield source.line(i, f"注释标签 '{tag}:' 须使用英文冒号后接单个半角空格和正文（格式：// {tag}: 中文说明）。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
