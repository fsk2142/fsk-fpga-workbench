"""Phase 3B gate tests: OOC gate, path slicer, release audit, coverage parser, verif assets."""

import json
import math
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = PLUGIN_ROOT / "skills/fpga-rtl-rules"
SCRIPTS_DIR = SKILL_ROOT / "scripts"
CLI = SCRIPTS_DIR / "fsk_wb.py"
VERIF_ASSETS = PLUGIN_ROOT / "skills/fpga-verif-flow/assets"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import workbench_cov_parser as cov_parser  # noqa: E402
import workbench_doc  # noqa: E402
import workbench_ooc_gate as ooc_gate  # noqa: E402
import workbench_path_slicer as path_slicer  # noqa: E402


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-B", str(CLI), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


class OocGateTests(unittest.TestCase):
    def test_timing_calibration_families_and_verdicts(self):
        self.assertEqual(ooc_gate.classify_device_family("xc7a100tfgg484-2"), ("7series", 2))
        self.assertEqual(ooc_gate.classify_device_family("xcku040-ffva1156-1-e"), ("ultrascale_plus", 1))
        self.assertEqual(ooc_gate.classify_device_family("xcvc1902-vsvd1760-2mp-e-S"), ("versal", 2))

        s7 = ooc_gate.evaluate_timing_calibration("xc7a100tfgg484-2", 10.0, 2.1, 15)
        self.assertEqual(s7["n_green"], 15)
        self.assertEqual(s7["n_red"], 17)
        self.assertAlmostEqual(s7["wns_green"], 2.0)
        self.assertAlmostEqual(s7["wns_yellow"], 1.2)
        self.assertEqual(s7["verdict"], "PASS")
        self.assertTrue(s7["calibrated"])
        self.assertFalse(s7["provisional"])

        usp = ooc_gate.evaluate_timing_calibration("xcku040-ffva1156-1-e", 8.0, 1.8, 15)
        self.assertEqual(usp["n_green"], 15)
        self.assertEqual(usp["n_red"], 18)
        self.assertAlmostEqual(usp["k_spd"], 1.18)
        self.assertAlmostEqual(usp["wns_green"], 1.6)
        self.assertEqual(usp["verdict"], "PASS")

        versal = ooc_gate.evaluate_timing_calibration("xcvc1902-vsvd1760-2mp-e-S", 8.0, 1.8, 20)
        self.assertEqual(versal["family"], "versal")
        self.assertEqual(versal["n_green"], 22)
        self.assertEqual(versal["n_red"], 26)
        self.assertEqual(versal["verdict"], "PASS")
        self.assertTrue(versal["provisional"])
        self.assertFalse(versal["calibrated"])

        warn_wns = ooc_gate.evaluate_timing_calibration("xc7a100tfgg484-2", 10.0, 1.5, 10)
        self.assertEqual(warn_wns["verdict"], "WARN")
        self.assertTrue(any("WNS_green" in reason for reason in warn_wns["reasons"]))
        warn_levels = ooc_gate.evaluate_timing_calibration("xc7a100tfgg484-2", 10.0, 2.1, 16)
        self.assertEqual(warn_levels["verdict"], "WARN")
        self.assertTrue(any("N_green" in reason for reason in warn_levels["reasons"]))
        fail_neg = ooc_gate.evaluate_timing_calibration("xc7a100tfgg484-2", 10.0, -0.2, 8)
        self.assertEqual(fail_neg["verdict"], "FAIL")
        fail_levels = ooc_gate.evaluate_timing_calibration("xc7a100tfgg484-2", 10.0, 0.8, 18)
        self.assertEqual(fail_levels["verdict"], "FAIL")
        self.assertTrue(any("N_red" in reason for reason in fail_levels["reasons"]))

    def test_control_sets_six_priority_levels(self):
        # Level 1: r_dev >= 15% -> FAIL (checked before small-design exemption)
        l1 = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 1600, 1000, 160, 0)
        self.assertEqual(l1["verdict"], "FAIL")
        self.assertIn("r_dev", l1["reason"])
        self.assertFalse(l1["exempt"])
        l1b = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 100, 70, 12, 0)
        self.assertEqual(l1b["verdict"], "FAIL")
        self.assertFalse(l1b["exempt"])

        # Level 2: FF < 256 or unique <= 16 -> PASS exempt
        l2 = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 100, 100000, 12, 0)
        self.assertEqual(l2["verdict"], "PASS")
        self.assertTrue(l2["exempt"])
        l2b = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 4000, 100000, 16, 0)
        self.assertEqual(l2b["verdict"], "PASS")
        self.assertTrue(l2b["exempt"])

        # Level 3: unique > max(32, 0.08*FF) -> FAIL
        l3 = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 1000, 10000, 100, 0)
        self.assertEqual(l3["verdict"], "FAIL")
        self.assertIn("唯一控制集", l3["reason"])

        # Level 4: r_dev >= 7.5% -> WARN
        l4 = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 1000, 1000, 80, 0)
        self.assertEqual(l4["verdict"], "WARN")
        self.assertIn("r_dev", l4["reason"])

        # Level 5: avg_ff_cs < 16 with rho_low > 50%, or avg_ff_cs < 12 -> WARN
        l5 = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 1000, 20000, 70, 40)
        self.assertEqual(l5["verdict"], "WARN")
        self.assertIn("平均每控制集 FF", l5["reason"])
        l5b = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 300, 100000, 30, 0)
        self.assertEqual(l5b["verdict"], "WARN")
        self.assertIn("< 12.0", l5b["reason"])

        # Level 6: within recommended range -> PASS
        l6 = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 1000, 10000, 50, 10)
        self.assertEqual(l6["verdict"], "PASS")
        self.assertFalse(l6["exempt"])
        self.assertIn("建议范围", l6["reason"])
        self.assertAlmostEqual(l6["avg_ff_cs"], 20.0)

    def test_high_fanout_xml_preferred_and_rpt_fallback(self):
        xml = (
            '<high_fanout>'
            '<net name="data_bus[0]" fanout="1500"/>'
            '<net name="ctrl_sig" fanout="300"/>'
            '<net name="i_clk" fanout="2000"/>'
            '</high_fanout>'
        )
        rpt = (
            "+----------------------+---------+\n"
            "| Net Name             | Fanout  |\n"
            "+----------------------+---------+\n"
            "| data_bus[0]          | 1500    |\n"
            "| ctrl_sig             | 300     |\n"
            "+----------------------+---------+\n"
        )
        with TemporaryDirectory() as tmp:
            reports = Path(tmp) / "reports"
            reports.mkdir()
            (reports / "high_fanout.xml").write_text(xml, encoding="utf-8")
            (reports / "high_fanout.rpt").write_text(
                "| Net Name | Fanout |\n| rpt_only | 250 |\n", encoding="utf-8"
            )
            result = ooc_gate.parse_high_fanout(reports)
            self.assertTrue(result["available"])
            self.assertEqual(result["source"], "xml")
            self.assertEqual(result["verdict"], "FAIL")
            self.assertEqual(result["max_fanout"], 1500)
            self.assertEqual([n["name"] for n in result["high"]], ["data_bus[0]"])
            self.assertEqual([n["name"] for n in result["warn"]], ["ctrl_sig"])
            clk = next(n for n in result["nets"] if n["name"] == "i_clk")
            self.assertTrue(clk["excluded"])
            self.assertEqual(clk["severity"], "OK")

        with TemporaryDirectory() as tmp:
            reports = Path(tmp) / "reports"
            reports.mkdir()
            (reports / "high_fanout.rpt").write_text(rpt, encoding="utf-8")
            result = ooc_gate.parse_high_fanout(reports)
            self.assertTrue(result["available"])
            self.assertEqual(result["source"], "rpt")
            self.assertEqual(result["verdict"], "FAIL")
            self.assertEqual([n["name"] for n in result["high"]], ["data_bus[0]"])
            self.assertEqual([n["name"] for n in result["warn"]], ["ctrl_sig"])

        with TemporaryDirectory() as tmp:
            reports = Path(tmp) / "reports"
            reports.mkdir()
            (reports / "high_fanout.xml").write_text("<broken", encoding="utf-8")
            (reports / "high_fanout.rpt").write_text(rpt, encoding="utf-8")
            result = ooc_gate.parse_high_fanout(reports)
            self.assertEqual(result["source"], "rpt")
            self.assertEqual(result["verdict"], "FAIL")

        with TemporaryDirectory() as tmp:
            result = ooc_gate.parse_high_fanout(Path(tmp))
            self.assertFalse(result["available"])
            self.assertEqual(result["verdict"], "SKIP")

    def test_rda_complexity_rent_activation_thresholds(self):
        with TemporaryDirectory() as tmp:
            reports = Path(tmp) / "reports"
            reports.mkdir()
            (reports / "rda_complexity.rpt").write_text(
                "| Leaf Instances Count | 15,000 |\n"
                "| Rent Exponent | 0.99 |\n"
                "| Average Fanout | 9.0 |\n",
                encoding="utf-8",
            )
            result = ooc_gate.parse_rda_complexity(reports)
            self.assertEqual(result["leaf_instances"], 15000)
            self.assertFalse(result["active"])
            self.assertEqual(result["verdict"], "PASS")
            self.assertEqual(result["alerts"], [])

            (reports / "rda_complexity.rpt").write_text(
                "| Leaf Instances Count | 15001 |\n"
                "| Rent Exponent | 0.70 |\n"
                "| Average Fanout | 2.0 |\n",
                encoding="utf-8",
            )
            warn = ooc_gate.parse_rda_complexity(reports)
            self.assertTrue(warn["active"])
            self.assertEqual(warn["verdict"], "WARN")
            self.assertTrue(any("Rent Exponent" in a for a in warn["alerts"]))

            (reports / "rda_complexity.rpt").write_text(
                "| Leaf Instances Count | 20000 |\n"
                "| Rent Exponent | 0.90 |\n"
                "| Average Fanout | 2.0 |\n",
                encoding="utf-8",
            )
            fail = ooc_gate.parse_rda_complexity(reports)
            self.assertEqual(fail["verdict"], "FAIL")
            self.assertTrue(any("0.85" in a for a in fail["alerts"]))

            (reports / "rda_complexity.rpt").write_text(
                "| Leaf Instances Count | 20000 |\n"
                "| Rent Exponent | 0.50 |\n"
                "| Average Fanout | 5.0 |\n",
                encoding="utf-8",
            )
            warn_fanout = ooc_gate.parse_rda_complexity(reports)
            self.assertEqual(warn_fanout["verdict"], "WARN")
            self.assertTrue(any("Average Fanout" in a for a in warn_fanout["alerts"]))

        with TemporaryDirectory() as tmp:
            result = ooc_gate.parse_rda_complexity(Path(tmp))
            self.assertFalse(result["available"])
            self.assertEqual(result["verdict"], "SKIP")

    def test_expected_resources_and_module_ooc_aggregation(self):
        manifest = {"expected_resources": {"bram_min": 2, "dsp_min": 4, "uram_min": 1}}
        util = {"bram": "4", "dsp": "2", "uram": "-"}
        violations = ooc_gate.evaluate_expected_resources(manifest, util)
        self.assertEqual(len(violations), 2)
        self.assertTrue(any("dsp_min=4" in v and "实测 2" in v for v in violations), violations)
        self.assertTrue(any("uram_min=1" in v and "缺失" in v for v in violations), violations)
        self.assertEqual(
            ooc_gate.evaluate_expected_resources(
                {"expected_resources": {"bram_min": 2, "dsp_min": 2}},
                {"bram": "4", "dsp": "2", "uram": "1"},
            ),
            [],
        )
        self.assertEqual(ooc_gate.evaluate_expected_resources({}, util), [])

        with TemporaryDirectory() as tmp:
            module = Path(tmp) / "m_ooc"
            reports = module / "synth/reports"
            reports.mkdir(parents=True)
            (reports / "utilization.rpt").write_text(
                "| Slice LUTs* | 120 | 0 | 0 | 63400 | 0.19 |\n"
                "| Slice Registers | 200 | 0 | 0 | 126800 | 0.16 |\n"
                "| Block RAM Tile | 1 | 0 | 0 | 140 | 0.71 |\n",
                encoding="utf-8",
            )
            (reports / "timing_summary.rpt").write_text(
                "Design Timing Summary\n---------------------\n"
                "  2.100  0.000  0  10  0.100  0.000  0  10  1.000  0.000  0  10\n"
                "Logic Levels: 10\n",
                encoding="utf-8",
            )
            (reports / "control_sets.rpt").write_text(
                "Number of unique control sets: 12\n", encoding="utf-8"
            )
            (reports / "high_fanout.xml").write_text(
                '<high_fanout><net name="i_clk" fanout="1500"/></high_fanout>',
                encoding="utf-8",
            )
            (reports / "rda_complexity.rpt").write_text(
                "| Leaf Instances Count | 100 |\n| Rent Exponent | 0.50 |\n",
                encoding="utf-8",
            )
            base_manifest = {
                "part": "xc7a100tfgg484-2",
                "clocks": {"i_clk": "10"},
            }
            clean = ooc_gate.evaluate_module_ooc(
                module=module, manifest=base_manifest, part="xc7a100tfgg484-2"
            )
            self.assertEqual(clean["verdict"], "PASS", clean["summary_parts"])
            failing_manifest = dict(base_manifest)
            failing_manifest["expected_resources"] = {"bram_min": 2}
            failing = ooc_gate.evaluate_module_ooc(
                module=module, manifest=failing_manifest, part="xc7a100tfgg484-2"
            )
            self.assertEqual(failing["verdict"], "FAIL")
            self.assertTrue(failing["expected_resources"])
            self.assertTrue(any("bram_min=2" in alert for alert in failing["alerts"]))

    def test_clock_reset_token_boundaries_and_control_sets_separator_rows(self):
        self.assertTrue(ooc_gate._is_clock_or_reset("i_clk"))
        self.assertTrue(ooc_gate._is_clock_or_reset("i_rst_n"))
        self.assertTrue(ooc_gate._is_clock_or_reset("clock"))
        self.assertTrue(ooc_gate._is_clock_or_reset("aresetn"))
        self.assertFalse(ooc_gate._is_clock_or_reset("first_data"))
        self.assertFalse(ooc_gate._is_clock_or_reset("burst_en"))
        self.assertFalse(ooc_gate._is_clock_or_reset("data_bus"))

        table = (
            "Number of unique control sets: 50\n"
            "1) Detailed Control Set Information\n"
            "+-------+------------------+----------------+\n"
            "| Index | Slice Load Count | Bel Load Count |\n"
            "+-------+------------------+----------------+\n"
            "| cs0   | 10               | 3              |\n"
            "+-------+------------------+----------------+\n"
            "| cs1   | 20               | 40             |\n"
            "+-------+------------------+----------------+\n"
            "| cs2   | 5                | 2              |\n"
            "+-------+------------------+----------------+\n"
        )
        info = ooc_gate._parse_control_sets_text(table)
        self.assertEqual(info["unique_cs"], 50)
        self.assertEqual(info["row_count"], 3)
        self.assertEqual(info["low_load_cs"], 2)

        with TemporaryDirectory() as tmp:
            reports = Path(tmp) / "reports"
            reports.mkdir()
            (reports / "control_sets.rpt").write_text(table, encoding="utf-8")
            (reports / "utilization.rpt").write_text(
                "| Slice Registers | 4000 | 0 | 0 | 126800 | 3.15 |\n",
                encoding="utf-8",
            )
            parsed = ooc_gate.parse_control_sets_report(
                reports, reports / "utilization.rpt", "xc7a100tfgg484-2"
            )
            self.assertTrue(parsed["available"])
            self.assertEqual(parsed["unique_cs"], 50)
            self.assertEqual(parsed["low_load_cs"], 2)
            self.assertAlmostEqual(parsed["rho_low"], 4.0)

    def test_control_sets_unparsed_ff_warns_without_small_module_exempt(self):
        unparsed = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 0, 100000, 50, 0)
        self.assertEqual(unparsed["verdict"], "WARN")
        self.assertFalse(unparsed["exempt"])
        self.assertIn("FF", unparsed["reason"])
        # 唯一控制集 <= 16 时仍可按小规模设计豁免
        small = ooc_gate.evaluate_control_sets("xc7a100tfgg484-2", 0, 100000, 12, 0)
        self.assertEqual(small["verdict"], "PASS")
        self.assertTrue(small["exempt"])

    def test_control_sets_blank_line_stops_table_scan(self):
        table = (
            "Number of unique control sets: 50\n"
            "1) Detailed Control Set Information\n"
            "+-------+------------------+----------------+\n"
            "| Index | Slice Load Count | Bel Load Count |\n"
            "+-------+------------------+----------------+\n"
            "| cs0   | 10               | 3              |\n"
            "+-------+------------------+----------------+\n"
            "| cs1   | 20               | 40             |\n"
            "| cs2   | 5                | 2              |\n"
            "+-------+------------------+----------------+\n"
            "\n"
            "Unrelated later table\n"
            "| Index | Slice Load Count | Bel Load Count |\n"
            "| cs9   | 1                | 1              |\n"
            "| cs10  | 1                | 1              |\n"
        )
        info = ooc_gate._parse_control_sets_text(table)
        self.assertEqual(info["unique_cs"], 50)
        self.assertEqual(info["row_count"], 3)
        self.assertEqual(info["low_load_cs"], 2)


