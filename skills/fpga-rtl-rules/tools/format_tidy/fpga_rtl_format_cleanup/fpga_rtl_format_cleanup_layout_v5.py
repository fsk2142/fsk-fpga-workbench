# -*- coding: utf-8 -*-
"""用途：按检查器识别的副标题区间补齐横线。"""

from fpga_rtl_format_cleanup_common import Source, apply_edits


RULE_ID = "V5"
TITLE = "副标题外形"
CATEGORY = "layout"

def fix(raw, ext=".sv"):
    """//---- 副标题已废止，不再自动补齐横线，保留源码交由人工/AI 改写为 // TAG: 中文说明。"""
    source = Source(raw, ext)
    return apply_edits(source, [])

