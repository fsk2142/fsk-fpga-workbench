# -*- coding: utf-8 -*-
"""用途：检查 R06 声明列，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import ATTRIBUTE_INSTANCE, indentation, is_module_header, next_tab_stop, read_list, section_groups


RULE_ID = "R06"
TITLE = "声明列"
CATEGORY = "layout"
COVERAGE = "partial"

PORT = re.compile(r"^[ \t]*(input|output|inout)\b")
INTERFACE_PORT = re.compile(r"^[ \t]*([A-Za-z_][\w$]*\.[A-Za-z_][\w$]*)[ \t]+")
EXPLICIT_TYPE = re.compile(
    r"(?:wire|logic|reg|bit|tri(?:0|1)?|wand|wor|uwire|integer|int|byte|shortint|longint|time)\b"
)
QUALIFIER = re.compile(r"(?:signed|unsigned|logic|bit)\b")
VARIABLE_KIND = re.compile(r"var\b")
PORT_NAME = re.compile(r"[A-Za-z_]\w*(?=[ \t]*(?:[,;=\[]|$))")
PARAMETER = re.compile(r"^[ \t]*(?:parameter|localparam)\b")
TYPE_PARAMETER = re.compile(r"[ \t]+(type)\b")
USER_NET_TYPE = re.compile(r"([A-Za-z_]\w*(?:::[A-Za-z_]\w*)?)[ \t]+(?=[A-Za-z_])")
USER_DECL_TYPE = re.compile(r"[A-Za-z_]\w*(?:::[A-Za-z_]\w*)?\b")
NON_DECL_KEYWORDS = frozenset({
    "assign", "always", "always_ff", "always_comb", "always_latch",
    "initial", "final", "if", "else", "for", "while", "repeat", "forever",
    "case", "casex", "casez", "unique", "unique0", "priority", "default",
    "begin", "end", "endcase", "generate", "endgenerate", "genvar",
    "typedef", "struct", "union", "enum", "import", "export",
    "function", "endfunction", "task", "endtask", "return",
    "module", "endmodule", "package", "endpackage", "interface", "endinterface",
    "parameter", "localparam", "input", "output", "inout", "ref",
    "assert", "assume", "cover", "property", "sequence", "restrict",
    "disable", "wait", "fork", "join", "join_any", "join_none",
})
PARAMETER_NAME = re.compile(r"\b([A-Za-z_]\w*)(?:[ \t]*\[[^\]\r\n]*\])*[ \t]*$")
DECLARATION_TYPE = re.compile(r"[A-Za-z_][\w$]*")
INTERNAL_NAME = re.compile(r"[A-Za-z_][\w$]*(?=[ \t]*(?:[,;=\[]|$))")


def skip_space(line, offset):
    return offset + len(line[offset:]) - len(line[offset:].lstrip(" \t"))


def aligned_column(target, previous_end):
    """目标列被占用时，留出分隔并顺延到下一个四空格列位。"""
    return max(target, next_tab_stop(previous_end))


def parameter_field(line, prefix):
    """找到默认值之前的参数名，跳过嵌套维度里的分隔符。"""
    depth = 0
    end = len(line)
    for i in range(prefix.end(), len(line)):
        char = line[i]
        if char in "([{":
            depth += 1
        elif char in ")]}":
            depth -= 1
        elif depth == 0 and char in "=,;":
            end = i
            break
    name = PARAMETER_NAME.search(line, prefix.end(), end)
    if not name:
        return None
    before = line[:name.start(1)].expandtabs(4).rstrip()
    indent = len(before) - len(before.lstrip(" "))
    expected = aligned_column(68, len(before) - indent + 16)
    return "参数名称", name.start(1), name.end(1), expected


def check_fields(line, base, fields):
    for label, start, end, expected in fields:
        actual = len(line[:start].expandtabs(4))
        if actual != expected:
            yield Finding(base + start, base + end,
                          f"{label}应从第 {expected + 1} 列开始，实际为第 {actual + 1} 列。")


def attributed_fields(line):
    """保留非模块直属同一行属性声明的字段网格。"""
    offset = skip_space(line, 0)
    attribute_end = None
    while match := ATTRIBUTE_INSTANCE.match(line, offset):
        attribute_end = match.end()
        offset = skip_space(line, attribute_end)
    kind = EXPLICIT_TYPE.match(line, offset)
    return on_grid(declaration_fields(line, kind, attribute_end), line) if attribute_end is not None and kind else []


def declaration_fields(line, kind, attribute_end=None):
    """定位信号的类型、前置位宽与名称，并按实际字段宽度顺延。"""
    end = kind.end()
    offset = skip_space(line, end)
    while qualifier := QUALIFIER.match(line, offset):
        end = qualifier.end()
        offset = skip_space(line, end)
    expected = 16 if attribute_end is None else aligned_column(0, len(line[:attribute_end].expandtabs(4)))
    fields = [("信号类型", attribute_end, kind.start(), kind.end(), expected)]
    previous_end = expected + len(line[kind.start():end].expandtabs(4))
    width_start = offset
    width_end = end
    while offset < len(line) and line[offset] == "[":
        closing, _ = read_list(line, offset)
        if closing is None:
            return fields if attribute_end is None else []
        width_end = closing + 1
        offset = skip_space(line, width_end)
    if width_end > end:
        expected = aligned_column(24, previous_end)
        fields.append(("属性声明的位宽", end, width_start, width_end, expected))
        previous_end = expected + len(line[width_start:width_end].expandtabs(4))
    if name := INTERNAL_NAME.match(line, offset):
        fields.append(("内部信号名称", width_end, name.start(), name.end(), aligned_column(68, previous_end)))
    elif attribute_end is not None:
        return []
    return fields


def on_grid(fields, line):
    """把已经满足「四空格网格 + 逐项靠右」的字段的期望值改成实际列。

    用户口径（2026-11-26）：可综合语句从第 16 列开始，往后用缩进分割关键字。
    因此带属性的声明只要求：

      * 每个关键字起始列是 4 的倍数；
      * 后一个关键字严格在前一字段结束之后（至少一个空格）。

    满足这两条时不报；不满足时保留规范列，报出预期与实际。
    """
    result = []
    for label, left, start, end, want in fields:
        actual = len(line[:start].expandtabs(4))
        previous = len(line[:left].expandtabs(4))
        if actual % 4 == 0 and actual > previous:
            want = actual
        result.append((label, left, start, end, want))
    return result


def declaration_targets(source, uncertain=None):
    """产出每行待对齐的声明字段 (row, [(label, ws_start, start, end, expected), ...])。"""
    register_rows = set()
    attributed_declarations = {}
    if ATTRIBUTE_INSTANCE.search(source.code):
        for _ in indentation(source, attributed_declarations=attributed_declarations):
            pass
    for _, stop, boxes in section_groups(source):
        for (start, name), (end, _) in zip(boxes, [*boxes[1:], (stop, "")]):
            if name in {"Registers", "Signals"}:
                register_rows.update(range(start + 2, end - 1))
    for row, raw in enumerate(source.code_lines):
        line = raw.rstrip("\r\n")
        base = source.starts[row]
        if row in attributed_declarations:
            attr_offset = attributed_declarations[row]
            kind = DECLARATION_TYPE.match(line, attr_offset)
            if kind:
                same_line_attr = bool(line[:attr_offset].strip())
                attr_end = len(line[:attr_offset].rstrip(" \t")) if same_line_attr else None
                fields = declaration_fields(line, kind, attr_end)
                if same_line_attr:
                    fields = on_grid(fields, line)
                yield row, [(label, left if left is not None else 0, start, end, want)
                            for label, left, start, end, want in fields]
            continue
        if prefix := PARAMETER.match(line):
            if field := parameter_field(line, prefix):
                label, p_start, p_end, p_exp = field
                fields = []
                prev_ws = prefix.end()
                if source.sv and (kind := TYPE_PARAMETER.match(line, prefix.end())):
                    fields.append(("类型参数关键字", prev_ws, kind.start(1), kind.end(1), 28))
                    prev_ws = kind.end(1)
                ws_start = p_start - (len(line[prev_ws:p_start]) - len(line[prev_ws:p_start].rstrip(" \t")))
                fields.append((label, ws_start, p_start, p_end, p_exp))
                yield row, fields
            elif uncertain is not None:
                uncertain.append((base + prefix.start(), "复杂或跨行参数的名称列需确认。"))
            continue
        direction = PORT.match(line)
        if not direction or not is_module_header(source, base + direction.start(1)):
            if (source.sv and (interface := INTERFACE_PORT.match(line))
                    and is_module_header(source, base + interface.start(1))
                    and (name := PORT_NAME.match(line, interface.end()))):
                width = len(interface[1])
                yield row, [
                    ("接口类型", 0, interface.start(1), interface.end(1), 4),
                    ("接口端口名称", interface.end(1), name.start(), name.end(), aligned_column(68, 4 + width)),
                ]
                continue
            if (fields := attributed_fields(line)) and not is_module_header(source, base + skip_space(line, 0)):
                if all(not source.lines[row][left:start].strip(" \t") for _, left, start, _, _ in fields):
                    yield row, [(label, left, start, end, want) for label, left, start, end, want in fields]
                continue
            leading = skip_space(line, 0)
            if row in register_rows and leading < len(line) and "(" not in line and line.rstrip().endswith(";"):
                kind = EXPLICIT_TYPE.match(line, leading)
                if kind is None and (cand := USER_DECL_TYPE.match(line, leading)):
                    if cand[0] not in NON_DECL_KEYWORDS:
                        kind = cand
                if kind is not None:
                    end = kind.end()
                    offset = skip_space(line, end)
                    while qualifier := QUALIFIER.match(line, offset):
                        end = qualifier.end()
                        offset = skip_space(line, end)
                    width_start = offset
                    width_end = end
                    while offset < len(line) and line[offset] == "[":
                        closing, _ = read_list(line, offset)
                        if closing is None:
                            break
                        width_end = closing + 1
                        offset = skip_space(line, width_end)
                    if name := INTERNAL_NAME.match(line, offset):
                        fields = [("信号类型", 0, kind.start(), kind.end(), 16)]
                        previous_end = 16 + len(line[kind.start():end].expandtabs(4))
                        prev_ws = end
                        if width_end > end:
                            expected_width = aligned_column(24, previous_end)
                            previous_end = expected_width + len(line[width_start:width_end].expandtabs(4))
                            prev_ws = width_end
                        target = aligned_column(68, previous_end)
                        fields.append(("内部信号名称", prev_ws, name.start(), name.end(), target))
                        yield row, fields
            continue
        fields = [("接口方向", 0, direction.start(1), direction.end(1), 4)]
        prev_ws = direction.end(1)
        offset = skip_space(line, direction.end())
        previous_end = 4 + len(direction[1])
        variable = VARIABLE_KIND.match(line, offset) if source.sv else None
        if kind := variable or EXPLICIT_TYPE.match(line, offset):
            type_end = kind.end()
            offset = skip_space(line, kind.end())
            while qualifier := QUALIFIER.match(line, offset):
                type_end = qualifier.end()
                offset = skip_space(line, type_end)
            if source.sv and kind[0] in {"wire", "var"} and (user_type := USER_NET_TYPE.match(line, offset)):
                type_end = user_type.end(1)
                offset = user_type.end()
            fields.append(("信号类型", prev_ws, kind.start(), kind.end(), 16))
            prev_ws = type_end
            previous_end = 16 + len(" ".join(line[kind.start():type_end].split()))
        width_start = offset
        width_end = offset
        while offset < len(line) and line[offset] == "[":
            closing, _ = read_list(line, offset)
            if closing is None:
                break
            width_end = closing + 1
            offset = skip_space(line, width_end)
        if width_end > width_start:
            expected_width = aligned_column(24, previous_end)
            fields.append(("位宽", prev_ws, width_start, width_start + 1, expected_width))
            prev_ws = width_end
            previous_end = expected_width + len(line[width_start:width_end].expandtabs(4))
        name = PORT_NAME.match(line, offset)
        if name:
            fields.append(("信号名称", prev_ws, name.start(), name.end(), aligned_column(68, previous_end)))
        elif uncertain is not None:
            uncertain.append((base + offset, "复杂或跨行端口的信号名称列需确认。"))
        yield row, fields


def check(source):
    """按项目专有列检查参数名、端口方向、类型、位宽和名称。"""
    uncertain = []
    for row, fields in declaration_targets(source, uncertain=uncertain):
        line = source.code_lines[row].rstrip("\r\n")
        base = source.starts[row]
        yield from check_fields(line, base, [(label, start, end, want) for label, _, start, end, want in fields])
    for pos, msg in uncertain:
        yield source.uncertain(msg, pos)


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
