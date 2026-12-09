"""Regression tests for the FPGA module scaffold command."""

import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import unittest


SCRIPT = (
    Path(__file__).resolve().parents[1]
    / "skills/fpga-module-scaffold/scripts/scaffold_module.py"
)
RTL_RULES = SCRIPT.parents[2] / "fpga-rtl-rules"


class ScaffoldTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(prefix="fpga-scaffold-")
        self.addCleanup(self.temp.cleanup)
        self.subsystem = Path(self.temp.name)
        self.readme = self.subsystem / "README.md"
        self.original_readme = b"\xef\xbb\xbf# Subsystem\r\n\r\nKeep this text.\r\n"
        self.readme.write_bytes(self.original_readme)

    def scaffold(self, name, *options, clock="i_clk", script=SCRIPT):
        return subprocess.run(
            [
                sys.executable, str(script), "--subsystem", str(self.subsystem),
                "--name", name, "--clock", f"{clock}=8", *options,
            ],
            capture_output=True,
            encoding="utf-8",
        )

    def test_standard_layout_and_document_boundaries(self):
        result = self.scaffold("unit_demo")
        self.assertEqual(result.returncode, 0, result.stderr)
        module = self.subsystem / "unit_demo"
        expected = {
            ".fpga-workbench.json",
            "rtl/unit_demo.sv",
            "spec/spec.md",
            "spec/pitfalls.md",
            "spec/lint.md",
            "synth/unit_demo.xdc",
            "synth/run_synth.tcl",
            "synth/run_synth.ps1",
            "synth/synth.md",
            "synth/reports/.gitkeep",
            "verif/tb_unit_demo.sv",
            "verif/tb_unit_demo_cov.sv",
            "verif/unit_demo_tb_common.svh",
            "verif/run.do",
            "verif/run_all.ps1",
            "verif/verif.md",
            "verif/cases/.gitkeep",
            "verif/models/.gitkeep",
            "verif/scripts/.gitkeep",
            "verif/vectors/.gitkeep",
        }
        self.assertEqual(
            {p.relative_to(module).as_posix() for p in module.rglob("*") if p.is_file()},
            expected,
        )
        metadata = json.loads((module / ".fpga-workbench.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata, {
            "kind": "module",
            "top": "unit_demo",
            "spec": "spec/spec.md",
            "clocks": {"i_clk": "8"},
            "part": "xc7a100tfgg484-2",
            "deps": [],
        })
        for bench in ("tb_unit_demo.sv", "tb_unit_demo_cov.sv"):
            self.assertIn('`include "unit_demo_tb_common.svh"',
                          (module / "verif" / bench).read_text(encoding="utf-8"))
        spec = (module / metadata["spec"]).read_text(encoding="utf-8")
        self.assertIn("## 2. 功能框架与子模块", spec)
        self.assertIn("flowchart LR", spec)
        self.assertIn("## 8. 修订历史", spec)
        self.assertIn("R65", spec)
        self.assertIn("DATA_W", spec)
        lint = (module / "spec/lint.md").read_text(encoding="utf-8")
        self.assertIn("质量快照", lint)
        self.assertIn("rtl_sha256:", lint)
        for doc in ("spec/lint.md", "synth/synth.md", "verif/verif.md"):
            self.assertIn("未运行", (module / doc).read_text(encoding="utf-8"))

    def test_multi_clock_scaffold_and_repeat_preserve_edits(self):
        result = self.scaffold("unit_dual", "--clock", "i_aux_clk=12.5", "--part", "xc7a100tfgg484-2")
        self.assertEqual(result.returncode, 0, result.stderr)
        module = self.subsystem / "unit_dual"
        metadata = json.loads((module / ".fpga-workbench.json").read_text(encoding="utf-8"))
        self.assertEqual(metadata["clocks"], {"i_clk": "8", "i_aux_clk": "12.5"})
        constraints = (module / "synth/unit_dual.xdc").read_text(encoding="utf-8")
        self.assertIn("create_clock -name i_clk -period 8", constraints)
        self.assertIn("create_clock -name i_aux_clk -period 12.5", constraints)
        # 保守策略：多时钟模块默认不生成 set_clock_groups（避免把同源分频误设为异步），
        # 由工程师按真实时钟关系在 synth/<mod>.xdc 中手动补充（见 rules/workspace-hygiene.md）。
        self.assertNotIn("set_clock_groups", constraints)
        self.assertTrue((module / "synth/report_cdc.tcl").is_file())
        spec = module / "spec/spec.md"
        spec.write_bytes(b"User's specification.\n")
        readme = self.readme.read_bytes()
        self.assertTrue(readme.startswith(self.original_readme))
        self.assertIn(b"(unit_dual/spec/spec.md)\r\n", readme)
        self.assertNotEqual(self.scaffold("unit_dual").returncode, 0)
        self.assertEqual(readme, self.readme.read_bytes())
        self.assertEqual(b"User's specification.\n", spec.read_bytes())
        self.assertEqual(self.scaffold("unit_next").returncode, 0)
        updated = self.readme.read_bytes()
        self.assertEqual(updated.count(b"(unit_dual/spec/spec.md)"), 1)
        self.assertEqual(updated.count(b"(unit_next/spec/spec.md)"), 1)

    def test_invalid_inputs_leave_the_subsystem_untouched(self):
        for name, options in (
            ("../escape", ()),
            ("con", ()),
            ("test_bad_clock", ("--clock", "i_clk=12")),
            ("test_bad_clock", ("--clock", "i_other=NaN")),
            ("test_bad_clock", ("--clock", "i_rst_n=8")),
            ("test_bad_part", ("--part", "[invalid]")),
        ):
            with self.subTest(name=name, options=options):
                self.assertNotEqual(self.scaffold(name, *options).returncode, 0)
                self.assertEqual(list(self.subsystem.iterdir()), [self.readme])
                self.assertEqual(self.readme.read_bytes(), self.original_readme)

    def test_selected_template_matches_both_benches_and_the_spec(self):
        for profile, ports in (
            ("register", {"i_en", "i_data", "o_data"}),
            ("fsm", {"i_start", "i_complete", "o_busy", "o_done"}),
            ("axis", {"s_axis_tvalid", "s_axis_tready", "s_axis_tdata", "s_axis_tlast",
                      "m_axis_tvalid", "m_axis_tready", "m_axis_tdata", "m_axis_tlast"}),
        ):
            with self.subTest(profile=profile):
                name = f"unit_{profile}"
                result = self.scaffold(name, "--template", profile, clock="i_core_clock")
                self.assertEqual(result.returncode, 0, result.stderr)
                module = self.subsystem / name
                rtl = (module / f"rtl/{name}.sv").read_text(encoding="utf-8")
                spec = (module / "spec/spec.md").read_text(encoding="utf-8")
                bench = (module / f"verif/{name}_tb_common.svh").read_text(encoding="utf-8")
                constraints = (module / f"synth/{name}.xdc").read_text(encoding="utf-8")
                expected = ports | {"i_core_clock", "i_rst_n"}
                self.assertEqual(
                    set(re.findall(r"^\s*(?:input|output)\s+wire\s+(?:\[.*?\]\s+)?(\w+)", rtl, re.M)),
                    expected,
                )
                self.assertEqual(set(re.findall(r"^\s*\.(\w+)\(", bench, re.M)), expected)
                self.assertEqual(set(re.findall(r"^\| `(\w+)` \| (?:输入|输出)", spec, re.M)), expected)
                self.assertIn(f"module {name} ", rtl)
                self.assertIn(f"{name} ", bench)
                self.assertEqual(".DATA_W" in bench, profile != "fsm")
                self.assertIn("get_inst_coverage()", bench)
                self.assertIn("get_ports {i_core_clock}", constraints)
                for top in (f"tb_{name}", f"tb_{name}_cov"):
                    source = (module / f"verif/{top}.sv").read_text(encoding="utf-8")
                    self.assertIn(f'`include "{name}_tb_common.svh"', source)

    def test_single_clock_profiles_reject_extra_clocks(self):
        for profile in ("fsm", "axis"):
            with self.subTest(profile=profile):
                result = self.scaffold("unit_bad", "--template", profile, "--clock", "i_aux_clk=12")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("one --clock", result.stderr)
                self.assertEqual(list(self.subsystem.iterdir()), [self.readme])

    def test_fsm_rejects_clock_conflicting_with_a_control_port(self):
        result = self.scaffold("unit_bad", "--template", "fsm", clock="i_start")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("generated signal names", result.stderr)
        self.assertEqual(list(self.subsystem.iterdir()), [self.readme])

    def test_standalone_scaffold_discovers_project_rtl_rules(self):
        copied_skill = self.subsystem / "standalone/fpga-module-scaffold"
        shutil.copytree(SCRIPT.parents[1], copied_skill)
        shutil.copytree(RTL_RULES / "assets", self.subsystem / ".agents/skills/fpga-rtl-rules/assets")
        result = self.scaffold("unit_standalone", "--template", "fsm",
                               script=copied_skill / f"scripts/{SCRIPT.name}")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertTrue((self.subsystem / "unit_standalone/rtl/unit_standalone.sv").is_file())

    def test_explicit_rtl_rules_directory_is_used_instead_of_the_bundled_skill(self):
        override = self.subsystem / "rtl-rules-override"
        shutil.copytree(RTL_RULES / "assets", override / "assets")
        source = override / "assets/templates/rtl_fsm_template.sv"
        source.write_text(source.read_text(encoding="utf-8").replace(
            "// Author       : FSK", "// Author       : ABC"), encoding="utf-8")
        result = self.scaffold("unit_override", "--template", "fsm", "--rtl-rules-dir", str(override))
        self.assertEqual(result.returncode, 0, result.stderr)
        rtl = (self.subsystem / "unit_override/rtl/unit_override.sv").read_text(encoding="utf-8")
        self.assertIn("// Author       : ABC", rtl)

    def test_invalid_explicit_rtl_rules_directory_does_not_fall_back(self):
        result = self.scaffold("unit_bad", "--rtl-rules-dir", str(self.subsystem / "missing"))
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("rtl_register_template.sv", result.stderr)
        self.assertEqual(list(self.subsystem.iterdir()), [self.readme])


if __name__ == "__main__":
    unittest.main()
