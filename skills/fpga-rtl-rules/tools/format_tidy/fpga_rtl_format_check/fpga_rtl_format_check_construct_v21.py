# -*- coding: utf-8 -*-
"""用途：检查 V21 端口连接表达式，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import ansi_port_lists, instances, read_list
from fpga_rtl_format_common.ports import named_port_tables
from fpga_rtl_format_check_other_o02 import is_known_vendor_primitive


RULE_ID = "V21"
TITLE = "端口连接表达式"
CATEGORY = "construct"
COVERAGE = "partial"

MODULE_TYPE = re.compile(r"[ \t]*(\w+)")
IDENTIFIER = re.compile(r"[A-Za-z_][\w$]*")
SIZED_CONSTANT = re.compile(r"[1-9][0-9_]*'[sS]?(?:[bB][01xXzZ?_]+|[oO][0-7xXzZ?_]+|[dD][0-9xXzZ?_]+|[hH][0-9a-fA-FxXzZ?_]+)")
FIXED_PORT = re.compile(
    r"(?:input|output|inout)\s+(?:(?:wire|reg|logic|bit)\s+)?"
    r"(?:(?:signed|unsigned)\s+)?(?:\[\s*[0-9_]+\s*:\s*[0-9_]+\s*\]\s*)?(\w+)"
)
# 已确认的厂商模板按模块类型和端口登记。
VENDOR_REPLICATION = {("xpm_fifo_axis", "s_axis_tstrb")}
BIT_SELECT = re.compile(r"[A-Za-z_]\w*\s*\[\s*([A-Za-z_]\w*)\s*\]")


def fixed_ports_from_entries(entries):
    """只记录 ANSI 声明中可证实的标量和数字范围。"""
    fixed = False
    for declaration, _ in entries:
        if explicit := FIXED_PORT.fullmatch(declaration):
            fixed = True
            yield explicit[1]
        elif fixed and IDENTIFIER.fullmatch(declaration):
            yield declaration
        else:
            fixed = False


def fixed_port_declarations(source):
    for name, entries in ansi_port_lists(source):
        yield name, set(fixed_ports_from_entries(entries))


def index_fixed_ports(sources):
    """只使用扫描范围内有唯一定义的模块。"""
    modules = {}
    for source in sources:
        for name, ports in fixed_port_declarations(source):
            modules[name] = ports if name not in modules else set()
    return {name: sorted(ports) for name, ports in modules.items() if ports}


def width_symbols(width):
    width = re.sub(r"[0-9_]+'[sS]?[bBoOdDhH][0-9a-fA-F_xXzZ?]+|\$[A-Za-z_]\w*", "", width)
    return set(re.findall(r"[A-Za-z_]\w*", width))


def module_parameters(source):
    """仅绑定声明参数及由它们推导的头部 localparam，不求任意常量值。"""
    result = {}
    for unit in re.finditer(r"\bmodule\s+(?:(?:automatic|static)\s+)?(\w+)", source.code):
        opening = re.match(r"\s*#\s*\(", source.code[unit.end():])
        names = set()
        if opening:
            _, entries = read_list(source.code, unit.end() + opening.end() - 1)
            kind = None
            for start,end in entries:
                code = source.code[start:end].strip()
                declaration = re.match(r"(parameter|localparam)\b", code)
                if declaration:
                    kind = declaration[1]
                    code = code[declaration.end():].strip()
                if kind is None or code.startswith("type "):
                    continue
                left, equal, value = code.partition("=")
                name = re.search(r"\b([A-Za-z_]\w*)\s*$", left)
                dependencies = width_symbols(value)
                if name and equal and (kind == "parameter" or (dependencies and dependencies <= names)):
                    names.add(name[1])
        result[unit[1]] = set() if unit[1] in result else names
    return result


def index_parameterized_ports(sources):
    """只认可唯一定义中可识别的参数化范围；资料缺失不是豁免。"""
    modules = {}
    declaration = re.compile(r"(?:input|output|inout)\s+(?:(?:wire|reg|logic|bit)\s+)?"
                             r"(?:(?:signed|unsigned)\s+)?(?P<width>(?:\[[^\[\]]+\]\s*)+)(?P<name>\w+)")
    for source in sources:
        parameters = module_parameters(source)
        for module, entries in ansi_port_lists(source):
            names = set()
            parameterized = False
            for code, _ in entries:
                match = declaration.fullmatch(code)
                if match:
                    symbols = width_symbols(match["width"])
                    parameterized = bool(symbols) and "::" not in match["width"] and symbols <= parameters.get(module, set())
                    if parameterized:
                        names.add(match["name"])
                elif parameterized and IDENTIFIER.fullmatch(code):
                    names.add(code)
                else:
                    parameterized = False
            modules[module] = set() if module in modules else names
    return {module: sorted(names) for module, names in modules.items() if names}


def generate_indices(source):
    """查找显式 generate 内能绑定到 genvar 的循环体。"""
    generate = re.compile(r"^[ \t]*generate\b([\s\S]*?)^[ \t]*endgenerate\b", re.M)
    declaration = re.compile(r"^[ \t]*genvar[ \t]+(\w+)\s*;", re.M)
    loop = re.compile(r"\bfor\s*\(\s*(?:(genvar)\s+)?(\w+)\s*=")
    begin = re.compile(r"\s*begin\b")
    block_tokens = re.compile(r"\b(?:begin|end)\b")
    for unit, following in zip(source.units, [*source.units[1:], None]):
        first = unit.start(1)
        last = following.start(1) if following else len(source.code)
        regions = list(generate.finditer(source.code, first, last))
        declared = {m[1]: m.start() for m in declaration.finditer(source.code, first, last)
                    if not any(region.start() < m.start() < region.end() for region in regions)}
        for region in regions:
            for match in loop.finditer(source.code, *region.span(1)):
                name = match[2]
                if not match[1] and declared.get(name, last) >= match.start():
                    continue
                opening = source.code.index("(", match.start(), match.end())
                closing, _ = read_list(source.code, opening, allow_semicolon=True)
                body = begin.match(source.code, closing + 1, region.end(1)) if closing is not None else None
                if not body:
                    continue
                depth = 1
                for token in block_tokens.finditer(source.code, body.end(), region.end(1)):
                    depth += 1 if token[0] == "begin" else -1
                    if not depth:
                        yield name, body.end(), token.start()
                        break


def check(source):
    """区分普通端口接法、常量复制及已登记的厂商端口。"""
    fixed_ports = source.fixed_instance_ports
    if fixed_ports is None:
        fixed_ports = index_fixed_ports((source,))
    parameterized_ports = source.parameterized_instance_ports
    if parameterized_ports is None:
        parameterized_ports = index_parameterized_ports((source,))
    genvar_scopes = list(generate_indices(source))
    for start, panels in instances(source):
        module_type = MODULE_TYPE.match(source.code, start)[1]
        tables = named_port_tables(source, panels[-1])
        if tables is None:
            opening = panels[-1][0]
            yield Finding(opening, opening + 1, f"{module_type} 的条件编译连接表需复核边界或宏展开。",
                          "review", None)
            continue
        ports = {port for table in tables for port in table if port is not None}
        for port in sorted(ports, key=lambda item: (item.start, item.end, item.expression)):
            expression = port.expression
            start_expr, end_expr = port.start, port.end
            qualified = f"{module_type}.{port.name}"
            if expression == '"':
                yield Finding(start_expr, end_expr, f"{qualified} 的字符串连接需核对模板。", "review", None)
                continue
            if expression in {"", "\\"} or IDENTIFIER.fullmatch(expression) or SIZED_CONSTANT.fullmatch(expression):
                continue
            bit = BIT_SELECT.fullmatch(expression)
            if bit and any(bit[1] == name and begin <= start < end for name, begin, end in genvar_scopes):
                yield Finding(start_expr, end_expr, f"{qualified} 的位选索引绑定到生成循环的 genvar。",
                              "info", None)
                continue
            # 复制的内层花括号须闭合于外层右花括号之前，排除普通拼接。
            repeat = re.match(r"\{\s*([^,{}]+?)\s*\{", expression)
            if (repeat and repeat[1].strip()
                    and (inner := read_list(expression, repeat.end() - 1)[0]) is not None
                    and expression[inner+1:].strip() == "}"):
                count = repeat[1].strip()
                value = expression[repeat.end():inner].strip()
                if port.name in fixed_ports.get(module_type, ()):
                    yield Finding(start_expr, end_expr, f"{qualified} 已确认是固定位宽端口，复制表达式应以具名常量连接。")
                elif (module_type, port.name) in VENDOR_REPLICATION and (
                    IDENTIFIER.fullmatch(count) or re.fullmatch(r"[1-9][0-9_]*", count)
                ) and SIZED_CONSTANT.fullmatch(value):
                    yield Finding(start_expr, end_expr, f"{qualified} 符合已登记的厂商常量复制模板。",
                                  "info", None)
                elif port.name not in parameterized_ports.get(module_type, ()):
                    if is_known_vendor_primitive(module_type):
                        yield Finding(
                            start_expr,
                            end_expr,
                            f"{qualified} 属于已知厂商原语/XPM/调试核连接，已记为 info 供按需核对。",
                            "info",
                            None,
                        )
                    else:
                        yield Finding(
                            start_expr,
                            end_expr,
                            f"{qualified} 的端口宽度资料未确认，不能将复制连接判作合规。",
                            "unresolved",
                            None,
                        )
            else:
                if is_known_vendor_primitive(module_type):
                    yield Finding(
                        start_expr,
                        end_expr,
                        f"{qualified} 属于已知厂商原语/XPM/调试核连接，已记为 info 供按需核对。",
                        "info",
                        None,
                    )
                else:
                    yield Finding(
                        start_expr,
                        end_expr,
                        f"{qualified} 的连接表达式需核对适用范围。",
                        "review",
                        None,
                    )


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
