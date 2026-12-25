"""Unit and integration tests for the opt-in pyslang semantic lint engine (M01-M29)."""

from contextlib import redirect_stdout
from io import StringIO
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest import mock


ROOT = Path(__file__).resolve().parents[1]
PLUGIN = ROOT.parents[1]
SEMANTIC_DIR = ROOT / "tools/semantic_lint"
SEMANTIC = SEMANTIC_DIR / "semantic_lint.py"
CLI = PLUGIN / "scripts/fsk_wb.py"

if str(SEMANTIC_DIR) not in sys.path:
    sys.path.insert(0, str(SEMANTIC_DIR))


def run_semantic(root: Path, target: Path, *extra):
    proc = subprocess.run(
        [sys.executable, "-B", str(SEMANTIC), "--json", "--root", str(root), *map(str, extra), str(target)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )
    try:
        report = json.loads(proc.stdout)
    except ValueError:
        raise AssertionError(f"invalid JSON (exit={proc.returncode}): {proc.stdout[:800]} / {proc.stderr[:800]}")
    return proc.returncode, report


class SemanticLintTestBase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="semantic-lint-")
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name).resolve()

    def make_module(self, name, code, *, part="xc7a100tfgg484-2", top="top",
                    manifest_extra=None, extra_files=None, directory=None):
        base = self.base if directory is None else directory
        mod = base / name
        (mod / "rtl").mkdir(parents=True, exist_ok=True)
        manifest = {
            "kind": "module",
            "top": top,
            "part": part,
            "clocks": {"i_clk": "10"},
            "deps": [],
        }
        if manifest_extra:
            manifest.update(manifest_extra)
        (mod / ".fpga-workbench.json").write_text(
            json.dumps(manifest, ensure_ascii=False), encoding="utf-8"
        )
        (mod / "rtl" / f"{name}.sv").write_text(code, encoding="utf-8")
        for rel, text in (extra_files or {}).items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return mod

    def find_rule(self, report, rule_id):
        return [f for f in report["findings"] if f["rule_id"] == rule_id]

    def assert_rule_positive(self, code, rule_id, *, exit_code=1, part="xc7a100tfgg484-2", manifest_extra=None):
        mod = self.make_module(f"m_{rule_id.lower()}_{part[:6]}", code, part=part, manifest_extra=manifest_extra)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, exit_code, report)
        hits = self.find_rule(report, rule_id)
        self.assertTrue(hits, f"{rule_id} not found: {report['findings']}")
        self.assertTrue(any(h["warning_level"] == "serious" for h in hits), hits)
        return mod, report, hits

    def assert_rule_negative(self, code, rule_id, *, part="xc7a100tfgg484-2", manifest_extra=None):
        mod = self.make_module(f"n_{rule_id.lower()}_{part[:6]}", code, part=part, manifest_extra=manifest_extra)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertFalse(self.find_rule(report, rule_id), report["findings"])
        return mod, report


class SemanticRuleM01M06Tests(SemanticLintTestBase):
    def test_m01_width_trunc_positive_and_negative(self):
        self.assert_rule_positive(
            """module top(input logic [7:0] i_d, output logic [3:0] o_q);
    assign o_q = i_d;
endmodule
""",
            "M01",
        )
        self.assert_rule_negative(
            """module top(input logic [7:0] i_d, output logic [3:0] o_q);
    assign o_q = i_d[3:0];
endmodule
""",
            "M01",
        )

    def test_m02_sign_conversion_positive_and_negative(self):
        self.assert_rule_positive(
            """module top(input logic [3:0] i_d, output logic signed [3:0] o_q);
    assign o_q = i_d;
endmodule
""",
            "M02",
        )
        self.assert_rule_negative(
            """module top(input logic signed [3:0] i_d, output logic signed [3:0] o_q);
    assign o_q = i_d;
endmodule
""",
            "M02",
        )

    def test_m03_port_width_positive_and_negative(self):
        self.assert_rule_positive(
            """module child(input logic [7:0] a, output logic [7:0] y);
    assign y = a;
endmodule
module top(input logic [3:0] i_a, output logic [7:0] o_y);
    child u0(.a(i_a), .y(o_y));
endmodule
""",
            "M03",
        )
        self.assert_rule_negative(
            """module child(input logic [3:0] a, output logic [3:0] y);
    assign y = a;
endmodule
module top(input logic [3:0] i_a, output logic [3:0] o_y);
    child u0(.a(i_a), .y(o_y));
endmodule
""",
            "M03",
        )

    def test_m04_flags_unconnected_input_and_v21_allows_empty_output(self):
        code = """module child(input logic a, input logic b, output logic y, output logic z);
    assign y = a & b;
    assign z = a;
endmodule
module top(input logic i_a, output logic o_y, output logic o_z);
    child u0(.a(i_a), .y(o_y), .z());
endmodule
"""
        mod = self.make_module("m04_case", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M04")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any("input port 'b'" in h["reason"] for h in hits), hits)
        self.assertFalse(any("output port 'z'" in h["reason"] for h in hits), hits)
        self.assertFalse(any("empty-output-connection" in h["reason"] for h in hits), hits)

    def test_m04_negative_all_inputs_connected(self):
        self.assert_rule_negative(
            """module child(input logic a, input logic b, output logic y, output logic z);
    assign y = a & b;
    assign z = a;
endmodule
module top(input logic i_a, input logic i_b, output logic o_y, output logic o_z);
    child u0(.a(i_a), .b(i_b), .y(o_y), .z());
endmodule
""",
            "M04",
        )

    def test_m05_parse_error_is_fail_and_non_waivable(self):
        code = """// WAIVE[M05]: 不接受解析错误豁免
module top(input logic i_a, output logic o_y)
    assign o_y = i_a;
endmodule
"""
        mod = self.make_module("m05_parse", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        self.assertEqual(report["status"], "fail", report)
        hits = self.find_rule(report, "M05")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["status"] == "warning" for h in hits), hits)

    def test_m05_negative_clean_module(self):
        self.assert_rule_negative(
            """module top(input logic i_a, output logic o_y);
    assign o_y = i_a;
endmodule
""",
            "M05",
        )

    def test_m06_logical_parentheses_and_seq_no_match(self):
        self.assert_rule_positive(
            """module top(input logic a, input logic b, input logic c, output logic y);
    assign y = a && b || c;
endmodule
""",
            "M06b",
        )
        mod = self.make_module(
            "m06_seq",
            """module top(input logic i_clk, input logic i_a, output logic o_y);
    sequence s_never;
        1'b0 ##1 1'b1;
    endsequence
    property p_never;
        @(posedge i_clk) s_never |-> i_a;
    endproperty
    assert property (p_never);
    assign o_y = i_a;
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        self.assertTrue(self.find_rule(report, "M06a"), report["findings"])
        self.assert_rule_negative(
            """module top(input logic a, input logic b, input logic c, output logic y);
    assign y = (a && b) || c;
endmodule
""",
            "M06b",
        )

    def test_v23_unique_case_default_does_not_trigger_rule(self):
        mod = self.make_module(
            "v23_case",
            """module top(input logic [1:0] i_sel, output logic o_y);
    always_comb begin
        unique case (i_sel)
            2'd0: o_y = 1'b0;
            2'd1: o_y = 1'b1;
            default: o_y = 1'b0;
        endcase
    end
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertFalse(report["findings"], report["findings"])

    def test_waiver_suppresses_m01_and_marks_status_waived(self):
        mod = self.make_module(
            "waive_m01",
            """module top(input logic [7:0] i_d, output logic [3:0] o_q);
    // WAIVE[M01]: 对齐上位协议位宽
    assign o_q = i_d;
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        hits = self.find_rule(report, "M01")
        self.assertEqual(len(hits), 1, report["findings"])
        self.assertEqual(hits[0]["status"], "waived", hits)
        self.assertEqual(report["summary"]["waived"], 1, report["summary"])


class SemanticRuleM07M14Tests(SemanticLintTestBase):
    def test_m07_reset_branch_memory_array_positive_and_negative(self):
        self.assert_rule_positive(
            """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] mem [0:3];
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) begin
            mem[0] <= '0;
            o_q <= '0;
        end else begin
            mem[0] <= i_d;
            o_q <= mem[0];
        end
    end
endmodule
""",
            "M07",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] mem [0:3];
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) begin
            o_q <= '0;
        end else begin
            mem[0] <= i_d;
            o_q <= mem[0];
        end
    end
endmodule
""",
            "M07",
        )

    def test_reset_condition_polarity_equality_and_logical_or_cover_m07_m08_m12(self):
        conditions = ("i_rst_n == 1'b0", "!i_rst_n || i_flush")
        for idx, cond in enumerate(conditions):
            with self.subTest(rule="M07", cond=cond):
                mod = self.make_module(
                    f"m07_polarity_{idx}",
                    f"""module top(input logic i_clk, input logic i_rst_n, input logic i_flush,
          input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] mem [0:3];
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if ({cond}) begin
            mem[0] <= '0;
            o_q <= '0;
        end else begin
            mem[0] <= i_d;
            o_q <= mem[0];
        end
    end
endmodule
""",
                )
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 1, report)
                self.assertTrue(self.find_rule(report, "M07"), report["findings"])
            with self.subTest(rule="M08", cond=cond):
                mod = self.make_module(
                    f"m08_polarity_{idx}",
                    f"""module top(input logic i_clk, input logic i_rst_n, input logic i_flush,
          input logic [7:0] i_a, input logic [7:0] i_b, output logic [15:0] o_y);
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if ({cond}) o_y <= '0;
        else o_y <= i_a * i_b;
    end
endmodule
""",
                )
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 1, report)
                self.assertTrue(self.find_rule(report, "M08"), report["findings"])
            with self.subTest(rule="M12", cond=cond):
                mod = self.make_module(
                    f"m12_polarity_{idx}",
                    "typedef enum logic [1:0] {S_IDLE=2'd0, S_RUN=2'd1, S_DONE=2'd2} state_t;\n"
                    f"""module top(input logic i_clk, input logic i_rst_n, input logic i_flush,
          input logic i_a, output logic o_y);
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if ({cond}) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_a) next_state = S_RUN;
            S_RUN: next_state = S_IDLE;
            default: next_state = S_IDLE;
        endcase
    end
    assign o_y = i_a;
endmodule
""",
                )
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 1, report)
                hits = self.find_rule(report, "M12")
                self.assertTrue(hits, report["findings"])
                self.assertTrue(any(h["warning_level"] == "serious" for h in hits), hits)

    def test_m07_skips_tiny_enum_control_table_but_flags_large_array(self):
        self.assert_rule_negative(
            """typedef enum logic [1:0] {S0=2'd0, S1=2'd1, S2=2'd2, S3=2'd3} entry_st_t;
module top(input logic i_clk, input logic i_rst, output logic o_y);
    entry_st_t st [0:3];
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) begin
            st[0] <= S0;
            st[1] <= S0;
            st[2] <= S0;
            st[3] <= S0;
            o_y <= 1'b0;
        end else begin
            st[0] <= S1;
            o_y <= 1'b1;
        end
    end
endmodule
""",
            "M07",
        )
        self.assert_rule_positive(
            """typedef enum logic [1:0] {S0=2'd0, S1=2'd1, S2=2'd2, S3=2'd3} entry_st_t;
module top(input logic i_clk, input logic i_rst, output logic o_y);
    entry_st_t st [0:31];
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) begin
            st[0] <= S0;
            o_y <= 1'b0;
        end else begin
            st[0] <= S1;
            o_y <= 1'b1;
        end
    end
endmodule
""",
            "M07",
        )
        # Tiny non-memory control/counter table (depth <= 8, <= 128 bits) is skipped;
        # larger data buffer array (48 bytes) is still flagged.
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst, output logic [15:0] o_y);
    logic [15:0] entry_age [0:3];
    always_ff @(posedge i_clk) begin
        if (i_rst) begin
            entry_age[0] <= 16'd0;
            entry_age[1] <= 16'd0;
        end else begin
            entry_age[0] <= entry_age[0] + 16'd1;
        end
    end
    assign o_y = entry_age[0];
endmodule
""",
            "M07",
        )
        self.assert_rule_positive(
            """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_d, output logic [7:0] o_y);
    logic [7:0] tx_buf [0:47];
    always_ff @(posedge i_clk) begin
        if (i_rst) begin
            tx_buf[0] <= 8'h00;
        end else begin
            tx_buf[0] <= i_d;
        end
    end
    assign o_y = tx_buf[0];
endmodule
""",
            "M07",
        )

    def test_m08_negedge_async_reset_multiplier_seven_ultrascale_and_versal(self):
        code = """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_a, input logic [7:0] i_b,
                  output logic [15:0] o_y);
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) o_y <= '0;
        else o_y <= i_a * i_b;
    end
