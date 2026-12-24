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
    RULE_GROUPS,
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
        self.assertEqual(len(self.rules), 137)
        self.assertEqual(len(CORE_RULES), 55)
        self.assertEqual(len(HABITS_RULES), 37)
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


if __name__ == "__main__":
    unittest.main()
