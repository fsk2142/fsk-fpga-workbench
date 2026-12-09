# -*- coding: utf-8 -*-
"""用途：检查 V26 注释标签与临时标记，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import (
    BLOCKING_COMMENT_TAGS,
    COMMENT_TAGS,
    COMMENT_TAG_RE,
    INLINE_WAIVER,
    run,
)
from fpga_rtl_format_common.layout import SUBTITLE, standalone_comments


RULE_ID = "V26"
TITLE = "注释标签与临时标记"
CATEGORY = "construct"
COVERAGE = "partial"

# TODO/FIXME/XXX 允许裸标记（在中文说明里不会自然出现）；
# NEC/HACK/TEMP/DEBUG 必须带冒号，避免 "NEC bus"、"temp register" 等正常英文被误判。
BLOCKING_BODY_RE = re.compile(
    r"^(?:(TODO|FIXME|XXX)\b[ \t]*(?:[:：]|$|[ \t])|(NEC|HACK|TEMP|DEBUG)[ \t]*[:：])"
)
# 故意放宽冒号前空格：让 // DATA : x 这类格式错也能先被识别为「标签」，
# 再由 COMMENT_TAG_RE 精确匹配并报格式错。不要收紧这里。
UPPER_TAG_RE = re.compile(r"^//[ \t]*([A-Z][A-Z_]{1,15})(?:[ \t]*\[[^\]]*\])?[ \t]*([:：])")


def check(source):
    """检查交付源码中的临时阻断标记（全注释）与封闭缩写标签词表（独立行）。"""
    reported_rows = set()
    for match in source.comments:
        raw = match[0]
        if raw.startswith("//") and INLINE_WAIVER.match(raw):
            continue
        is_block = raw.startswith("/*")
        for offset, line in enumerate(raw.split("\n")):
            line = line.rstrip("\r")
            head = line.lstrip()
            if is_block:
                body = re.sub(r"^(?:/\*+|\*+)[ \t]*", "", head)
                body = re.sub(r"[ \t]*\*/[ \t]*$", "", body)
            else:
                body = re.sub(r"^//+[ \t]*", "", head)
            m_blk = BLOCKING_BODY_RE.match(body)
            if m_blk:
                row = source.point(match.start())["line"] - 1 + offset
                if row not in reported_rows:
                    reported_rows.add(row)
                    tag = (m_blk.group(1) or m_blk.group(2)).upper()
                    yield source.line(row, f"交付源码禁止残留临时/阻断标记 {tag}:，交付前请清零或按规定处理。")

    for i, text, match in standalone_comments(source):
        if i in reported_rows or match.start() < source.header_limit:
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
            yield source.line(i, f"交付源码禁止残留临时/阻断标记 {tag}:，交付前请清零或按规定处理。")
        elif tag == "WAIVE":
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
        elif tag in COMMENT_TAGS and not COMMENT_TAG_RE.match(text):
            yield source.line(i, f"注释标签 '{tag}:' 须使用英文冒号后接单个半角空格和正文（格式：// {tag}: 中文说明）。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