endmodule
"""
        for part in ("xc7a100tfgg484-2", "xcku5p-ffvb676-2-e"):
            with self.subTest(part=part):
                mod = self.make_module(f"m08_{part[:5]}", code, part=part)
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 1, report)
                self.assertTrue(self.find_rule(report, "M08"), report["findings"])
        versal = self.make_module("m08_versal", code, part="xcvc1902-vsva2197-2MP-e-S")
        rc, report = run_semantic(self.base, versal)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M08"), report["findings"])
        # --part override also exempts Versal
        rc2, report2 = run_semantic(self.base, versal, "--part", "xcvc1902-vsva2197-2MP-e-S")
        self.assertEqual(rc2, 0, report2)
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_a, input logic [7:0] i_b,
                      output logic [15:0] o_y);
    always_ff @(posedge i_clk) begin
        if (i_rst) o_y <= '0;
        else o_y <= i_a * i_b;
    end
endmodule
""",
            "M08",
        )

    def test_m08_versal_whitelist_excludes_virtex_and_zynq_ultrascale_plus(self):
        code = """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_a, input logic [7:0] i_b,
                  output logic [15:0] o_y);
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) o_y <= '0;
        else o_y <= i_a * i_b;
    end
endmodule
"""
        for part in ("xcvu9p-flga2104-2L-e", "xczu7ev-ffvc1156-2-e", "xcku5p-ffvb676-2-e", "xcau25p-ffvb676-2-e"):
            with self.subTest(part=part):
                mod = self.make_module(f"m08_{part[:4]}", code, part=part)
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 1, report)
                self.assertTrue(self.find_rule(report, "M08"), report["findings"])
        versal = self.make_module("m08_xcvc1902", code, part="xcvc1902-vsva2197-2MP-e-S")
        rc, report = run_semantic(self.base, versal)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M08"), report["findings"])

    def test_m08_precision_requires_reset_product_and_skips_shift_mul(self):
        ctrl_only = self.make_module(
            "m08_ctrl_only",
            """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_a, input logic [7:0] i_b,
                      output logic ctrl, output logic [15:0] o_p);
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) begin
            ctrl <= 1'b0;
        end else begin
            ctrl <= 1'b1;
            o_p <= i_a * i_b;
        end
    end
endmodule
""",
        )
        rc, report = run_semantic(self.base, ctrl_only)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M08"), report["findings"])
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_a,
                      output logic [15:0] o_p, output logic [15:0] o_c);
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) begin
            o_p <= '0;
            o_c <= '0;
        end else begin
            o_p <= i_a * 16'd2;
            o_c <= 16'd4 * 16'd5;
        end
    end
endmodule
""",
            "M08",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst, input logic signed [7:0] i_a,
                      output logic signed [15:0] o_p, output logic signed [15:0] o_c);
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) begin
            o_p <= '0;
            o_c <= '0;
        end else begin
            o_p <= i_a * 8'sd0;
            o_c <= i_a * -8'sd2;
        end
    end
endmodule
""",
            "M08",
        )

    def test_m07_reset_polarity_and_reset_name_precision(self):
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst_n, input logic i_wr, input logic [7:0] i_d,
                      output logic [7:0] o_q);
    logic [7:0] mem [0:3];
    logic [1:0] wptr;
    always_ff @(posedge i_clk) begin
        if (i_rst_n) begin
            if (i_wr) begin
                mem[wptr] <= i_d;
            end
        end else begin
            wptr <= 2'd0;
        end
    end
    assign o_q = mem[wptr];
endmodule
""",
            "M07",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic [3:0] rst_cnt, input logic [7:0] i_d,
                      output logic [7:0] o_q);
    logic [7:0] mem [0:3];
    always_ff @(posedge i_clk) begin
        if (rst_cnt != 4'd0) begin
            mem[0] <= i_d;
        end
        o_q <= mem[0];
    end
endmodule
""",
            "M07",
        )

    def test_m09_multiple_drivers_positive_and_negative(self):
        self.assert_rule_positive(
            """module top(input logic i_clk, input logic i_a, input logic i_b, output logic o_y);
    always_ff @(posedge i_clk) o_y <= i_a;
    always_ff @(posedge i_clk) o_y <= i_b;
endmodule
""",
            "M09",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_a, output logic o_y);
    always_ff @(posedge i_clk) o_y <= i_a;
endmodule
""",
            "M09",
        )

    def test_m09_ignores_initializer_and_same_block_indexed_writes(self):
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_d, output logic o_q);
    logic x = 1'b0;
    always_ff @(posedge i_clk) x <= i_d;
    assign o_q = x;
endmodule
""",
            "M09",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic [7:0] i_d, output logic [7:0] o_q);
    logic [3:0] st [0:3];
    logic [1:0] wr_ptr, cur_idx, head_ptr;
    always_ff @(posedge i_clk) begin
        st[wr_ptr] <= i_d[3:0];
        st[cur_idx] <= i_d[3:0];
        st[head_ptr] <= i_d[3:0];
        o_q <= i_d;
    end
endmodule
""",
            "M09",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic [7:0] i_d, output logic [7:0] o_q);
    logic [3:0] st [0:3];
    always_ff @(posedge i_clk) begin
        st[0] <= i_d[3:0];
        st[1] <= i_d[7:4];
        o_q <= i_d;
    end
endmodule
""",
            "M09",
        )
        self.assert_rule_positive(
            """module top(input logic i_clk, input logic i_d, output logic o_q);
    logic x;
    always_ff @(posedge i_clk) x <= i_d;
    assign x = ~i_d;
    assign o_q = x;
endmodule
""",
            "M09",
        )

    def test_m09_overlapping_continuous_slices_dedup_and_nonoverlapping_ok(self):
        overlap = self.make_module(
            "m09_overlap",
            """module top(input logic [3:0] i_x, input logic [3:0] i_y, output logic [7:0] o_y);
    assign o_y[5:2] = i_x;
    assign o_y[7:4] = i_y;
endmodule
""",
        )
        rc, report = run_semantic(self.base, overlap)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M09")
        self.assertEqual(len(hits), 1, hits)
        self.assert_rule_negative(
            """module top(input logic [3:0] i_x, input logic [3:0] i_y, output logic [7:0] o_y);
    assign o_y[3:0] = i_x;
    assign o_y[7:4] = i_y;
endmodule
""",
            "M09",
        )

    def test_m10_combinational_loop_positive_and_no_false_positive_on_slice_chain(self):
        self.assert_rule_positive(
            """module top(input logic i_a, input logic i_b, output logic o_y);
    logic a, b;
    assign a = b;
    assign b = a;
    assign o_y = a & i_b;
endmodule
""",
            "M10",
        )
        slice_mod = self.make_module(
            "m10_slice_ok",
            """module top(input logic i_clk, input logic [3:0] i_d, output logic [3:0] o_q);
    logic [3:0] r;
    always_comb begin
        r = i_d;
        for (int i = 1; i < 4; i++) r[i] = r[i-1];
    end
    always_ff @(posedge i_clk) o_q <= r;
endmodule
""",
        )
        rc, report = run_semantic(self.base, slice_mod, "--rules", "M10")
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M10"), report["findings"])
        seq_mod = self.make_module(
            "m10_seq_ok",
            """module top(input logic i_clk, input logic i_d, output logic o_q1, output logic o_q2);
    logic r1, r2;
    always_ff @(posedge i_clk) begin
        r1 <= r2;
        r2 <= r1;
        o_q1 <= r1;
        o_q2 <= r2;
    end
endmodule
""",
        )
        rc2, report2 = run_semantic(self.base, seq_mod)
        self.assertEqual(rc2, 0, report2)
        self.assertFalse(self.find_rule(report2, "M10"), report2["findings"])

    def test_m10_lhs_index_read_closes_combinational_loop(self):
        self.assert_rule_positive(
            """module top(input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] a;
    logic [2:0] sel;
    always_comb begin
        sel = a[0];
        a[sel] = i_d;
        o_q = a;
    end
endmodule
""",
            "M10",
        )

    def test_m10_procedural_loop_acc_and_control_flow_cycles(self):
        for name, code in (
            (
                "m10_for_ok",
                """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    always_comb begin
        for (int i = 0; i < 4; i = i + 1) begin
            o_q[i] = i_d[i];
        end
    end
endmodule
""",
            ),
            (
                "m10_acc_ok",
                """module top(input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] acc;
    always_comb begin
        acc = i_d;
        acc = acc + 8'd1;
        o_q = acc;
    end
endmodule
""",
            ),
        ):
            with self.subTest(name=name):
                mod = self.make_module(name, code)
                rc, report = run_semantic(self.base, mod, "--rules", "M10")
                self.assertEqual(rc, 0, report)
                self.assertFalse(self.find_rule(report, "M10"), report["findings"])
        self.assert_rule_positive(
            """module top(input logic i_sel, output logic o_a, output logic o_b);
    logic a;
    logic b;
    always_comb begin
        if (b) a = 1'b1;
        if (a) b = 1'b1;
    end
    assign o_a = a;
    assign o_b = b;
endmodule
""",
            "M10",
        )
        for name, code in (
            (
                "m10_self_before_assign",
                """module top(input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] acc;
    always_comb begin
        acc = acc + 8'd1;
        o_q = acc;
    end
endmodule
""",
            ),
            (
                "m10_cross_block",
                """module top(input logic i_sel, output logic o_a, output logic o_b);
    logic a;
    logic b;
    always_comb begin
        if (i_sel) begin
            a = b;
        end
    end
    always_comb begin
        b = a;
    end
    assign o_a = a;
    assign o_b = b;
endmodule
""",
            ),
        ):
            with self.subTest(name=name):
                mod = self.make_module(name, code)
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 1, report)
                self.assertTrue(self.find_rule(report, "M10"), report["findings"])

    def test_m11_conditional_ready_dependency_is_detected(self):
        self.assert_rule_positive(
            """module top(input logic m_ready, output logic m_valid);
    always_comb begin
        if (m_ready) begin
            m_valid = 1'b1;
        end else begin
            m_valid = 1'b0;
        end
    end
endmodule
""",
            "M11",
        )

    def test_m11_valid_depends_on_ready_positive_and_ready_depends_on_valid_negative(self):
        self.assert_rule_positive(
            """module top(input logic i_valid, output logic s_axis_tvalid);
    logic s_axis_tready;
    assign s_axis_tready = 1'b1;
    assign s_axis_tvalid = s_axis_tready;
endmodule
""",
            "M11",
        )
        self.assert_rule_negative(
            """module top(input logic i_valid, output logic s_axis_tvalid, output logic s_axis_tready);
    assign s_axis_tvalid = i_valid;
    assign s_axis_tready = s_axis_tvalid;
endmodule
""",
            "M11",
        )

    def test_m12_fsm_unreachable_trap_positive_and_complete_fsm_negative(self):
        typedef = "typedef enum logic [1:0] {S_IDLE=2'd0, S_RUN=2'd1, S_DONE=2'd2} state_t;\n"
        self.assert_rule_positive(
            typedef
            + """module top(input logic i_clk, input logic i_rst, input logic i_a, output logic o_y);
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_a) next_state = S_RUN;
            S_RUN: next_state = S_IDLE;
            default: next_state = S_IDLE;
        endcase
    end
    assign o_y = i_a;
endmodule
""",
            "M12",
        )
        mod = self.make_module(
            "m12_complete",
            typedef
            + """module top(input logic i_clk, input logic i_rst, input logic i_a, output logic o_y);
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_a) next_state = S_RUN;
            S_RUN: next_state = S_DONE;
            S_DONE: next_state = S_IDLE;
            default: next_state = S_IDLE;
        endcase
    end
    assign o_y = i_a;
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M12"), report["findings"])

    def test_m12_default_fallback_and_reachable_self_hold_terminal_state(self):
        typedef = "typedef enum logic [1:0] {S_IDLE=2'd0, S_RUN=2'd1, S_DONE=2'd2} state_t;\n"
        fallback_ok = self.make_module(
            "m12_fallback_ok",
            typedef
            + """module top(input logic i_clk, input logic i_rst, input logic i_a, output logic o_y);
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_a) next_state = S_RUN;
            S_RUN: next_state = S_DONE;
            default: next_state = S_IDLE;
        endcase
    end
    assign o_y = i_a;
endmodule
""",
        )
        rc, report = run_semantic(self.base, fallback_ok)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M12"), report["findings"])
        self_hold = self.make_module(
            "m12_self_hold",
            typedef
            + """module top(input logic i_clk, input logic i_rst, input logic i_a, output logic o_y);
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_a) next_state = S_RUN;
            S_RUN: next_state = S_DONE;
            S_DONE: next_state = S_DONE;
            default: next_state = S_IDLE;
        endcase
    end
    assign o_y = i_a;
endmodule
""",
        )
        rc2, report2 = run_semantic(self.base, self_hold)
        self.assertEqual(rc2, 0, report2)
        self.assertEqual(report2["status"], "pass", report2)
        hits = self.find_rule(report2, "M12")
        self.assertTrue(hits, report2["findings"])
        self.assertTrue(all(h["status"] == "review" and h["warning_level"] == "info" for h in hits), hits)
        self.assertEqual(report2["summary"]["serious"], 0, report2["summary"])

    def test_m12_default_and_pre_case_state_self_hold_downgrades_terminal_state(self):
        typedef = "typedef enum logic [1:0] {S_IDLE=2'd0, S_RUN=2'd1, S_DONE=2'd2} state_t;\n"
        cases = {
            "default_state": """        case (state)
            S_IDLE: next_state = S_RUN;
            S_RUN: next_state = S_DONE;
            default: next_state = state;
        endcase
""",
            "pre_case_state": """        case (state)
            S_IDLE: next_state = S_RUN;
            S_RUN: next_state = S_DONE;
        endcase
""",
        }
        for name, case_block in cases.items():
            with self.subTest(name=name):
                mod = self.make_module(
                    f"m12_{name}",
                    typedef
                    + f"""module top(input logic i_clk, input logic i_rst, output logic o_y);
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst) begin
        if (!i_rst) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
{case_block}    end
    assign o_y = (state == S_DONE);
endmodule
""",
                )
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 0, report)
                self.assertEqual(report["status"], "pass", report)
                hits = self.find_rule(report, "M12")
                self.assertTrue(hits, report["findings"])
                self.assertTrue(all(h["status"] == "review" and h["warning_level"] == "info" for h in hits), hits)
                self.assertEqual(report["summary"]["serious"], 0, report["summary"])
                self.assertEqual(report["summary"]["review"], len(hits), report["summary"])
                self.assertEqual(report["summary"]["info"], 0, report["summary"])

    def test_m12_single_file_target_falls_back_to_state_var_location(self):
        rtl = self.base / "rtl"
        rtl.mkdir(parents=True, exist_ok=True)
        (rtl / "state_pkg.sv").write_text(
            "package state_pkg;\n"
            "    typedef enum logic [1:0] {S_IDLE=2'd0, S_RUN=2'd1, S_ERR=2'd2} state_t;\n"
            "endpackage\n",
            encoding="utf-8",
        )
        top = rtl / "top.sv"
        top.write_text(
            """module top(input logic i_clk, input logic i_rst_n, input logic i_a, output logic o_y);
    import state_pkg::*;
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_a) next_state = S_RUN;
            S_RUN: next_state = S_IDLE;
            default: next_state = S_IDLE;
        endcase
    end
    assign o_y = i_a;
