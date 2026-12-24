"""Phase 5B tool tests: waveform slicer, sandboxed RTL mutator and CLI routing."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PLUGIN_ROOT / "skills/fpga-rtl-rules/scripts"
CLI = SCRIPTS_DIR / "fsk_wb.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import workbench_rtl_mutator as rtl_mutator  # noqa: E402
import workbench_vcd_slicer as vcd_slicer  # noqa: E402


def run_cli(*args, cwd=None):
    return subprocess.run(
        [sys.executable, "-B", str(CLI), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
        cwd=cwd,
    )


def write_text_lf(path: Path, text: str) -> None:
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        handle.write(text)


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


SAMPLE_VCD = """$date today $end
$version demo $end
$timescale 1ns $end
$scope module top $end
$var wire 1 ! i_clk $end
$var wire 1 ! clk_alias $end
$var wire 1 a i_rst_n $end
$var wire 1 b err_flag $end
$var wire 2 c state [1:0] $end
$var wire 4 d data [3:0] $end
$upscope $end
$enddefinitions $end
$dumpvars
0!
1!
1a
0b
b00 c
b0000 d
$end
#20
1!
1b
b01 c
b1010 d
#30
1!
0b
b00 c
b1010 d
#40
0!
b10 c
bxxxx d
#100
1!
1b
b11 c
b1x0z d
#110
1!
b11 c
#120
0!
0b
"""


def build_budget_vcd() -> str:
    lines = [
        "$timescale 1ns $end",
        "$scope module top $end",
        "$var wire 1 ! err_flag $end",
        "$upscope $end",
        "$enddefinitions $end",
        "$dumpvars",
        "0!",
        "$end",
    ]
    for step, time_value in enumerate(range(10, 201, 10), start=1):
        lines.append(f"#{time_value}")
        lines.append("1!" if step % 2 else "0!")
    return "\n".join(lines) + "\n"


MUT_SAMPLE_RTL = """// Comment: if (!i_rst_n) && i_ready <= 1'b1 must never be mutated
module mut_demo #(
    parameter int W = 8,
    parameter int P = (16 >= 8) ? 1 : 0,
    localparam int LIMIT = 16
) (
    input  logic       i_clk,
    input  logic       i_rst_n,
    input  logic       i_valid,
    input  logic       i_ready,
    input  logic [7:0] i_data,
    output logic [7:0] o_data,
    output logic       o_flag
);

    typedef enum logic [1:0] {S_IDLE = 2'b00, S_RUN = 2'b01} state_t;
    import demo_pkg::*;
    logic [7:0] cnt_q;
    logic [1:0] state_q;
    localparam int EXTRA = (8 == 8) ? 1 : 0;
    initial $display("if (!i_rst_n) && i_ready <= 1'b1");

    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) begin
            cnt_q <= 8'd0;
            state_q <= S_IDLE;
            o_flag <= 1'b0;
        end else if (i_valid && i_ready) begin
            if (cnt_q == 8'd15) begin
                cnt_q <= 8'd0;
            end else begin
                cnt_q <= cnt_q + 8'd1;
            end
        end
    end

    assign o_data = (state_q >= S_RUN) ? cnt_q : 8'd0;
    assign o_flag_next = (cnt_q <= 8'd7) || (state_q != S_IDLE);
endmodule
"""


MUT_EXEC_RTL = """// Comment: if (!i_rst_n) && i_ready <= 1'b1
module mut_exec (
    input  logic i_clk,
    input  logic i_rst_n,
    input  logic i_valid,
    input  logic i_ready,
    output logic o_hit,
    output logic o_flag
);
    localparam int P = 4;
    assign o_flag = 1'b1;
    always_ff @(posedge i_clk or negedge i_rst_n) begin
        if (!i_rst_n) begin
            o_hit <= 1'b0;
        end else if (i_valid && i_ready) begin
            if (P >= 2) begin
                o_hit <= 1'b1;
            end
        end
    end
endmodule
"""


def write_sim_helper(path: Path, body: str) -> None:
    write_text_lf(path, body)


class WaveSliceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.vcd = self.base / "sample.vcd"
        write_text_lf(self.vcd, SAMPLE_VCD)

    def run_slice(self, *args):
        proc = run_cli("wave-slice", *args)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_vcd_parse_window_initial_state_alias_and_dedupe(self):
        data = self.run_slice(
            self.vcd, "--fail-time", "100", "--pre", "50", "--post", "20", "--json"
        )
        self.assertEqual(data["tool"], "workbench_vcd_slicer")
        self.assertEqual(data["source"], str(self.vcd))
        self.assertEqual(data["timescale"], "1ns")
        self.assertEqual(data["fail_time"], 100)
        self.assertEqual(data["window"], [50, 120])
        self.assertFalse(data["truncated"])
        self.assertEqual(data["estimated_tokens"], vcd_slicer.estimate_tokens(data))

        # Same VCD symbol ID maps to two alias signals without overwriting.
        self.assertIn("top.i_clk", data["signals"])
        self.assertIn("top.clk_alias", data["signals"])

        initial = data["initial_state"]
        self.assertEqual(initial["top.i_clk"], "0")
        self.assertEqual(initial["top.clk_alias"], "0")
        self.assertEqual(initial["top.i_rst_n"], "1")
        self.assertEqual(initial["top.err_flag"], "0")
        self.assertEqual(initial["top.state[1:0]"], "0x2")
        self.assertEqual(initial["top.data[3:0]"], "bxxxx")

        events = data["events"]
        times = [event["t"] for event in events]
        self.assertEqual(times, sorted(times))
        self.assertNotIn(30, times)
        self.assertNotIn(40, times)
        self.assertNotIn(110, times)  # redundant same-value ld-none assignments skipped
        self.assertIn(100, times)
        self.assertIn(120, times)
        by_time = {event["t"]: event["changes"] for event in events}
        self.assertEqual(by_time[100]["top.i_clk"], "1")
        self.assertEqual(by_time[100]["top.clk_alias"], "1")
        self.assertEqual(by_time[100]["top.err_flag"], "1")
        self.assertEqual(by_time[100]["top.state[1:0]"], "0x3")
        self.assertEqual(by_time[100]["top.data[3:0]"], "b1x0z")
        self.assertNotIn("top.i_rst_n", by_time[100])
        self.assertEqual(by_time[120]["top.i_clk"], "0")
        self.assertEqual(by_time[120]["top.err_flag"], "0")

    def test_auto_priority_and_signal_filters(self):
        data = self.run_slice(
            self.vcd, "--fail-time", "100", "--pre", "50", "--post", "20",
            "--max-signals", "2",
        )
        self.assertEqual(len(data["signals"]), 2)
        self.assertIn("top.err_flag", data["signals"])
        self.assertIn("top.state[1:0]", data["signals"])

        filtered = self.run_slice(
            self.vcd, "--fail-time", "100", "--pre", "50", "--post", "20",
            "--signals", "stat,clk_alias",
        )
        self.assertEqual(set(filtered["signals"]), {"top.state[1:0]", "top.clk_alias"})
        for event in filtered["events"]:
            self.assertTrue(
                set(event["changes"]).issubset({"top.state[1:0]", "top.clk_alias"})
            )

        limited = self.run_slice(
            self.vcd, "--fail-time", "100", "--pre", "50", "--post", "20",
            "--signals", "state,data", "--max-signals", "1",
        )
        self.assertEqual(limited["signals"], ["top.state[1:0]"])

    def test_clk_period_auto_window_and_explicit_pre_post(self):
        data = self.run_slice(
            self.vcd, "--fail-time", "1000", "--clk-period", "10",
            "--signals", "state",
        )
        self.assertEqual(data["window"], [850, 1050])

        default_data = self.run_slice(
            self.vcd, "--fail-time", "500", "--signals", "state"
        )
        self.assertEqual(default_data["window"], [350, 550])

        explicit = self.run_slice(
            self.vcd, "--fail-time", "1000", "--clk-period", "10",
            "--pre", "20", "--post", "30", "--signals", "state",
        )
        self.assertEqual(explicit["window"], [980, 1030])

    def test_default_fail_time_uses_last_timestamp(self):
        data = self.run_slice(self.vcd, "--pre", "10", "--post", "5", "--signals", "state")
        self.assertEqual(data["fail_time"], 120)
        self.assertEqual(data["window"], [110, 125])

    def test_max_tokens_hard_budget_truncates_valid_json(self):
        budget_vcd = self.base / "budget.vcd"
        write_text_lf(budget_vcd, build_budget_vcd())
        data = self.run_slice(
            budget_vcd, "--fail-time", "100", "--pre", "100", "--post", "100",
            "--max-tokens", "160", "--json",
        )
        self.assertTrue(data["truncated"])
        self.assertLessEqual(data["estimated_tokens"], 160)
        self.assertEqual(data["estimated_tokens"], vcd_slicer.estimate_tokens(data))
        self.assertIn("top.err_flag", data["signals"])
        times = [event["t"] for event in data["events"]]
        self.assertIn(100, times)
        self.assertNotIn(10, times)
        self.assertNotIn(190, times)
        self.assertEqual(times, sorted(times))

    def test_output_file_and_error_exit_codes(self):
        out_file = self.base / "out/slice.json"
        proc = run_cli(
            "wave-slice", self.vcd, "--fail-time", "100", "--pre", "50",
            "--post", "20", "--signals", "state", "-o", out_file,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(out_file.is_file())
        file_data = json.loads(out_file.read_text(encoding="utf-8"))
        stdout_data = json.loads(proc.stdout)
        self.assertEqual(file_data["signals"], stdout_data["signals"])

        missing = run_cli("wave-slice", self.base / "no_such.vcd")
        self.assertNotEqual(missing.returncode, 0)
        self.assertIn("不存在", missing.stderr)

        garbage = self.base / "garbage.vcd"
        write_text_lf(garbage, "this is not a vcd file\n")
        invalid = run_cli("wave-slice", garbage)
        self.assertNotEqual(invalid.returncode, 0)
        self.assertIn("ERROR", invalid.stderr)

        too_small = run_cli("wave-slice", self.vcd, "--max-tokens", "30")
        self.assertEqual(too_small.returncode, 2, too_small.stderr)
        self.assertIn("[ERROR]", too_small.stderr)
        self.assertIn("60", too_small.stderr)

        blocker = self.base / "not_a_dir"
        write_text_lf(blocker, "x")
        unwritable = run_cli(
            "wave-slice", self.vcd, "--fail-time", "100", "--pre", "10",
            "--post", "10", "--signals", "state", "-o", blocker / "slice.json",
        )
        self.assertEqual(unwritable.returncode, 2, unwritable.stderr)
        self.assertIn("[ERROR]", unwritable.stderr)

        negative = run_cli(
            "wave-slice", self.vcd, "--fail-time", "100", "--pre", "-1",
            "--post", "10", "--signals", "state",
        )
        self.assertEqual(negative.returncode, 2, negative.stderr)
        self.assertIn("[ERROR]", negative.stderr)

    def test_no_whitespace_vector_and_real_tokens_split(self):
        vcd = self.base / "attached_tokens.vcd"
        write_text_lf(
            vcd,
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 ! data [3:0] $end\n"
            "$var real 64 % rval $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "$dumpvars\n"
            "b0000!\n"
            "r0.0%\n"
            "$end\n"
            "#10\n"
            "b1010!\n"
            "r1.5%\n"
            "#20\n"
            "b0000!\n",
        )
        data = self.run_slice(
            vcd, "--fail-time", "10", "--pre", "5", "--post", "5",
            "--signals", "data,rval", "--max-tokens", "200",
        )
        self.assertEqual(data["signals"], ["top.data[3:0]", "top.rval"])
        self.assertEqual(data["initial_state"]["top.data[3:0]"], "0x0")
        self.assertEqual(data["initial_state"]["top.rval"], "0.0")
        by_time = {event["t"]: event["changes"] for event in data["events"]}
        self.assertIn(10, by_time)
        self.assertEqual(by_time[10]["top.data[3:0]"], "0xa")
        self.assertEqual(by_time[10]["top.rval"], "1.5")
        self.assertEqual(vcd_slicer.last_vcd_timestamp(vcd), 20)

        invalid = self.base / "invalid_vector.vcd"
        write_text_lf(
            invalid,
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 ! data [3:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#10\n"
            "b2 !\n",
        )
        with self.assertRaises(vcd_slicer.VcdParseError):
            vcd_slicer.parse_vcd(invalid, fail_time=10, pre=5, post=5)

        missing_sym = self.base / "missing_symbol.vcd"
        write_text_lf(
            missing_sym,
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 ! data [3:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "#10\n"
            "b1010\n"
            "#20\n",
        )
        with self.assertRaises(vcd_slicer.VcdParseError):
            vcd_slicer.parse_vcd(missing_sym, fail_time=15, pre=10, post=10)

    def test_bit_expanded_var_select_names_are_preserved(self):
        vcd = self.base / "bit_expanded.vcd"
        write_text_lf(
            vcd,
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 1 p d [0] $end\n"
            "$var wire 1 q d [1] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "$dumpvars\n"
            "0p\n"
            "1q\n"
            "$end\n"
            "#10\n"
            "1p\n"
            "0q\n",
        )
        data = self.run_slice(
            vcd, "--fail-time", "10", "--pre", "5", "--post", "5",
            "--max-tokens", "200",
        )
        self.assertIn("top.d[0]", data["signals"])
        self.assertIn("top.d[1]", data["signals"])
        self.assertEqual(len([s for s in data["signals"] if s.startswith("top.d[")]), 2)
        self.assertEqual(data["initial_state"]["top.d[0]"], "0")
        self.assertEqual(data["initial_state"]["top.d[1]"], "1")
        by_time = {event["t"]: event["changes"] for event in data["events"]}
        self.assertEqual(by_time[10]["top.d[0]"], "1")
        self.assertEqual(by_time[10]["top.d[1]"], "0")

    def test_source_override_participates_in_budget(self):
        long_override = "C:/" + ("very_long_directory_name/" * 80) + "sim.wlf"
        loose = vcd_slicer.parse_vcd(
            self.vcd,
            fail_time=100,
            pre=50,
            post=20,
            max_tokens=2000,
            signal_patterns=["state"],
            source_override=long_override,
        )
        self.assertEqual(loose["source"], long_override)
        self.assertEqual(loose["estimated_tokens"], vcd_slicer.estimate_tokens(loose))
        self.assertLessEqual(loose["estimated_tokens"], 2000)

        tight = vcd_slicer.parse_vcd(
            self.vcd,
            fail_time=100,
            pre=50,
            post=20,
            max_tokens=80,
            signal_patterns=["state"],
            source_override=long_override,
        )
        self.assertTrue(tight["truncated"])
        self.assertLessEqual(tight["estimated_tokens"], 80)
        self.assertEqual(tight["estimated_tokens"], vcd_slicer.estimate_tokens(tight))
        self.assertNotEqual(tight["source"], long_override)

    def test_questa_bin_file_matching_does_not_cross_resolve(self):
        tool_dir = self.base / "questa"
        tool_dir.mkdir(parents=True)
        wlfman = tool_dir / "wlfman.exe"
        wlf2vcd = tool_dir / "wlf2vcd.exe"
        wlfman.write_bytes(b"wlfman")
        wlf2vcd.write_bytes(b"wlf2vcd")

        self.assertEqual(vcd_slicer.find_questa_tool("wlf2vcd", wlfman), wlf2vcd)
        self.assertEqual(vcd_slicer.find_questa_tool("wlfman", wlfman), wlfman)
        self.assertEqual(vcd_slicer.find_questa_tool("wlf2vcd", tool_dir), wlf2vcd)
        self.assertEqual(vcd_slicer.find_questa_tool("wlf2vcd", wlf2vcd), wlf2vcd)

    def test_wlf_negative_start_clamped_and_source_override(self):
        wlf = self.base / "sim.wlf"
        wlf.write_bytes(b"not a real wlf")
        tool_dir = self.base / "questa_tools"
        tool_dir.mkdir(parents=True)
        for name in ("wlfman.exe", "wlf2vcd.exe"):
            (tool_dir / name).write_bytes(name.encode("ascii"))
        minimal_vcd = (
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 1 ! err_flag $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "$dumpvars\n"
            "0!\n"
            "$end\n"
            "#0\n"
            "1!\n"
            "#10\n"
            "0!\n"
        )
        commands = []
        original_find = vcd_slicer.find_questa_tool
        original_run = vcd_slicer._run_external

        def fake_find(exe_name, questa_bin=None):
            return tool_dir / f"{exe_name}.exe"

        def fake_run(cmd, label):
            commands.append((label, list(cmd)))
            if label == "wlf2vcd":
                out = Path(cmd[cmd.index("-o") + 1])
                out.write_text(minimal_vcd, encoding="utf-8", newline="\n")

        vcd_slicer.find_questa_tool = fake_find
        vcd_slicer._run_external = fake_run
        try:
            result = vcd_slicer.slice_wlf(
                wlf,
                fail_time=5,
                pre=50,
                post=10,
                work_dir=self.base / "wlf_work",
                max_tokens=200,
            )
        finally:
            vcd_slicer.find_questa_tool = original_find
            vcd_slicer._run_external = original_run
        filter_cmd = next(cmd for label, cmd in commands if label == "wlfman filter")
        self.assertEqual(filter_cmd[filter_cmd.index("-begin") + 1], "0")
        self.assertEqual(filter_cmd[filter_cmd.index("-end") + 1], "15")
        self.assertEqual(result["window"], [0, 15])
        self.assertEqual(result["source"], str(wlf))
        self.assertEqual(result["estimated_tokens"], vcd_slicer.estimate_tokens(result))

        with self.assertRaises(vcd_slicer.SlicerError):
            vcd_slicer.slice_wlf(
                wlf,
                fail_time=5,
                pre=-1,
                post=10,
                work_dir=self.base / "wlf_work",
                max_tokens=200,
            )

    def test_wlf_default_work_dir_selection(self):
        build_wlf = self.base / "subsys/build/mod_a/sim.wlf"
        build_wlf.parent.mkdir(parents=True, exist_ok=True)
        build_wlf.write_bytes(b"x")
        default_build = vcd_slicer._default_wlf_work_dir(build_wlf)
        self.assertEqual(
            default_build,
            build_wlf.resolve().parent / f"wave_slice_{os.getpid()}",
        )
        other_wlf = self.base / "var/sim.wlf"
        other_wlf.parent.mkdir(parents=True, exist_ok=True)
        other_wlf.write_bytes(b"x")
        default_temp = vcd_slicer._default_wlf_work_dir(other_wlf)
        self.assertEqual(
            default_temp,
            Path(tempfile.gettempdir())
            / "fsk_wb_wave_slice"
            / f"run_{os.getpid()}",
        )

    def test_last_vcd_timestamp_skips_comments_and_symbol_ids(self):
        vcd = self.base / "comment_ts.vcd"
        write_text_lf(
            vcd,
            "$timescale 1ns $end\n"
            "$scope module top $end\n"
            "$var wire 4 ! data [3:0] $end\n"
            "$upscope $end\n"
            "$enddefinitions $end\n"
            "$comment #999 $end\n"
            "#10\n"
            "b1010 #0\n"
            "$comment multiline #555\n"
            "$end\n"
            "#20\n"
            "b0000 !\n"
            "#30\n",
        )
        self.assertEqual(vcd_slicer.last_vcd_timestamp(vcd), 30)

    def test_wlf_missing_questa_tools_reports_error(self):
        fake_wlf = self.base / "sim.wlf"
        fake_wlf.write_bytes(b"not a real wlf")
        original_find = vcd_slicer.find_questa_tool
        try:
            vcd_slicer.find_questa_tool = lambda *_args, **_kwargs: None
            with self.assertRaises(vcd_slicer.SlicerError) as ctx:
                vcd_slicer.slice_wlf(
                    fake_wlf,
                    fail_time=100,
                    pre=10,
                    post=10,
                    work_dir=self.base / "work",
                )
            self.assertIn("wlfman", str(ctx.exception))
        finally:
            vcd_slicer.find_questa_tool = original_find


class RtlMutatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.base = Path(self.tmp.name)
        self.rtl = self.base / "rtl/mut_demo.sv"
        self.rtl.parent.mkdir(parents=True)
        write_text_lf(self.rtl, MUT_SAMPLE_RTL)
        self.work = self.base / "work"

    def dry_run(self, *extra, rtl=None):
        target = rtl or self.rtl
        proc = run_cli(
            "mutate", target, "--dry-run", "--work-dir", self.work,
            "--max-mutants", "12", "--seed", "42", "--json", *extra,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_five_operator_candidates_and_comment_string_param_skips(self):
        data = self.dry_run()
        self.assertEqual(data["tool"], "workbench_rtl_mutator")
        self.assertEqual(data["rtl_file"], str(self.rtl))
        self.assertEqual(data["baseline_passed"], None)
        operators = {m["operator"] for m in data["mutants"]}
        self.assertEqual(
            operators,
            {
                "MUT_DROP_RST",
                "MUT_DROP_STALL_GUARD",
                "MUT_BOUNDARY_OP",
                "MUT_LOGIC_OP",
                "MUT_CONST_FLIP",
            },
        )
        candidates = rtl_mutator.scan_mutants(MUT_SAMPLE_RTL)
        self.assertEqual(data["total_candidates"], len(candidates))
        self.assertEqual(data["selected_count"], len(data["mutants"]))

        lines = MUT_SAMPLE_RTL.splitlines()
        skipped_fragments = (
            "// Comment:",
            "initial $display",
            "parameter int",
            "localparam int",
            "typedef enum",
            "import demo_pkg",
        )
        skipped_lines = {
            idx + 1
            for idx, line in enumerate(lines)
            if any(fragment in line for fragment in skipped_fragments)
        }
        for mutant in data["mutants"]:
            self.assertNotIn(mutant["line"], skipped_lines, mutant)

        # Nonblocking assignments (including 'q <= d;') must never be boundary-mutated.
        nonblocking_lines = {
            idx + 1
            for idx, line in enumerate(lines)
            if ("<=" in line and "if" not in line and "assign" not in line)
        }
        boundary_lines = {
            m["line"] for m in candidates if m["operator"] == "MUT_BOUNDARY_OP"
        }
        self.assertTrue(nonblocking_lines)
        self.assertTrue(boundary_lines)
        self.assertTrue(boundary_lines.isdisjoint(nonblocking_lines))
        for mutant in candidates:
            if mutant["operator"] == "MUT_BOUNDARY_OP":
                self.assertNotIn(mutant["line"], nonblocking_lines)

        # Reset / stall mutations preserve exact line/before/after semantics.
        reset_mutants = [m for m in candidates if m["operator"] == "MUT_DROP_RST"]
        self.assertEqual(len(reset_mutants), 1)
        self.assertIn("i_rst_n", reset_mutants[0]["before"])
        self.assertIn("1'b0", reset_mutants[0]["after"])
        stall_mutants = [
            m for m in candidates if m["operator"] == "MUT_DROP_STALL_GUARD"
        ]
        self.assertEqual(len(stall_mutants), 1)
        self.assertIn("i_ready", stall_mutants[0]["before"])
        self.assertEqual(stall_mutants[0]["after"], "&& 1'b1")

        # Comment / string / parameter operators never become candidates.
        for mutant in candidates:
            self.assertNotIn("//", mutant["before"])
            self.assertNotIn("$display", mutant["before"])
            self.assertNotIn("parameter", mutant["before"])

    def test_dry_run_is_deterministic_and_prioritizes_critical_operators(self):
        first = self.dry_run("--max-mutants", "2")
        second = self.dry_run("--max-mutants", "2")
        self.assertEqual(first["selected_count"], 2)
        self.assertEqual(
            [(m["id"], m["operator"], m["line"], m["before"], m["after"])
             for m in first["mutants"]],
            [(m["id"], m["operator"], m["line"], m["before"], m["after"])
             for m in second["mutants"]],
        )
        operators = {m["operator"] for m in first["mutants"]}
        self.assertIn("MUT_DROP_RST", operators)
        self.assertIn("MUT_DROP_STALL_GUARD", operators)
        self.assertFalse(self.work.exists())

        capped = self.dry_run("--max-mutants", "3")
        self.assertEqual(capped["selected_count"], 3)
        self.assertLessEqual(capped["selected_count"], 3)

    def test_auto_work_dir_resolution_and_missing_work_dir_error(self):
        subsystem = self.base / "subsys"
        rtl = subsystem / "mod_a/rtl/mut_exec.sv"
        rtl.parent.mkdir(parents=True)
        write_text_lf(rtl, MUT_EXEC_RTL)
        write_text_lf(subsystem / ".fpga-workbench.json", json.dumps({"kind": "subsystem"}))
        write_text_lf(subsystem / "mod_a/.fpga-workbench.json", json.dumps({"kind": "module"}))
        proc = run_cli(
            "mutate", rtl, "--dry-run", "--max-mutants", "2", "--seed", "7", "--json"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(
            Path(data["work_dir"]).resolve(),
            (subsystem / "build/mod_a/verif/mutate").resolve(),
        )
        self.assertFalse((subsystem / "build").exists())

        # RTL directory matching is case-insensitive when manifests are valid.
        rtl_upper = subsystem / "mod_b/RTL/mut_exec.sv"
        rtl_upper.parent.mkdir(parents=True)
        write_text_lf(rtl_upper, MUT_EXEC_RTL)
        write_text_lf(subsystem / "mod_b/.fpga-workbench.json", json.dumps({"kind": "module"}))
        self.assertEqual(
            rtl_mutator.resolve_work_dir(rtl_upper, None),
            (subsystem / "build/mod_b/verif/mutate").resolve(),
        )

        standalone = self.base / "standalone.sv"
        write_text_lf(standalone, MUT_SAMPLE_RTL)
        dry = run_cli("mutate", standalone, "--dry-run", "--json")
        self.assertEqual(dry.returncode, 0, dry.stderr)
        dry_data = json.loads(dry.stdout)
        self.assertIsNone(dry_data["work_dir"])
        self.assertGreater(dry_data["selected_count"], 0)

        # Non-standard directory or wrong manifest kind refuses default work_dir.
        nonstandard = self.base / "not_a_subsystem/mod_c/rtl/mut_exec.sv"
        nonstandard.parent.mkdir(parents=True)
        write_text_lf(nonstandard, MUT_EXEC_RTL)
        with self.assertRaises(rtl_mutator.MutatorError):
            rtl_mutator.resolve_work_dir(nonstandard, None)
        write_text_lf(
            self.base / "not_a_subsystem/mod_c/.fpga-workbench.json",
            json.dumps({"kind": "subsystem"}),
        )
        write_text_lf(
            self.base / "not_a_subsystem/.fpga-workbench.json",
            json.dumps({"kind": "subsystem"}),
        )
        with self.assertRaises(rtl_mutator.MutatorError):
            rtl_mutator.resolve_work_dir(nonstandard, None)
        helper = self.base / "pass_sim.py"
        write_sim_helper(helper, "import sys\nsys.exit(0)\n")
        sim_cmd = f'"{sys.executable}" "{helper}" {{mutated_file}}'
        bad = run_cli("mutate", nonstandard, "--sim-cmd", sim_cmd, "--json")
        self.assertEqual(bad.returncode, 2, bad.stderr)
        self.assertIn("--work-dir", bad.stderr)

    def test_relative_work_dir_executes_with_resolved_absolute_paths(self):
        rtl = self.base / "rtl/mut_exec.sv"
        rtl.parent.mkdir(parents=True, exist_ok=True)
        write_text_lf(rtl, MUT_EXEC_RTL)
        helper = self.base / "abs_path_sim.py"
        write_sim_helper(
            helper,
            "import sys\n"
            "from pathlib import Path\n"
            "mutated = Path(sys.argv[1])\n"
            "work = Path(sys.argv[2])\n"
            "if not mutated.is_absolute() or not work.is_absolute():\n"
            "    sys.exit(2)\n"
            "if not mutated.is_file():\n"
            "    sys.exit(3)\n"
            "if Path.cwd().resolve() != work.resolve():\n"
            "    sys.exit(4)\n"
            "sys.exit(1 if \"if (1'b0)\" in mutated.read_text(encoding='utf-8') else 0)\n",
        )
        sim_cmd = f'"{sys.executable}" "{helper}" {{mutated_file}} {{work_dir}}'
        before = sha256(rtl)
        proc = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", "rel_work",
            "--max-mutants", "1", "--seed", "42", "--json",
            cwd=self.base,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        expected_work = (self.base / "rel_work").resolve()
        self.assertEqual(data["work_dir"], str(expected_work))
        self.assertTrue(data["baseline_passed"])
        self.assertEqual(data["mutants"][0]["status"], "KILLED")
        slot = expected_work / "mutated_rtl" / rtl.name
        self.assertTrue(slot.is_file())
        self.assertEqual(sha256(rtl), before)

    def test_stall_guard_ignores_calls_indexes_members_and_already_done(self):
        text = (
            "module stall_guard_demo (\n"
            "    input logic i_clk,\n"
            "    input logic i_valid,\n"
            "    input logic i_ready,\n"
            "    input logic [3:0] req,\n"
            "    input logic [3:0] ready_flag,\n"
            "    input logic already_done,\n"
            "    output logic o_a,\n"
            "    output logic o_b,\n"
            "    output logic o_c,\n"
            "    output logic o_d,\n"
            "    output logic o_e,\n"
            "    output logic o_f\n"
            ");\n"
            "    function automatic logic ready_ok(input logic x);\n"
            "        ready_ok = x;\n"
            "    endfunction\n"
            "    assign o_a = i_valid && ready_ok(req[0]);\n"
            "    assign o_b = i_valid && ready_flag[0];\n"
            "    assign o_c = i_valid && already_done;\n"
            "    assign o_d = i_valid && bus.ready;\n"
            "    assign o_e = i_valid && i_ready;\n"
            "    assign o_f = i_valid && (i_ready);\n"
            "endmodule\n"
        )
        candidates = rtl_mutator.scan_mutants(text)
        stall = [
            m for m in candidates if m["operator"] == rtl_mutator.MUT_DROP_STALL_GUARD
        ]
        lines = text.splitlines()

        def line_of(fragment):
            return next(i + 1 for i, line in enumerate(lines) if fragment in line)

        stall_lines = {m["line"] for m in stall}
        for fragment in (
            "ready_ok(req[0])",
            "ready_flag[0]",
            "already_done",
            "bus.ready",
        ):
            with self.subTest(fragment=fragment):
                self.assertNotIn(line_of(fragment), stall_lines)
        self.assertIn(line_of("&& i_ready;"), stall_lines)
        self.assertIn(line_of("&& (i_ready);"), stall_lines)
        self.assertEqual(len(stall), 2)
        self.assertEqual(
            {m["before"] for m in stall},
            {"&& i_ready", "&& (i_ready)"},
        )

    def test_const_flip_skips_case_labels_and_label_lists(self):
        text = (
            "module case_demo (\n"
            "    input logic i_sel,\n"
            "    output logic [1:0] o_y,\n"
            "    output logic o_z\n"
            ");\n"
            "    always_comb begin\n"
            "        unique case (i_sel)\n"
            "            1'b0: o_y = 2'b00;\n"
            "            1'b1: o_y = 2'b01;\n"
            "            default: o_y = 2'b10;\n"
            "        endcase\n"
            "    end\n"
            "    always_comb begin\n"
            "        case (i_sel)\n"
            "            1'b0, 1'b1: o_z = 1'b0;\n"
            "            default: o_z = 1'b1;\n"
            "        endcase\n"
            "    end\n"
            "endmodule\n"
        )
        candidates = rtl_mutator.scan_mutants(text)
        const = [m for m in candidates if m["operator"] == rtl_mutator.MUT_CONST_FLIP]
        lines = text.splitlines()

        def line_of(fragment):
            return next(i + 1 for i, line in enumerate(lines) if fragment in line)

        const_lines = {m["line"] for m in const}
        self.assertNotIn(line_of("1'b0: o_y"), const_lines)
        self.assertNotIn(line_of("1'b1: o_y"), const_lines)
        self.assertEqual(len(const), 2, const)
        self.assertEqual(
            const_lines,
            {line_of("1'b0, 1'b1: o_z"), line_of("default: o_z")},
        )

    def test_for_header_blocking_assign_never_mutates_loop_body_nba(self):
        text = (
            "module nba_loop_demo (\n"
            "    input logic i_clk,\n"
            "    input logic [7:0] d,\n"
            "    input logic i_a,\n"
            "    input logic i_b,\n"
            "    output logic [7:0] q,\n"
            "    output logic o_y,\n"
            "    output logic o_z\n"
            ");\n"
            "    always_ff @(posedge i_clk) begin\n"
            "        for (int i = 0; i < 8; i = i + 1) begin\n"
            "            q[i] <= d[i];\n"
            "        end\n"
            "    end\n"
            "    always_ff @(posedge i_clk) begin\n"
            "        if (i_a == i_b) q[0] <= 1'b0;\n"
            "    end\n"
            "    assign o_y = i_a ? 1'b0 : 1'b1;\n"
            "    assign o_z = i_a &&\n"
            "                 i_ready;\n"
            "endmodule\n"
        )
        candidates = rtl_mutator.scan_mutants(text)
        lines = text.splitlines()

        def line_of(fragment):
            return next(i + 1 for i, line in enumerate(lines) if fragment in line)

        boundary = [m for m in candidates if m["operator"] == rtl_mutator.MUT_BOUNDARY_OP]
        nba_lines = {line_of("q[i] <= d[i];"), line_of("q[0] <= 1'b0;")}
        for m in boundary:
            if m["before"] == "<=":
                self.assertNotIn(m["line"], nba_lines, f"误改非阻塞赋值 <=: {m}")
        # Ternary true branch 1'b0 and false branch 1'b1 must BOTH be mutated
        tern_line = line_of("i_a ? 1'b0 : 1'b1;")
        tern_consts = [
            m for m in candidates
            if m["operator"] == rtl_mutator.MUT_CONST_FLIP and m["line"] == tern_line
        ]
        self.assertEqual(len(tern_consts), 2, tern_consts)
        # Multiline && i_ready must produce MUT_DROP_STALL_GUARD
        stall = [m for m in candidates if m["operator"] == rtl_mutator.MUT_DROP_STALL_GUARD]
        self.assertEqual(len(stall), 1, stall)

    def test_refuses_in_place_overwrite_when_rtl_is_sandbox_slot_and_resolves_rtl_path(self):
        work_dir = self.base / "wb_slot"
        slot_dir = work_dir / "mutated_rtl"
        slot_dir.mkdir(parents=True, exist_ok=True)
        slot_rtl = slot_dir / "same_slot.sv"
        original = "module same_slot(input logic i_rst_n, output logic o_q);\n    always_ff @(posedge i_clk) if (!i_rst_n) o_q <= 1'b0;\nendmodule\n"
        slot_rtl.write_text(original, encoding="utf-8")
        proc = run_cli(
            "mutate", slot_rtl, "--work-dir", work_dir,
            "--sim-cmd", f'"{sys.executable}" -c "import sys; sys.exit(0)"',
            "--json",
            cwd=self.base,
        )
        self.assertEqual(proc.returncode, 2)
        self.assertIn("拒绝原地覆写", proc.stderr)
        self.assertEqual(slot_rtl.read_text(encoding="utf-8"), original)

        # Relative rtl_file path in --dry-run must report resolved absolute rtl_file
        rel_rtl = self.base / "rel_check.sv"
        rel_rtl.write_text(original, encoding="utf-8")
        dry = run_cli("mutate", "rel_check.sv", "--dry-run", "--json", cwd=self.base)
        self.assertEqual(dry.returncode, 0, dry.stderr)
        self.assertEqual(json.loads(dry.stdout)["rtl_file"], str(rel_rtl.resolve()))

    def test_boundary_op_covers_procedural_rhs_and_loop_conditions(self):
        text = (
            "module proc_boundary_demo (\n"
            "    input logic i_clk,\n"
            "    input logic [7:0] cnt,\n"
            "    input logic [7:0] lim,\n"
            "    output logic y,\n"
            "    output logic q\n"
            ");\n"
            "    localparam int LIMIT = 16;\n"
            "    integer i;\n"
            "    always_comb begin\n"
            "        y = (cnt >= LIMIT);\n"
            "    end\n"
            "    always_ff @(posedge i_clk) begin\n"
            "        q <= cnt[0];\n"
            "    end\n"
            "    always_comb begin\n"
            "        for (i = 0; i < 4; i = i + 1) begin\n"
            "            y = (cnt > i);\n"
            "        end\n"
            "    end\n"
            "    always_comb begin\n"
            "        while (cnt < lim) begin\n"
            "            y = 1'b0;\n"
            "        end\n"
            "    end\n"
            "endmodule\n"
        )
        candidates = rtl_mutator.scan_mutants(text)
        boundary = [
            m for m in candidates if m["operator"] == rtl_mutator.MUT_BOUNDARY_OP
        ]
        lines = text.splitlines()

        def line_of(fragment):
            return next(i + 1 for i, line in enumerate(lines) if fragment in line)

        self.assertIn(">=", {m["before"] for m in boundary})
        self.assertIn(">", {m["before"] for m in boundary})
        self.assertIn("<", {m["before"] for m in boundary})
        self.assertIn(line_of("y = (cnt >= LIMIT);"), {m["line"] for m in boundary})
        self.assertIn(line_of("for (i = 0; i < 4"), {m["line"] for m in boundary})
        self.assertIn(line_of("while (cnt < lim)"), {m["line"] for m in boundary})
        nonblocking_line = line_of("q <= cnt[0];")
        self.assertNotIn(nonblocking_line, {m["line"] for m in boundary})
        self.assertNotIn("<=", {m["before"] for m in boundary})

    def test_stratified_sampling_does_not_starve_non_critical_operators(self):
        text = (
            "module strat_demo (\n"
            "    input logic i_clk,\n"
            "    input logic i_rst_n,\n"
            "    input logic i_ready,\n"
            "    input logic i_valid,\n"
            "    input logic i_a,\n"
            "    input logic i_b,\n"
            "    output logic o_rst,\n"
            "    output logic o_s1,\n"
            "    output logic o_s2,\n"
            "    output logic o_s3,\n"
            "    output logic o_s4,\n"
            "    output logic o_cmp,\n"
            "    output logic o_logic,\n"
            "    output logic o_const\n"
            ");\n"
            "    always_ff @(posedge i_clk) begin\n"
            "        if (!i_rst_n) begin\n"
            "            o_rst <= 1'b0;\n"
            "        end\n"
            "    end\n"
            "    assign o_s1 = i_valid && i_ready;\n"
            "    assign o_s2 = i_valid && i_ready;\n"
            "    assign o_s3 = i_valid && i_ready;\n"
            "    assign o_s4 = i_valid && i_ready;\n"
            "    assign o_cmp = (i_a == i_b);\n"
            "    assign o_logic = i_a || i_b;\n"
            "    assign o_const = 1'b1;\n"
            "endmodule\n"
        )
        candidates = rtl_mutator.scan_mutants(text)
        selected = rtl_mutator.select_mutants(candidates, 6, 42)
        self.assertEqual(len(selected), 6)
        self.assertEqual(
            {m["operator"] for m in selected},
            set(rtl_mutator.ALL_OPERATORS),
        )
        critical_selected = [
            m
            for m in selected
            if m["operator"] in rtl_mutator.CRITICAL_OPERATORS
        ]
        self.assertEqual(len(critical_selected), 3)

    def test_critical_kill_rate_null_when_no_critical_candidates(self):
        rtl = self.base / "rtl/noncrit_demo.sv"
        rtl.parent.mkdir(parents=True, exist_ok=True)
        write_text_lf(
            rtl,
            "module noncrit_demo (\n"
            "    input logic i_a,\n"
            "    input logic i_b,\n"
            "    output logic o_y,\n"
            "    output logic o_z\n"
            ");\n"
            "    assign o_y = (i_a == i_b);\n"
            "    assign o_z = 1'b1;\n"
            "endmodule\n",
        )
        proc = run_cli(
            "mutate", rtl, "--dry-run", "--max-mutants", "4", "--seed", "42", "--json"
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["critical_total"], 0)
        self.assertIsNone(data["critical_kill_rate"])
        self.assertIn("null", proc.stdout)

    def test_zero_candidates_min_kill_rate_hint_without_failure(self):
        rtl = self.base / "rtl/no_cand_demo.sv"
        rtl.parent.mkdir(parents=True, exist_ok=True)
        write_text_lf(
            rtl,
            "module no_cand_demo (\n"
            "    input logic i_a,\n"
            "    output logic o_y\n"
            ");\n"
            "    assign o_y = i_a;\n"
            "endmodule\n",
        )
        helper = self.base / "zero_pass_sim.py"
        write_sim_helper(helper, "import sys\nsys.exit(0)\n")
        sim_cmd = f'"{sys.executable}" "{helper}" {{mutated_file}}'
        proc = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", self.base / "zero_work",
            "--min-kill-rate", "0.5", "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["total_candidates"], 0)
        self.assertEqual(data["selected_count"], 0)
        self.assertIsNone(data["critical_kill_rate"])
        self.assertIn("--min-kill-rate", proc.stderr)
        self.assertIn("候选", proc.stderr)

    def _exec_fixture(self):
        rtl = self.base / "rtl/mut_exec.sv"
        rtl.parent.mkdir(parents=True, exist_ok=True)
        write_text_lf(rtl, MUT_EXEC_RTL)
        helper = self.base / "sim_helper.py"
        write_sim_helper(
            helper,
            "import sys, time\n"
            "from pathlib import Path\n"
            "text = Path(sys.argv[1]).read_text(encoding='utf-8')\n"
            "if \"if (1'b0)\" in text:\n"
            "    sys.exit(1)\n"
            "if \"&& 1'b1\" in text:\n"
            "    sys.exit(1)\n"
            "if '||' in text:\n"
            "    sys.exit(1)\n"
            "if 'P > 2' in text:\n"
            "    sys.exit(0)\n"
            "if \"assign o_flag = 1'b0\" in text:\n"
            "    time.sleep(2)\n"
            "    sys.exit(0)\n"
            "sys.exit(0)\n",
        )
        sim_cmd = f'"{sys.executable}" "{helper}" {{mutated_file}}'
        return rtl, sim_cmd

    def test_killed_survived_timeout_and_sha_unchanged(self):
        rtl, sim_cmd = self._exec_fixture()
        before = sha256(rtl)
        work = self.base / "exec_work"
        proc = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", work,
            "--max-mutants", "12", "--seed", "42", "--timeout", "1", "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["baseline_passed"])
        self.assertEqual(data["selected_count"], data["total_candidates"])
        statuses = [m["status"] for m in data["mutants"]]
        self.assertIn("KILLED", statuses)
        self.assertIn("SURVIVED", statuses)
        self.assertIn("TIMEOUT", statuses)
        self.assertEqual(
            data["killed"] + data["survived"] + data["timeout"],
            data["selected_count"],
        )
        self.assertEqual(data["timeout"], 1)
        self.assertEqual(data["killed"], statuses.count("KILLED"))
        self.assertEqual(data["survived"], statuses.count("SURVIVED"))
        self.assertEqual(data["critical_total"], 2)
        self.assertEqual(data["critical_killed"], 2)
        self.assertAlmostEqual(data["critical_kill_rate"], 1.0)
        self.assertAlmostEqual(
            data["kill_rate"], data["killed"] / data["selected_count"]
        )
        timeout_entry = next(m for m in data["mutants"] if m["status"] == "TIMEOUT")
        self.assertIsNone(timeout_entry["returncode"])
        self.assertEqual(sha256(rtl), before)
        self.assertEqual(data["rtl_sha256_before"], data["rtl_sha256_after"])
        slot = work / "mutated_rtl/mut_exec.sv"
        self.assertTrue(slot.is_file())
        self.assertNotEqual(slot.read_text(encoding="utf-8"), MUT_EXEC_RTL)

    def test_baseline_failure_exits_two(self):
        rtl = self.base / "rtl/mut_exec.sv"
        rtl.parent.mkdir(parents=True, exist_ok=True)
        write_text_lf(rtl, MUT_EXEC_RTL)
        helper = self.base / "fail_sim.py"
        write_sim_helper(helper, "import sys\nsys.exit(1)\n")
        sim_cmd = f'"{sys.executable}" "{helper}" {{mutated_file}}'
        before = sha256(rtl)
        proc = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", self.base / "fail_work",
            "--max-mutants", "2", "--json",
        )
        self.assertEqual(proc.returncode, 2, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertFalse(data["baseline_passed"])
        self.assertEqual(sha256(rtl), before)

    def test_min_kill_rate_and_strict_critical_gates(self):
        rtl = self.base / "rtl/mut_exec.sv"
        rtl.parent.mkdir(parents=True, exist_ok=True)
        write_text_lf(rtl, MUT_EXEC_RTL)
        helper = self.base / "pass_sim.py"
        write_sim_helper(helper, "import sys\nsys.exit(0)\n")
        sim_cmd = f'"{sys.executable}" "{helper}" {{mutated_file}}'
        work = self.base / "gate_work"

        proc = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", work,
            "--max-mutants", "2", "--json",
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["killed"], 0)
        self.assertEqual(report["survived"], 2)
        self.assertEqual(report["critical_total"], 2)
        self.assertEqual(report["critical_killed"], 0)

        failed_rate = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", work,
            "--max-mutants", "2", "--min-kill-rate", "0.5", "--json",
        )
        self.assertEqual(failed_rate.returncode, 1, failed_rate.stderr)

        passed_rate = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", work,
            "--max-mutants", "2", "--min-kill-rate", "0.0", "--json",
        )
        self.assertEqual(passed_rate.returncode, 0, passed_rate.stderr)

        strict = run_cli(
            "mutate", rtl, "--sim-cmd", sim_cmd, "--work-dir", work,
            "--max-mutants", "2", "--strict-critical", "--json",
        )
        self.assertEqual(strict.returncode, 1, strict.stderr)

    def test_json_output_file(self):
        out = self.base / "reports/mutate.json"
        proc = run_cli(
            "mutate", self.rtl, "--dry-run", "--work-dir", self.work,
            "--max-mutants", "3", "--seed", "42", "-o", out,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertTrue(out.is_file())
        data = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(data["tool"], "workbench_rtl_mutator")
        self.assertEqual(data["selected_count"], 3)


class CliRoutingAndSafetyTests(unittest.TestCase):
    def test_fsk_wb_help_routes_new_subcommands(self):
        slice_help = run_cli("wave-slice", "--help")
        self.assertEqual(slice_help.returncode, 0, slice_help.stderr)
        self.assertIn("--max-tokens", slice_help.stdout)
        self.assertIn("最小 60", slice_help.stdout)
        self.assertIn("--fail-time", slice_help.stdout)
        self.assertIn("--questa-bin", slice_help.stdout)

        mutate_help = run_cli("mutate", "--help")
        self.assertEqual(mutate_help.returncode, 0, mutate_help.stderr)
        self.assertIn("--sim-cmd", mutate_help.stdout)
        self.assertIn("--dry-run", mutate_help.stdout)
        self.assertIn("--strict-critical", mutate_help.stdout)

    def test_no_permanent_delete_api_in_new_tool_sources(self):
        forbidden = [
            "os." + "remove",
            "os." + "unlink",
            "." + "unlink(",
            "shutil." + "rmtree",
        ]
        for name in ("workbench_vcd_slicer.py", "workbench_rtl_mutator.py"):
            source = (SCRIPTS_DIR / name).read_text(encoding="utf-8")
            for token in forbidden:
                with self.subTest(script=name, token=token):
                    self.assertNotIn(token, source)
        self.assertNotIn("pyslang", (SCRIPTS_DIR / "workbench_vcd_slicer.py").read_text(encoding="utf-8"))
        self.assertNotIn("pyslang", (SCRIPTS_DIR / "workbench_rtl_mutator.py").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
