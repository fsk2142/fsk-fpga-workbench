# -*- coding: utf-8 -*-
"""用途：检查 O02 命名例化中遗漏或留空的必接输入。"""

import re

from fpga_rtl_format_check_construct_r65 import GUARD, guard_context, guard_definitions
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import ansi_port_lists, instances
from fpga_rtl_format_common.ports import named_port_tables


RULE_ID = "O02"
TITLE = "例化输入端口遗漏与空接"
CATEGORY = "other"
COVERAGE = "partial"

DIRECTION = re.compile(r"(input|output|inout|ref)\b")
IDENTIFIER = re.compile(r"[A-Za-z_][\w$]*")
PORT_NAME = re.compile(r"(?<![\w$])[A-Za-z_][\w$]*\s*$")
MODULE_TYPE = re.compile(r"[ \t]*(\w+)")
EXTERNAL_MODULES = frozenset({
    "BUFG", "BUFGCE", "BUFGCE_DIV", "BUFGMUX", "BUFGCTRL", "BUFR", "BUFIO",
    "IBUF", "OBUF", "IOBUF", "IBUFDS", "OBUFDS", "IOBUFDS",
    "IDDR", "ODDR", "IDDRE1", "ODDRE1",
    "IDELAYCTRL", "IDELAYE2", "IDELAYE3", "ODELAYE2", "ODELAYE3",
    "ISERDESE2", "ISERDESE3", "OSERDESE2", "OSERDESE3",
    "MMCME2_ADV", "MMCME2_BASE", "MMCME4_ADV", "PLLE2_ADV", "PLLE4_ADV",
    "DSP48E1", "DSP48E2", "DSP58",
    "STARTUPE2", "STARTUPE3", "FDCE", "FDPE", "FDRE", "FDSE", "SRL16E", "SRLC32E",
    "RAMB18E1", "RAMB36E1", "RAMB18E2", "RAMB36E2", "URAM288",
})
VENDOR_PREFIXES = ("xpm_", "ila_", "vio_")


def is_known_vendor_primitive(module_name: str) -> bool:
    """识别 AMD/Xilinx UNISIM 原语、XPM 宏及 Vivado 调试核（ila_*/vio_*）。"""
    return module_name in EXTERNAL_MODULES or module_name.lower().startswith(VENDOR_PREFIXES)


def required_inputs(entries):
    """记录没有默认值的 ANSI 输入，支持同一声明中的连续名字。"""
    return input_signature(entries) or []


def input_signature(entries):
    """返回完整签名中的必接输入，无法确认 ANSI 声明时返回 None。"""
    if not entries:
        return None
    if len(entries) == 1 and not entries[0][0]:
        return []
    required = []
    names = set()
    direction = None
    for declaration, _ in entries:
        left, default, _ = declaration.partition("=")
        if explicit := DIRECTION.match(left):
            direction = explicit[1]
            left = re.sub(r"\[[^\[\]]*\]", " ", left[explicit.end():]).strip()
            name = PORT_NAME.search(left)
            if name is None or any(char in left for char in "[]()\\\x60"):
                return None
            name = name[0].strip()
        elif direction and IDENTIFIER.fullmatch(left.strip()):
            name = left.strip()
        else:
            return None
        if name in names:
            return None
        names.add(name)
        if direction == "input" and not default:
            required.append(name)
    return sorted(required)


def index_input_ports(sources):
    """区分缺失或无法绑定的签名与没有必接输入的已确认签名。"""
    index = {}
    for source in sources:
        for name, entries in ansi_port_lists(source):
            index[name] = None if name in index else input_signature(entries)
    return index


def check(source):
    """只检查可绑定的命名连接及空连接表。"""
    index = source.input_instance_ports
    if index is None:
        index = index_input_ports((source,))
    reported = set()
    definitions = None
    definition_errors = ()
    for start, panels in instances(source):
        item = MODULE_TYPE.match(source.code, start)
        module = item[1]
        required = index.get(module)
        if required == []:
            continue
        opening = panels[-1][0]
        tables = named_port_tables(source, panels[-1])
        if tables is None:
            yield Finding(opening, opening + 1, f"{module} 的条件编译连接表需复核边界或宏展开。",
                          "review", None)
            continue
        if any(None in table or len({item.name for item in table}) != len(table) for table in tables):
            continue
        if required is None:
            if (module not in index and not any(tables) and GUARD.match(source.code, start)
                    and guard_context(source, item.start(1))):
                if definitions is None:
                    _, definitions, definition_errors = guard_definitions(source)
                if not definition_errors and module not in definitions:
                    yield Finding(*item.span(1), f"{module} 是本地无定义的空端口参数守卫，登记由 R65 核查。",
                                  "info", None)
                    continue
            if module not in reported:
                reported.add(module)
                if module not in index and is_known_vendor_primitive(module):
                    reason = f"{module} 是已识别的外部原语、XPM 宏或调试核，当前扫描未核验其输入签名。"
                    status = "info"
                else:
                    reason = f"无法绑定 {module} 的唯一 ANSI 端口签名，必接输入未核验。"
                    status = "unresolved"
                yield Finding(*item.span(1), reason, status, None)
            continue
        findings = set()
        context = "的条件编译分支中，" if len(tables) > 1 else "的"
        for table in tables:
            given = {port.name: port for port in table}
            for name in required:
                if name not in given:
                    findings.add(Finding(opening + 1, opening + 1, f"{module}{context}必接输入 {name} 未出现在连接表中。"))
                elif not given[name].expression:
                    pos = given[name].name_start
                    findings.add(Finding(pos, pos + len(name), f"{module}{context}必接输入 {name} 连接为空。"))
        yield from sorted(findings, key=lambda item: (item.start, item.reason))


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))

