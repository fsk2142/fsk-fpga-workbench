# -*- coding: utf-8 -*-
"""用途：检查 P1 端口命名，输出可定位的源码诊断。"""

import re
from fpga_rtl_format_common import Finding, run
from fpga_rtl_format_common.layout import is_module_header


RULE_ID = "P1"
TITLE = "端口命名"
CATEGORY = "naming"
COVERAGE = "partial"
COMPLETE_UNIT = True


# 协议接口端口的前缀：这类端口的方向由协议定义（AXI 的 awready 是输入、rready
# 是输出），不能按 i_/o_ 判。清单来自配置，默认只含 AXI/AXIS —— 它描述的是
# 「哪些前缀代表一个有自己方向语义的协议接口」，与具体工程无关。
#
# 2026-11-26 之前这里把 `rgmii_` / `mdio_` 也写进豁免表。那让 eth_rgmii_io_xilinx7 的
# 14 个普通并行端口（rgmii_txd_rise_i、rgmii_rxd_rise 等）完全绕过方向前缀检查，
# 每轮都报 0。协议豁免只该覆盖「端口名本身带协议角色」的接口，不该覆盖普通信号。
PROTOCOL_PREFIXES = ("s_axi_", "m_axi_", "s_axil_", "m_axil_", "s_axis_", "m_axis_")


def protocol_prefixes(root=None):
    """配置里的协议端口前缀；配置缺失或没写时退回内置默认值。"""
    try:
        from fpga_rtl_format_common import protocol_port_prefixes
        return protocol_port_prefixes(root)
    except Exception:                     # noqa: BLE001 - 独立运行时要仍可用
        return PROTOCOL_PREFIXES


def check(source):
    """读取共享源码视图并逐条报告。"""
    prefixes = protocol_prefixes(source.project_root)
    for m in re.finditer(
        r"^[ \t]*(input|output|inout)[ \t]+(?:(?:var|signed|unsigned|wire|logic|reg|tri|bit|int|integer|\w+(?:::\w+)?)[ \t]+)*(?:\[[^\r\n\]]+\][ \t]*)*(\w+)(?:[ \t]*=[^,);\r\n]+)?[ \t]*(?:[,;)]|\r?$)",
        source.code,
        re.M,
    ):
        if not is_module_header(source,m.start()):
            continue
        name=m[2]
        if name.startswith(prefixes):
            continue
        want={"input":"i_","output":"o_","inout":"io_"}[m[1]]
        if not name.startswith(want):
            yield Finding(*m.span(2),f"离散端口按声明方向应采用 {want} 前缀。")


if __name__ == "__main__":
    raise SystemExit(run(single=RULE_ID))
