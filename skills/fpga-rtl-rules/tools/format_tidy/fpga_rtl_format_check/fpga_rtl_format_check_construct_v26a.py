# -*- coding: utf-8 -*-
"""用途：检查 V26a 交付源码禁止残留临时阻断标记，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import (
    BLOCKING_COMMENT_TAGS,
    INLINE_WAIVER,
    run,
)
from fpga_rtl_format_common.layout import SUBTITLE, standalone_comments


RULE_ID = "V26a"
TITLE = "交付源码禁止残留临时阻断标记"
CATEGORY = "construct"
COVERAGE = "partial"

# TODO/FIXME/XXX 允许裸标记（在中文说明里不会自然出现）；
# NEC/HACK/TEMP/DEBUG 必须带冒号，避免 "NEC bus"、"temp register" 等正常英文被误判。
BLOCKING_BODY_RE = re.compile(
    r"^(?:(TODO|FIXME|XXX)\b[ \t]*(?:[:：]|$|[ \t])|(NEC|HACK|TEMP|DEBUG)[ \t]*[:：])"
)
UPPER_TAG_RE = re.compile(r"^//[ \t]*([A-Z][A-Z_]{1,15})(?:[ \t]*\[[^\]]*\])?[ \t]*([:：])")


def check(source):
    """检查所有注释中的临时阻断标记（TODO/FIXME/NEC/HACK/TEMP/DEBUG/XXX）。"""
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
        if m_tag and m_tag.group(1) in BLOCKING_COMMENT_TAGS:
            reported_rows.add(i)
            tag = m_tag.group(1)
            yield source.line(i, f"交付源码禁止残留临时/阻断标记 {tag}:，交付前请清零或按规定处理。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
