# -*- coding: utf-8 -*-
"""Explicit positive & negative coverage tests for all 39 FULL-only static rules."""

from pathlib import Path
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK_DIR = ROOT / "tools/format_tidy/fpga_rtl_format_check"
if str(CHECK_DIR) not in sys.path:
    sys.path.insert(0, str(CHECK_DIR))

from fpga_rtl_format_common import (  # noqa: E402
    CORE_RULES,
    HABITS_RULES,
    Source,
    inspect,
    load_rules,
)


HDR = "// Author : FSK\n"
BOX_LINE = "//" + "=" * 82 + "//\n"


def _box(title):
    pad = 80 - len(title) - 4
    return f"{BOX_LINE}//    {title}{' ' * max(1, pad)}//\n{BOX_LINE}"


FULL_ONLY_39 = (
    "C1", "I1", "I2", "I3", "K1", "L1",
    "R10", "R11", "R12", "R13", "R14", "R21", "R31",
    "R35", "R36", "R37", "R38", "R39", "R42", "R45", "R47", "R50",
    "R54", "R55", "R56", "R58", "R64", "S4",
    "V10c", "V10d", "V11", "V11b", "V11c", "V11d", "V11e",
    "V19", "V4", "V6b", "V8",
)


class FullOnlyRulesCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()

    def _inspect(self, rule_id, code, ext=".sv", filename="demo.sv"):
        src = Source(code.encode("utf-8"), ext, filename)
        return inspect(src, self.rules[rule_id])

    def test_all_39_full_only_rules_exist_and_are_full_only(self):
        core_or_habits = set(CORE_RULES) | set(HABITS_RULES)
        for rid in FULL_ONLY_39:
            self.assertIn(rid, self.rules)
            self.assertNotIn(rid, core_or_habits)

    def test_full_only_rules_trigger_and_clean_paths(self):
        cases = {
            "C1": (
                HDR + "// 以前是用异步复位的。\nmodule demo;\nendmodule\n",
                HDR + "// REG: 同步控制逻辑。\nmodule demo;\nendmodule\n",
            ),
            "I1": (
                HDR + "module demo;\n// RST: i_rst_n 为高有效复位。\nalways_ff @( posedge i_clk or negedge i_rst_n ) begin\n    if (!i_rst_n) q <= 1'b0;\n    else q <= d;\nend\nendmodule\n",
                HDR + "module demo;\n// RST: i_rst_n 为低有效复位。\nalways_ff @( posedge i_clk or negedge i_rst_n ) begin\n    if (!i_rst_n) q <= 1'b0;\n    else q <= d;\nend\nendmodule\n",
            ),
            "I2": (
                HDR + "module demo;\n" + _box("Other") + "endmodule\n",
                HDR + "module demo;\n" + _box("Registers") + "endmodule\n",
            ),
            "I3": (
                HDR + "module demo;\nendmodule\n",
                None,  # I3 always reports physical line count as info
            ),
            "K1": (
                HDR + "module demo;\nassign o_val = tmp;\nendmodule\n",
                HDR + "module demo;\nassign tmp = i_a & i_b;\nendmodule\n",
            ),
            "L1": (
                HDR + "module demo;\n" + "".join(f"// 连续说明第 {i} 行。\n" for i in range(7)) + "endmodule\n",
                HDR + "module demo;\n// 简短说明一行。\nendmodule\n",
            ),
            "R10": (
                HDR + "module demo;\n// REG: 状态寄存器\n\nlogic st;\nendmodule\n",
                HDR + "module demo;\n// REG: 状态寄存器\nlogic st;\nendmodule\n",
            ),
            "R11": (
                BOX_LINE + "// File Name : wrong_name.sv //\n" + HDR + BOX_LINE + "module demo;\nendmodule\n",
                BOX_LINE + "// File Name : demo.sv //\n// Module Name : demo //\n" + HDR + BOX_LINE + "module demo;\nendmodule\n",
            ),
            "R12": (
                HDR + "module demo;\nlogic w_en;\nendmodule\n",
                HDR + "module demo;\nlogic wr_en;\nendmodule\n",
            ),
            "R13": (
                HDR + "module demo;\nlogic byte_count;\nendmodule\n",
                HDR + "module demo;\nlogic byte_cnt;\nendmodule\n",
            ),
            "R14": (
                HDR + "module demo;\nlogic s_axis_tvalid;\nendmodule\n",
                HDR + "module demo;\nlogic plain_sig;\nendmodule\n",
            ),
            "R21": (
                HDR + "module other_name;\nendmodule\n",
                HDR + "module demo;\nendmodule\n",
            ),
            "R31": (
                HDR + "module demo;\nfunction automatic logic f(\n    input logic a,\n      input logic [3:0] b\n);\n    return a;\nendfunction\nendmodule\n",
                HDR + "module demo;\nfunction automatic logic f(input logic a, input logic b);\n    return a & b;\nendfunction\nendmodule\n",
            ),
            "R35": (
                HDR + "module demo;\nlocalparam int RTRY_MAX = 3;\nendmodule\n",
                HDR + "module demo;\nlocalparam int DATA_W = 8;\nlogic data_vld;\nendmodule\n",
            ),
            "R36": (
                HDR + "module demo;\nassign rx_data_ok = s_axis_tvalid;\nendmodule\n",
                HDR + "module demo;\nassign rx_vld = s_axis_tvalid;\nendmodule\n",
            ),
            "R37": (
                HDR + "module demo;\nlogic lk_en;\nlogic lookup_en;\nendmodule\n",
                HDR + "module demo;\nlogic lookup_en;\nlogic lookup_req;\nendmodule\n",
            ),
            "R38": (
                HDR + "module demo;\nlogic i_s_axis_tdata;\nendmodule\n",
                HDR + "module demo;\nlogic s_axis_tdata;\nendmodule\n",
            ),
            "R39": (
                HDR + "module demo;\nlogic frame_vld;\nendmodule\n",
                HDR + "module demo;\nlogic plain_sig;\nendmodule\n",
            ),
            "R42": (
                HDR + "module demo;\nassign y = a&&b;\nendmodule\n",
                HDR + "module demo;\nassign y = a && b;\nendmodule\n",
            ),
            "R45": (
                HDR + "module demo;\nassign y = { a, b};\nendmodule\n",
                HDR + "module demo;\nassign y = {a, b};\nendmodule\n",
            ),
            "R47": (
                HDR + "module demo;\ntypedef struct packed { logic a; logic b; } pair_t;\nendmodule\n",
                HDR + "module demo;\ntypedef struct  packed  {\n    logic a;\n    logic b;\n}   pair_t;\nendmodule\n",
            ),
            "R50": (
                HDR + "module demo;\nproperty p_req; a |-> b;\nendproperty\nendmodule\n",
                HDR + "module demo;\nproperty p_req;\n    a |-> b;\nendproperty\nendmodule\n",
            ),
            "R54": (
                HDR + "module demo;\nlocalparam int DATA_W = 8;\nendmodule\n",
                HDR + "module demo;\nlocalparam int SCALE = 8;\nendmodule\n",
            ),
            "R55": (
                HDR + "module demo;\nlogic tx_req;\nendmodule\n",
                HDR + "module demo;\nlogic tx_flag;\nendmodule\n",
            ),
            "R56": (
                HDR + "module demo (input logic clk_sys, input logic rst_n);\nendmodule\n",
                HDR + "module demo (input logic i_data, output logic o_data);\nendmodule\n",
            ),
            "R58": (
                HDR + (
                    "module demo;\n"
                    "typedef enum logic [1:0] {\n"
                    "    ST_IDLE   = 2'd0,\n"
                    "    ST_RUN    = 2'd1,\n"
                    "    OTHER_END = 2'd2\n"
                    "} state_t;\n"
                    "state_t state;\n"
                    "always_ff @( posedge i_clk ) begin\n"
                    "    case (state)\n"
                    "        ST_IDLE: state <= ST_RUN;\n"
                    "        ST_RUN: state <= OTHER_END;\n"
                    "        default: state <= ST_IDLE;\n"
                    "    endcase\n"
                    "end\n"
                    "endmodule\n"
                ),
                HDR + (
                    "module demo;\n"
                    "typedef enum logic [1:0] {\n"
                    "    ST_IDLE = 2'd0,\n"
                    "    ST_RUN  = 2'd1,\n"
                    "    ST_DONE = 2'd2\n"
                    "} state_t;\n"
                    "state_t state;\n"
                    "always_ff @( posedge i_clk ) begin\n"
                    "    case (state)\n"
                    "        ST_IDLE: state <= ST_RUN;\n"
                    "        ST_RUN: state <= ST_DONE;\n"
                    "        default: state <= ST_IDLE;\n"
                    "    endcase\n"
                    "end\n"
                    "endmodule\n"
                ),
            ),
            "R64": (
                HDR + "module demo;\nlogic lanemask;\nendmodule\n",
                HDR + "module demo;\nlogic lane_mask;\nendmodule\n",
            ),
            "S4": (
                HDR + "module demo;\nlogic a;\nendmodule\n",
                HDR + "module demo;\n//---- 信号声明 ----\nlogic a;\nendmodule\n",
            ),
            "V10c": (
                HDR + "module demo;\n// REG: None.\nalways_ff @( posedge i_clk ) begin\n    q <= d;\nend\nendmodule\n",
                HDR + "module demo;\n// REG: 状态寄存\n// 在时钟上升沿锁存输入数据。\nalways_ff @( posedge i_clk ) begin\n    q <= d;\nend\nendmodule\n",
            ),
            "V10d": (
                HDR + "module demo;\n// REG: 状态寄存\n" + "".join(f"// 超长说明段落用于触发上限校验第 {i} 行内容补充文字再长一点。\n" for i in range(12)) + "logic q;\nendmodule\n",
                HDR + "module demo;\n// REG: 状态寄存\n// 简明说明一行。\nlogic q;\nendmodule\n",
            ),
            "V11": (
                HDR + "module demo;\nlogic a, b;\nendmodule\n",
                HDR + "module demo;\nlogic a;\nlogic b;\nendmodule\n",
            ),
            "V11b": (
                HDR + "module demo;\nlogic a;\nendmodule\n",
                HDR + "module demo;\n//---- 信号声明 ----\nlogic a;\nendmodule\n",
            ),
            "V11c": (
                HDR + "module demo;\nassign y = a;\nendmodule\n",
                HDR + "module demo;\n//---- 输出映射 ----\nassign y = a;\nendmodule\n",
            ),
            "V11d": (
                HDR + "module demo;\nlocalparam int W = 8;\nendmodule\n",
                HDR + "module demo;\n//---- 位宽配置 ----\nlocalparam int W = 8;\nendmodule\n",
            ),
            "V11e": (
                HDR + "module demo (\n    input logic i_clk\n);\nendmodule\n",
                HDR + "module demo (\n    //---- 时钟输入 ----\n    input logic i_clk\n);\nendmodule\n",
            ),
            "V19": (
                HDR + "module demo;\n" + _box("Combinational Logic") + "always_ff @( posedge i_clk ) begin\n    q <= d;\nend\nendmodule\n",
                HDR + "module demo;\n" + _box("Sequential Logic") + "always_ff @( posedge i_clk ) begin\n    q <= d;\nend\nendmodule\n",
            ),
            "V4": (
                HDR + "module demo;\n" + _box("Wrong Section") + "endmodule\n",
                None,
            ),
            "V6b": (
                HDR + (
                    "module demo;\n"
                    "generate\n"
                    "    if (1) begin : g_a\n"
                    "// REG: 顶格副标题错位\n"
                    "        always_ff @( posedge i_clk ) begin\n"
                    "            q <= d;\n"
                    "        end\n"
                    "    end\n"
                    "endgenerate\n"
                    "endmodule\n"
                ),
                HDR + (
                    "module demo;\n"
                    "generate\n"
                    "    if (1) begin : g_a\n"
                    "        // REG: 同列副标题\n"
                    "        always_ff @( posedge i_clk ) begin\n"
                    "            q <= d;\n"
                    "        end\n"
                    "    end\n"
                    "endgenerate\n"
                    "endmodule\n"
                ),
            ),
            "V8": (
                HDR + "module demo;\nalways_comb begin\n    y = a;\n    // 过程内块内说明\n    z = b;\nend\nendmodule\n",
                HDR + "module demo;\nalways_comb begin\n    y = a;\nend\nendmodule\n",
            ),
        }
        self.assertEqual(set(cases.keys()), set(FULL_ONLY_39))
        for rid, (bad_code, good_code) in cases.items():
            with self.subTest(rule=rid):
                bad_res = self._inspect(rid, bad_code)
                self.assertTrue(bad_res["findings"], f"{rid} did not trigger on bad fixture: {bad_res}")
                if good_code is not None:
                    good_res = self._inspect(rid, good_code)
                    self.assertEqual(good_res["findings"], [], f"{rid} false-triggered on clean fixture: {good_res}")


if __name__ == "__main__":
    unittest.main()
