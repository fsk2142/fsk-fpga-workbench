# -*- coding: utf-8 -*-
"""用途：检查 S5 声明组过大，输出可定位的源码诊断。"""

import re
from collections import Counter

from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import is_tag_heading, section_groups, standalone_comments


RULE_ID = "S5"
TITLE = "声明组过大"
CATEGORY = "placement"
COVERAGE = "partial"

SIGNAL = re.compile(
    r"\s*(?:logic|reg|wire|bit|tri|\w+_t)\s+(?:(?:signed|unsigned)\s+)?"
    r"(?:\[[^\]]+\]\s*)*([A-Za-z_]\w*)(?:\s*\[[^\]]+\])*\s*(?:;|=(?!=).+;)"
)


def check(source):
    """以重复的信号名前缀提示可能需要复核的声明组。"""
    headings = {row for row, comment, _ in standalone_comments(source)
                if is_tag_heading(comment) and source.lines[row].startswith("//")}
    for _, stop, boxes in section_groups(source):
        for (section, title), (section_end, _) in zip(boxes, [*boxes[1:], (stop, "")]):
            if title != "Registers":
                continue
            groups = [row for row in range(section + 2, section_end) if row in headings]
            for first, last in zip(groups, [*groups[1:], section_end]):
                names = []
                for row in range(first + 1, last):
                    code = source.code_lines[row].strip()
                    if not code:
                        continue
                    match = SIGNAL.fullmatch(code)
                    if not match:
                        break
                    names.append((row, match[1]))
                roots = Counter(name.split("_", 1)[0] for _, name in names if "_" in name)
                repeated = [root for root, count in roots.items() if count >= 2]
                if len(repeated) < 2:
                    continue
                labels = "、".join(f"`{root}_*`" for root in repeated)
                end = names[-1][0]
                yield Finding(source.starts[first], source.starts[end] + len(source.lines[end].rstrip("\r\n")),
                              f"同一副标题下有 {len(names)} 条声明，名称中重复出现 {labels} 等前缀；按实际用途判断是否拆组。",
                              "advisory", None)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
