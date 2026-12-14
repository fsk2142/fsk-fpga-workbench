# -*- coding: utf-8 -*-
"""用途：检查 R07 实例端口列，输出可定位的源码诊断。"""

import re
from collections import Counter

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import instances, next_tab_stop, read_list


RULE_ID = "R07"
TITLE = "实例端口列"
CATEGORY = "layout"
COVERAGE = "partial"


def instance_targets(source, uncertain=None):
    """产出多行例化端口连接的目标列 (name_end_pos, left, right, name_end_col, value, left_column, right_column)。"""
    for _, panels in instances(source):
        rows = []
        for opening, closing, _, items in panels:
            if source.point(opening)["line"] == source.point(closing)["line"]:
                continue
            for start, stop in items:
                entry = re.match(r"[ \t\r\n]*\.(\w+)[ \t]*\(", source.code[start:stop])
                if not entry:
                    continue
                left = start + entry.end() - 1
                right, _ = read_list(source.code, left)
                if right is None or right >= stop or source.point(left)["line"] != source.point(right)["line"]:
                    if uncertain is not None:
                        uncertain.append((left, "该连接项跨行或括号不完整，右括号公共列待确认。"))
                    continue
                name_end_pos = start + entry.end(1)
                name_end_col = source.point(name_end_pos)["column"] - 1
                value = source.text[left + 1:right].strip()
                rows.append((name_end_pos, left, right, name_end_col, value))
        if not rows:
            continue
        left_column = max(68, max(next_tab_stop(ne) for _, _, _, ne, _ in rows))
        max_val_end = max(left_column + (2 + len(v) if v else 1) for _, _, _, _, v in rows)
        right_column = next_tab_stop(max_val_end)
        for name_end_pos, left, right, name_end_col, value in rows:
            yield name_end_pos, left, right, name_end_col, value, left_column, right_column


def check(source):
    """按实例检查左括号固定列和右括号公共 4 空格制表位。"""
    uncertain = []
    for _name_end_pos, left, right, _name_end_col, _value, left_column, right_column in instance_targets(source, uncertain=uncertain):
        actual_left = source.point(left)["column"] - 1
        if actual_left != left_column:
            yield Finding(left, left + 1, f"同一例化的左括号应对齐到第 {left_column + 1} 列，实际为第 {actual_left + 1} 列。")
        actual_right = source.point(right)["column"] - 1
        if actual_right != right_column:
            yield Finding(right, right + 1, f"同一例化的右括号应对齐到 4 空格制表位（第 {right_column + 1} 列），实际为第 {actual_right + 1} 列。")
    for pos, msg in uncertain:
        yield source.uncertain(msg, pos)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