class SynthTemplateRegressionTests(unittest.TestCase):
    def test_run_synth_tcl_template_has_no_shell_redirection_or_filter_expression(self):
        template = (
            PLUGIN_ROOT
            / "skills/fpga-module-scaffold/assets/templates/synth/run_synth.tcl.tmpl"
        )
        text = template.read_text(encoding="utf-8")
        self.assertNotIn("2>/dev/null", text)
        self.assertNotIn("-expression", text)
        self.assertIn("close $cp_fh", text)
        self.assertIn("get_pins -of_objects $p -quiet", text)
        self.assertIn("ORIG_CELL_NAME", text)


class PathSlicerTests(unittest.TestCase):
    def _write_rtl(self, path: Path, lines: int, prefix: str):
        path.parent.mkdir(parents=True, exist_ok=True)
        content = []
        for idx in range(1, lines + 1):
            content.append(f"    logic {prefix}_{idx};")
        path.write_text("\n".join(content) + "\n", encoding="utf-8")

    def test_crit_paths_merge_classification_primitives_and_pattern_hint(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            reports = root / "mod/synth/reports"
            rtl_dir = root / "mod/rtl"
            reports.mkdir(parents=True)
            rtl_a = rtl_dir / "top.sv"
            rtl_b = rtl_dir / "ctrl.sv"
            rtl_c = rtl_dir / "dsp.sv"
            self._write_rtl(rtl_a, 40, "a")
            self._write_rtl(rtl_b, 25, "b")
            self._write_rtl(rtl_c, 20, "c")

            header = (
                "SLACK\tLOGIC_LEVELS\tNETS\tPRIMITIVE_COUNTS\tFILE_NAME\tLINE_NUMBER\t"
                "START_POINT\tEND_POINT\tLOGIC_PCT"
            )
            rows = [
                f"0.200\t12\t20\tLUT6:3,CARRY8:1,FDRE:2\t{rtl_a}\t10\tu_x/u_a/Y\tu_x/u_b/D\t60",
                f"-0.100\t14\t25\tLUT6:2\t{rtl_a}\t14\tu_x/u_b/Y\tu_x/u_c/D\t55",
                f"0.500\t4\t3\tLUT6:4\t{rtl_b}\t5\tu_y/u_a/Y\tu_y/u_b/D\t10",
                f"0.300\t8\t10\tDSP48E2:2\t{rtl_c}\t3\tu_z/u_a/Y\tu_z/u_b/D\t45",
            ]
            crit = reports / "crit_paths.tsv"
            crit.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")

            payload = path_slicer.build_crit_slice(crit, part="xc7a100tfgg484-2")
            self.assertEqual(payload["total_paths"], 4)
            self.assertEqual(len(payload["slices"]), 3)
            merged = payload["slices"][0]
            self.assertEqual(merged["window"], [6, 18])
            self.assertEqual(merged["line"], 10)
            self.assertEqual(merged["snippet"].count("\n") + 1, 13)
            self.assertIn("6: ", merged["snippet"])
            self.assertIn("18: ", merged["snippet"])
            self.assertIn("a_10", merged["snippet"])
            self.assertEqual(merged["primitive_counts"], "5×LUT6 + 2×FDRE + 1×CARRY8")
            self.assertEqual(merged["classification"], "LOGIC_BOUND")
            self.assertEqual(merged["pattern_hint"], "p01_binary_tree.md")
            self.assertAlmostEqual(merged["slack"], -0.1)
            self.assertEqual(merged["logic_levels"], 14)

            dsp = payload["slices"][1]
            self.assertEqual(dsp["classification"], "LOGIC_BOUND")
            self.assertEqual(dsp["pattern_hint"], "p04_dsp_pipe.md")
            self.assertEqual(dsp["primitive_counts"], "2×DSP48E2")

            net_bound = payload["slices"][2]
            self.assertEqual(net_bound["classification"], "NET_OR_FANOUT_BOUND")
            self.assertEqual(net_bound["pattern_hint"], "p07_mem_banking_fanout.md")
            self.assertEqual(net_bound["primitive_counts"], "4×LUT6")

            # CLI writes <= 600-token crit_slice.json into reports dir.
            from contextlib import redirect_stdout
            from io import StringIO

            with redirect_stdout(StringIO()):
                rc = path_slicer.main(
                    ["--reports-dir", str(reports), "--part", "xc7a100tfgg484-2"]
                )
            self.assertEqual(rc, 0)
            out_file = reports / "crit_slice.json"
            self.assertTrue(out_file.is_file())
            text = out_file.read_text(encoding="utf-8").strip()
            self.assertLessEqual(path_slicer.estimate_tokens(text), 600)
            written = json.loads(text)
            self.assertEqual(written["total_paths"], 4)
            self.assertLessEqual(written["estimated_tokens"], 600)

            # US+ family threshold (50%) flips LOGIC_PCT=45 into NET_OR_FANOUT_BOUND.
            usp = path_slicer.build_crit_slice(crit, part="xcku040-ffva1156-1-e")
            usp_dsp = next(s for s in usp["slices"] if s["pattern_hint"] == "p04_dsp_pipe.md")
            self.assertEqual(usp_dsp["classification"], "NET_OR_FANOUT_BOUND")

    def test_token_budget_trims_many_long_slices_to_600(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            reports = root / "mod/synth/reports"
            rtl_dir = root / "mod/rtl"
            reports.mkdir(parents=True)
            header = (
                "SLACK\tLOGIC_LEVELS\tNETS\tPRIMITIVE_COUNTS\tFILE_NAME\tLINE_NUMBER\t"
                "START_POINT\tEND_POINT\tLOGIC_PCT"
            )
            rows = []
            for idx in range(40):
                rtl = rtl_dir / f"long_file_name_{idx:02d}_datapath_pipeline.sv"
                rtl.parent.mkdir(parents=True, exist_ok=True)
                long_prefix = f"sig_{idx:02d}_" + "x" * 80
                self._write_rtl(rtl, 12, long_prefix)
                rows.append(
                    f"{0.05 * idx:.2f}\t20\t30\tLUT6:6,CARRY8:2,FDRE:4\t{rtl}\t6\t"
                    f"u_top/u_stage_{idx}/u_comb/Y\tu_top/u_stage_{idx}/u_reg/D\t70"
                )
            crit = reports / "crit_paths.tsv"
            crit.write_text("\n".join([header, *rows]) + "\n", encoding="utf-8")
            payload = path_slicer.build_crit_slice(crit, part="xc7a100tfgg484-2")
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
            self.assertLessEqual(path_slicer.estimate_tokens(text), 600)
            self.assertGreater(len(payload["slices"]), 0)
            self.assertLess(len(payload["slices"]), 40)


class DocIntegrationTests(unittest.TestCase):
    def _make_module(self, tmp: str, name: str = "m_ooc"):
        sub = Path(tmp) / "sub"
        run_cli("new", "--kind", "subsystem", "--subsystem", sub)
        proc = run_cli("new", "--kind", "module", "--subsystem", sub, "--name", name, "--clock", "i_clk=10")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        return sub, sub / name

    def test_update_synth_ooc_gate_opt_in_and_default_behavior(self):
        with TemporaryDirectory() as tmp:
            _sub, mod = self._make_module(tmp, "m_ooc_gate")
            reports = mod / "synth/reports"
            reports.mkdir(parents=True, exist_ok=True)
            (reports / "utilization.rpt").write_text(
                "| Slice LUTs* | 120 | 0 | 0 | 63400 | 0.19 |\n"
                "| Slice Registers | 200 | 0 | 0 | 126800 | 0.16 |\n"
                "| Register as Latch | 0 | 0 | 0 | 126800 | 0.00 |\n"
                "| Block RAM Tile | 0 | 0 | 0 | 140 | 0.00 |\n"
                "| DSPs | 0 | 0 | 0 | 240 | 0.00 |\n",
                encoding="utf-8",
            )
            (reports / "timing_summary.rpt").write_text(
                "Design Timing Summary\n---------------------\n"
                "  2.100  0.000  0  10  0.100  0.000  0  10  1.000  0.000  0  10\n"
                "Logic Levels: 10\n",
                encoding="utf-8",
            )
            (reports / "control_sets.rpt").write_text(
                "Number of unique control sets: 12\n", encoding="utf-8"
            )
            (reports / "high_fanout.xml").write_text(
                '<high_fanout><net name="i_clk" fanout="1500"/></high_fanout>',
                encoding="utf-8",
            )
            (reports / "rda_complexity.rpt").write_text(
                "| Leaf Instances Count | 12000 |\n| Rent Exponent | 0.50 |\n",
                encoding="utf-8",
            )

            proc = run_cli("doc", "update-synth", mod, "--ooc-gate")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            synth_md = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", synth_md)
            self.assertIn("## 3.1 OOC 量化门禁", synth_md)
            self.assertIn("量化门禁结论**：PASS", synth_md)
            self.assertIn("时序校准 PASS", synth_md)
            self.assertIn("Control Set 门禁 PASS", synth_md)
            self.assertIn("高扇出门禁 PASS", synth_md)
            self.assertIn("复杂度门禁 PASS", synth_md)

            # Gate fail caused by HIGH fanout net; default without --ooc-gate keeps PASS.
            (reports / "high_fanout.xml").write_text(
                '<high_fanout><net name="data_bus" fanout="1500"/></high_fanout>',
                encoding="utf-8",
            )
            proc_fail = run_cli("doc", "update-synth", mod, "--ooc-gate")
            self.assertEqual(proc_fail.returncode, 0, proc_fail.stdout + proc_fail.stderr)
            synth_fail = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", synth_fail)
            self.assertIn("量化门禁结论**：FAIL", synth_fail)
            self.assertIn("data_bus(1500)", synth_fail)

            proc_default = run_cli("doc", "update-synth", mod)
            self.assertEqual(proc_default.returncode, 0, proc_default.stdout + proc_default.stderr)
            synth_default = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", synth_default)
            self.assertNotIn("## 3.1 OOC 量化门禁", synth_default)

    def test_update_impl_release_audit_gates_and_default_behavior(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub"
            run_cli("new", "--kind", "subsystem", "--subsystem", sub)
            proc = run_cli("new", "--kind", "board", "--subsystem", sub, "--name", "b_rel")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            board = sub / "b_rel"
            reports = board / "doc/reports"
            reports.mkdir(parents=True, exist_ok=True)
            (reports / "utilization_impl.rpt").write_text(
                "| Slice LUTs | 1000 | 0 | 63400 |\n"
                "| Slice Registers | 2000 | 0 | 126800 |\n"
                "| Register as Latch | 0 |\n"
                "| Block RAM Tile | 4.5 |\n"
                "| DSPs | 1 |\n",
                encoding="utf-8",
            )
            (reports / "timing_summary_impl.rpt").write_text(
                "Design Timing Summary\n---------------------\n"
                "  2.500  0.000  0  100  0.120  0.000  0  100  3.100  0.000  0  50\n"
                "Logic Levels: 5\n",
                encoding="utf-8",
            )
            (reports / "drc_impl.rpt").write_text(
                "+--------+----------+-------------------+--------+\n"
                "| DPIP-1 | Warning  | Input pipelining  | 2      |\n"
                "+--------+----------+-------------------+--------+\n",
                encoding="utf-8",
            )
            (reports / "clock_interaction_impl.rpt").write_text("ok\n", encoding="utf-8")

            def write_release(debug=None, cdc=(0, 0)):
                (reports / "methodology_impl.rpt").write_text(
                    "+----------+----------+----------------+-------+\n"
                    "| SYNTH-1  | Warning  | Test check     | 2     |\n"
                    "+----------+----------+----------------+-------+\n",
                    encoding="utf-8",
                )
                (reports / "cdc_impl.rpt").write_text(
                    f"| Unsafe | {cdc[0]} |\n| Unknown | {cdc[1]} |\n", encoding="utf-8"
                )
                (reports / "bus_skew_impl.rpt").write_text(
                    "Failing Endpoints: 0\n", encoding="utf-8"
                )
                (reports / "io_impl.xml").write_text(
                    '<report><io><port name="led"/></io></report>', encoding="utf-8"
                )
                values = {"DEBUG_CORES": 0, "MARK_DEBUG_NETS": 0, "VIO_ILA_CELLS": 0}
                values.update(debug or {})
                (reports / "debug_audit_impl.rpt").write_text(
                    "\n".join(f"{k}={v}" for k, v in values.items()) + "\n",
                    encoding="utf-8",
                )

            write_release()
            proc_clean = run_cli(
                "doc", "update-impl", board, "--release", "--date", "2026-12-08",
                "--clocks", "125 MHz",
            )
            self.assertEqual(proc_clean.returncode, 0, proc_clean.stdout + proc_clean.stderr)
            impl_md = (board / "doc/impl.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", impl_md)
            self.assertIn("Release 审计**：PASS", impl_md)
            self.assertIn("methodology=PASS", impl_md)
            self.assertIn("cdc=PASS", impl_md)
            self.assertIn("bus_skew=PASS", impl_md)
            self.assertIn("io=PASS", impl_md)
            self.assertIn("debug_audit=PASS", impl_md)

            for key in ("VIO_ILA_CELLS", "DEBUG_CORES", "MARK_DEBUG_NETS"):
                with self.subTest(debug_key=key):
                    write_release(debug={key: 1})
                    proc_bad = run_cli(
                        "doc", "update-impl", board, "--release", "--date", "2026-12-08",
                        "--clocks", "125 MHz",
                    )
                    self.assertEqual(proc_bad.returncode, 0, proc_bad.stdout + proc_bad.stderr)
                    text = (board / "doc/impl.md").read_text(encoding="utf-8")
                    self.assertIn("**结论**：FAIL", text)
                    self.assertIn("Release 审计**：FAIL", text)
                    self.assertIn(key, text)

            write_release(cdc=(3, 0))
            proc_cdc = run_cli(
                "doc", "update-impl", board, "--release", "--date", "2026-12-08",
                "--clocks", "125 MHz",
            )
            self.assertEqual(proc_cdc.returncode, 0, proc_cdc.stdout + proc_cdc.stderr)
            text_cdc = (board / "doc/impl.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", text_cdc)
            self.assertIn("cdc_impl.rpt 未通过", text_cdc)
            self.assertIn("Unsafe=3", text_cdc)

            write_release()
            (reports / "bus_skew_impl.rpt").unlink()
            proc_missing = run_cli(
                "doc", "update-impl", board, "--release", "--date", "2026-12-08",
                "--clocks", "125 MHz",
            )
            self.assertEqual(proc_missing.returncode, 0, proc_missing.stdout + proc_missing.stderr)
            text_missing = (board / "doc/impl.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", text_missing)
            self.assertIn("缺少必需发布报告 bus_skew_impl.rpt", text_missing)

            proc_default = run_cli(
                "doc", "update-impl", board, "--date", "2026-12-08", "--clocks", "125 MHz"
            )
            self.assertEqual(proc_default.returncode, 0, proc_default.stdout + proc_default.stderr)
            text_default = (board / "doc/impl.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", text_default)
            self.assertNotIn("Release 审计", text_default)

    def test_update_verif_cov_report_strict_cov_and_waivers(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub"
            run_cli("new", "--kind", "subsystem", "--subsystem", sub)
            proc = run_cli("new", "--kind", "module", "--subsystem", sub, "--name", "m_cov", "--clock", "i_clk=8")
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            mod = sub / "m_cov"
            summary = sub / "build/m_cov/verif/summary.json"
            summary.parent.mkdir(parents=True, exist_ok=True)
            summary.write_text(
                json.dumps(
                    {
                        "status": "PASS",
                        "date": "2026-12-08",
                        "benches": [
                            {
                                "name": "tb_m_cov",
                                "status": "PASS",
                                "checks": "10",
                                "errors": "0",
                                "warnings": "0",
                            }
                        ],
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            cov_dir = summary.parent
            cov_pass = cov_dir / "coverage_summary_pass.rpt"
            cov_pass.write_text(REAL_QUESTA_PASS_SUMMARY, encoding="utf-8")
            cov_cond_fail = cov_dir / "coverage_summary_cond.rpt"
            cov_cond_fail.write_text(
                REAL_QUESTA_PASS_SUMMARY.replace("85.00%", "80.00%").replace(
                    "Conditions                      20        18         2         1    90.00%",
                    "Conditions                      20        16         4         1    80.00%",
                ).replace(
                    "Statements                      30        29         1         1    96.67%",
                    "Statements                      30        27         3         1    90.00%",
                ).replace(
                    "Branches                        10         9         1         1    90.00%",
                    "Branches                        10         8         2         1    80.00%",
                ).replace(
                    "Expressions                     12        11         1         1    91.67%",
                    "Expressions                     12         10         2         1    83.33%",
                ).replace("Total coverage (filtered view): 91.25%",
                          "Total coverage (filtered view): 82.00%"),
                encoding="utf-8",
            )

            proc_pass = run_cli(
                "doc", "update-verif", mod, "--summary", summary,
                "--cov-report", cov_pass, "--profile", "CTRL_FSM", "--strict-cov",
            )
            self.assertEqual(proc_pass.returncode, 0, proc_pass.stdout + proc_pass.stderr)
            verif_pass = (mod / "verif/verif.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", verif_pass)
            self.assertIn("覆盖率画像**：CTRL_FSM 结论 PASS", verif_pass)
            self.assertIn("vcover 总计 91.25%", verif_pass)
            self.assertIn("[PASS] branches：90.00%（阈值 90.00%）", verif_pass)

            proc_fail = run_cli(
                "doc", "update-verif", mod, "--summary", summary,
                "--cov-report", cov_cond_fail, "--profile", "CTRL_FSM", "--strict-cov",
            )
            self.assertEqual(proc_fail.returncode, 0, proc_fail.stdout + proc_fail.stderr)
            verif_fail = (mod / "verif/verif.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", verif_fail)
            self.assertIn("覆盖率画像**：CTRL_FSM 结论 FAIL", verif_fail)
            self.assertIn("[FAIL] conditions", verif_fail)

            # Without --strict-cov the simulation PASS verdict is retained, while coverage stays FAIL.
            proc_nonstrict = run_cli(
                "doc", "update-verif", mod, "--summary", summary,
                "--cov-report", cov_cond_fail, "--profile", "CTRL_FSM",
            )
            self.assertEqual(proc_nonstrict.returncode, 0, proc_nonstrict.stdout + proc_nonstrict.stderr)
            verif_nonstrict = (mod / "verif/verif.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", verif_nonstrict)
            self.assertIn("画像 CTRL_FSM：FAIL", verif_nonstrict)

            proc_missing = run_cli(
                "doc", "update-verif", mod, "--summary", summary,
                "--cov-report", cov_dir / "does_not_exist.rpt", "--strict-cov",
            )
            self.assertEqual(proc_missing.returncode, 0, proc_missing.stdout + proc_missing.stderr)
            verif_missing = (mod / "verif/verif.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", verif_missing)
            self.assertIn("未运行（缺少覆盖率报告）", verif_missing)

            proc_no_report = run_cli(
                "doc", "update-verif", mod, "--summary", summary, "--strict-cov"
            )
            self.assertEqual(proc_no_report.returncode, 0, proc_no_report.stdout + proc_no_report.stderr)
            verif_no_report = (mod / "verif/verif.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", verif_no_report)
            self.assertIn("未运行（缺少覆盖率报告）", verif_no_report)

            # Default verif/cov_waivers.json is auto-loaded for --cov-report evaluation.
            waivers = mod / "verif/cov_waivers.json"
            waivers.parent.mkdir(parents=True, exist_ok=True)
            waivers.write_text(
                json.dumps(
                    {
                        "metrics": {
                            "conditions": {"waived": True, "reason": "异步复位路径不可控"},
                            "statements": {"threshold": 90.0},
                            "branches": {"threshold": 80.0},
                            "expressions": {"threshold": 80.0},
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            proc_waived = run_cli(
                "doc", "update-verif", mod, "--summary", summary,
                "--cov-report", cov_cond_fail, "--profile", "CTRL_FSM", "--strict-cov",
            )
            self.assertEqual(proc_waived.returncode, 0, proc_waived.stdout + proc_waived.stderr)
            verif_waived = (mod / "verif/verif.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", verif_waived)
            self.assertIn("覆盖率画像**：CTRL_FSM 结论 PASS", verif_waived)
            self.assertIn("[WAIVED] conditions", verif_waived)
            self.assertIn("异步复位路径不可控", verif_waived)


# Real QuestaSim 2024.1 `vcover report -summary -code sbceft -cvg -assert -directive`
# output format (header + BY INSTANCES totals table + filtered total line).
REAL_QUESTA_PASS_SUMMARY = """Coverage Report Totals BY INSTANCES: Number of Instances 3

    Enabled Coverage              Bins      Hits    Misses    Weight  Coverage
    ----------------              ----      ----    ------    ------  --------
    Assertions                       1         1         0         1   100.00%
    Directives                       2         2         0         1   100.00%
    Branches                        10         9         1         1    90.00%
    Conditions                      20        18         2         1    90.00%
    Expressions                     12        11         1         1    91.67%
    Statements                      30        29         1         1    96.67%
    FSM States                       4         4         0         1   100.00%
    FSM Transitions                  8         8         0         1   100.00%
    Covergroup Bins                 16        15         1         1    93.75%

Total coverage (filtered view): 91.25%
"""


REAL_VIVADO_CDC_CLEAN = """\
Report : CDC Report
Design : m_cdc_top
Device : xc7a100t
+-----------+--------------+------------------+----------+------------+-----------+------+--------+---------+-------------+
| Severity  | Source Clock | Destination Clock| CDC Type | Exceptions | Endpoints | Safe | Unsafe | Unknown | No ASYNC_REG |
+-----------+--------------+------------------+----------+------------+-----------+------+--------+---------+-------------+
| Info      | clk_a        | clk_b            | CDC-3    | 0          | 2         | 2    | 0      | 0       | 0           |
+-----------+--------------+------------------+----------+------------+-----------+------+--------+---------+-------------+
"""

REAL_VIVADO_CDC_UNSAFE = """\
Report : CDC Report
Design : m_cdc_top
+-----------+--------------+------------------+----------+------------+-----------+------+--------+---------+-------------+
| Severity  | Source Clock | Destination Clock| CDC Type | Exceptions | Endpoints | Safe | Unsafe | Unknown | No ASYNC_REG |
+-----------+--------------+------------------+----------+------------+-----------+------+--------+---------+-------------+
| Warning   | clk_a        | clk_b            | CDC-10   | 0          | 3         | 1    | 2      | 0       | 0           |
| Critical  | clk_c        | clk_d            | CDC-12   | 0          | 1         | 0    | 0      | 1       | 0           |
+-----------+--------------+------------------+----------+------------+-----------+------+--------+---------+-------------+
"""

REAL_VIVADO_CDC_WHITESPACE = """\
CDC Report
Severity  Source Clock  Destination Clock  CDC Type  Exceptions  Endpoints  Safe  Unsafe  Unknown  No ASYNC_REG
Info      clk_a         clk_b              CDC-3     False Path  2          2     0     0       0
"""


class CdcReportParserTests(unittest.TestCase):
    def test_parse_real_vivado_columnar_report_cdc_pass_and_fail(self):
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "cdc_impl.rpt"
            path.write_text(REAL_VIVADO_CDC_CLEAN, encoding="utf-8")
            clean = workbench_doc.parse_cdc_report(path)
            self.assertEqual(clean, {"unsafe": 0, "unknown": 0, "verdict": "PASS"})

            path.write_text(REAL_VIVADO_CDC_UNSAFE, encoding="utf-8")
            bad = workbench_doc.parse_cdc_report(path)
            self.assertEqual(bad["unsafe"], 2)
            self.assertEqual(bad["unknown"], 1)
            self.assertEqual(bad["verdict"], "FAIL")

            path.write_text(REAL_VIVADO_CDC_WHITESPACE, encoding="utf-8")
            ws = workbench_doc.parse_cdc_report(path)
            self.assertEqual(ws, {"unsafe": 0, "unknown": 0, "verdict": "PASS"})

            # 键值格式回退仍保持支持
            path.write_text("| Unsafe | 0 |\n| Unknown | 0 |\n", encoding="utf-8")
            kv = workbench_doc.parse_cdc_report(path)
            self.assertEqual(kv, {"unsafe": 0, "unknown": 0, "verdict": "PASS"})


class CovParserTests(unittest.TestCase):
    def test_parse_real_questa_vcover_summary_format(self):
        parsed = cov_parser.parse_vcover_summary(REAL_QUESTA_PASS_SUMMARY)
        self.assertEqual(parsed["format"], "questa_vcover_summary")
        self.assertEqual(parsed["instances"], 3)
        self.assertAlmostEqual(parsed["total_coverage"], 91.25)
        metrics = parsed["metrics"]
        for key in (
            "assertions", "directives", "branches", "conditions", "expressions",
            "statements", "fsm_states", "fsm_transitions", "covergroup_bins",
        ):
            self.assertIn(key, metrics)
        branches = metrics["branches"]
        self.assertEqual(branches["bins"], 10)
        self.assertEqual(branches["hits"], 9)
        self.assertEqual(branches["misses"], 1)
        self.assertEqual(branches["weight"], 1)
        self.assertAlmostEqual(branches["coverage"], 90.0)
        self.assertAlmostEqual(metrics["assertions"]["coverage"], 100.0)
        self.assertAlmostEqual(parsed["total"], 91.25)

        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "coverage_summary.rpt"
            path.write_text(REAL_QUESTA_PASS_SUMMARY, encoding="utf-8")
            from_file = cov_parser.parse_vcover_report(path)
            self.assertAlmostEqual(from_file["total_coverage"], 91.25)
            self.assertEqual(from_file["instances"], 3)

        # Weighted fallback total when the explicit Total line is absent.
        no_total = REAL_QUESTA_PASS_SUMMARY.replace(
            "Total coverage (filtered view): 91.25%", ""
        )
        parsed_fallback = cov_parser.parse_vcover_summary(no_total)
        expected = round(
            (100.0 + 90.0 + 90.0 + 91.67 + 96.67 + 100.0 + 100.0 + 93.75) / 8,
            2,
        )
        self.assertAlmostEqual(parsed_fallback["total_coverage"], expected)

    def test_profile_thresholds_aliases_and_missing_metrics(self):
        self.assertEqual(cov_parser.normalize_profile("FSM"), "CTRL_FSM")
        self.assertEqual(cov_parser.normalize_profile("axi"), "BUS_PROTO")
        self.assertEqual(cov_parser.normalize_profile("dsp"), "DATAPATH")
        self.assertEqual(cov_parser.normalize_profile("fifo"), "MEM_FIFO")
        self.assertEqual(cov_parser.normalize_profile("rdc"), "CDC_RDC")
        self.assertEqual(cov_parser.normalize_profile(None), "CTRL_FSM")
        with self.assertRaises(ValueError):
            cov_parser.normalize_profile("UNKNOWN_PROFILE")
        self.assertEqual(
            set(cov_parser.PROFILE_THRESHOLDS),
            {"CTRL_FSM", "BUS_PROTO", "DATAPATH", "MEM_FIFO", "CDC_RDC"},
        )

        report_text = """Coverage Report Totals BY INSTANCES: Number of Instances 2

    Enabled Coverage              Bins      Hits    Misses    Weight  Coverage
    ----------------              ----      ----    ------    ------  --------
    Assertions                       1         1         0         1   100.00%
    Directives                       2         2         0         1   100.00%
    Branches                        10         9         1         1    92.00%
    Conditions                      20        18         2         1    88.00%
    Expressions                     12        10         2         1    86.00%
    Statements                      30        29         1         1    96.00%
    Toggles                         50        43         7         1    85.00%
    FSM States                       4         4         0         1   100.00%
    FSM Transitions                  8         8         0         1    96.00%
    Covergroup Bins                 16        16         0         1   100.00%

Total coverage (filtered view): 90.00%
"""
        parsed = cov_parser.parse_vcover_summary(report_text)
        for profile in ("CTRL_FSM", "BUS_PROTO", "DATAPATH", "MEM_FIFO"):
            with self.subTest(profile=profile):
                evaluation = cov_parser.evaluate_coverage(parsed, profile=profile)
                self.assertEqual(evaluation["verdict"], "PASS", evaluation["checks"])
        cdc = cov_parser.evaluate_coverage(parsed, profile="CDC_RDC")
        self.assertEqual(cdc["verdict"], "FAIL")
        cond_check = next(c for c in cdc["checks"] if c["metric"] == "conditions")
        self.assertFalse(cond_check["pass"])
        self.assertEqual(cond_check["threshold"], 90.0)

        # Missing required metric (fsm_transitions) fails CTRL_FSM with missing=True.
        missing_text = "\n".join(
            line for line in report_text.splitlines() if "FSM Transitions" not in line
        )
        missing = cov_parser.parse_vcover_summary(missing_text)
        missing_eval = cov_parser.evaluate_coverage(missing, profile="CTRL_FSM")
        self.assertEqual(missing_eval["verdict"], "FAIL")
        fsm_check = next(c for c in missing_eval["checks"] if c["metric"] == "fsm_transitions")
        self.assertTrue(fsm_check["missing"])
        self.assertFalse(fsm_check["pass"])

    def test_waivers_file_load_threshold_override_and_profile_scope(self):
        with TemporaryDirectory() as tmp:
            waivers_path = Path(tmp) / "cov_waivers.json"
            waivers_path.write_text(
                json.dumps(
                    {
                        "metrics": {
                            "conditions": {"threshold": 80.0, "profile": "CDC_RDC"},
                            "branches": {"waived": True, "reason": "架构约束"},
                        }
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            waivers = cov_parser.load_waivers(waivers_path)
            self.assertIn("conditions", waivers)
            self.assertEqual(waivers["conditions"]["threshold"], 80.0)
            self.assertEqual(waivers["conditions"]["profile"], "CDC_RDC")
            self.assertTrue(waivers["branches"]["waived"])
            self.assertEqual(waivers["branches"]["reason"], "架构约束")

            report_text = """Coverage Report Totals BY INSTANCES: Number of Instances 1

    Enabled Coverage              Bins      Hits    Misses    Weight  Coverage
    ----------------              ----      ----    ------    ------  --------
    Assertions                       1         1         0         1   100.00%
    Directives                       2         2         0         1   100.00%
    Branches                        10         8         2         1    80.00%
    Conditions                      20        17         3         1    85.00%
    Expressions                     12        10         2         1    86.00%
    Statements                      30        29         1         1    96.67%
    FSM States                       4         4         0         1   100.00%
    FSM Transitions                  8         8         0         1   100.00%

Total coverage (filtered view): 88.00%
"""
            parsed = cov_parser.parse_vcover_summary(report_text)
            # Without waiver CDC_RDC fails on conditions (>=90 required).
            strict = cov_parser.evaluate_coverage(parsed, profile="CDC_RDC")
            self.assertEqual(strict["verdict"], "FAIL")
            # Waiver lowers CDC_RDC conditions threshold to 80 and waves branches.
            waived = cov_parser.evaluate_coverage(parsed, profile="CDC_RDC", waivers=waivers)
            self.assertEqual(waived["verdict"], "PASS")
            cond = next(c for c in waived["checks"] if c["metric"] == "conditions")
            self.assertTrue(cond["pass"])
            self.assertEqual(cond["threshold"], 80.0)
            branch = next(c for c in waived["checks"] if c["metric"] == "branches")
            self.assertTrue(branch["waived"])
            self.assertTrue(branch["pass"])
            self.assertEqual(branch["waiver_reason"], "架构约束")

            # Profile-scoped conditions waiver must not lower CTRL_FSM (needs 85) threshold.
            ctrl = cov_parser.evaluate_coverage(parsed, profile="CTRL_FSM", waivers=waivers)
            self.assertEqual(ctrl["verdict"], "PASS")
            ctrl_cond = next(c for c in ctrl["checks"] if c["metric"] == "conditions")
            self.assertEqual(ctrl_cond["threshold"], 85.0)
            self.assertTrue(ctrl_cond["pass"])
            # Under CTRL_FSM, conditions=84 fails; waiver is scoped to CDC_RDC so it stays 85.
            low_cond = cov_parser.parse_vcover_summary(
                report_text.replace("85.00%", "84.00%")
            )
            ctrl_low = cov_parser.evaluate_coverage(low_cond, profile="CTRL_FSM", waivers=waivers)
            self.assertEqual(ctrl_low["verdict"], "FAIL")
            low_cond_check = next(c for c in ctrl_low["checks"] if c["metric"] == "conditions")
            self.assertEqual(low_cond_check["threshold"], 85.0)
            self.assertFalse(low_cond_check["pass"])

    def test_cli_unreadable_report_exits_without_traceback(self):
        script = SCRIPTS_DIR / "workbench_cov_parser.py"
        with TemporaryDirectory() as tmp:
            missing = Path(tmp) / "does_not_exist.rpt"
            for target in (missing, Path(tmp)):
                with self.subTest(target=str(target)):
                    proc = subprocess.run(
                        [sys.executable, "-B", str(script), str(target)],
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                    )
                    self.assertNotEqual(proc.returncode, 0)
                    self.assertNotIn("Traceback", proc.stderr)
                    self.assertIn("error", proc.stderr.lower())


class VerifAssetHeaderTests(unittest.TestCase):
    def test_all_seven_verif_asset_headers_compile_in_wrapper_testbench(self):
        headers = sorted(
            [p for p in (VERIF_ASSETS / "sva").glob("*.svh")]
            + [p for p in (VERIF_ASSETS / "bfm").glob("*.svh")]
        )
        expected = {
            "fsk_sva_axis.svh", "fsk_sva_axi4.svh", "fsk_sva_axil.svh", "fsk_sva_cdc.svh",
            "fsk_bfm_axis.svh", "fsk_bfm_axi4.svh", "fsk_bfm_axil.svh",
        }
        self.assertEqual({p.name for p in headers}, expected)
        try:
            import pyslang
            from pyslang.ast import Compilation, CompilationOptions
            from pyslang.syntax import SyntaxTree
        except ImportError as exc:  # pragma: no cover - optional dependency
            self.skipTest(f"pyslang unavailable: {exc}")

        with TemporaryDirectory() as tmp:
            tb_dir = Path(tmp)
            for header in headers:
                shutil.copy2(header, tb_dir / header.name)
            includes = "\n".join(f'`include "{header.name}"' for header in headers)
            wrapper = tb_dir / "tb_assets_wrapper.sv"
            wrapper.write_text(
                f"{includes}\n\n"
                "module tb_assets_wrapper;\n"
                "    logic i_clk;\n"
                "    initial i_clk = 1'b0;\n"
                "endmodule\n",
                encoding="utf-8",
            )
            sm = pyslang.SourceManager()
            bag = pyslang.Bag()
            options = CompilationOptions()
            options.topModules = ["tb_assets_wrapper"]
            bag.compilationOptions = options
            comp = Compilation(bag)
            comp.addSyntaxTree(SyntaxTree.fromFile(str(wrapper), sm, bag))
            de = pyslang.DiagnosticEngine(sm)
            errors = []
            for diag in comp.getAllDiagnostics():
                severity = de.getSeverity(diag.code, diag.location)
                if severity in (
                    pyslang.DiagnosticSeverity.Error,
                    pyslang.DiagnosticSeverity.Fatal,
                ):
                    errors.append(de.formatMessage(diag))
            self.assertEqual(errors, [])

    def test_axi4_assets_and_p08_p12_protocol_invariants(self):
        sva_axi4 = (VERIF_ASSETS / "sva/fsk_sva_axi4.svh").read_text(encoding="utf-8")
        self.assertIn("awburst_q", sva_axi4)
        self.assertIn("w_wrap_mask", sva_axi4)
        self.assertIn("i_rvalid && i_rready && i_rlast", sva_axi4)

        bfm_axi4 = (VERIF_ASSETS / "bfm/fsk_bfm_axi4.svh").read_text(encoding="utf-8")
        self.assertIn("awid_q", bfm_axi4)
        self.assertIn("while ((completed < i_transactions) || (awid_q.size() > 0))", bfm_axi4)

        patterns_dir = PLUGIN_ROOT / "skills/fpga-rtl-rules/references/patterns"
        p08 = (patterns_dir / "p08_axi4_dma_4kb.md").read_text(encoding="utf-8")
        self.assertIn("cmd_fifo_empty = (cmd_cnt == '0);", p08)
        self.assertIn("(cmd_fifo_empty && i_aw_fire) ? calc_awlen", p08)
        self.assertLessEqual(len(p08.splitlines()), 150)

        p12 = (patterns_dir / "p12_axis_gearbox_sparse_flush.md").read_text(encoding="utf-8")
        self.assertIn("acc_cnt < OUT_BYTES[CNT_W-1:0]", p12)
        self.assertLessEqual(len(p12.splitlines()), 150)


if __name__ == "__main__":
    unittest.main()
