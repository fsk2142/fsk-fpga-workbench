# -*- coding: utf-8 -*-
"""Targeted violation-must-hit tests for Phase 6 atomic rules, V34 fixer, V33 divisor wrap,
and all 35 default gate rules previously lacking direct rule-ID violation assertions."""

import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


ROOT = Path(__file__).resolve().parents[1]
CHECK_DIR = ROOT / "tools/format_tidy/fpga_rtl_format_check"
CLEANUP_DIR = ROOT / "tools/format_tidy/fpga_rtl_format_cleanup"
CLI = ROOT / "scripts/fsk_wb.py"

for p in (CHECK_DIR, CLEANUP_DIR):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

from fpga_rtl_format_common import (  # noqa: E402
    CORE_RULES,
    HABITS_RULES,
    HW_CRITICAL_RULES,
    RULE_GROUPS,
    WAIVABLE_RULES,
    Source,
    expand_rule_ids,
    inspect,
    load_rules,
)
from fpga_rtl_format_cleanup_common import load_fixers  # noqa: E402


HDR = "// Author : FSK\n"
BOX_LINE = "//" + "=" * 82 + "//\n"


def _box(title):
    pad = 80 - len(title) - 4
    return f"{BOX_LINE}//    {title}{' ' * max(1, pad)}//\n{BOX_LINE}"


class GateRuleCoverageTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = load_rules()
        cls.fixers = load_fixers()

    def _inspect(self, rule_id, code, ext=".sv", filename="demo.sv"):
        src = Source(code.encode("utf-8"), ext, filename)
        return inspect(src, self.rules[rule_id])

    def test_rule_registry_counts_and_group_expansion(self):
        self.assertEqual(len(self.rules), 145)
        self.assertEqual(len(HW_CRITICAL_RULES), 20)
        self.assertEqual(len(CORE_RULES), 75)
        self.assertEqual(len(HABITS_RULES), 26)
        self.assertTrue(set(HW_CRITICAL_RULES) <= set(CORE_RULES))
        self.assertNotIn("R16", WAIVABLE_RULES)
        self.assertNotIn("V30a", WAIVABLE_RULES)
        self.assertNotIn("V35a", WAIVABLE_RULES)
        self.assertIn("V32b", WAIVABLE_RULES)
        for parent, children in RULE_GROUPS.items():
            self.assertNotIn(parent, self.rules)
            self.assertEqual(tuple(expand_rule_ids([parent])), children)
            for child in children:
                self.assertIn(child, self.rules)

    def test_14_split_static_atomic_rules_isolated(self):
        cases = [
            # V16a vs V16b
            ("V16a", "V16b", HDR + "module demo;\n\tlogic a;\nendmodule\n"),
            ("V16b", "V16a", HDR + "module demo;\nlogic a;   \nendmodule\n"),
            # V20a vs V20b
            ("V20a", "V20b", HDR + "module demo;\n    logic q = 1'b0;\nendmodule\n"),
            ("V20b", "V20a", HDR + "module demo;\n    assign y = u_sub.sig;\nendmodule\n"),
            # V26a vs V26b
            ("V26a", "V26b", HDR + "module demo;\n// TODO: 待清理\nendmodule\n"),
            ("V26b", "V26a", HDR + "module demo;\n// BOGUS: 未登记标签\nendmodule\n"),
            # V29a vs V29b
            ("V29a", "V29b", HDR + "module demo;\nalways_comb begin\n    casex (a)\n        default: y = 1'b0;\n    endcase\nend\nendmodule\n"),
            ("V29b", "V29a", HDR + "module demo;\nalways_comb begin\n    case (a) // synopsys full_case\n        default: y = 1'b0;\n    endcase\nend\nendmodule\n"),
            # V30a / V30b / V30c / V30d
            ("V30a", "V30b", HDR + "module demo;\nassign y = #1 a;\nendmodule\n"),
            ("V30b", "V30a", HDR + "module demo;\nassign y = (a === 1'b1);\nendmodule\n"),
            ("V30c", "V30d", HDR + "module demo;\nalways_comb begin\n    force y = 1'b0;\nend\nendmodule\n"),
            ("V30d", "V30c", HDR + "module demo;\ninitial begin\n    q = 1'b0;\nend\nendmodule\n"),
            # V32a vs V32b
            ("V32a", "V32b", HDR + "module demo;\nassign g_clk = i_clk & i_en;\nendmodule\n"),
            ("V32b", "V32a", HDR + "module demo;\nalways_ff @( posedge i_clk ) begin q0 <= a; end\nalways_ff @( negedge i_clk ) begin q1 <= a; end\nendmodule\n"),
        ]
        for hit_id, sibling_id, code in cases:
            with self.subTest(hit=hit_id, sibling=sibling_id):
                res_hit = self._inspect(hit_id, code)
                res_sib = self._inspect(sibling_id, code)
                self.assertTrue(res_hit["findings"], f"{hit_id} should trigger on sample")
                self.assertEqual(res_sib["findings"], [], f"{sibling_id} should NOT trigger on {hit_id} sample")

    def test_v33_divisor_side_unsigned_signed_and_cast_wrap(self):
        bad_cases = [
            "assign q = i_a / $unsigned(i_b);",
            "assign q = i_a % $signed(i_b);",
            "assign q = i_a / ($unsigned(i_b));",
            "assign q = i_a / 8'(i_b);",
            "assign q = $unsigned(i_a) / $unsigned(i_b);",
        ]
        for stmt in bad_cases:
            with self.subTest(bad=stmt):
                code = HDR + f"module demo;\n    {stmt}\nendmodule\n"
                res = self._inspect("V33", code)
                self.assertTrue(res["findings"], stmt)

        good_cases = [
            "localparam int P_DIV = 10;\n    assign q = i_a / $unsigned(P_DIV);",
            "assign q = i_a / $unsigned(8'd4);",
            "assign q = i_a / 8'(1'b1);",
            "assign q = i_a / 2;",
        ]
        for stmt in good_cases:
            with self.subTest(good=stmt):
                code = HDR + f"module demo;\n    {stmt}\nendmodule\n"
                res = self._inspect("V33", code)
                self.assertEqual(res["findings"], [], stmt)

    def test_v34_explicit_fixer_and_v16_group_tidy(self):
        base = (ROOT / "assets/templates/rtl_register_template.sv").read_text(encoding="utf-8")
        v34_sv = base.replace(
            "        data_d <= '0;",
            "        data_d <= DATA_W'(0);",
        ).replace(
            "        data_d <= i_data;",
            "        data_d <= i_data + DATA_W'(1) + DATA_W'(10);",
        ).replace(
            "assign o_data   =   data_d;",
            "// WAIVE[V34]: 显式保留测试豁免位宽强转\nassign o_data   =   data_d + DATA_W'(3);",
        )
        self.assertIn("V34", self.fixers)
        self.assertTrue(getattr(self.fixers["V34"], "EXPLICIT_ONLY", False))
        self.assertTrue(getattr(self.fixers["V34"], "ALLOW_TOKEN_REWRITE", False))

        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "rtl_register_template.sv"
            p.write_text(v34_sv, encoding="utf-8", newline="\n")

            # Default tidy (without --rule V34) must NOT touch V34
            p_def = subprocess.run(
                [sys.executable, "-B", str(CLI), "tidy", "--dry-run", "--root", tmp, str(p)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(p_def.returncode, 0, p_def.stdout + p_def.stderr)
            self.assertNotIn("V34", p_def.stdout)

            # Explicit --rule V34 --apply rewrites only unwaived sites and stays clean + idempotent
            p_apply = subprocess.run(
                [sys.executable, "-B", str(CLI), "tidy", "--rule", "V34", "--apply", "--root", tmp, str(p)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(p_apply.returncode, 0, p_apply.stdout + p_apply.stderr)
            updated = p.read_text(encoding="utf-8")
            self.assertIn("DATA_W'(1'b0)", updated)
            self.assertIn("DATA_W'(1'b1)", updated)
            self.assertIn("DATA_W'('d10)", updated)
            self.assertIn("DATA_W'(3)", updated)  # waived site preserved

            # Re-check V34 -> 0 unwaived findings
            chk = subprocess.run(
                [sys.executable, "-B", str(CLI), "check", "--rule", "V34", "--json", "--root", tmp, str(p)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(chk.returncode, 0, chk.stdout + chk.stderr)

            # Idempotent on second dry-run
            p_idem = subprocess.run(
                [sys.executable, "-B", str(CLI), "tidy", "--rule", "V34", "--dry-run", "--root", tmp, str(p)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(p_idem.returncode, 0, p_idem.stdout + p_idem.stderr)
            self.assertIn("预演通过：0 个文件", p_idem.stdout)

            # Group alias --rule V16 expands to V16a + V16b in tidy
            tab_trail = Path(tmp) / "tab_trail.sv"
            tab_trail.write_text(HDR + "\tmodule demo;   \nendmodule\n", encoding="utf-8", newline="\n")
            p_v16 = subprocess.run(
                [sys.executable, "-B", str(CLI), "tidy", "--rule", "V16", "--apply", "--root", tmp, str(tab_trail)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(p_v16.returncode, 0, p_v16.stdout + p_v16.stderr)
            self.assertEqual(tab_trail.read_text(encoding="utf-8"), HDR + "    module demo;\nendmodule\n")

    def test_35_default_gate_rules_minimal_violation_must_hit(self):
        base = (ROOT / "assets/templates/rtl_register_template.sv").read_text(encoding="utf-8")
        # 26 CORE rules + 9 HABITS rules previously lacking explicit violation tests
        cases = [
            # --- 26 CORE rules ---
            ("N2", base.replace("//    Registers", "//    CustomSection"), ".sv"),
            ("N4", HDR + "`default_nettype none\nmodule demo;\n" + _box("Registers") + "// None.\n\n" + _box("Registers") + "// None.\nendmodule\n`default_nettype wire\n", ".sv"),
            ("N5", HDR + "`default_nettype none\nmodule demo;\n" + _box("Local Parameters") + "\n" + _box("Types") + "// None.\nendmodule\n`default_nettype wire\n", ".sv"),
            ("N6", HDR + "module demo;\n//=======//\n//    Local Parameters    //\n//=======//\n// None.\nendmodule\n", ".sv"),
            ("R04", HDR + "`default_nettype none\nmodule demo;\nendmodule\n", ".sv"),
            ("R19", HDR + "module demo;\n// ASSERT: 第一条断言\n// 占多行便于检查相邻间隔。\nassert property (\n    @(posedge i_clk) a\n);\n// ASSERT: 第二条断言紧贴无空行\nassert property (@(posedge i_clk) b);\nendmodule\n", ".sv"),
            ("R25", HDR + "module demo;\nalways_comb begin\n    if (a) begin\n        y = 1'b1;\n    end\n    else begin\n        y = 1'b0;\n    end\nend\nendmodule\n", ".sv"),
            ("R26", HDR + "module demo;\nchild #( .W(8) ) u_child ( .a(a) );\nendmodule\n", ".sv"),
            ("R30", HDR + "module demo;\n    assign y = 8'HFF;\nendmodule\n", ".sv"),
            ("R32", HDR + "module demo;\nassert property (@(posedge i_clk)\n    a\n&& b\n) else $error(\"bad\");\nendmodule\n", ".sv"),
            ("R43", HDR + "module demo;\n    assign y = pkg :: VAL;\nendmodule\n", ".sv"),
            ("R44", HDR + "module demo;\n    assign y = logic ' (a);\nendmodule\n", ".sv"),
            ("R48", HDR + "module demo;\n    logic [7:0] [3:0] arr;\nendmodule\n", ".sv"),
            ("R49", HDR + "module demo;\n    always_comb begin\n        a = 1'b0; b = 1'b1;\n    end\nendmodule\n", ".sv"),
            ("R51", HDR + "`ifdef A\n    `endif\nmodule demo;\nendmodule\n", ".sv"),
            ("R52", HDR + "module demo;\nalways_comb begin\n    case (a)\n        default: y = 1'b0;\n  endcase\nend\nendmodule\n", ".sv"),
            ("R53", HDR + "module demo (\n    input wire a, input wire b\n);\nendmodule\n", ".sv"),
            ("R60", HDR + "module demo;\n    localparam int W = $clog2 (8);\nendmodule\n", ".sv"),
            ("R62", HDR + "module demo;\n// Compute next output value for data channel\nassign y = a;\nendmodule\n", ".sv"),
            ("V1", HDR + "module demo;\nendmodule\n", ".sv"),
            ("V10b", HDR + "module demo;\n// DATA: 悬空标题\nendmodule\n", ".sv"),
            ("V13", HDR + "module demo;\nassert property (@(posedge i_clk) (a == b));\nendmodule\n", ".sv"),
            ("V2", HDR + "module demo;\nendmodule\n", ".sv"),
            ("V25", HDR + "module demo;\n// 数据通道使能说明\n// 过早换行。\nassign y = a;\nendmodule\n", ".sv"),
            ("V3", HDR + "module demo #(parameter int W = 8)();\nendmodule\n", ".sv"),
            ("V7", HDR + "module demo;\n    assign y = a; // 行尾注释\nendmodule\n", ".sv"),
            # --- 9 HABITS rules ---
            ("F2", HDR + "module demo;\ntypedef enum logic [1:0] {ST_IDLE, ST_RUN} state_t;\nstate_t state;\nstate_t state_nxt;\nalways_comb begin\n    state_nxt = i_go ? ST_RUN : ST_IDLE;\nend\nendmodule\n", ".sv"),
            ("O01", HDR + "module demo (\n    input wire i_en = 1'b0\n);\nendmodule\n", ".sv"),
            ("R15", HDR + "module demo;\nalways @(*) begin\n    y = a;\nend\nendmodule\n", ".sv"),
            ("R17", HDR + "module demo;\ngenerate\n    if (1) begin\n        assign y = a;\n    end\nendgenerate\nendmodule\n", ".sv"),
            ("R18", HDR + "module demo;\nalways_comb begin\n    case (sel)\n        1'b0: y = a;\n    endcase\nend\nendmodule\n", ".sv"),
            ("V21", HDR + "module demo;\nsub u_sub (\n    .i_d ( a & b )\n);\nendmodule\n", ".sv"),
            ("V23", HDR + "module demo;\nalways_comb begin\n    if (a)\n        y = 1'b1;\n    else\n        y = 1'b0;\nend\nendmodule\n", ".sv"),
            ("V24", HDR + "module demo;\nalways_ff @( posedge i_clk ) begin\n    if (i_rst || i_flush) begin\n        q <= 1'b0;\n    end else begin\n        q <= a;\n    end\nend\nendmodule\n", ".sv"),
        ]
        for rule_id, code, ext in cases:
            with self.subTest(rule=rule_id):
                res = self._inspect(rule_id, code, ext=ext)
                self.assertTrue(
                    res["findings"],
                    f"Rule {rule_id} failed to produce finding on minimal violation sample: {res}",
                )

        # O02 requires indexed child module input ports
        with self.subTest(rule="O02"):
            with TemporaryDirectory() as tmp:
                sub_p = Path(tmp) / "sub_m.sv"
                top_p = Path(tmp) / "top_m.sv"
                sub_p.write_text(
                    HDR + "module sub_m (\n    input wire i_a,\n    input wire i_b\n);\nendmodule\n",
                    encoding="utf-8",
                    newline="\n",
                )
                top_p.write_text(
                    HDR + "module top_m (\n    input wire i_a\n);\nsub_m u_sub (\n    .i_a ( i_a )\n);\nendmodule\n",
                    encoding="utf-8",
                    newline="\n",
                )
                proc = subprocess.run(
                    [sys.executable, "-B", str(CLI), "check", "--rule", "O02", "--json", "--root", tmp, str(top_p), str(sub_p)],
                    capture_output=True, text=True, encoding="utf-8",
                )
                rep = json.loads(proc.stdout)
                top_rec = next(f for f in rep["files"] if f["path"].endswith("top_m.sv"))
                o02 = next(r for r in top_rec["rules"] if r["rule_id"] == "O02")
                self.assertTrue(o02["findings"], o02)

    def test_v28_strict_interval_guards_and_v24_enable_before_reset_and_v26b_retired_waiver(self):
        # 1) V28 accepts stricter integer-interval guards (>2, >=3, <=2, <3, ==1) while still catching fake guards
        v28_good = [
            "localparam int W = (MDC_HALF > 2) ? $clog2(MDC_HALF) : 1;",
            "localparam int W = (PHY_RST_CYC >= 3) ? $clog2(PHY_RST_CYC) : 1;",
            "localparam int W = (3 <= DEPTH) ? $clog2(DEPTH) : 1;",
            "localparam int W = (DEPTH <= 2) ? 1 : $clog2(DEPTH);",
            "localparam int W = (DEPTH < 3) ? 1 : $clog2(DEPTH);",
            "localparam int W = (DEPTH == 0 || DEPTH == 1) ? 1 : $clog2(DEPTH);",
        ]
        for decl in v28_good:
            with self.subTest(v28_good=decl):
                res = self._inspect("V28", HDR + f"module demo;\n    {decl}\nendmodule\n")
                self.assertEqual(res["findings"], [], decl)

        v28_bad = [
            "localparam int W = (DEPTH >= 1) ? $clog2(DEPTH) : 1;",
            "localparam int W = (DEPTH > 0) ? $clog2(DEPTH) : 1;",
            "localparam int W = (DEPTH < 2) ? $clog2(DEPTH) : 1;",
            "localparam int W = (DEPTH <= 0) ? 1 : $clog2(DEPTH);",
            "localparam int W = (DEPTH == 2) ? 1 : $clog2(DEPTH);",
        ]
        for decl in v28_bad:
            with self.subTest(v28_bad=decl):
                res = self._inspect("V28", HDR + f"module demo;\n    {decl}\nendmodule\n")
                self.assertTrue(res["findings"], decl)

        # 2) V24 flags enable-before-reset (AMD RST-2) but skips hard-reset-then-soft-reset and protocol events
        v24_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_en) begin\n"
            "        q <= i_d;\n"
            "    end else if (i_rst) begin\n"
            "        q <= 1'b0;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        self.assertTrue(self._inspect("V24", v24_bad)["findings"])

        v24_ok = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n) begin\n"
            "        q <= 1'b0;\n"
            "    end else if (i_soft_rst) begin\n"
            "        q <= 1'b0;\n"
            "    end else if (ev_rx_rst) begin\n"
            "        q <= 1'b0;\n"
            "    end else if (i_en) begin\n"
            "        q <= i_d;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V24", v24_ok)["findings"], [])

        # 3) V26b flags retired parent-ID waivers with atomic migration guidance
        for parent, expected_sub in (("V30", "V30a"), ("V32", "V32a"), ("M19", "M19a")):
            with self.subTest(retired_waive=parent):
                code = HDR + f"module demo;\n// WAIVE[{parent}]: 旧父编号豁免\nassign y = a;\nendmodule\n"
                res = self._inspect("V26b", code)
                self.assertEqual(len(res["findings"]), 1, res)
                self.assertIn(expected_sub, res["findings"][0]["reason"])

    def test_v22b_v22c_fsk_delay_suffix_semantics(self):
        # V22b bad cases (non-delay registers misusing _r)
        v22b_bad = [
            ("counter", "logic [7:0] cnt_r;\nalways_ff @( posedge i_clk ) begin\n    cnt_r <= cnt_r + 8'd1;\nend\n"),
            ("next_state", "logic [7:0] wr_bin_r;\nalways_ff @( posedge i_clk ) begin\n    wr_bin_r <= wr_bin_next;\nend\n"),
            ("enum_const", "logic [1:0] st_r;\nalways_ff @( posedge i_clk ) begin\n    if (!i_rst_n) st_r <= ST_IDLE;\n    else st_r <= ST_RUN;\nend\n"),
            ("flag_const", "logic err_r;\nalways_ff @( posedge i_clk ) begin\n    if (!i_rst_n) err_r <= 1'b0;\n    else if (bad) err_r <= 1'b1;\nend\n"),
            ("mem_read", "logic [7:0] head_byte_r;\nalways_ff @( posedge i_clk ) begin\n    head_byte_r <= mem[rd_addr];\nend\n"),
            ("comb_assign", "logic x_r;\nassign x_r = a & b;\n"),
            ("multibit_copy", "logic [31:0] high_10us_r;\nalways_ff @( posedge i_clk ) begin\n    high_10us_r <= div_wb_val;\nend\n"),
        ]
        for label, body in v22b_bad:
            with self.subTest(v22b_bad=label):
                res = self._inspect("V22b", HDR + f"module demo;\n{body}endmodule\n")
                self.assertTrue(res["findings"], f"V22b missed {label}: {res}")
                self.assertEqual(res["findings"][0]["warning_level"], "serious", res)

        # V22b good cases (true 1-bit control delay & shift registers)
        v22b_good = [
            ("ctrl_1ff", "logic req_r;\nalways_ff @( posedge i_clk ) begin\n    if (!i_rst_n) req_r <= 1'b0;\n    else req_r <= i_req;\nend\n"),
            ("proto_valid", "logic valid_r;\nalways_ff @( posedge i_clk ) begin\n    valid_r <= s_axis_tvalid;\nend\n"),
            ("ctrl_2ff", "logic req_rr;\nalways_ff @( posedge i_clk ) begin\n    req_rr <= req_r;\nend\n"),
            ("shift_concat", "logic [2:0] req_r;\nalways_ff @( posedge i_clk ) begin\n    if (!i_rst_n) req_r <= '0;\n    else req_r <= {req_r[1:0], i_req};\nend\n"),
            ("shift_elem", "logic [1:0] req_r;\nalways_ff @( posedge i_clk ) begin\n    req_r[0] <= i_req;\n    req_r[1] <= req_r[0];\nend\n"),
        ]
        for label, body in v22b_good:
            with self.subTest(v22b_good=label):
                res = self._inspect("V22b", HDR + f"module demo;\n{body}endmodule\n")
                self.assertEqual(res["findings"], [], f"V22b false positive on {label}: {res}")

        # V22c bad vs good cases
        v22c_bad = HDR + (
            "module demo;\n"
            "logic [7:0] cnt_d;\n"
            "logic [7:0] mem_d;\n"
            "logic req_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    cnt_d <= cnt_d + 8'd1;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    mem_d <= mem[addr];\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    req_d <= i_req;\n"
            "end\n"
            "endmodule\n"
        )
        res_c_bad = self._inspect("V22c", v22c_bad)
        self.assertEqual(len(res_c_bad["findings"]), 3, res_c_bad)

        v22c_good = HDR + (
            "module demo;\n"
            "logic [31:0] data_d;\n"
            "logic [31:0] s_aw_addr_d;\n"
            "logic [1:0] learn_idx_d;\n"
            "logic [3:0] data_nib_d;\n"
            "logic [ROW_LW-1:0] addr_d;\n"
            "logic [7:0] byte_d;\n"
            "logic last_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) data_d <= '0;\n"
            "    else if (i_en) data_d <= i_data;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    s_aw_addr_d <= s_axi_awaddr;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) learn_idx_d <= IDX_W'(0);\n"
            "    else learn_idx_d <= learn_idx;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    data_nib_d <= i_data_nib[3:0];\n"
            "    addr_d <= i_addr[ROW_LW-1:0];\n"
            "    byte_d <= i_byte[lane*8 +: 8];\n"
            "    last_d <= s_axis_tlast;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V22c", v22c_good)["findings"], [])

        # V22b constant-index slice on 1-bit control signal passes
        v22b_const_idx = HDR + (
            "module demo;\n"
            "logic rst_r;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    rst_r <= i_rst[STAGES_SAFE-1];\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V22b", v22b_const_idx)["findings"], [])

    def test_v32a_comb_invert_and_v35a_v35b_reset_rules_and_vendor_noise_downgrade(self):
        # V32a: clock inversion, always_comb gating (block & single-line)
        v32a_code = HDR + (
            "module demo;\n"
            "assign inv_clk = ~i_clk;\n"
            "always_comb begin\n"
            "    gate_clk = i_clk & i_en;\n"
            "end\n"
            "always_comb one_clk = i_clk & i_sel;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V32a", v32a_code)["findings"]), 3)

        # V35a: mixed sync and async reset on same reset signal in one module
        v35a_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n) q0 <= 1'b0;\n"
            "    else q0 <= a;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) q1 <= 1'b0;\n"
            "    else q1 <= b;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35a", v35a_bad)["findings"]), 1)

        v35a_good = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n) q0 <= 1'b0;\n"
            "    else q0 <= a;\n"
            "end\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n) q1 <= 1'b0;\n"
            "    else q1 <= b;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35a", v35a_good)["findings"], [])

        # Standard async-assert / sync-deassert reset synchronizer bridge is exempted from V35a
        v35a_bridge = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_cam_pclk or posedge i_core_rst ) begin\n"
            "    if (i_core_rst) pclk_rst_sync <= 2'b11;\n"
            "    else pclk_rst_sync <= {pclk_rst_sync[0], 1'b0};\n"
            "end\n"
            "always_ff @( posedge i_eth_clk or posedge i_core_rst ) begin\n"
            "    if (i_core_rst) rst_rx_launch <= 1'b1;\n"
            "    else rst_rx_launch <= 1'b0;\n"
            "end\n"
            "always_ff @( posedge i_eth_clk ) begin\n"
            "    if (i_core_rst) q1 <= 1'b0;\n"
            "    else q1 <= b;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35a", v35a_bridge)["findings"], [])

        # V35b: multiple async control events in one sensitivity list
        v35b_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n or posedge i_set ) begin\n"
            "    if (!i_rst_n) q <= 1'b0;\n"
            "    else if (i_set) q <= 1'b1;\n"
            "    else q <= a;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35b", v35b_bad)["findings"]), 1)

        # V21 & O02 downgrade known AMD primitives / XPM / ILA / VIO to info (not review/unresolved)
        vendor_inst = HDR + (
            "module demo;\n"
            "ila_c2d u_ila (\n"
            "    .clk ( i_clk ),\n"
            "    .probe0 ( a & b )\n"
            ");\n"
            "xpm_memory_sdpram u_ram (\n"
            "    .clka ( i_clk ),\n"
            "    .addra ( addr + 1'b1 )\n"
            ");\n"
            "endmodule\n"
        )
        v21_res = self._inspect("V21", vendor_inst)
        self.assertTrue(v21_res["findings"])
        self.assertTrue(all(f["status"] == "info" for f in v21_res["findings"]), v21_res)
        o02_res = self._inspect("O02", vendor_inst)
        self.assertTrue(o02_res["findings"])
        self.assertTrue(all(f["status"] == "info" for f in o02_res["findings"]), o02_res)

    def test_v35c_reset_polarity_and_r40a_to_r40d_structural_naming_rules(self):
        # V35c: mismatched _n vs posedge/negedge & if (rst_n) / if (!rst)
        v35c_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or posedge i_rst_n ) begin\n"
            "    if (i_rst_n) q0 <= 1'b0;\n"
            "    else q0 <= a;\n"
            "end\n"
            "always_ff @( posedge i_clk or negedge i_rst ) begin\n"
            "    if (!i_rst) q1 <= 1'b0;\n"
            "    else q1 <= b;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_bad)["findings"]), 4)

        v35c_good = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n) q0 <= 1'b0;\n"
            "    else q0 <= a;\n"
            "end\n"
            "always_ff @( posedge i_clk or posedge i_rst ) begin\n"
            "    if (i_rst) q1 <= 1'b0;\n"
            "    else q1 <= b;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35c", v35c_good)["findings"], [])

        # R40a: typedef must end with _t (struct/enum members must NOT false-trigger)
        r40a_bad = HDR + (
            "module demo;\n"
            "typedef struct packed {\n"
            "    logic [3:0] id;\n"
            "    logic       valid;\n"
            "} bad_pkt;\n"
            "typedef logic [7:0] byte_type;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40a", r40a_bad)["findings"]), 2)

        r40a_good = HDR + (
            "module demo;\n"
            "typedef struct packed {\n"
            "    logic [3:0] id;\n"
            "    logic       valid;\n"
            "} good_pkt_t;\n"
            "typedef enum logic [1:0] {\n"
            "    ST_IDLE = 2'd0,\n"
            "    ST_RUN  = 2'd1\n"
            "} state_t;\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40a", r40a_good)["findings"], [])

        # R40b: module instance name must start with u_ (or u0_/u1_)
        r40b_bad = HDR + (
            "module demo;\n"
            "my_sub fifo_inst (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "my_sub #(\n"
            "    .W ( 8 )\n"
            ") core_i (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40b", r40b_bad)["findings"]), 2)

        r40b_good = HDR + (
            "module demo;\n"
            "my_sub u_fifo (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "my_sub #(\n"
            "    .W ( 8 )\n"
            ") u0_core (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40b", r40b_good)["findings"], [])

        # R40c: generate branch label must start with g_
        r40c_bad = HDR + (
            "module demo;\n"
            "generate\n"
            "    for (genvar i = 0; i < 2; i = i + 1) begin : gen_lane\n"
            "        assign y[i] = a[i];\n"
            "    end\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40c", r40c_bad)["findings"]), 1)

        r40c_good = HDR + (
            "module demo;\n"
            "generate\n"
            "    for (genvar i = 0; i < 2; i = i + 1) begin : g_lane\n"
            "        assign y[i] = a[i];\n"
            "    end\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", r40c_good)["findings"], [])

        # R40d: parameter / localparam / enum item ALL_CAPS (vio_*/ila_* exempted)
        r40d_bad = HDR + (
            "module demo #(\n"
            "    parameter int bad_width = 8\n"
            ");\n"
            "localparam logic [3:0] bad_const = 4'd1;\n"
            "typedef enum logic [1:0] {\n"
            "    st_idle = 2'd0,\n"
            "    ST_RUN  = 2'd1\n"
            "} state_t;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40d", r40d_bad)["findings"]), 3)

        r40d_good = HDR + (
            "module demo #(\n"
            "    parameter int DATA_W = 8\n"
            ");\n"
            "localparam logic [3:0] MAX_CNT = 4'd1;\n"
            "`ifdef NO_VIO\n"
            "localparam logic vio_img_trig = 1'b0;\n"
            "localparam logic ila_probe_en = 1'b0;\n"
            "`endif\n"
            "typedef enum logic [1:0] {\n"
            "    ST_IDLE = 2'd0,\n"
            "    ST_RUN  = 2'd1\n"
            "} state_t;\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40d", r40d_good)["findings"], [])

        # CLI group expansion for V35 and R40
        self.assertEqual(expand_rule_ids(["V35"]), ["V35a", "V35b", "V35c"])
        self.assertEqual(expand_rule_ids(["R40"]), ["R40a", "R40b", "R40c", "R40d"])

    def test_audit_2026_12_25_p1_p2_regressions(self):
        # P1-1: V35c legal sync reset in else branch must pass; inverted else polarity must warn
        v35c_else_ok = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_rst_n) o_q0 <= i_d;\n"
            "    else         o_q0 <= 1'b0;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst) o_q1 <= i_d;\n"
            "    else        o_q1 <= 1'b0;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35c", v35c_else_ok)["findings"], [])

        v35c_else_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) o_q <= i_d;\n"
            "    else          o_q <= 1'b0;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_else_bad)["findings"]), 1)

        # P1-2: V35c begin : label polarity inversion
        v35c_lbl_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin : p_main\n"
            "    if (i_rst_n) o_q <= 1'b0;\n"
            "    else         o_q <= i_d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_lbl_bad)["findings"]), 1)

        # P1-3: V35c & V35a reset listed first in sensitivity list
        v35c_rst_first = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_rst_n or posedge i_clk ) begin\n"
            "    if (!i_rst_n) o_q <= 1'b0;\n"
            "    else          o_q <= i_d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_rst_first)["findings"]), 1)

        v35a_rst_first = HDR + (
            "module demo;\n"
            "always_ff @( negedge i_rst_n or posedge i_clk ) begin\n"
            "    if (!i_rst_n) o_a <= 1'b0;\n"
            "    else          o_a <= i_d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) o_b <= 1'b0;\n"
            "    else          o_b <= i_d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35a", v35a_rst_first)["findings"]), 1)

        # P1-4: single-statement always_ff / always_comb without begin
        v35a_nobegin = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) if (!i_rst_n) o_a <= 1'b0; else o_a <= i_d;\n"
            "always_ff @( posedge i_clk ) if (!i_rst_n) o_b <= 1'b0; else o_b <= i_d;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35a", v35a_nobegin)["findings"]), 1)

        v35b_nobegin = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n or posedge i_set ) o_q <= i_d;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35b", v35b_nobegin)["findings"]), 1)

        v35c_nobegin = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or posedge i_rst_n ) if (!i_rst_n) o_q <= 1'b0; else o_q <= i_d;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_nobegin)["findings"]), 1)

        v22b_nobegin = HDR + (
            "module demo;\n"
            "logic [7:0] cnt_r;\n"
            "logic x_r;\n"
            "always_ff @( posedge i_clk ) cnt_r <= cnt_r + 8'd1;\n"
            "always_comb x_r = a & b;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22b", v22b_nobegin)["findings"]), 2)

        v22c_nobegin = HDR + (
            "module demo;\n"
            "logic [7:0] cnt_d;\n"
            "logic [7:0] x_d;\n"
            "always_ff @( posedge i_clk ) cnt_d <= cnt_d + 8'd1;\n"
            "always_comb x_d = a & b;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22c", v22c_nobegin)["findings"]), 2)

        # P1-5: clocked + comb multi-driver on _r / _d
        v22b_multi = HDR + (
            "module demo;\n"
            "logic req_r;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    req_r <= i_req;\n"
            "end\n"
            "always_comb begin\n"
            "    req_r = i_en;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22b", v22b_multi)["findings"]), 1)

        v22c_multi = HDR + (
            "module demo;\n"
            "logic [7:0] data_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    data_d <= i_data;\n"
            "end\n"
            "assign data_d = 8'd0;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22c", v22c_multi)["findings"]), 1)

        # P1-10: unpacked array read with ALL_CAPS index must warn in V22c (packed slice still passes)
        v22c_unpacked = HDR + (
            "module demo;\n"
            "localparam int RD_ADDR = 2;\n"
            "logic [7:0] mem [0:15];\n"
            "logic [7:0] mem_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    mem_d <= mem[RD_ADDR];\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22c", v22c_unpacked)["findings"]), 1)

        # P2-1: single-bit req_d <= i_req reported solely by V22c (no duplicate in V22)
        v22_dedup = HDR + (
            "module demo;\n"
            "logic req_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    req_d <= i_req;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V22", v22_dedup)["findings"], [])
        self.assertEqual(len(self._inspect("V22c", v22_dedup)["findings"]), 1)

        # P1-11: V32a logical inversion !i_clk, conditional gating, no-begin comb, and unconditional passthrough
        v32a_cases = HDR + (
            "module demo;\n"
            "assign inv_clk = !i_clk;\n"
            "always_comb begin\n"
            "    if (i_en) gate_clk = i_clk;\n"
            "    else      gate_clk = 1'b0;\n"
            "end\n"
            "always_comb if (i_en) nb_clk = i_clk & i_en;\n"
            "always_comb pass_clk = i_clk;\n"
            "endmodule\n"
        )
        v32a_res = self._inspect("V32a", v32a_cases)["findings"]
        self.assertEqual(len(v32a_res), 3, v32a_res)

        # P1-6 & P2-5: R40b instance arrays (plain & parameterized) and macro instantiations
        r40b_ext_bad = HDR + (
            "module demo;\n"
            "my_mod buf_inst [3:0] (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "my_mod #(.W(8)) bad_arr [1:0] (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "`MY_MOD bad_macro (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40b", r40b_ext_bad)["findings"]), 3)

        r40b_ext_good = HDR + (
            "module demo;\n"
            "my_mod u_buf [3:0] (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "`MY_MOD u_good (\n"
            "    .i_clk ( i_clk )\n"
            ");\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40b", r40b_ext_good)["findings"], [])

        # P1-7 & P3-3: R40c implicit generate, generate case, inline generate for; R17 missing label
        r40c_ext_bad = HDR + (
            "module demo;\n"
            "for (genvar i = 0; i < 2; i = i + 1) begin : gen_lane\n"
            "    assign y[i] = a[i];\n"
            "end\n"
            "if (EN) begin : gen_a\n"
            "    assign z = b;\n"
            "end\n"
            "generate\n"
            "    case (W)\n"
            "        1: begin : gen_one\n"
            "            assign c = d;\n"
            "        end\n"
            "    endcase\n"
            "endgenerate\n"
            "generate for (genvar j = 0; j < 2; j = j + 1) begin : gen_inline\n"
            "    assign e[j] = f[j];\n"
            "end\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40c", r40c_ext_bad)["findings"]), 4)

        r40c_ext_good = HDR + (
            "module demo;\n"
            "for (genvar i = 0; i < 2; i = i + 1) begin : g_lane\n"
            "    always_ff @( posedge i_clk ) begin : p_blk\n"
            "        q[i] <= a[i];\n"
            "    end\n"
            "end\n"
            "generate\n"
            "    case (W)\n"
            "        1: begin : g_one\n"
            "            assign c = d;\n"
            "        end\n"
            "    endcase\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", r40c_ext_good)["findings"], [])

        r17_ext_bad = HDR + (
            "module demo;\n"
            "for (genvar i = 0; i < 2; i = i + 1) begin\n"
            "    assign y[i] = a[i];\n"
            "end\n"
            "generate\n"
            "    case (W)\n"
            "        1: begin\n"
            "            assign c = d;\n"
            "        end\n"
            "    endcase\n"
            "endgenerate\n"
            "assert property (@( posedge i_clk ) req |-> ack)\n"
            "    else begin\n"
            "        $error(\"bad\");\n"
            "    end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R17", r17_ext_bad)["findings"]), 2)

        # P1-8, P2-3, P2-4: R40d comma-separated, multiline, inline ANSI, attributed, scoped vio_*
        r40d_ext_bad = HDR + (
            "module demo #(parameter int A = 1, bad_b = 2)(input logic i_clk);\n"
            "parameter int C = 1, bad_d = 2;\n"
            "localparam logic [7:0] bad_const\n"
            "    = 8'd1;\n"
            "(* keep = \"true\" *) parameter int bad_attr = 1;\n"
            "localparam logic vio_bad = 1'b0;\n"
            "endmodule\n"
        )
        r40d_hits = self._inspect("R40d", r40d_ext_bad)["findings"]
        self.assertEqual(len(r40d_hits), 5, r40d_hits)

        r40d_board_ok = HDR + (
            "module demo;\n"
            "localparam logic vio_ok = 1'b0;\n"
            "localparam logic ila_ok = 1'b0;\n"
            "endmodule\n"
        )
        self.assertEqual(
            self._inspect("R40d", r40d_board_ok, filename=str(Path.cwd() / "rtl" / "board" / "top.sv"))["findings"],
            [],
        )

    def test_dsh_review_2026_12_25_regressions(self):
        # P1-1: R40b must NOT flag interface modport / checker / primitive / covergroup declarations
        r40b_modport_ok = HDR + (
            "interface my_if;\n"
            "    logic i_clk;\n"
            "    logic o_data;\n"
            "    modport master (\n"
            "        input  i_clk,\n"
            "        output o_data\n"
            "    );\n"
            "    modport slave (input i_clk, output o_data);\n"
            "endinterface\n"
        )
        self.assertEqual(self._inspect("R40b", r40b_modport_ok)["findings"], [])

        # P2-12: R40b catches comma-separated multi-instances and named gate primitives (skips unnamed)
        r40b_multi_and_gate = HDR + (
            "module demo;\n"
            "my_mod u_good (.i_clk(i_clk)), bad_inst (.i_clk(i_clk));\n"
            "and bad_and (y0, a, b);\n"
            "and u_and (y1, a, b);\n"
            "buf (y2, a);\n"
            "endmodule\n"
        )
        r40b_hits = self._inspect("R40b", r40b_multi_and_gate)["findings"]
        self.assertEqual(len(r40b_hits), 2, r40b_hits)

        # P2-2: multi-statement assert property else action block with inner if/begin must NOT trigger R40c/R17
        assert_multi_stmt = HDR + (
            "module demo;\n"
            "ap: assert property (@( posedge i_clk ) req |-> ack)\n"
            "    else begin\n"
            "        $error(\"bad\");\n"
            "        if (i_en) begin : p_err\n"
            "            $display(\"x\");\n"
            "        end\n"
            "        if (i_en) begin\n"
            "            $display(\"y\");\n"
            "        end\n"
            "    end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", assert_multi_stmt)["findings"], [])
        self.assertEqual(self._inspect("R17", assert_multi_stmt)["findings"], [])

        # P2-3: multiline always_ff header (@ on next line) must NOT truncate before inner if/begin
        multiline_always = HDR + (
            "module demo;\n"
            "always_ff\n"
            "@( posedge i_clk )\n"
            "begin : p_main\n"
            "    q <= d;\n"
            "    if (i_en) begin : p_blk\n"
            "        r <= q;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", multiline_always)["findings"], [])
        self.assertEqual(self._inspect("R17", multiline_always)["findings"], [])

        # P3-13 & P3-14: else + newline + begin triggers R40c/R17; bare generate if without begin triggers R17
        gen_edge = HDR + (
            "module demo;\n"
            "if (EN) begin : g_a\n"
            "    assign y = a;\n"
            "end else\n"
            "begin : bad_b\n"
            "    assign y = b;\n"
            "end\n"
            "if (EN2) assign z = c;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40c", gen_edge)["findings"]), 1)
        self.assertEqual(len(self._inspect("R17", gen_edge)["findings"]), 1)

        # P2-4: sync reset after local block declaration in V35a & V35c
        v35_local_decl = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n) q0 <= 1'b0;\n"
            "    else          q0 <= i_d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    logic tmp;\n"
            "    if (i_rst_n) q1 <= 1'b0;\n"
            "    else         q1 <= i_d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35a", v35_local_decl)["findings"]), 1)
        self.assertEqual(len(self._inspect("V35c", v35_local_decl)["findings"]), 1)

        # P2-5: reset names containing clk segment (sys_clk_rst_n / i_clk_rst_n) must NOT be skipped
        v35_clk_rst = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge sys_clk_rst_n ) begin\n"
            "    if (sys_clk_rst_n) q0 <= 1'b0;\n"
            "    else               q0 <= i_d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!sys_clk_rst_n) q1 <= 1'b0;\n"
            "    else                q1 <= i_d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35a", v35_clk_rst)["findings"]), 1)
        self.assertEqual(len(self._inspect("V35c", v35_clk_rst)["findings"]), 1)

        # P2-6 & P3-15: nrst / i_rst_ni low-active alignment, plus else-if reset polarity check
        v35c_nrst_ok = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge nrst ) begin\n"
            "    if (!nrst) q0 <= 1'b0;\n"
            "    else       q0 <= d;\n"
            "end\n"
            "always_ff @( posedge i_clk or negedge i_rst_ni ) begin\n"
            "    if (!i_rst_ni) q1 <= 1'b0;\n"
            "    else           q1 <= d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35c", v35c_nrst_ok)["findings"], [])

        v35c_elif_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_en) q <= d;\n"
            "    else if (i_rst_n) q <= 1'b0;\n"
            "    else q <= q;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_elif_bad)["findings"]), 1)

        # P2-7: no-begin always_comb if (...) triggers V22b/V22c multi-driver
        v22_comb_if_multi = HDR + (
            "module demo;\n"
            "logic req_r;\n"
            "logic [7:0] data_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    req_r <= i_req;\n"
            "    data_d <= i_data;\n"
            "end\n"
            "always_comb if (i_en) req_r = i_en;\n"
            "always_comb if (i_en) data_d = 8'd0;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22b", v22_comb_if_multi)["findings"]), 1)
        self.assertEqual(len(self._inspect("V22c", v22_comb_if_multi)["findings"]), 1)

        # P2-8, P2-9, P3-18: R40d unrelated ifdef/else must NOT exempt vio_*; attributed enum item; board enum vio_*
        r40d_review = HDR + (
            "module demo;\n"
            "`ifdef FOO\n"
            "localparam int OK_A = 1;\n"
            "`else\n"
            "localparam logic vio_bad = 1'b0;\n"
            "`endif\n"
            "typedef enum logic [1:0] {\n"
            "    (* keep = \"true\" *) ST_IDLE = 2'd0,\n"
            "    ST_RUN = 2'd1\n"
            "} state_t;\n"
            "endmodule\n"
        )
        r40d_rev_hits = self._inspect("R40d", r40d_review)["findings"]
        self.assertEqual(len(r40d_rev_hits), 1, r40d_rev_hits)
        self.assertIn("vio_bad", r40d_rev_hits[0]["reason"])

        r40d_board_enum = HDR + (
            "module demo;\n"
            "typedef enum logic [1:0] {\n"
            "    vio_idle = 2'd0,\n"
            "    VIO_RUN  = 2'd1\n"
            "} state_t;\n"
            "endmodule\n"
        )
        self.assertEqual(
            self._inspect("R40d", r40d_board_enum, filename=str(Path.cwd() / "rtl" / "board" / "top.sv"))["findings"],
            [],
        )

        # P2-10, P2-11, P3-16: V32a != not inversion, unconditional passthrough after unrelated if, single hit on op+else
        v32a_review = HDR + (
            "module demo;\n"
            "assign clk_active = (state != IDLE);\n"
            "always_comb begin\n"
            "    if (i_en) x = i_a;\n"
            "    clk_out = i_clk;\n"
            "end\n"
            "always_comb begin\n"
            "    if (i_en) gate_clk = i_clk & i_en;\n"
            "    else      gate_clk = 1'b0;\n"
            "end\n"
            "always_comb begin\n"
            "    mux_clk = 1'b0;\n"
            "    if (i_en) mux_clk = i_clk;\n"
            "end\n"
            "endmodule\n"
        )
        v32a_rev_hits = self._inspect("V32a", v32a_review)["findings"]
        self.assertEqual(len(v32a_rev_hits), 2, v32a_rev_hits)
        self.assertEqual(v32a_rev_hits[1]["start"]["line"], 14)

    def test_dsh_review_round2_regressions(self):
        import time

        # P1-1: writes() must NOT suffer exponential backtracking on repeated `else if (...)` prefixes
        redos_line = "    " + ("else if (a) " * 30) + "$display(\"ok\");\n"
        redos_code = HDR + f"module demo;\nalways_comb begin\n{redos_line}end\nendmodule\n"
        t0 = time.monotonic()
        self._inspect("V22b", redos_code)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.5, f"writes() backtracking regression: {elapsed:.3f}s")

        # P1-2: ifdef inside an earlier always_comb must NOT silence downstream implicit generate R40c/R17
        ifdef_then_gen = HDR + (
            "module demo;\n"
            "always_comb begin\n"
            "`ifdef FOO\n"
            "    y = a;\n"
            "`else\n"
            "    y = b;\n"
            "`endif\n"
            "end\n"
            "for (genvar i = 0; i < 2; i = i + 1) begin : gen_lane\n"
            "    assign z[i] = d[i];\n"
            "end\n"
            "if (EN) begin\n"
            "    assign w = e;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40c", ifdef_then_gen)["findings"]), 1)
        self.assertEqual(len(self._inspect("R17", ifdef_then_gen)["findings"]), 1)

        # P2-1: *resetn / *reset_n stem must be recognized by V35a & V35c
        resetn_code = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_reset_n ) begin\n"
            "    if (i_reset_n) q0 <= 1'b0;\n"
            "    else           q0 <= d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_reset_n) q1 <= 1'b0;\n"
            "    else            q1 <= d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35a", resetn_code)["findings"]), 1)
        self.assertEqual(len(self._inspect("V35c", resetn_code)["findings"]), 1)

        # P2-2: R40b catches inline-attributed and single-line-generate instantiations
        r40b_prefixed = HDR + (
            "module demo;\n"
            "(* keep = \"true\" *) my_mod inst3 (.i_clk(i_clk));\n"
            "if (EN) my_mod bad_inst (.i_clk(i_clk));\n"
            "(* keep = \"true\" *) my_mod u_ok (.i_clk(i_clk));\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40b", r40b_prefixed)["findings"]), 2)

        # P3-1: comma-chained parameterized instantiation must NOT duplicate R07 findings on param panel
        r07_chain = HDR + (
            "module demo;\n"
            "my_mod #(\n"
            "    .W ( 8 )\n"
            ") u0_a (\n"
            "    .a ( b )\n"
            "), u1_b (\n"
            "    .a ( b )\n"
            ");\n"
            "endmodule\n"
        )
        r07_findings = self._inspect("R07", r07_chain)["findings"]
        r07_keys = [(f["start"]["line"], f["start"]["column"], f["reason"]) for f in r07_findings]
        self.assertEqual(len(r07_keys), len(set(r07_keys)), f"Duplicate R07 findings: {r07_keys}")

        # P3-2: V35c catches Yoda comparisons `1'b1 == i_rst_n` / `1'b0 == i_rst` and passes `1'b0 == i_rst_n`
        v35c_yoda_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (1'b1 == i_rst_n) q0 <= 1'b0;\n"
            "    else                 q0 <= d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (1'b0 == i_rst) q1 <= 1'b0;\n"
            "    else               q1 <= d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_yoda_bad)["findings"]), 2)

        v35c_yoda_ok = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (1'b0 == i_rst_n) q0 <= 1'b0;\n"
            "    else                 q0 <= d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35c", v35c_yoda_ok)["findings"], [])

        # P3-3: covergroup ... endgroup must be excluded by generate_branches()
        covergroup_code = HDR + (
            "module demo;\n"
            "covergroup cg @( posedge i_clk );\n"
            "    if (x) begin : not_gen\n"
            "        cp: coverpoint y;\n"
            "    end\n"
            "endgroup\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", covergroup_code)["findings"], [])
        self.assertEqual(self._inspect("R17", covergroup_code)["findings"], [])

    def test_dsh_review_round3_regressions(self):
        # P1: layout.py must stay Python 3.10 regex compatible (no 3.11+ `(?>` or `*+` / `++`)
        layout_src = (CHECK_DIR / "fpga_rtl_format_common/layout.py").read_text(encoding="utf-8")
        self.assertNotIn("(?>", layout_src)
        self.assertNotIn("*+", layout_src)

        # P2-1: inline-attributed always_ff inside generate must NOT cause R40c/R17 false positives
        attr_always = HDR + (
            "module demo;\n"
            "generate\n"
            "    if (EN) begin : g_a\n"
            "        (* keep = \"true\" *) always_ff @( posedge i_clk ) begin\n"
            "            if (i_en) begin : p_x\n"
            "                q <= d;\n"
            "            end\n"
            "            if (i_en) begin\n"
            "                r <= d;\n"
            "            end\n"
            "        end\n"
            "    end\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", attr_always)["findings"], [])
        self.assertEqual(self._inspect("R17", attr_always)["findings"], [])

        # P2-2: V35c both-const sync reset downgrades to non-blocking review (not serious warning)
        v35c_both_const = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_rst_n) state <= ST_RUN;\n"
            "    else         state <= ST_IDLE;\n"
            "end\n"
            "endmodule\n"
        )
        bc_hits = self._inspect("V35c", v35c_both_const)["findings"]
        self.assertEqual(len(bc_hits), 1, bc_hits)
        self.assertEqual(bc_hits[0]["status"], "review")
        self.assertIsNone(bc_hits[0]["warning_level"])

        # P2-3: bare generate case item without begin triggers R17
        gen_case_bare = HDR + (
            "module demo;\n"
            "generate\n"
            "    case (W)\n"
            "        1: assign y = a;\n"
            "        2: begin\n"
            "            assign y = b;\n"
            "        end\n"
            "    endcase\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R17", gen_case_bare)["findings"]), 2)

        # P3-1: writes() covers `unique if` / `priority if` prefixes
        unique_if_write = HDR + (
            "module demo;\n"
            "logic [7:0] cnt_r;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    unique if (i_en) cnt_r <= cnt_r + 8'd1;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22b", unique_if_write)["findings"]), 1)

        # P3-3: initial begin inside explicit generate does NOT trigger R17 unresolved
        gen_init = HDR + (
            "module demo;\n"
            "generate\n"
            "    if (1) begin : g_a\n"
            "        initial begin\n"
            "            if (x) q = 1'b1;\n"
            "        end\n"
            "    end\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R17", gen_init)["findings"], [])

    def test_dsh_review_round4_regressions(self):
        import time

        # P1: V35c must recognize low-active reset with trailing qualifier (_sync/_i/_d/_2)
        v35c_sync_ok = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge rst_n_sync ) begin\n"
            "    if (!rst_n_sync) q0 <= 1'b0;\n"
            "    else             q0 <= d;\n"
            "end\n"
            "always_ff @( posedge i_clk or negedge i_rst_n_i ) begin\n"
            "    if (!i_rst_n_i) q1 <= 1'b0;\n"
            "    else            q1 <= d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35c", v35c_sync_ok)["findings"], [])

        # P2-2: deterministic attribute prefix regexes must NOT suffer exponential ReDoS (n=30 < 0.5s)
        attr_redos = HDR + "module demo;\n" + ("(*a*)" * 30) + "\nendmodule\n"
        t0 = time.monotonic()
        for rid in ("R40b", "R40d", "V22b", "V32a", "V35a", "V35c"):
            self._inspect(rid, attr_redos)
        elapsed = time.monotonic() - t0
        self.assertLess(elapsed, 0.5, f"Attribute prefix ReDoS regression: {elapsed:.3f}s")

        # P2-3: attributed or virtual function/task must be excluded from generate_branches (R40c/R17)
        attr_func = HDR + (
            "module demo;\n"
            "(* keep = \"true\" *) function automatic logic f(input logic a);\n"
            "    if (a) begin : p_x\n"
            "        return 1'b1;\n"
            "    end\n"
            "    if (a) begin\n"
            "        return 1'b0;\n"
            "    end\n"
            "    return 1'b0;\n"
            "endfunction\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", attr_func)["findings"], [])
        self.assertEqual(self._inspect("R17", attr_func)["findings"], [])

        # P2-4: package-qualified or custom typedef local declarations before sync reset in V35a & V35c
        pkg_local_decl = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n) q0 <= 1'b0;\n"
            "    else          q0 <= d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    my_pkg::state_t tmp;\n"
            "    state_e s_tmp;\n"
            "    if (i_rst_n) q1 <= 1'b0;\n"
            "    else         q1 <= d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35a", pkg_local_decl)["findings"]), 1)
        self.assertEqual(len(self._inspect("V35c", pkg_local_decl)["findings"]), 1)

        # P2-5: attributed bare `always @(posedge i_clk)` must stay clocked in V22b/V22
        attr_always_bare = HDR + (
            "module demo;\n"
            "logic req_r;\n"
            "(* keep = \"true\" *) always @( posedge i_clk ) begin\n"
            "    req_r <= i_req;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V22b", attr_always_bare)["findings"], [])

        # P2-6 & P2-7: R17 skips legal null `default: ;` and catches multiline bare case item
        gen_case_null_and_nl = HDR + (
            "module demo;\n"
            "generate\n"
            "    case (W)\n"
            "        1:\n"
            "            assign y = a;\n"
            "        2: begin : g_two\n"
            "            assign y = b;\n"
            "        end\n"
            "        default: ;\n"
            "    endcase\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R17", gen_case_null_and_nl)["findings"]), 1)

        # P3-8: V32a catches conditional clock gating inside for loop
        v32a_loop = HDR + (
            "module demo;\n"
            "always_comb begin\n"
            "    for (int i = 0; i < 4; i = i + 1) begin\n"
            "        if (i_en) gate_clk = i_clk;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V32a", v32a_loop)["findings"]), 1)

        # P3-11: V22c suggests `_rr` for single-bit `_stage2_d`
        v22c_s2 = HDR + (
            "module demo;\n"
            "logic req_stage2_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    req_stage2_d <= req_d;\n"
            "end\n"
            "endmodule\n"
        )
        s2_hits = self._inspect("V22c", v22c_s2)["findings"]
        self.assertEqual(len(s2_hits), 1)
        self.assertIn("_rr", s2_hits[0]["reason"])

    def test_final_audit_p1_regressions(self):
        import time

        # P1-1: compact single-line begin/end, begin : label, case, multi-assign, nested-paren if
        compact_cases = [
            ("inline_if_begin", "logic [7:0] cnt_r;\nalways_ff @( posedge i_clk ) if (i_en) begin cnt_r <= cnt_r + 8'd1; end\n", 1),
            ("inline_begin_lbl", "logic [7:0] cnt_r;\nalways_ff @( posedge i_clk ) begin : p_main cnt_r <= cnt_r + 8'd1; end\n", 1),
            ("inline_case", "logic x_r;\nalways_comb case (sel) 2'd0: x_r = 1'b1; default: x_r = 1'b0; endcase\n", 1),
            ("multi_assign", "logic [7:0] cnt_r;\nlogic x_r;\nalways_ff @( posedge i_clk ) begin cnt_r <= cnt_r + 8'd1; x_r <= a; end\n", 2),
            ("nested_paren_if", "logic [7:0] cnt_r;\nalways_ff @( posedge i_clk ) if (foo(i_en)) cnt_r <= cnt_r + 8'd1;\n", 1),
        ]
        for label, body, expect in compact_cases:
            with self.subTest(compact=label):
                hits = self._inspect("V22b", HDR + f"module demo;\n{body}endmodule\n")["findings"]
                self.assertEqual(len(hits), expect, f"V22b {label}: {hits}")

        # P1-2: comma-separated 2nd unpacked array & ANSI port unpacked array
        comma_arr = HDR + (
            "module demo;\n"
            "localparam int RD_ADDR = 1;\n"
            "logic [7:0] mem [0:15], mem2 [0:3];\n"
            "logic [7:0] mem2_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    mem2_d <= mem2[RD_ADDR];\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22c", comma_arr)["findings"]), 1)

        ansi_arr = HDR + (
            "module m(input logic i_clk, input logic [7:0] mem [0:15], input logic [3:0] addr, output logic [7:0] o_q);\n"
            "localparam int RD_ADDR = 1;\n"
            "logic [7:0] mem_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    mem_d <= mem[RD_ADDR];\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V22c", ansi_arr)["findings"]), 1)

        # P1-3: attribute-prefixed generate if/for/case (named bad/good, unnamed, plus ReDoS check)
        attr_gen_bad = HDR + (
            "module m #(parameter int W = 1)(input logic a, output logic y);\n"
            "generate\n"
            "    (* keep = \"true\" *) if (W == 1) begin : gen_a\n"
            "        assign y = a;\n"
            "    end\n"
            "    (* keep = \"true\" *) for (genvar i = 0; i < 2; i = i + 1) begin : gen_i\n"
            "        assign z[i] = a;\n"
            "    end\n"
            "    (* keep = \"true\" *) case (W)\n"
            "        1: begin : gen_c\n"
            "            assign c = a;\n"
            "        end\n"
            "    endcase\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R40c", attr_gen_bad)["findings"]), 3)
        self.assertEqual(self._inspect("R17", attr_gen_bad)["findings"], [])

        attr_gen_unnamed = HDR + (
            "module m #(parameter int W = 1)(input logic a, output logic y);\n"
            "generate\n"
            "    (* keep = \"true\" *) if (W == 1) begin\n"
            "        assign y = a;\n"
            "    end\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("R17", attr_gen_unnamed)["findings"]), 1)

        attr_gen_good = HDR + (
            "module m #(parameter int W = 1)(input logic a, output logic y);\n"
            "generate\n"
            "    (* keep = \"true\" *) if (W == 1) begin : g_a\n"
            "        assign y = a;\n"
            "    end\n"
            "endgenerate\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R40c", attr_gen_good)["findings"], [])
        self.assertEqual(self._inspect("R17", attr_gen_good)["findings"], [])

        t0 = time.monotonic()
        attr_redos = HDR + "module demo;\n" + ("(*a*)" * 30) + "\nendmodule\n"
        self._inspect("R40c", attr_redos)
        self._inspect("R17", attr_redos)
        self.assertLess(time.monotonic() - t0, 0.5)

        # P2-1: V35c both-const matching polarity passes; mismatched polarity yields review
        v35c_bc_match = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) o_q0 <= 1'b0;\n"
            "    else          o_q0 <= 1'b1;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_rst) o_q1 <= 1'b0;\n"
            "    else       o_q1 <= 1'b1;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35c", v35c_bc_match)["findings"], [])

        # Consecutive local declarations inside always_ff must all be tracked as local (no R16/V9 FP)
        consec_locals = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_en) begin\n"
            "        logic [31:0] cb_u;\n"
            "        logic [31:0] cb_y;\n"
            "        cb_u = a;\n"
            "        cb_y = b;\n"
            "        o_q <= cb_u + cb_y;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R16", consec_locals)["findings"], [])
        self.assertEqual(self._inspect("V9", consec_locals)["findings"], [])

        # P3-2: V34 literal width casts (`8'(0)`, `8'(1)`, `8'(5)`) checked and fixed by V34 fixer
        v34_lit = HDR + (
            "module demo;\n"
            "assign a = 8'(0);\n"
            "assign b = 8'(1);\n"
            "assign c = 8'(5);\n"
            "assign d = 8'd5;\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V34", v34_lit)["findings"]), 3)
        fixed_lit = self.fixers["V34"].fix(v34_lit.encode("utf-8"), ".sv").decode("utf-8")
        self.assertIn("8'(1'b0)", fixed_lit)
        self.assertIn("8'(1'b1)", fixed_lit)
        self.assertIn("8'('d5)", fixed_lit)
        self.assertEqual(self._inspect("V34", fixed_lit)["findings"], [])

        # P3-3: V35c compound reset conditions (`&&`/`||`) on constant reset branches
        v35c_comp_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (i_rst_n && i_en) o_q0 <= 1'b0;\n"
            "    else                 o_q0 <= i_d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_rst_n || i_clr) o_q1 <= 1'b0;\n"
            "    else                  o_q1 <= i_d;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(len(self._inspect("V35c", v35c_comp_bad)["findings"]), 2)

        v35c_comp_ok = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk or negedge i_rst_n ) begin\n"
            "    if (!i_rst_n && i_en) o_q0 <= 1'b0;\n"
            "    else                  o_q0 <= i_d;\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_rst_n && i_en) o_q1 <= i_d;\n"
            "    else                 o_q1 <= 1'b0;\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V35c", v35c_comp_ok)["findings"], [])

    def test_strict_tightening_v22_r09_r16_r59_and_package_indent(self):
        # 1) V22b/V22c custom *_t types, struct member writes, unpacked arrays, and serious cross-stem
        v22b_custom_bad = HDR + (
            "module demo;\n"
            "sl_pkg::sl_cfg_all_t cfg_reg_r;\n"
            "sl_pkg::sl_cfg_s2_t  in_cfg_s2_r;\n"
            "logic [11:0] pm_r [0:3];\n"
            "logic foo_r;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    cfg_reg_r.img_w <= 16'd2448;\n"
            "    in_cfg_s2_r     <= i_cfg_s2;\n"
            "    pm_r[0]         <= new_pm_c[0];\n"
            "    foo_r           <= bar_en;\n"
            "end\n"
            "endmodule\n"
        )
        res_b = self._inspect("V22b", v22b_custom_bad)
        self.assertEqual(len(res_b["findings"]), 4, res_b)
        self.assertTrue(all(f["warning_level"] == "serious" for f in res_b["findings"]), res_b)

        v22c_custom = HDR + (
            "module demo;\n"
            "sl_pkg::sl_cfg_s2_t in_cfg_s2_d;\n"
            "logic [7:0] other_d;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    in_cfg_s2_d <= i_cfg_s2;\n"
            "    other_d     <= i_src;\n"
            "end\n"
            "endmodule\n"
        )
        res_c = self._inspect("V22c", v22c_custom)
        self.assertEqual(len(res_c["findings"]), 1, res_c)
        self.assertEqual(res_c["findings"][0]["warning_level"], "serious")
        self.assertIn("other_d", res_c["findings"][0]["reason"])

        # 2) V22 bans legacy _reg / _reg0 suffixes on clocked registers
        v22_reg = HDR + (
            "module demo;\n"
            "logic [7:0] cfg_reg;\n"
            "logic [7:0] data_reg0;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    cfg_reg   <= i_cfg;\n"
            "    data_reg0 <= i_data;\n"
            "end\n"
            "endmodule\n"
        )
        res_v22 = self._inspect("V22", v22_reg)
        self.assertEqual(len(res_v22["findings"]), 2, res_v22)
        self.assertTrue(all(f["warning_level"] == "serious" for f in res_v22["findings"]), res_v22)

        # 3) R09 positional and .port shorthand are serious
        r09_bad = HDR + (
            "module demo;\n"
            "sub u_pos (i_clk, i_d);\n"
            "sub u_short (\n"
            "    .i_clk,\n"
            "    .i_d ( i_d )\n"
            ");\n"
            "endmodule\n"
        )
        res_r09 = self._inspect("R09", r09_bad)
        self.assertEqual(len(res_r09["findings"]), 3, res_r09)
        self.assertTrue(all(f["warning_level"] == "serious" for f in res_r09["findings"]), res_r09)

        # 4) R16 always_ff blocking '=' on non-local register is serious; for-loop var & local var pass
        r16_bad = HDR + (
            "module demo;\n"
            "logic q;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    q = i_d;\n"
            "end\n"
            "endmodule\n"
        )
        res_r16 = self._inspect("R16", r16_bad)
        self.assertEqual(len(res_r16["findings"]), 1, res_r16)
        self.assertEqual(res_r16["findings"][0]["warning_level"], "serious")

        r16_for_ok = HDR + (
            "module demo;\n"
            "logic [3:0] q;\n"
            "integer k;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    for (k = 0; k < 4; k = k + 1) begin\n"
            "        logic tmp;\n"
            "        tmp = i_d[k];\n"
            "        q[k] <= tmp;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("R16", r16_for_ok)["findings"], [])

        # 5) R59 strict 4-space grid (off-grid col 23 fails; fixer snaps to 4-space grid)
        r59_offgrid = HDR + (
            "module demo;\n"
            "assign y_long_signal = a_sig\n"
            "                      && b_sig;\n"
            "endmodule\n"
        )
        res_r59 = self._inspect("R59", r59_offgrid)
        self.assertTrue(res_r59["findings"], res_r59)
        fixed_r59 = self.fixers["R59"].fix(r59_offgrid.encode("utf-8"), ".sv").decode("utf-8")
        self.assertEqual(self._inspect("R59", fixed_r59)["findings"], [])

        # 6) R05 strict 4-space package indentation
        pkg_zero_indent = HDR + (
            "package demo_pkg;\n"
            "typedef logic [7:0] byte_t;\n"
            "endpackage\n"
        )
        self.assertTrue(self._inspect("R05", pkg_zero_indent)["findings"])

        pkg_four_indent = HDR + (
            "package demo_pkg;\n"
            "    typedef logic [7:0] byte_t;\n"
            "endpackage\n"
        )
        self.assertEqual(self._inspect("R05", pkg_four_indent)["findings"], [])

        # 7) Relaxed V9: same reset strategy or no-reset data block passes; mixed reset/non-reset fails
        v9_same_reset_ok = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) begin\n"
            "        vld  <= 1'b0;\n"
            "        last <= 1'b0;\n"
            "    end else if (en) begin\n"
            "        vld  <= i_vld;\n"
            "        last <= i_last;\n"
            "    end\n"
            "end\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (en) begin\n"
            "        data_buf <= i_data;\n"
            "        keep_buf <= i_keep;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        self.assertEqual(self._inspect("V9", v9_same_reset_ok)["findings"], [])

        v9_mixed_reset_bad = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (!i_rst_n) begin\n"
            "        vld <= 1'b0;\n"
            "    end else if (en) begin\n"
            "        vld      <= i_vld;\n"
            "        data_buf <= i_data;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        res_v9 = self._inspect("V9", v9_mixed_reset_bad)
        self.assertEqual(len(res_v9["findings"]), 1, res_v9)
        self.assertEqual(res_v9["findings"][0]["warning_level"], "serious")
        self.assertIn("data_buf", res_v9["findings"][0]["reason"])

        # 8) V9 inverted reset polarity (if (i_rst_n) active else reset) still catches mixed reset/non-reset
        v9_inverted_mixed = HDR + (
            "module demo;\n"
            "always_ff @( posedge i_clk ) begin\n"
            "    if (i_rst_n) begin\n"
            "        vld      <= i_vld;\n"
            "        data_buf <= i_data;\n"
            "    end else begin\n"
            "        vld <= 1'b0;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        res_v9_inv = self._inspect("V9", v9_inverted_mixed)
        self.assertEqual(len(res_v9_inv["findings"]), 1, res_v9_inv)
        self.assertIn("data_buf", res_v9_inv["findings"][0]["reason"])

        # 9) 6 new mechanical fixers: R41 (incl. multi-space collapse), R43, R44, R46, R60, N6 (28 fixers total)
        self.assertEqual(len(self.fixers), 28)
        fixer_cases = [
            ("R41", HDR + "module demo;\nassign y = fn(a ,b);\nendmodule\n"),
            ("R43", HDR + "module demo;\nassign y = pkg :: val + st . fld;\nendmodule\n"),
            ("R44", HDR + "module demo;\nassign y = 8 ' (1'b1) + W' (1'b0);\nendmodule\n"),
            ("R46", HDR + "module demo;\n(*ASYNC_REG = \"TRUE\"*)\nlogic [1:0] s;\nendmodule\n"),
            ("R60", HDR + "module demo;\nlocalparam int W = $clog2 (8);\nendmodule\n"),
            (
                "N6",
                HDR + (
                    "module demo;\n"
                    "//========================================//\n"
                    "//   Registers //\n"
                    "//========================================//\n"
                    "endmodule\n"
                ),
            ),
        ]
        for rid, bad_code in fixer_cases:
            with self.subTest(new_fixer=rid):
                self.assertTrue(self._inspect(rid, bad_code)["findings"], f"{rid} did not fire")
                fixed = self.fixers[rid].fix(bad_code.encode("utf-8"), ".sv").decode("utf-8")
                self.assertEqual(self._inspect(rid, fixed)["findings"], [], f"{rid} fix left findings: {fixed}")
        r41_multi = HDR + "module demo;\nassign y = fn(a,   b);\nendmodule\n"
        self.assertIn("fn(a, b)", self.fixers["R41"].fix(r41_multi.encode("utf-8"), ".sv").decode("utf-8"))

        # 10) fsk_wb.py gate one-shot CLI (--fix, anti-false-pass on 0 files, and AUTO_TIDY_RULES consistency)
        import json
        import subprocess
        from tempfile import TemporaryDirectory

        scripts_dir = str(ROOT / "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)
        import workbench_gate
        self.assertNotIn("R03", workbench_gate.AUTO_TIDY_RULES)
        self.assertNotIn("V34", workbench_gate.AUTO_TIDY_RULES)
        self.assertIn("R60", workbench_gate.AUTO_TIDY_RULES)

        cli = ROOT / "scripts/fsk_wb.py"
        tmpl = (ROOT / "assets/templates/rtl_register_template.sv").read_text(encoding="utf-8")
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "rtl_register_template.sv"
            dirty = tmpl.replace("assign o_data   =   data_d;", "assign o_data=data_d;   ")
            self.assertNotEqual(dirty, tmpl)
            p.write_text(dirty, encoding="utf-8", newline="\n")
            res = subprocess.run(
                [sys.executable, "-B", str(cli), "gate", "--fix", "--no-semantic", "--json", "--root", tmp, str(p)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)
            rep = json.loads(res.stdout)
            self.assertTrue(rep["passed"], rep)
            self.assertTrue(rep["tidy"]["applied"])
            self.assertEqual(rep["counts"]["total"], 0)

            # Anti-false-pass: file without Author : FSK -> checked_files=0 -> FAIL (exit 2)
            unowned = Path(tmp) / "unowned.sv"
            unowned.write_text("module unowned;\nendmodule\n", encoding="utf-8", newline="\n")
            res0 = subprocess.run(
                [sys.executable, "-B", str(cli), "gate", "--no-semantic", "--json", "--root", tmp, str(unowned)],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertEqual(res0.returncode, 2, res0.stdout + res0.stderr)
            rep0 = json.loads(res0.stdout)
            self.assertFalse(rep0["passed"], rep0)
            self.assertEqual(rep0["checked_files"], 0)
            self.assertTrue(rep0["gate_errors"])


if __name__ == "__main__":
    unittest.main()