endmodule
""",
            encoding="utf-8",
        )
        rc, report = run_semantic(self.base, top)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M12")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any(h["path"] == "rtl/top.sv" and "S_ERR" in h["reason"] for h in hits), hits)

    def test_constant_unbased_unsized_literals_support_m07_m08_m12(self):
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst_n, input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] mem [0:3];
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (i_rst_n == '0) o_q <= '0;
        else begin
            mem[0] <= i_d;
            o_q <= mem[0];
        end
    end
endmodule
""",
            "M07",
        )
        self.assert_rule_positive(
            """module top(input logic i_clk, input logic i_rst_n, input logic i_a, output logic o_y);
    typedef enum logic [1:0] {S_IDLE=2'd0, S_RUN=2'd1, S_DONE=2'd2} state_t;
    state_t state;
    state_t next_state;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (i_rst_n == '0) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_a) next_state = S_RUN;
            S_RUN: next_state = S_IDLE;
            default: next_state = S_IDLE;
        endcase
    end
    assign o_y = i_a;
endmodule
""",
            "M12",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst_n, input logic [7:0] i_a, output logic [7:0] o_p);
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) o_p <= '0;
        else o_p <= i_a * '0;
    end
endmodule
""",
            "M08",
        )

    def test_m13_is_serious_and_waivable(self):
        mod = self.make_module(
            "m13_case",
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    logic [3:0] r;
    always_comb begin
        r = i_d;
        for (int i = 1; i < 4; i++) r[i] = r[i-1] ^ i_d[i];
        o_q = r;
    end
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        self.assertEqual(report["status"], "fail", report)
        hits = self.find_rule(report, "M13")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["status"] == "warning" for h in hits), hits)
        self.assertTrue(all(h["warning_level"] == "serious" for h in hits), hits)
        self.assertEqual(report["summary"]["serious"], len(hits), report["summary"])
        self.assert_rule_negative(
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    logic [3:0] r;
    always_comb begin
        r = '0;
        for (int i = 0; i < 4; i++) r[i] = i_d[i];
        o_q = r;
    end
endmodule
""",
            "M13",
        )

    def test_m13_for_loop_control_flow_reads_trigger_serious(self):
        mod = self.make_module(
            "m13_ctrl_flow",
            """module top(input logic [7:0] i_val, output logic [7:0] o_best);
    logic [7:0] best_val;
    always_comb begin
        best_val = 8'd0;
        for (int i = 0; i < 4; i = i + 1) begin
            if (i_val[i] > best_val[0]) begin
                best_val[0] = i_val[i];
            end
        end
        o_best = best_val;
    end
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        self.assertEqual(report["status"], "fail", report)
        hits = self.find_rule(report, "M13")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["status"] == "warning" and h["warning_level"] == "serious" for h in hits), hits)
        canonical = self.make_module(
            "m13_canonical",
            """module top(input logic [7:0] i_val [0:3], output logic [7:0] o_best);
    logic [7:0] best_val;
    always_comb begin
        best_val = 8'd0;
        for (int i = 0; i < 4; i = i + 1) begin
            if (i_val[i] > best_val) begin
                best_val = i_val[i];
            end
        end
        o_best = best_val;
    end
endmodule
""",
        )
        rc2, report2 = run_semantic(self.base, canonical)
        self.assertEqual(rc2, 1, report2)
        hits2 = self.find_rule(report2, "M13")
        self.assertTrue(hits2, report2["findings"])
        self.assertTrue(all(h["status"] == "warning" and h["warning_level"] == "serious" for h in hits2), hits2)

    def test_m14_packed_type_too_large_error_maps_to_m14_not_m05(self):
        mod = self.make_module(
            "m14_packed_large",
            """module top(input logic i_clk, output logic o_q);
    logic [100000000:0] x;
    assign o_q = i_clk;
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M14")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any("PackedTypeTooLarge" in h["reason"] for h in hits), hits)
        self.assertFalse(self.find_rule(report, "M05"), report["findings"])

    def test_m14_clog2_degenerate_positive_and_negative(self):
        self.assert_rule_positive(
            """module top #(parameter int DEPTH = 1, parameter int AW = $clog2(DEPTH))
          (input logic i_clk, output logic [AW:0] o_q);
    assign o_q = '0;
endmodule
""",
            "M14",
        )
        self.assert_rule_negative(
            """module top #(parameter int DEPTH = 8, parameter int AW = $clog2(DEPTH))
          (input logic i_clk, output logic [AW:0] o_q);
    assign o_q = '0;
endmodule
""",
            "M14",
        )


class SemanticClosureAndIntegrationTests(SemanticLintTestBase):
    def test_builtin_amd_stubs_elaborate_cleanly_and_no_amd_stubs_unresolved(self):
        code = """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_d, output logic o_q);
    logic cdc_out;
    logic [7:0] fifo_out;
    logic buf_clk;
    logic mmcm_fb;
    logic mmcm_clk;
    logic locked;
    xpm_cdc_single u_cdc (
        .src_clk(i_clk),
        .src_in(i_d[0]),
        .dest_clk(i_clk),
        .dest_out(cdc_out)
    );
    xpm_fifo_async #(
        .READ_DATA_WIDTH(8),
        .WRITE_DATA_WIDTH(8),
        .FIFO_WRITE_DEPTH(16),
        .FIFO_MEMORY_TYPE("block")
    ) u_fifo (
        .wr_clk(i_clk),
        .rd_clk(i_clk),
        .rst(i_rst),
        .wr_en(1'b0),
        .rd_en(1'b0),
        .din(i_d),
        .dout(fifo_out),
        .full(),
        .empty()
    );
    BUFG u_bufg (.I(i_clk), .O(buf_clk));
    MMCME2_ADV u_mmcm (
        .CLKIN1(buf_clk),
        .CLKFBIN(mmcm_fb),
        .CLKFBOUT(mmcm_fb),
        .CLKOUT0(mmcm_clk),
        .LOCKED(locked)
    );
    assign o_q = cdc_out ^ (^fifo_out) ^ locked ^ mmcm_clk;
endmodule
"""
        mod = self.make_module("stub_case", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertFalse(self.find_rule(report, "M05"), report["findings"])
        rc2, report2 = run_semantic(self.base, mod, "--no-amd-stubs")
        self.assertEqual(rc2, 2, report2)
        self.assertEqual(report2["status"], "unresolved", report2)
        self.assertTrue(self.find_rule(report2, "M05"), report2["findings"])

    def test_amd_stubs_match_vivado_2025_2_headers(self):
        code = """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] fifo_dout;
    logic [7:0] axis_data;
    logic axis_valid;
    logic axis_ready;
    logic [7:0] ram_dout;
    logic [47:0] dsp_p;
    assign axis_ready = 1'b1;
    xpm_fifo_async #(
        .CASCADE_HEIGHT(0),
        .EN_SIM_ASSERT_ERR("warning"),
        .READ_DATA_WIDTH(8),
        .WRITE_DATA_WIDTH(8),
        .FIFO_WRITE_DEPTH(16),
        .FIFO_MEMORY_TYPE("block")
    ) u_fifo (
        .wr_clk(i_clk),
        .rd_clk(i_clk),
        .rst(i_rst),
        .wr_en(1'b0),
        .rd_en(1'b0),
        .din(i_d),
        .dout(fifo_dout),
        .full(),
        .empty()
    );
    xpm_fifo_axis #(
        .CLOCKING_MODE("common_clock"),
        .TDATA_WIDTH(8),
        .FIFO_DEPTH(16),
        .CASCADE_HEIGHT(0),
        .EN_SIM_ASSERT_ERR("warning")
    ) u_axis (
        .s_aresetn(~i_rst),
        .s_aclk(i_clk),
        .m_aclk(i_clk),
        .s_axis_tvalid(1'b0),
        .s_axis_tdata(i_d),
        .s_axis_tstrb(1'b1),
        .s_axis_tkeep(1'b1),
        .s_axis_tlast(1'b0),
        .s_axis_tready(),
        .m_axis_tvalid(axis_valid),
        .m_axis_tready(axis_ready),
        .m_axis_tdata(axis_data),
        .wr_data_count_axis(),
        .rd_data_count_axis()
    );
    xpm_memory_spram #(
        .MEMORY_SIZE(256),
        .WRITE_DATA_WIDTH_A(8),
        .READ_DATA_WIDTH_A(8),
        .BYTE_WRITE_WIDTH_A(8),
        .ADDR_WIDTH_A(5),
        .CASCADE_HEIGHT(0),
        .ECC_TYPE("NONE"),
        .ECC_BIT_RANGE("[7:0]"),
        .USE_MEM_INIT_MMI(0),
        .RAM_DECOMP("auto"),
        .WRITE_PROTECT(1),
        .IGNORE_INIT_SYNTH(0)
    ) u_ram (
        .sleep(1'b0),
        .clka(i_clk),
        .rsta(i_rst),
        .ena(1'b1),
        .regcea(1'b1),
        .wea(1'b0),
        .addra(5'd0),
        .dina(i_d),
        .douta(ram_dout),
        .injectsbiterra(1'b0),
        .injectdbiterra(1'b0),
        .sbiterra(),
        .dbiterra()
    );
    DSP48E1 #(
        .CARRYINSELREG(1),
        .USE_DPORT("FALSE"),
        .USE_MULT("MULTIPLY")
    ) u_dsp (
        .CLK(i_clk),
        .CARRYINSEL(3'b000),
        .CEINMODE(1'b1),
        .CEM(1'b1),
        .CEP(1'b1),
        .OPMODE(7'b0000101),
        .A(30'd0),
        .B(18'd0),
        .P(dsp_p)
    );
    assign o_q = fifo_dout ^ axis_data ^ ram_dout;
endmodule
"""
        mod = self.make_module("stub_2025_2", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertFalse(self.find_rule(report, "M05"), report["findings"])

    def test_mmcm4_adv_stub_supports_cddc_ports_and_official_params(self):
        code = """module top(input logic i_clk, input logic i_rst, output logic o_q);
    logic mmcm_fb;
    logic mmcm_clk;
    logic locked;
    MMCME4_ADV #(
        .CLKOUT4_CASCADE("FALSE"),
        .CLKOUT0_USE_FINE_PS("FALSE"),
        .CLKOUT6_USE_FINE_PS("FALSE"),
        .SS_EN("FALSE"),
        .SS_MODE("CENTER_HIGH"),
        .SS_MOD_PERIOD(10000),
        .IS_RST_INVERTED(1'b0),
        .IS_CLKFBIN_INVERTED(1'b0)
    ) u_mmcm (
        .CLKIN1(i_clk),
        .CLKFBIN(mmcm_fb),
        .CLKFBOUT(mmcm_fb),
        .CLKOUT0(mmcm_clk),
        .CDDCREQ(1'b0),
        .CDDCDONE(),
        .RST(i_rst),
        .PWRDWN(1'b0),
        .LOCKED(locked)
    );
    assign o_q = mmcm_clk ^ locked;
endmodule
"""
        mod = self.make_module("stub_mmcm4", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertFalse(self.find_rule(report, "M05"), report["findings"])

    def test_xpm_instantiation_in_included_svh_selects_stub(self):
        mod = self.make_module(
            "svh_include",
            """module top(input logic i_clk, input logic i_rst, input logic [7:0] i_d, output logic [7:0] o_q);
    logic [7:0] fifo_out;
`include "xpm_inst.svh"
    assign o_q = fifo_out;
endmodule
""",
            extra_files={
                "svh_include/rtl/xpm_inst.svh": """xpm_fifo_async #(
    .READ_DATA_WIDTH(8),
    .WRITE_DATA_WIDTH(8),
    .FIFO_WRITE_DEPTH(16),
    .FIFO_MEMORY_TYPE("block")
) u_fifo (
    .wr_clk(i_clk),
    .rd_clk(i_clk),
    .rst(i_rst),
    .wr_en(1'b0),
    .rd_en(1'b0),
    .din(i_d),
    .dout(fifo_out),
    .full(),
    .empty()
);
"""
            },
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertFalse(self.find_rule(report, "M05"), report["findings"])

    def test_manifest_deps_bare_sibling_and_relative_and_missing(self):
        self.make_module(
            "dep_sib_pkg",
            """package dep_sib_pkg;
    localparam logic [3:0] MAGIC = 4'd5;
endpackage
""",
            top="dep_sib_pkg",
        )
        code = """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    import dep_sib_pkg::*;
    assign o_q = i_d ^ dep_sib_pkg::MAGIC;
endmodule
"""
        for name, deps in (("dep_bare", ["dep_sib_pkg"]), ("dep_rel", ["../dep_sib_pkg"])):
            with self.subTest(name=name):
                mod = self.make_module(name, code, manifest_extra={"deps": deps})
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 0, report)
                self.assertEqual(report["status"], "pass", report)
                self.assertEqual(report["unresolved"], [], report["unresolved"])
        missing = self.make_module(
            "dep_bare_missing",
            """module top(input logic i_d, output logic o_q);
    assign o_q = i_d;
endmodule
""",
            manifest_extra={"deps": ["no_such_dep"]},
        )
        rc2, report2 = run_semantic(self.base, missing)
        self.assertEqual(rc2, 2, report2)
        self.assertEqual(report2["status"], "unresolved", report2)
        self.assertTrue(any("no_such_dep" in item for item in report2["unresolved"]), report2["unresolved"])

    def test_missing_unknown_module_triggers_m05_unresolved_exit_2(self):
        mod = self.make_module(
            "unknown_mod",
            """module top(input logic i_a, output logic o_y);
    missing_mod u0(.a(i_a), .y(o_y));
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 2, report)
        self.assertEqual(report["status"], "unresolved", report)
        hits = self.find_rule(report, "M05")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any("missing_mod" in h["reason"] for h in hits), hits)
        self.assertIn("missing_mod", report["missing_modules"])

    def test_manifest_semantic_precedence_over_missing_deps(self):
        mod = self.make_module(
            "semantic_wins",
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    import mypkg::*;
    assign o_q = i_d ^ mypkg::ZERO[3:0];
endmodule
""",
            manifest_extra={
                "deps": ["../missing_dep_should_be_ignored"],
                "semantic": {
                    "packages": ["rtl/mypkg_pkg.sv"],
                    "sources": ["rtl/semantic_wins.sv"],
                    "incdirs": ["rtl"],
                    "defines": ["SYNTHESIS"],
                    "top_params": {},
                    "use_amd_stubs": True,
                },
            },
            extra_files={
                "semantic_wins/rtl/mypkg_pkg.sv": "package mypkg;\n    localparam logic [3:0] ZERO = 4'd0;\nendpackage\n"
            },
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["unresolved"], [], report["unresolved"])

    def test_manifest_partial_semantic_falls_back_to_deps_and_rtl(self):
        self.make_module(
            "part_dep_pkg",
            """package part_dep_pkg;
    localparam logic [3:0] MAGIC = 4'd5;
endpackage
""",
            top="part_dep_pkg",
        )
        with_deps = self.make_module(
            "partial_sem_deps",
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    import part_dep_pkg::*;
    assign o_q = i_d ^ part_dep_pkg::MAGIC;
endmodule
""",
            manifest_extra={
                "deps": ["../part_dep_pkg"],
                "semantic": {"defines": ["SYNTHESIS"], "incdirs": ["rtl"], "top_params": {}},
            },
        )
        rc, report = run_semantic(self.base, with_deps)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["unresolved"], [], report["unresolved"])
        local_only = self.make_module(
            "partial_sem_local",
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    assign o_q = i_d ^ 4'd5;
endmodule
""",
            manifest_extra={"semantic": {"incdirs": ["rtl"], "top_params": {}}},
        )
        rc2, report2 = run_semantic(self.base, local_only)
        self.assertEqual(rc2, 0, report2)
        self.assertEqual(report2["status"], "pass", report2)
        self.assertEqual(report2["unresolved"], [], report2["unresolved"])

    def test_manifest_deps_header_file_adds_parent_incdir(self):
        mod = self.make_module(
            "dep_header",
            """`include "dep_defs.svh"
module top(input logic [3:0] i_d, output logic [3:0] o_q);
    assign o_q = i_d ^ `DEP_HEADER_MAGIC;
endmodule
""",
            manifest_extra={"deps": ["../shared_inc/dep_defs.svh"]},
            extra_files={"shared_inc/dep_defs.svh": "`define DEP_HEADER_MAGIC 4'd5\n"},
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["unresolved"], [], report["unresolved"])

    def test_manifest_deps_precedence_over_rtl_fallback(self):
        dep = self.make_module(
            "dep_pkg",
            """package dep_pkg;
    localparam logic [3:0] MAGIC = 4'd5;
endpackage
""",
            top="dep_pkg_pkg",
        )
        # dependency only exposes its package from rtl/*_pkg.sv
        mod = self.make_module(
            "uses_dep",
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    import dep_pkg::*;
    assign o_q = i_d ^ dep_pkg::MAGIC;
endmodule
""",
            manifest_extra={"deps": ["../dep_pkg"]},
        )
        self.assertTrue((dep / "rtl").is_dir())
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertEqual(report["unresolved"], [], report["unresolved"])

    def test_missing_declared_dep_reports_unresolved_exit_2(self):
        mod = self.make_module(
            "missing_dep_uses",
            """module top(input logic i_d, output logic o_q);
    assign o_q = i_d;
endmodule
""",
            manifest_extra={"deps": ["../no_such_dep"]},
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 2, report)
        self.assertEqual(report["status"], "unresolved", report)
        self.assertTrue(any("no_such_dep" in item for item in report["unresolved"]), report["unresolved"])

    def test_rtl_fallback_and_sibling_package_scan(self):
        # no semantic / no deps: fallback scans rtl/*.sv and skips excluded dirs
        mod = self.make_module(
            "fallback_mod",
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    assign o_q = i_d;
endmodule
""",
            extra_files={
                "fallback_mod/rtl/arch/ignored_bad.sv": "module bad(input logic [7:0] a, output logic [3:0] y); assign y = a; endmodule\n",
            },
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)

        sibling = self.make_module(
            "sib_pkg",
            """package sib;
    localparam logic [3:0] ONE = 4'd1;
endpackage
""",
            top="sib_pkg",
        )
        target = self.make_module(
            "uses_sibling",
            """module top(input logic [3:0] i_d, output logic [3:0] o_q);
    import sib::*;
    assign o_q = i_d ^ sib::ONE;
endmodule
""",
            directory=self.base,
        )
        rc2, report2 = run_semantic(self.base, target)
        self.assertEqual(rc2, 0, report2)
        self.assertEqual(report2["status"], "pass", report2)

    def test_fsk_wb_cli_routes_semantic_profile(self):
        good = self.make_module(
            "cli_good",
            """module top(input logic i_d, output logic o_q);
    assign o_q = i_d;
endmodule
""",
        )
        bad = self.make_module(
            "cli_bad",
            """module top(input logic [7:0] i_d, output logic [3:0] o_q);
    assign o_q = i_d;
endmodule
""",
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(CLI), "check", "--profile", "semantic", "--json",
             "--root", str(self.base), str(good)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr + proc.stdout)
        report = json.loads(proc.stdout)
        self.assertEqual(report["profile"], "semantic")
        self.assertEqual(report["status"], "pass")
        proc2 = subprocess.run(
            [sys.executable, "-B", str(CLI), "check", "--profile=semantic", "--json",
             "--root", str(self.base), str(bad)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc2.returncode, 1, proc2.stderr + proc2.stdout)
        report2 = json.loads(proc2.stdout)
        self.assertEqual(report2["profile"], "semantic")
        self.assertEqual(report2["status"], "fail")
        self.assertTrue(self.find_rule(report2, "M01"), report2["findings"])

    def test_doctor_semantic_clean_and_bad_module(self):
        sub = self.base / "doctor_sub"
        subprocess.run(
            [sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub),
             "--name", "m_sem", "--clock", "i_clk=8"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, "-B", str(CLI), "doc", "sync-lint", str(sub / "m_sem"), "--check"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        clean = subprocess.run(
            [sys.executable, "-B", str(CLI), "doctor", "--semantic", "--json", str(sub)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(clean.returncode, 0, clean.stdout + clean.stderr)
        clean_report = json.loads(clean.stdout)
        self.assertTrue(clean_report["passed"], clean_report)
        self.assertFalse([i for i in clean_report["issues"] if i["code"] == "D8"], clean_report["issues"])

        bad = sub / "m_sem_bad"
        subprocess.run(
            [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub),
             "--name", "m_sem_bad", "--clock", "i_clk=8"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        (bad / "rtl/m_sem_bad.sv").write_text(
            "module m_sem_bad(input logic [7:0] i_d, output logic [3:0] o_q);\n"
            "    assign o_q = i_d;\n"
            "endmodule\n",
            encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, "-B", str(CLI), "doc", "sync-lint", str(bad), "--check"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        dirty = subprocess.run(
            [sys.executable, "-B", str(CLI), "doctor", "--semantic", "--skip-core", "--json", str(sub)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(dirty.returncode, 1, dirty.stdout + dirty.stderr)
        dirty_report = json.loads(dirty.stdout)
        d8_errors = [i for i in dirty_report["issues"] if i["code"] == "D8" and i["severity"] == "ERROR"]
        self.assertTrue(any("semantic:M01" in i["message"] for i in d8_errors), dirty_report["issues"])

    def test_m14_package_fatal_error_outside_target_is_unresolved(self):
        rtl = self.base / "pkg_fatal/rtl"
        rtl.mkdir(parents=True, exist_ok=True)
        (rtl / "bad_pkg.sv").write_text(
            "package bad_pkg;\n"
            "    typedef logic [100000000:0] huge_t;\n"
            "endpackage\n",
            encoding="utf-8",
        )
        top = rtl / "top.sv"
        top.write_text(
            """module top(input logic i_clk, input logic i_a, output logic o_y);
    import bad_pkg::*;
    assign o_y = i_a;
endmodule
""",
            encoding="utf-8",
        )
        rc, report = run_semantic(self.base, top)
        self.assertEqual(rc, 2, report)
        self.assertEqual(report["status"], "unresolved", report)
        self.assertTrue(report["unresolved"], report)

    def test_doctor_semantic_package_m14_checked(self):
        sub = self.base / "doctor_pkg_sub"
        subprocess.run(
            [sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub),
             "--name", "m_pkg_bad", "--clock", "i_clk=8"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        mod = sub / "m_pkg_bad"
        manifest_path = mod / ".fpga-workbench.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["is_package"] = True
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        (mod / "rtl/m_pkg_bad.sv").write_text(
            "package m_pkg_bad;\n"
            "    typedef logic [100000000:0] huge_t;\n"
            "endpackage\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(CLI), "doctor", "--semantic", "--skip-core", "--json", str(sub)],
            capture_output=True, text=True, encoding="utf-8",
        )
        report = json.loads(proc.stdout)
        d8_errors = [i for i in report["issues"] if i["code"] == "D8" and i["severity"] == "ERROR"]
        self.assertTrue(any("semantic:M14" in i["message"] for i in d8_errors), report["issues"])

    def test_doctor_semantic_unresolved_keeps_findings(self):
        sub = self.base / "doctor_unresolved_sub"
        subprocess.run(
            [sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        subprocess.run(
            [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub),
             "--name", "m_unres", "--clock", "i_clk=8"],
            check=True, capture_output=True, text=True, encoding="utf-8",
        )
        mod = sub / "m_unres"
        manifest_path = mod / ".fpga-workbench.json"
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        manifest["deps"] = ["../no_such_dep"]
        manifest_path.write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")
        (mod / "rtl/m_unres.sv").write_text(
            "module m_unres(input logic [7:0] i_d, output logic [3:0] o_q);\n"
            "    assign o_q = i_d;\n"
            "endmodule\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(CLI), "doctor", "--semantic", "--skip-core", "--json", str(sub)],
            capture_output=True, text=True, encoding="utf-8",
        )
        report = json.loads(proc.stdout)
        d8 = [i for i in report["issues"] if i["code"] == "D8"]
        self.assertTrue(any(i["severity"] == "WARN" and "unresolved" in i["message"] for i in d8), d8)
        self.assertTrue(
            any(i["severity"] == "ERROR" and "semantic:M01" in i["message"] for i in d8),
            d8,
        )

    def test_unavailable_fallback_simulated_and_mocked(self):
        mod = self.make_module(
            "unavailable_case",
            """module top(input logic i_d, output logic o_q);
    assign o_q = i_d;
endmodule
""",
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(SEMANTIC), "--simulate-unavailable", "--json",
             "--root", str(self.base), str(mod)],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertEqual(proc.returncode, 3, proc.stdout + proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["status"], "unavailable")
        self.assertIsNone(report["availability"]["pyslang"])

        import semantic_lint as semantic_cli

        with mock.patch.object(
            semantic_cli,
            "check_pyslang_availability",
            return_value={"available": False, "pyslang": None, "reason": "mocked unavailable"},
        ):
            buf = StringIO()
            with redirect_stdout(buf):
                rc = semantic_cli.run_cli(["--json", "--root", str(self.base), str(mod)])
        self.assertEqual(rc, 3)
        mocked = json.loads(buf.getvalue())
        self.assertEqual(mocked["status"], "unavailable")
        self.assertIsNone(mocked["availability"]["pyslang"])
        self.assertIn("mocked unavailable", mocked["availability"]["reason"])

    def test_env_gated_hook_appends_semantic_serious_findings(self):
        scripts_dir = PLUGIN / "scripts"
        if str(scripts_dir) not in sys.path:
            sys.path.insert(0, str(scripts_dir))
        import post_edit_rtl_hook as hook

        mod = self.make_module(
            "hook_case",
            """module top(input logic [7:0] i_d, output logic [3:0] o_q);
    assign o_q = i_d;
endmodule
""",
        )
        target = mod / "rtl/hook_case.sv"
        relative = target.relative_to(self.base)
        with mock.patch.dict(os.environ, {"FSK_WB_HOOK_SEMANTIC": "0"}, clear=False):
            self.assertEqual(hook.append_semantic_diagnostics([], self.base, relative, target), [])
        with mock.patch.dict(os.environ, {}, clear=False):
            os.environ.pop("FSK_WB_HOOK_SEMANTIC", None)
            diagnostics = hook.append_semantic_diagnostics([], self.base, relative, target)
            self.assertTrue(any(item["rule"] == "M01" for item in diagnostics), diagnostics)
            for item in diagnostics:
                self.assertEqual(set(item), {"workspace", "path", "rule", "line", "reason"})
                self.assertLessEqual(len(item["reason"]), 360)
                self.assertEqual(item["path"], relative.as_posix())
        # unavailable/exit 3 is fail-open
        with mock.patch.dict(os.environ, {"FSK_WB_HOOK_SEMANTIC": "1"}, clear=False):
            with mock.patch.object(hook.subprocess, "run") as run_mock:
                run_mock.return_value = mock.Mock(returncode=3, stdout="{}", stderr="")
                self.assertEqual(hook.append_semantic_diagnostics([], self.base, relative, target), [])
            with mock.patch.object(hook.subprocess, "run", side_effect=hook.subprocess.TimeoutExpired("sem", 8)):
                self.assertEqual(hook.append_semantic_diagnostics([], self.base, relative, target), [])

    def test_block_level_waive_above_always_ff_suppresses_semantic_finding(self):
        mod = self.make_module(
            "block_waive_m08",
            """module top(
    input  logic       i_clk,
    input  logic       i_rst_n,
    input  logic [7:0] i_a,
    input  logic [7:0] i_b,
    output logic [15:0] o_p
);
    // WAIVE[M08]: 块首豁免验证，与 V7 禁行尾注释完全兼容
    // PIPE: 乘积寄存
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) begin
            o_p <= 16'd0;
        end else begin
            o_p <= i_a * i_b;
        end
    end
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod, "--rules", "M08")
        self.assertEqual(rc, 0, report)
        hits = self.find_rule(report, "M08")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["status"] == "waived" for h in hits), hits)

        # Contiguous assign group waiver + single-statement if/else always_ff without begin/end
        mod2 = self.make_module(
            "group_and_nobracket_waive",
            """module top(
    input  logic       i_clk,
    input  logic       i_rst_n,
    input  logic [7:0] i_a,
    input  logic [7:0] i_b,
    output logic [3:0] o_x,
    output logic [3:0] o_y,
    output logic [15:0] o_p
);
    // WAIVE[M01]: 连续 assign 组统一截断低 4 位
    assign o_x = i_a;
    assign o_y = i_b;

    // WAIVE[M08]: 单语句 if/else 无 begin/end 块首豁免
    always_ff @(posedge i_clk or negedge i_rst_n)
        if (!i_rst_n) o_p <= 16'd0;
        else          o_p <= i_a * i_b;
endmodule
""",
        )
        rc2, report2 = run_semantic(self.base, mod2, "--rules", "M01,M08")
        self.assertEqual(rc2, 0, report2)
        self.assertEqual(len(self.find_rule(report2, "M01")), 2, report2["findings"])
        self.assertTrue(all(h["status"] == "waived" for h in self.find_rule(report2, "M01")))
        self.assertTrue(all(h["status"] == "waived" for h in self.find_rule(report2, "M08")))

    def test_m12_explicit_empty_case_branch_inherits_pre_case_self_hold(self):
        mod = self.make_module(
            "m12_empty_branch",
            """module top(input logic i_clk, input logic i_rst_n, input logic i_go, output logic o_done);
    typedef enum logic [1:0] {S_IDLE = 2'd0, S_RUN = 2'd1, S_DONE = 2'd2} state_t;
    state_t state, next_state;
    always_ff @(posedge i_clk) begin
        if (!i_rst_n) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        next_state = state;
        case (state)
            S_IDLE: if (i_go) next_state = S_RUN;
            S_RUN: next_state = S_DONE;
            S_DONE: begin end
            default: next_state = S_IDLE;
        endcase
    end
    assign o_done = (state == S_DONE);
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        m12 = [f for f in report["findings"] if f["rule_id"] == "M12"]
        self.assertTrue(m12, report)
        self.assertTrue(all(f["status"] == "review" and f["warning_level"] == "info" for f in m12), m12)

    def test_m12_unrelated_enum_var_does_not_masquerade_as_next_state_self_hold(self):
        mod = self.make_module(
            "m12_dbg_enum",
            """module top(input logic i_clk, input logic i_rst_n, input logic i_go, output logic o_done);
    typedef enum logic [1:0] {S_IDLE = 2'd0, S_RUN = 2'd1, S_DONE = 2'd2} state_t;
    state_t state, next_state, dbg_state;
    always_ff @(posedge i_clk) begin
        if (!i_rst_n) state <= S_IDLE;
        else state <= next_state;
    end
    always_comb begin
        dbg_state = state;
        case (state)
            S_IDLE: next_state = i_go ? S_RUN : S_IDLE;
            S_RUN: next_state = S_DONE;
            S_DONE: begin end
            default: next_state = S_IDLE;
        endcase
    end
    assign o_done = (dbg_state == S_DONE);
endmodule
""",
        )
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        m12 = [f for f in report["findings"] if f["rule_id"] == "M12"]
        self.assertTrue(any(f["warning_level"] == "serious" for f in m12), m12)

    def test_doctor_semantic_checks_board_prj_root(self):
        board = self.base / "demo_board_prj"
        (board / "rtl/board").mkdir(parents=True)
        (board / ".fpga-workbench.json").write_text(
            json.dumps({"kind": "board_prj", "top": "demo_top", "part": "xc7a100tfgg484-2"}),
            encoding="utf-8",
        )
        (board / "rtl/board/demo_top.sv").write_text(
            "module demo_top(input logic [7:0] i_d, output logic [3:0] o_q);\n"
            "    assign o_q = i_d;\n"
            "endmodule\n",
            encoding="utf-8",
        )
        proc = subprocess.run(
            [sys.executable, "-B", str(CLI), "doctor", str(board), "--skip-core", "--semantic", "--json"],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertNotEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        issues = json.loads(proc.stdout)["issues"]
        self.assertTrue(any(i["code"] == "D8" and i["severity"] == "ERROR" and "M01" in i["message"] for i in issues), issues)


class SemanticRuleM17M28Tests(SemanticLintTestBase):
    def test_m17_int_index_comparison_and_dynamic_wide_shift(self):
        self.assert_rule_positive(
            """module top(input logic [7:0] i_a, output logic [7:0] o_q);
    logic [7:0] mem [0:7];
    int idx;
    always_comb begin
        o_q = mem[idx];
    end
endmodule
""",
            "M17a",
        )
        self.assert_rule_positive(
            """module top(input logic i_clk, input logic i_a, output logic o_q);
    integer cnt;
    always_ff @(posedge i_clk) begin
        if (cnt < 4) o_q <= 1'b1;
        else o_q <= 1'b0;
    end
endmodule
""",
            "M17a",
        )
        self.assert_rule_positive(
            """module top(input logic [63:0] i_a, input logic [5:0] i_sh, output logic [63:0] o_q);
    assign o_q = i_a << i_sh;
endmodule
""",
            "M17b",
        )
        self.assert_rule_negative(
            """module top(input logic [7:0] i_a, output logic [7:0] o_q);
    logic [7:0] mem [0:7];
    always_comb begin
        o_q = 8'd0;
        for (int i = 0; i < 8; i++) begin
            o_q[i] = mem[i][0] ^ i_a[i];
        end
    end
endmodule
""",
            "M17a",
        )

    def test_m21_async_reset_combinational_driver(self):
        self.assert_rule_positive(
            """module top(input logic i_clk, input logic i_rst_n, input logic i_soft_clr,
          input logic [7:0] i_a, output logic [7:0] o_q);
    logic arst_n;
    assign arst_n = i_rst_n & ~i_soft_clr;
    always_ff @(posedge i_clk or negedge arst_n) begin
        if (!arst_n) o_q <= '0;
        else o_q <= i_a;
    end
endmodule
""",
            "M21",
        )
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic i_rst_n, input logic [7:0] i_a, output logic [7:0] o_q);
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) o_q <= '0;
        else o_q <= i_a;
    end
endmodule
""",
            "M21",
        )

    def test_m22_inferred_latch_from_analysis_manager(self):
        self.assert_rule_positive(
            """module top(input logic i_a, output logic o_q);
    always_comb begin
        if (i_a) o_q = 1'b1;
    end
endmodule
""",
            "M22",
        )
        self.assert_rule_negative(
            """module top(input logic i_a, output logic o_q);
    always_comb begin
        if (i_a) o_q = 1'b1;
        else o_q = 1'b0;
    end
endmodule
""",
            "M22",
        )

    def test_m23_signed_logical_shift_shift_overflow_and_tautological_compare(self):
        self.assert_rule_positive(
            """module top(input logic signed [7:0] i_a, output logic signed [7:0] o_y);
    assign o_y = i_a >> 1;
endmodule
""",
            "M23b",
        )
        self.assert_rule_positive(
            """module top(input logic [7:0] i_a, output logic [7:0] o_y);
    localparam logic [7:0] C = 8'd1 << 9;
    assign o_y = i_a ^ C;
endmodule
""",
            "M23a",
        )
        self.assert_rule_positive(
            """module top(input logic [7:0] i_a, output logic o_y);
    assign o_y = (i_a < 8'd0) | (i_a >= 16'd256);
endmodule
""",
            "M23c",
        )
        self.assert_rule_negative(
            """module top #(parameter int P = 4) (input logic [7:0] i_a, output logic o_y, output logic o_z);
    assign o_y = (i_a < 8'd10) && (P <= 1);
    assign o_z = (i_a == 8'd0);
endmodule
""",
            "M23c",
        )

    def test_m24_self_determined_carry_loss_only(self):
        self.assert_rule_positive(
            """module top(input logic [7:0] i_a, input logic [7:0] i_b,
          output logic [8:0] o_y, output logic [7:0] o_z);
    assign o_y = {1'b0, i_a + i_b};
    assign o_z = (i_a + i_b) >> 1;
endmodule
""",
            "M24",
        )
        self.assert_rule_negative(
            """module top(input logic [7:0] i_a, input logic [7:0] i_b, input logic [8:0] i_c,
          output logic o_y);
    assign o_y = ((i_a + i_b) == i_c);
endmodule
""",
            "M24",
        )

    def test_m26_large_array_comb_read_distributed_negative(self):
        self.assert_rule_positive(
            """module top(input logic [7:0] i_a, output logic [7:0] o_y);
    logic [7:0] mem [0:511];
    assign o_y = mem[i_a];
endmodule
""",
            "M26",
        )
        self.assert_rule_negative(
            """module top(input logic [7:0] i_a, output logic [7:0] o_y);
    (* ram_style = "distributed" *) logic [7:0] mem [0:511];
    assign o_y = mem[i_a];
endmodule
""",
            "M26",
        )

    def test_m27_bare_interface_and_cross_instance_hierarchy(self):
        self.assert_rule_positive(
            """interface bus_if(input logic clk);
    logic [7:0] data;
    modport slave(input data, input clk);
endinterface
module top(input logic i_clk, input logic [7:0] i_a, output logic [7:0] o_y, bus_if raw_if);
    assign o_y = i_a;
endmodule
""",
            "M27a",
        )
        self.assert_rule_positive(
            """module sub(input logic clk, input logic a, output logic internal_sig);
    assign internal_sig = a;
endmodule
module top(input logic i_clk, input logic i_a, output logic o_y);
    sub u_sub(.clk(i_clk), .a(i_a), .internal_sig());
    assign o_y = u_sub.internal_sig;
endmodule
""",
            "M27b",
        )
        self.assert_rule_negative(
            """package my_pkg;
    localparam int MAGIC = 5;
    typedef struct packed { logic [3:0] a; } s_t;
endpackage
interface bus_if(input logic clk);
    logic [7:0] data;
    modport slave(input data, input clk);
endinterface
module top(input logic i_clk, input logic [7:0] i_a, output logic [7:0] o_y, bus_if.slave s_bus);
    import my_pkg::*;
    s_t st;
    assign o_y = s_bus.data ^ {4'd0, st.a} ^ my_pkg::MAGIC[7:0];
endmodule
""",
            "M27a",
        )

    def test_m28_sweep_params_and_quick_skip(self):
        code = """module top #(parameter int DEPTH = 8, parameter int AW = $clog2(DEPTH))
          (input logic i_clk, output logic [AW:0] o_q);
    assign o_q = '0;
endmodule
"""
        mod = self.make_module("m28_sweep", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M28"), report["findings"])
        rc2, report2 = run_semantic(self.base, mod, "--sweep-params")
        self.assertEqual(rc2, 1, report2)
        hits = self.find_rule(report2, "M28")
        self.assertTrue(hits, report2["findings"])
        self.assertTrue(any("DEPTH=1" in h["reason"] for h in hits), hits)
        rc3, report3 = run_semantic(self.base, mod, "--sweep-params", "--quick")
        self.assertEqual(rc3, 0, report3)
        self.assertFalse(self.find_rule(report3, "M28"), report3["findings"])
        safe = self.make_module(
            "m28_safe",
            """module top #(parameter int DEPTH = 8,
              parameter int AW = (DEPTH <= 1) ? 1 : $clog2(DEPTH))
              (input logic i_clk, output logic [AW:0] o_q);
    assign o_q = '0;
endmodule
""",
        )
        rc4, report4 = run_semantic(self.base, safe, "--sweep-params")
        self.assertEqual(rc4, 0, report4)
        self.assertFalse(self.find_rule(report4, "M28"), report4["findings"])

    def test_new_rules_waiver_support(self):
        cases = [
            (
                "w_m17",
                "M17a",
                """module top(input logic [7:0] i_a, output logic [7:0] o_q);
    logic [7:0] mem [0:7];
    int idx;
    always_comb begin
        o_q = mem[idx];
    end
endmodule
""",
                (),
            ),
            (
                "w_m21",
                "M21",
                """module top(input logic i_clk, input logic i_rst_n, input logic i_soft_clr,
          input logic [7:0] i_a, output logic [7:0] o_q);
    logic arst_n;
    assign arst_n = i_rst_n & ~i_soft_clr;
    always_ff @(posedge i_clk or negedge arst_n) begin
        if (!arst_n) o_q <= '0;
        else o_q <= i_a;
    end
endmodule
""",
                (),
            ),
            (
                "w_m22",
                "M22",
                """module top(input logic i_a, output logic o_q);
    always_comb begin
        if (i_a) o_q = 1'b1;
    end
endmodule
""",
                (),
            ),
            (
                "w_m23",
                "M23b",
                """module top(input logic signed [7:0] i_a, output logic signed [7:0] o_y);
    assign o_y = i_a >> 1;
endmodule
""",
                (),
            ),
            (
                "w_m24",
                "M24",
                """module top(input logic [7:0] i_a, input logic [7:0] i_b, output logic [8:0] o_y);
    assign o_y = {1'b0, i_a + i_b};
endmodule
""",
                (),
            ),
            (
                "w_m26",
                "M26",
                """module top(input logic [7:0] i_a, output logic [7:0] o_y);
    logic [7:0] mem [0:511];
    assign o_y = mem[i_a];
endmodule
""",
                (),
            ),
            (
                "w_m27",
                "M27b",
                """module sub(input logic clk, input logic a, output logic internal_sig);
    assign internal_sig = a;
endmodule
module top(input logic i_clk, input logic i_a, output logic o_y);
    sub u_sub(.clk(i_clk), .a(i_a), .internal_sig());
    assign o_y = u_sub.internal_sig;
endmodule
""",
                (),
            ),
            (
                "w_m28",
                "M28",
                """module top #(parameter int DEPTH = 8, parameter int AW = $clog2(DEPTH))
          (input logic i_clk, output logic [AW:0] o_q);
    assign o_q = '0;
endmodule
""",
                ("--sweep-params",),
            ),
        ]
        for name, rule_id, code, extra in cases:
            with self.subTest(rule=rule_id):
                mod = self.make_module(name, code)
                rc, report = run_semantic(self.base, mod, *extra)
                self.assertEqual(rc, 1, report)
                hits = self.find_rule(report, rule_id)
                self.assertTrue(hits, report["findings"])
                line = hits[0]["start"]["line"]
                sv_path = mod / "rtl" / f"{name}.sv"
                lines = sv_path.read_text(encoding="utf-8").splitlines()
                lines[line - 1] = lines[line - 1] + f" // WAIVE[{rule_id}]: 测试豁免理由"
                sv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
                rc2, report2 = run_semantic(self.base, mod, *extra)
                self.assertEqual(rc2, 0, report2)
                hits2 = self.find_rule(report2, rule_id)
                self.assertTrue(hits2, report2["findings"])
                self.assertTrue(all(h["status"] == "waived" for h in hits2), hits2)


class SemanticRuleM29Tests(SemanticLintTestBase):
    INTERNAL_TRI = """module sub(input logic i_a, input logic i_oe, output logic o_y);
    assign o_y = i_oe ? i_a : 1'bz;
endmodule
module top(input logic i_a, input logic i_oe, output logic o_y);
    sub u_sub(.i_a(i_a), .i_oe(i_oe), .o_y(o_y));
endmodule
"""

    INTERNAL_TRI_UNBASED = """module sub(input logic i_oe, output logic o_y);
    always_comb begin
        o_y = i_oe ? 'z : 1'b0;
    end
endmodule
module top(input logic i_oe, output logic o_y);
    sub u_sub(.i_oe(i_oe), .o_y(o_y));
endmodule
"""

    CASEZ_WILDCARD = """module sub(input logic [7:0] i_d, output logic o_y);
    always_comb begin
        casez (i_d)
            8'b1???????: o_y = 1'b1;
            default: o_y = 1'b0;
        endcase
    end
endmodule
module top(input logic [7:0] i_d, output logic o_y);
    sub u_sub(.i_d(i_d), .o_y(o_y));
endmodule
"""

    X_LITERAL = """module sub(input logic i_a, output logic o_y);
    assign o_y = i_a ? 1'bx : 1'b0;
endmodule
module top(input logic i_a, output logic o_y);
    sub u_sub(.i_a(i_a), .o_y(o_y));
endmodule
"""

    INTERNAL_INOUT = """module sub(input logic i_a, inout wire io_b, output logic o_y);
    assign o_y = i_a;
endmodule
module top(input logic i_a, output logic o_y);
    wire io_b;
    sub u_sub(.i_a(i_a), .io_b(io_b), .o_y(o_y));
endmodule
"""

    TOP_ALLOWED = """module top(input logic i_a, input logic i_oe, inout wire io_b, output logic o_y);
    assign o_y = i_oe ? i_a : 1'bz;
endmodule
"""

    ARCH_SUB = """module arch_io(input logic i_a, input logic i_oe, inout wire io_b, output logic o_y);
    assign o_y = i_oe ? i_a : 1'bz;
endmodule
"""

    def test_m29_internal_tristate_literal_positive_and_quick(self):
        mod = self.make_module("m29_tri", self.INTERNAL_TRI)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29b")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["warning_level"] == "serious" for h in hits), hits)
        self.assertTrue(any("三态" in h["reason"] for h in hits), hits)

        rc_q, report_q = run_semantic(self.base, mod, "--quick")
        self.assertEqual(rc_q, 1, report_q)
        self.assertTrue(self.find_rule(report_q, "M29b"), report_q["findings"])

        mod2 = self.make_module("m29_tri_unbased", self.INTERNAL_TRI_UNBASED)
        rc2, report2 = run_semantic(self.base, mod2)
        self.assertEqual(rc2, 1, report2)
        hits2 = self.find_rule(report2, "M29b")
        self.assertTrue(hits2, report2["findings"])

    def test_m29_internal_inout_port_positive(self):
        mod = self.make_module("m29_inout", self.INTERNAL_INOUT)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29a")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any("inout" in h["reason"] for h in hits), hits)

    def test_m29_casez_wildcards_and_x_literal_no_false_positive(self):
        mod = self.make_module("m29_casez", self.CASEZ_WILDCARD)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        self.assertFalse(self.find_rule(report, "M29a") or self.find_rule(report, "M29b"), report["findings"])

        mod2 = self.make_module("m29_xlit", self.X_LITERAL)
        rc2, report2 = run_semantic(self.base, mod2)
        self.assertEqual(rc2, 0, report2)
        self.assertFalse(self.find_rule(report2, "M29a") or self.find_rule(report2, "M29b"), report2["findings"])

    def test_m29_top_and_rtl_arch_exemptions(self):
        mod = self.make_module("m29_top", self.TOP_ALLOWED)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M29a") or self.find_rule(report, "M29b"), report["findings"])

        clean_top = "module top(input logic i_a, output logic o_y);\n    assign o_y = i_a;\nendmodule\n"
        arch_mod = self.make_module("m29_arch", clean_top, top="unused_top")
        arch_dir = arch_mod / "rtl" / "arch"
        arch_dir.mkdir(parents=True, exist_ok=True)
        arch_file = arch_dir / "arch_sub.sv"
        arch_file.write_text(self.ARCH_SUB, encoding="utf-8")
        rc2, report2 = run_semantic(self.base, arch_mod, arch_file)
        self.assertEqual(rc2, 0, report2)
        self.assertFalse(self.find_rule(report2, "M29a") or self.find_rule(report2, "M29b"), report2["findings"])

        # Same non-arch file must be flagged for BOTH M29a (inout) and M29b (tristate z); also verify --rules M29 group expansion.
        plain_file = arch_mod / "rtl" / "arch_plain.sv"
        plain_file.write_text(self.ARCH_SUB, encoding="utf-8")
        arch_file.unlink()
        rc3, report3 = run_semantic(self.base, plain_file, "--rules", "M29")
        self.assertEqual(rc3, 1, report3)
        self.assertTrue(self.find_rule(report3, "M29a"), report3["findings"])
        self.assertTrue(self.find_rule(report3, "M29b"), report3["findings"])

    def test_m29_waiver_support(self):
        mod = self.make_module("m29_waive", self.INTERNAL_TRI)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29b")
        self.assertTrue(hits, report["findings"])
        line = hits[0]["start"]["line"]
        sv_path = mod / "rtl" / "m29_waive.sv"
        lines = sv_path.read_text(encoding="utf-8").splitlines()
        lines[line - 1] = lines[line - 1] + " // WAIVE[M29b]: 测试豁免理由"
        sv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rc2, report2 = run_semantic(self.base, mod)
        self.assertEqual(rc2, 0, report2)
        hits2 = self.find_rule(report2, "M29b")
        self.assertTrue(hits2, report2["findings"])
        self.assertTrue(all(h["status"] == "waived" for h in hits2), hits2)

    def test_m29_wire_and_logic_initializers_positive(self):
        code = """module sub(input logic i_oe, output logic o_y);
    wire w_io = i_oe ? 1'bz : 1'b0;
    logic l = 'z;
    assign o_y = w_io ? 1'b1 : l;
endmodule
module top(input logic i_oe, output logic o_y);
    sub u_sub(.i_oe(i_oe), .o_y(o_y));
endmodule
"""
        mod = self.make_module("m29_init", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29b")
        self.assertGreaterEqual(len(hits), 2, hits)
        self.assertTrue(any("三态" in h["reason"] for h in hits), hits)

    def test_m29_function_return_tristate_positive(self):
        code = """module sub(input logic i_oe, output logic o_y);
    function automatic logic f(input logic oe);
        return oe ? 1'bz : 1'b0;
    endfunction
    assign o_y = f(i_oe);
endmodule
module top(input logic i_oe, output logic o_y);
    sub u_sub(.i_oe(i_oe), .o_y(o_y));
endmodule
"""
        mod = self.make_module("m29_ret", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29b")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any("三态" in h["reason"] for h in hits), hits)

    def test_m29_wildcard_and_case_equality_no_false_positive(self):
        code = """module sub(input logic [7:0] i_d, input logic i_pad, output logic o_y);
    assign o_y = (i_d ==? 8'b10zzzzzz) || (i_pad === 1'bz)
              || (i_d !=? 8'b0000_0000) || (i_pad !== 1'b0);
endmodule
module top(input logic [7:0] i_d, input logic i_pad, output logic o_y);
    sub u_sub(.i_d(i_d), .i_pad(i_pad), .o_y(o_y));
endmodule
"""
        mod = self.make_module("m29_eq", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M29a") or self.find_rule(report, "M29b"), report["findings"])

    def test_m29_no_manifest_multiple_top_instances_not_exempt(self):
        code = """module top(input logic i_a, output logic o_y);
    assign o_y = i_a;
endmodule
module dead_sub(input logic i_oe, output logic o_y);
    assign o_y = i_oe ? 1'bz : 1'b0;
endmodule
"""
        standalone = self.base / "m29_multi_top.sv"
        standalone.write_text(code, encoding="utf-8")
        rc, report = run_semantic(self.base, standalone)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29b")
        self.assertTrue(any("dead_sub" in h["reason"] for h in hits), hits)

    def test_m29_ancestor_rtl_arch_path_not_exempt(self):
        nested = self.base / "rtl" / "arch" / "outer"
        mod = self.make_module("m29_nested", self.INTERNAL_TRI, directory=nested)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29b")
        self.assertTrue(hits, report["findings"])

    def test_m29_same_line_multiple_findings_keep_column(self):
        code = """module sub(input logic i_oe, output logic o_y0, output logic o_y1);
    assign o_y0 = i_oe ? 1'bz : 1'b0; assign o_y1 = i_oe ? 1'bz : 1'b0;
endmodule
module top(input logic i_oe, output logic o_y0, output logic o_y1);
    sub u_sub(.i_oe(i_oe), .o_y0(o_y0), .o_y1(o_y1));
endmodule
"""
        mod = self.make_module("m29_col", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M29b")
        self.assertGreaterEqual(len(hits), 2, hits)
        self.assertEqual(len({h["start"]["col"] for h in hits}), len(hits), hits)


class SemanticPhase3B15M25Tests(SemanticLintTestBase):
    DUAL_CLOCKS = {"i_clk_a": "10", "i_clk_b": "10"}

    M15_SERIAL_ARGMAX = """module top(input logic [15:0] i_val, input logic [3:0] i_d, output logic [3:0] o_best);
    logic [3:0] best_val;
    always_comb begin
        best_val = 4'd0;
        for (int i = 0; i < 16; i = i + 1) begin
            if (i_val[i] && (i_d > best_val)) best_val = i_d;
        end
    end
    assign o_best = best_val;
endmodule
"""

    M15_PARALLEL_TREE = """module top(input logic [7:0] i_d0, i_d1, i_d2, i_d3, i_d4, i_d5, i_d6, i_d7, output logic [10:0] o_q);
    logic [8:0] s01, s23, s45, s67;
    logic [9:0] s0123, s4567;
    assign s01 = {1'b0, i_d0} + {1'b0, i_d1};
    assign s23 = {1'b0, i_d2} + {1'b0, i_d3};
    assign s45 = {1'b0, i_d4} + {1'b0, i_d5};
    assign s67 = {1'b0, i_d6} + {1'b0, i_d7};
    assign s0123 = {1'b0, s01} + {1'b0, s23};
    assign s4567 = {1'b0, s45} + {1'b0, s67};
    assign o_q = {1'b0, s0123} + {1'b0, s4567};
endmodule
"""

    M16_DEEP_OUTPUT = """module top(input logic i_clk, input logic [7:0] i_a, output logic [7:0] o_q);
    logic [7:0] r, c1, c2, c3, c4, c5;
    always_ff @(posedge i_clk) r <= i_a;
    assign c1 = r ^ 8'h55;
    assign c2 = c1 & 8'hf0;
    assign c3 = c2 | 8'h0f;
    assign c4 = ~c3;
    assign c5 = c4 ^ 8'h01;
    assign o_q = c5;
endmodule
"""

    M18_BARE_CDC = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_a, output logic o_b);
    logic qa, qb;
    always_ff @(posedge i_clk_a) qa <= i_a;
    always_ff @(posedge i_clk_b) qb <= qa;
    assign o_b = qb;
endmodule
"""

    M18_SYNC_CHAIN = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_a, output logic o_b);
    logic qa;
    (* ASYNC_REG = "TRUE" *) logic sync1, sync2;
    always_ff @(posedge i_clk_a) qa <= i_a;
    always_ff @(posedge i_clk_b) begin
        sync1 <= qa;
        sync2 <= sync1;
    end
    assign o_b = sync2;
endmodule
"""

    M18_XPM = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_a, output logic o_b);
    logic qa, xc;
    always_ff @(posedge i_clk_a) qa <= i_a;
    xpm_cdc_single #(.DEST_SYNC_FF(2), .SRC_INPUT_REG(0)) u_cdc (
        .src_clk(i_clk_a),
        .dest_clk(i_clk_b),
        .src_in(qa),
        .dest_out(xc)
    );
    assign o_b = xc;
endmodule
"""

    M19_WIDE = """module top(input logic i_clk_a, input logic i_clk_b, input logic [7:0] i_a, output logic [7:0] o_b);
    logic [7:0] qa;
    (* ASYNC_REG = "TRUE" *) logic [7:0] sync1, sync2;
    always_ff @(posedge i_clk_a) qa <= i_a;
    always_ff @(posedge i_clk_b) begin
        sync1 <= qa;
        sync2 <= sync1;
    end
    assign o_b = sync2;
endmodule
"""

    M19_COMB = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_a, output logic o_b);
    logic qa;
    (* ASYNC_REG = "TRUE" *) logic sync1, sync2;
    always_ff @(posedge i_clk_a) qa <= i_a;
    always_ff @(posedge i_clk_b) begin
        sync1 <= qa ^ i_a;
        sync2 <= sync1;
    end
    assign o_b = sync2;
endmodule
"""

    M19_FANOUT = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_a, output logic o_b, output logic o_c);
    logic qa;
    (* ASYNC_REG = "TRUE" *) logic sa1, sa2, sb1, sb2;
    always_ff @(posedge i_clk_a) qa <= i_a;
    always_ff @(posedge i_clk_b) begin
        sa1 <= qa;
        sa2 <= sa1;
        sb1 <= qa;
        sb2 <= sb1;
    end
    assign o_b = sa2;
    assign o_c = sb2;
endmodule
"""

    M20_DATA_SAME_CLK = """module top(input logic i_clk, input logic i_rst_a_n, input logic i_rst_b_n,
          input logic [7:0] i_a, output logic [7:0] o_b);
    logic [7:0] qa, qb;
    always_ff @(posedge i_clk or negedge i_rst_a_n) if (!i_rst_a_n) qa <= '0; else qa <= i_a;
    always_ff @(posedge i_clk or negedge i_rst_b_n) if (!i_rst_b_n) qb <= '0; else qb <= qa;
    assign o_b = qb;
endmodule
"""

    M20_SAME_RESET = """module top(input logic i_clk, input logic i_rst_n, input logic [7:0] i_a, output logic [7:0] o_b);
    logic [7:0] qa, qb;
    always_ff @(posedge i_clk or negedge i_rst_n) if (!i_rst_n) qa <= '0; else qa <= i_a;
    always_ff @(posedge i_clk or negedge i_rst_n) if (!i_rst_n) qb <= '0; else qb <= qa;
    assign o_b = qb;
endmodule
"""

    M20_ENUM_SAME_CLK = """module top(input logic i_clk, input logic i_rst_a_n, input logic i_rst_b_n, output logic [1:0] o_b);
    typedef enum logic [1:0] {S_IDLE = 2'd0, S_RUN = 2'd1, S_DONE = 2'd2} state_t;
    state_t state_a, state_b;
    always_ff @(posedge i_clk or negedge i_rst_a_n) if (!i_rst_a_n) state_a <= S_IDLE; else state_a <= S_RUN;
    always_ff @(posedge i_clk or negedge i_rst_b_n) if (!i_rst_b_n) state_b <= S_IDLE; else state_b <= state_a;
    assign o_b = state_b;
endmodule
"""

    M25_READY = """module top(input logic i_clk, input logic i_rst_n, input logic i_valid, output logic o_ready);
    logic q;
    always_ff @(posedge i_clk or negedge i_rst_n) if (!i_rst_n) q <= 1'b0; else q <= i_valid;
    assign o_ready = i_valid | q;
endmodule
"""

    M25_READY_GATED = """module top(input logic i_clk, input logic i_rst_n, input logic i_valid, output logic o_ready);
    logic q;
    always_ff @(posedge i_clk or negedge i_rst_n) if (!i_rst_n) q <= 1'b0; else q <= i_valid;
    assign o_ready = (i_valid | q) & i_rst_n;
endmodule
"""

    def _waive_hit(self, mod, name, rule_id, extra=(), expect_rc_before=1):
        rc, report = run_semantic(self.base, mod, *extra)
        self.assertEqual(rc, expect_rc_before, report)
        hits = self.find_rule(report, rule_id)
        self.assertTrue(hits, report["findings"])
        line = hits[0]["start"]["line"]
        sv_path = mod / "rtl" / f"{name}.sv"
        lines = sv_path.read_text(encoding="utf-8").splitlines()
        lines[line - 1] = lines[line - 1] + f" // WAIVE[{rule_id}]: 测试豁免理由"
        sv_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        rc2, report2 = run_semantic(self.base, mod, *extra)
        self.assertEqual(rc2, 0, report2)
        hits2 = self.find_rule(report2, rule_id)
        self.assertTrue(hits2, report2["findings"])
        self.assertTrue(all(h["status"] == "waived" for h in hits2), hits2)
        return report2

    def test_rule_meta_covers_all_37_atomic_rules(self):
        import semantic_lint as engine

        expected = (
            {f"M{i:02d}" for i in range(1, 30)}
            - set(engine.SEMANTIC_RULE_GROUPS)
            | {sub for subs in engine.SEMANTIC_RULE_GROUPS.values() for sub in subs}
        )
        self.assertEqual(len(expected), 37)
        self.assertEqual(set(engine.RULE_META), expected)
        for rule_id, meta in engine.RULE_META.items():
            with self.subTest(rule=rule_id):
                self.assertTrue(meta.get("title"))
                self.assertIn(meta.get("warning_level"), ("serious", "info", "general"))
                self.assertTrue(meta.get("pattern_hint"))

    def test_m15_serial_argmax_serious_parallel_tree_pass(self):
        mod = self.make_module("p3b_m15_serial", self.M15_SERIAL_ARGMAX)
        rc, report = run_semantic(self.base, mod, "--rules", "M15")
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M15")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any(h["warning_level"] == "serious" for h in hits), hits)
        self.assert_rule_negative(self.M15_PARALLEL_TREE, "M15")
        self._waive_hit(mod, "p3b_m15_serial", "M15", extra=("--rules", "M15"))

    def test_m16_sequential_output_comb_cone_serious(self):
        mod = self.make_module("p3b_m16_out", self.M16_DEEP_OUTPUT)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        self.assertEqual(report["status"], "fail", report)
        hits = self.find_rule(report, "M16")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["status"] == "warning" for h in hits), hits)
        self.assertTrue(all(h["warning_level"] == "serious" for h in hits), hits)
        self.assert_rule_negative(
            """module top(input logic i_clk, input logic [7:0] i_a, output logic [7:0] o_q);
    logic [7:0] r;
    always_ff @(posedge i_clk) r <= i_a;
    always_ff @(posedge i_clk) o_q <= r;
endmodule
""",
            "M16",
        )
        report2 = self._waive_hit(mod, "p3b_m16_out", "M16", expect_rc_before=1)
        self.assertTrue(all(h["status"] == "waived" for h in self.find_rule(report2, "M16")))

    def test_m18_bare_cdc_serious_vs_xpm_and_async_reg_chain(self):
        extra = {"clocks": self.DUAL_CLOCKS}
        mod = self.make_module("p3b_m18_bare", self.M18_BARE_CDC, manifest_extra=extra)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M18")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any(h["warning_level"] == "serious" for h in hits), hits)
        self.assert_rule_negative(self.M18_SYNC_CHAIN, "M18", manifest_extra=extra)
        self.assert_rule_negative(self.M18_XPM, "M18", manifest_extra=extra)
        self._waive_hit(mod, "p3b_m18_bare", "M18")

    def test_m19_wide_async_reg_comb_feed_and_fanout_split(self):
        extra = {"clocks": self.DUAL_CLOCKS}
        for name, code, expected_rule in (
            ("p3b_m19_wide", self.M19_WIDE, "M19a"),
            ("p3b_m19_comb", self.M19_COMB, "M19b"),
            ("p3b_m19_fanout", self.M19_FANOUT, "M19c"),
        ):
            with self.subTest(case=name):
                mod = self.make_module(name, code, manifest_extra=extra)
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 1, report)
                hits = self.find_rule(report, expected_rule)
                self.assertTrue(hits, report["findings"])
                self.assertTrue(any(h["warning_level"] == "serious" for h in hits), hits)
        for sub_rule in ("M19a", "M19b", "M19c"):
            self.assert_rule_negative(self.M18_SYNC_CHAIN, sub_rule, manifest_extra=extra)
        comb_mod = self.base / "p3b_m19_comb"
        self._waive_hit(comb_mod, "p3b_m19_comb", "M19b")

    def test_m19a_async_reg_does_not_bleed_across_semicolon(self):
        code = """module top(
    input  logic        i_clk,
    input  logic        i_rst_n,
    input  logic        i_req,
    input  logic [31:0] i_cfg,
    output logic [31:0] o_cfg
);
    (* ASYNC_REG = "TRUE" *)
    logic [1:0]  ack_sync_r;
    logic [31:0] core_cfg;
    (* ASYNC_REG = "TRUE" *) logic [1:0] req_sync_r;
    logic [31:0] next_cfg;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) begin
            ack_sync_r <= 2'b00;
            req_sync_r <= 2'b00;
            core_cfg   <= 32'd0;
            next_cfg   <= 32'd0;
        end else begin
            ack_sync_r <= {ack_sync_r[0], i_req};
            req_sync_r <= {req_sync_r[0], i_req};
            core_cfg   <= i_cfg;
            next_cfg   <= core_cfg;
        end
    end
    assign o_cfg = next_cfg;
endmodule
"""
        mod = self.make_module("p3b_m19a_nobleed", code)
        rc, report = run_semantic(self.base, mod, "--rules", "M19a")
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M19a"), report["findings"])

    def test_m20_rdc_data_review_vs_fsm_enum_serious(self):
        data_mod = self.make_module("p3b_m20_data", self.M20_DATA_SAME_CLK)
        rc, report = run_semantic(self.base, data_mod)
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["status"], "pass", report)
        hits = self.find_rule(report, "M20")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["status"] == "review" and h["warning_level"] == "info" for h in hits), hits)
        self.assert_rule_negative(self.M20_SAME_RESET, "M20")
        enum_mod = self.make_module("p3b_m20_enum", self.M20_ENUM_SAME_CLK)
        rc2, report2 = run_semantic(self.base, enum_mod)
        self.assertEqual(rc2, 1, report2)
        hits2 = self.find_rule(report2, "M20")
        self.assertTrue(hits2, report2["findings"])
        self.assertTrue(any(h["warning_level"] == "serious" for h in hits2), hits2)
        self._waive_hit(enum_mod, "p3b_m20_enum", "M20")

    def test_m25_comb_ready_output_reset_gating_serious(self):
        mod = self.make_module("p3b_m25_bad", self.M25_READY)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        self.assertEqual(report["status"], "fail", report)
        hits = self.find_rule(report, "M25")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(all(h["status"] == "warning" and h["warning_level"] == "serious" for h in hits), hits)
        self.assert_rule_negative(self.M25_READY_GATED, "M25")
        self._waive_hit(mod, "p3b_m25_bad", "M25", expect_rc_before=1)

    def test_m25_aliased_registered_ready_output_skipped(self):
        code = """module top(input logic i_clk, input logic i_rst_n, input logic i_valid,
          output logic o_tready);
    logic ready_q;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) ready_q <= 1'b0;
        else ready_q <= i_valid;
    end
    assign o_tready = ready_q;
endmodule
"""
        self.assert_rule_negative(code, "M25")
        mod = self.make_module("p3b_m25_alias", code)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M25"), report["findings"])

    def test_quick_skips_phase3b_depth_cdc_rdc_ready_rules(self):
        cases = [
            ("p3b_q_m15", self.M15_SERIAL_ARGMAX, None, "M15", 1, ["--rules", "M15"]),
            ("p3b_q_m16", self.M16_DEEP_OUTPUT, None, "M16", 1, []),
            ("p3b_q_m18", self.M18_BARE_CDC, {"clocks": self.DUAL_CLOCKS}, "M18", 1, []),
            ("p3b_q_m19", self.M19_FANOUT, {"clocks": self.DUAL_CLOCKS}, "M19c", 1, []),
            ("p3b_q_m20", self.M20_ENUM_SAME_CLK, None, "M20", 1, []),
            ("p3b_q_m25", self.M25_READY, None, "M25", 1, []),
        ]
        for name, code, extra, rule_id, full_rc, extra_cli in cases:
            with self.subTest(rule=rule_id):
                mod = self.make_module(name, code, manifest_extra=extra)
                rc, report = run_semantic(self.base, mod, *extra_cli)
                self.assertEqual(rc, full_rc, report)
                self.assertTrue(self.find_rule(report, rule_id), report["findings"])
                rc_q, report_q = run_semantic(self.base, mod, "--quick", *extra_cli)
                self.assertEqual(rc_q, 0, report_q)
                self.assertFalse(self.find_rule(report_q, rule_id), report_q["findings"])

    def test_rules_filter_cli_and_manifest_semantic_rules(self):
        mod = self.make_module("p3b_rules", self.M15_SERIAL_ARGMAX)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 1, report)
        self.assertEqual({f["rule_id"] for f in report["findings"]}, {"M13", "M15"})
        rc_m15, report_m15 = run_semantic(self.base, mod, "--rules", "M15")
        self.assertEqual(rc_m15, 1, report_m15)
        self.assertEqual({f["rule_id"] for f in report_m15["findings"]}, {"M15"})
        rc_m13, report_m13 = run_semantic(self.base, mod, "--rules", "M13")
        self.assertEqual(rc_m13, 1, report_m13)
        self.assertEqual(report_m13["status"], "fail", report_m13)
        self.assertEqual({f["rule_id"] for f in report_m13["findings"]}, {"M13"})
        rc_all, report_all = run_semantic(self.base, mod, "--rules", "ALL")
        self.assertEqual(rc_all, 1, report_all)
        self.assertEqual({f["rule_id"] for f in report_all["findings"]}, {"M13", "M15"})
        rc_bad, report_bad = run_semantic(self.base, mod, "--rules", "BOGUS")
        self.assertEqual(rc_bad, 2, report_bad)
        self.assertEqual(report_bad["status"], "unresolved", report_bad)
        self.assertTrue(any("非法语义规则 ID" in msg for msg in report_bad["unresolved"]), report_bad)

        manifest_list = self.make_module(
            "p3b_rules_manifest_list", self.M15_SERIAL_ARGMAX,
            manifest_extra={"semantic": {"rules": ["M13"]}},
        )
        rc_m, report_m = run_semantic(self.base, manifest_list)
        self.assertEqual(rc_m, 1, report_m)
        self.assertEqual({f["rule_id"] for f in report_m["findings"]}, {"M13"})
        rc_override, report_override = run_semantic(self.base, manifest_list, "--rules", "M15")
        self.assertEqual(rc_override, 1, report_override)
        self.assertEqual({f["rule_id"] for f in report_override["findings"]}, {"M15"})

        manifest_str = self.make_module(
            "p3b_rules_manifest_str", self.M15_SERIAL_ARGMAX,
            manifest_extra={"semantic": {"rules": "M15"}},
        )
        rc_s, report_s = run_semantic(self.base, manifest_str)
        self.assertEqual(rc_s, 1, report_s)
        self.assertEqual({f["rule_id"] for f in report_s["findings"]}, {"M15"})


class SemanticPhase3Round2FixTests(SemanticLintTestBase):
    DUAL_CLOCKS = {"i_clk_a": "10", "i_clk_b": "10"}

    M15_CASE_NO_DEFAULT = """module top(input logic [1:0] i_sel, input logic [7:0] i_a, i_b, i_c, i_d,
          output logic [7:0] o_q);
    logic [7:0] q;
    always_comb begin
        q = 8'd0;
        case (i_sel)
            2'd0: q = i_a;
            2'd1: q = i_b;
            2'd2: q = i_c;
            2'd3: q = i_d;
        endcase
    end
    assign o_q = q;
endmodule
"""

    M15_ELEMENT_DEEP_CHAIN = """module top(input logic [23:0] i_a, output logic [23:0] o_q);
    always_comb begin
        o_q[0] = i_a[0];
        for (int i = 1; i < 24; i = i + 1) begin
            o_q[i] = o_q[i-1] + i_a[i];
        end
    end
endmodule
"""

    SHIFT_SYNC_CODE = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_rst_b_n,
          input logic i_a, output logic o_b);
    logic src_tgl;
    (* ASYNC_REG = "TRUE" *) logic [1:0] crc_sync;
    always_ff @(posedge i_clk_a) src_tgl <= i_a;
    always_ff @(posedge i_clk_b or negedge i_rst_b_n) begin
        if (!i_rst_b_n) crc_sync <= 2'b00;
        else crc_sync <= {crc_sync[0], src_tgl};
    end
    assign o_b = crc_sync[1];
endmodule
"""

    SHIFT_SYNC_ELEMENTWISE = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_a, output logic o_b);
    logic src_tgl;
    (* ASYNC_REG = "TRUE" *) logic [2:0] crc_sync;
    always_ff @(posedge i_clk_a) src_tgl <= i_a;
    always_ff @(posedge i_clk_b) begin
        crc_sync[0] <= src_tgl;
        crc_sync[1] <= crc_sync[0];
        crc_sync[2] <= crc_sync[1];
    end
    assign o_b = crc_sync[2];
endmodule
"""

    def test_m15_case_without_default_no_positive_feedback(self):
        mod = self.make_module("r2_m15_case", self.M15_CASE_NO_DEFAULT)
        rc, report = run_semantic(self.base, mod, "--rules", "M15")
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M15"), report["findings"])

    def test_m15_elementwise_deep_chain_detected(self):
        mod = self.make_module("r2_m15_elem", self.M15_ELEMENT_DEEP_CHAIN)
        rc, report = run_semantic(self.base, mod, "--rules", "M15")
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M15")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any(h["warning_level"] == "serious" for h in hits), hits)

    def test_m24_extended_context_left_shift_no_false_positive(self):
        for name, code in (
            (
                "r2_m24_shift_left",
                """module top(input logic [7:0] i_a, input logic [7:0] i_b, output logic [9:0] o_y);
    assign o_y = (i_a + i_b) << 2;
endmodule
""",
            ),
            (
                "r2_m24_nested_shift_left",
                """module top(input logic [7:0] i_a, input logic [7:0] i_b, output logic [9:0] o_y);
    assign o_y = ((i_a << 2) + i_b) << 1;
endmodule
""",
            ),
        ):
            with self.subTest(case=name):
                mod = self.make_module(name, code)
                rc, report = run_semantic(self.base, mod, "--rules", "M24")
                self.assertEqual(rc, 0, report)
                self.assertFalse(self.find_rule(report, "M24"), report["findings"])

    def test_m26_multidim_array_caught_and_lhs_write_not_read(self):
        multidim = """module top(input logic [4:0] i_a, input logic [4:0] i_b,
          input logic [7:0] i_d, output logic [7:0] o_y);
    logic [7:0] mem [0:15][0:31];
    assign o_y = mem[i_a][i_b];
endmodule
"""
        mod = self.make_module("r2_m26_multidim", multidim)
        rc, report = run_semantic(self.base, mod, "--rules", "M26")
        self.assertEqual(rc, 1, report)
        hits = self.find_rule(report, "M26")
        self.assertTrue(hits, report["findings"])
        self.assertTrue(any(h["warning_level"] == "serious" for h in hits), hits)

        lhs_write = """module top(input logic [8:0] i_a, input logic [7:0] i_d, output logic [7:0] o_y);
    logic [7:0] mem [0:511];
    always_comb begin
        mem[i_a] = i_d;
        o_y = i_d;
    end
endmodule
"""
        mod_w = self.make_module("r2_m26_lhs_write", lhs_write)
        rc_w, report_w = run_semantic(self.base, mod_w, "--rules", "M26")
        self.assertEqual(rc_w, 0, report_w)
        self.assertFalse(self.find_rule(report_w, "M26"), report_w["findings"])

    def test_m18_m19_shift_register_sync_recognized(self):
        extra = {"clocks": self.DUAL_CLOCKS}
        for name, code in (
            ("r2_shift_concat", self.SHIFT_SYNC_CODE),
            ("r2_shift_elem", self.SHIFT_SYNC_ELEMENTWISE),
        ):
            with self.subTest(case=name):
                mod = self.make_module(name, code, manifest_extra=extra)
                rc, report = run_semantic(self.base, mod)
                self.assertEqual(rc, 0, report)
                self.assertFalse(self.find_rule(report, "M18"), report["findings"])
                self.assertFalse(
                    self.find_rule(report, "M19a")
                    or self.find_rule(report, "M19b")
                    or self.find_rule(report, "M19c"),
                    report["findings"],
                )

        # Real multi-bit bus ASYNC_REG must still be flagged as M19a.
        wide_bus = """module top(input logic i_clk_a, input logic i_clk_b,
          input logic [3:0] i_a, output logic [3:0] o_b);
    logic [3:0] qa;
    (* ASYNC_REG = "TRUE" *) logic [3:0] sync_bus;
    always_ff @(posedge i_clk_a) qa <= i_a;
    always_ff @(posedge i_clk_b) sync_bus <= qa;
    assign o_b = sync_bus;
endmodule
"""
        mod_bus = self.make_module("r2_wide_bus_async", wide_bus, manifest_extra=extra)
        rc_b, report_b = run_semantic(self.base, mod_bus)
        self.assertEqual(rc_b, 1, report_b)
        self.assertTrue(self.find_rule(report_b, "M19a"), report_b["findings"])

        # Combinational logic on the 1-bit shift-in source must still trigger CDC-10 (M19b); --rules M19 expands group.
        comb_src = """module top(input logic i_clk_a, input logic i_clk_b,
          input logic i_a, input logic i_b, output logic o_b);
    logic src_tgl;
    (* ASYNC_REG = "TRUE" *) logic [1:0] crc_sync;
    always_ff @(posedge i_clk_a) src_tgl <= i_a;
    always_ff @(posedge i_clk_b) crc_sync <= {crc_sync[0], (src_tgl ^ i_b)};
    assign o_b = crc_sync[1];
endmodule
"""
        mod_comb = self.make_module("r2_shift_comb_src", comb_src, manifest_extra=extra)
        rc_c, report_c = run_semantic(self.base, mod_comb, "--rules", "M19")
        self.assertEqual(rc_c, 1, report_c)
        self.assertTrue(self.find_rule(report_c, "M19b"), report_c["findings"])

    def test_clock_groups_dict_of_string_group_ids(self):
        code = """module top(input logic i_clk_a, input logic i_clk_b, input logic i_a, output logic o_b);
    logic qa, qb;
    always_ff @(posedge i_clk_a) qa <= i_a;
    always_ff @(posedge i_clk_b) qb <= qa;
    assign o_b = qb;
endmodule
"""
        extra = {
            "clocks": self.DUAL_CLOCKS,
            "clock_groups": {"i_clk_a": "grp", "i_clk_b": "grp"},
        }
        mod = self.make_module("r2_clk_groups_str", code, manifest_extra=extra)
        rc, report = run_semantic(self.base, mod)
        self.assertEqual(rc, 0, report)
        self.assertFalse(self.find_rule(report, "M18"), report["findings"])

    def test_unknown_rule_id_m51_returns_unresolved_exit_2(self):
        mod = self.make_module("r2_rules_m51", self.M15_CASE_NO_DEFAULT)
        rc, report = run_semantic(self.base, mod, "--rules", "M51")
        self.assertEqual(rc, 2, report)
        self.assertEqual(report["status"], "unresolved", report)
        self.assertTrue(
            any("M51" in msg and "非法语义规则 ID" in msg for msg in report["unresolved"]),
            report,
        )

    def test_sibling_package_inside_non_pkg_named_module_dir_auto_discovered(self):
        sub = self.base / "sub_sib_pkg"
        sub.mkdir()
        (sub / ".fpga-workbench.json").write_text(
            json.dumps({"kind": "subsystem", "name": "sub_sib_pkg"}),
            encoding="utf-8",
        )
        host = sub / "sl_top"
        (host / "rtl").mkdir(parents=True)
        (host / ".fpga-workbench.json").write_text(
            json.dumps({"kind": "module", "top": "sl_top", "part": "xc7a35t"}),
            encoding="utf-8",
        )
        (host / "rtl" / "sl_pkg.sv").write_text(
            "package sl_pkg;\n    localparam int W = 8;\nendpackage\n",
            encoding="utf-8",
        )
        (host / "rtl" / "sl_top.sv").write_text(
            "module sl_top(input logic i_a, output logic o_y);\n    assign o_y = i_a;\nendmodule\n",
            encoding="utf-8",
        )
        user_mod = sub / "sl_worker"
        (user_mod / "rtl").mkdir(parents=True)
        (user_mod / ".fpga-workbench.json").write_text(
            json.dumps({"kind": "module", "top": "sl_worker", "part": "xc7a35t"}),
            encoding="utf-8",
        )
        (user_mod / "rtl" / "sl_worker.sv").write_text(
            "module sl_worker import sl_pkg::*; (input logic [W-1:0] i_d, output logic [W-1:0] o_d);\n"
            "    assign o_d = i_d;\nendmodule\n",
            encoding="utf-8",
        )
        rc, report = run_semantic(self.base, user_mod, "--quick")
        self.assertEqual(rc, 0, report)
        self.assertEqual(report["unresolved"], [], report["unresolved"])

        # Qualified package reference (sl_pkg::W) without explicit `import sl_pkg::*;`
        qual_mod = sub / "sl_qual"
        (qual_mod / "rtl").mkdir(parents=True)
        (qual_mod / ".fpga-workbench.json").write_text(
            json.dumps({"kind": "module", "top": "sl_qual", "part": "xc7a35t"}),
            encoding="utf-8",
        )
        (qual_mod / "rtl" / "sl_qual.sv").write_text(
            "module sl_qual(input logic [sl_pkg::W-1:0] i_d, output logic [sl_pkg::W-1:0] o_d);\n"
            "    assign o_d = i_d;\nendmodule\n",
            encoding="utf-8",
        )
        rc_q, report_q = run_semantic(self.base, qual_mod, "--quick")
        self.assertEqual(rc_q, 0, report_q)
        self.assertEqual(report_q["unresolved"], [], report_q["unresolved"])

        # UnknownModule referencing sibling module dir prints actionable deps hint
        dep_mod = sub / "sl_caller"
        (dep_mod / "rtl").mkdir(parents=True)
        (dep_mod / ".fpga-workbench.json").write_text(
            json.dumps({"kind": "module", "top": "sl_caller", "part": "xc7a35t"}),
            encoding="utf-8",
        )
        (dep_mod / "rtl" / "sl_caller.sv").write_text(
            "module sl_caller(input logic i_a, output logic o_y);\n"
            "    sl_top u_top(.i_a(i_a), .o_y(o_y));\nendmodule\n",
            encoding="utf-8",
        )
        rc_d, report_d = run_semantic(self.base, dep_mod, "--quick")
        self.assertEqual(rc_d, 2, report_d)
        self.assertTrue(
            any("检测到同级模块目录 'sl_top'" in msg and "deps" in msg for msg in report_d["unresolved"]),
            report_d["unresolved"],
        )

        # Sub-module defined inside a sibling module's rtl/*.sv also gets exact deps hint
        (host / "rtl" / "sl_helper_dp.sv").write_text(
            "module sl_helper_dp(input logic i_a, output logic o_y);\n    assign o_y = i_a;\nendmodule\n",
            encoding="utf-8",
        )
        sub_caller = sub / "sl_sub_caller"
        (sub_caller / "rtl").mkdir(parents=True)
        (sub_caller / ".fpga-workbench.json").write_text(
            json.dumps({"kind": "module", "top": "sl_sub_caller", "part": "xc7a35t"}),
            encoding="utf-8",
        )
        (sub_caller / "rtl" / "sl_sub_caller.sv").write_text(
            "module sl_sub_caller(input logic i_a, output logic o_y);\n"
            "    sl_helper_dp u_dp(.i_a(i_a), .o_y(o_y));\nendmodule\n",
            encoding="utf-8",
        )
        rc_s, report_s = run_semantic(self.base, sub_caller, "--quick")
        self.assertEqual(rc_s, 2, report_s)
        self.assertTrue(
            any("sl_helper_dp" in msg and "'sl_top'" in msg and "deps" in msg for msg in report_s["unresolved"]),
            report_s["unresolved"],
        )


if __name__ == "__main__":
    unittest.main()
