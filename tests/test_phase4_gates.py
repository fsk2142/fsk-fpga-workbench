"""Phase 4B gate tests: D5 dependency/package checks, D4 board XDC/DFV, skill links."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = PLUGIN_ROOT / "skills/fpga-rtl-rules"
SCRIPTS_DIR = SKILL_ROOT / "scripts"
CLI = SCRIPTS_DIR / "fsk_wb.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import workbench_doctor as doctor  # noqa: E402
import workbench_hygiene as hygiene  # noqa: E402


def run_cli(*args):
    return subprocess.run(
        [sys.executable, "-B", str(CLI), *map(str, args)],
        capture_output=True,
        text=True,
        encoding="utf-8",
    )


def doctor_json(root: Path, *extra):
    proc = run_cli("doctor", root, "--skip-core", "--json", *extra)
    return json.loads(proc.stdout), proc.returncode


def make_subsystem(base: Path, name: str = "sub") -> Path:
    sub = base / name
    run_cli("new", "--kind", "subsystem", "--subsystem", sub)
    if not (sub / ".fpga-workbench.json").is_file():
        raise AssertionError(f"failed to scaffold subsystem: {sub}")
    return sub


def make_module(sub: Path, name: str, clock: str = "i_clk=8") -> Path:
    cmd = ["new", "--kind", "module", "--subsystem", sub, "--name", name]
    if clock:
        cmd.extend(["--clock", clock])
    run_cli(*cmd)
    mod = sub / name
    if not (mod / ".fpga-workbench.json").is_file():
        raise AssertionError(f"failed to scaffold module: {mod}")
    return mod


def make_board(sub: Path, name: str) -> Path:
    run_cli("new", "--kind", "board", "--subsystem", sub, "--name", name)
    board = sub / name
    if not (board / ".fpga-workbench.json").is_file():
        raise AssertionError(f"failed to scaffold board project: {board}")
    return board


def update_manifest(target: Path, **changes):
    path = target / ".fpga-workbench.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    for key, value in changes.items():
        if value is None:
            data.pop(key, None)
        else:
            data[key] = value
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def write_verif_pass(mod: Path):
    (mod / "verif" / "verif.md").write_text(
        "# verif — 验证与覆盖率报告\n\n"
        "- **结论**：PASS ｜ **日期**：2026-12-09 ｜ **工具**：QuestaSim\n\n"
        "## 1. 复现命令\n\n## 2. 仿真结果\n\n## 3. 覆盖率汇总\n\n"
        "## 4. 关键验证场景\n\n## 5. 验证边界与未覆盖项\n",
        encoding="utf-8",
    )


class DependencyCycleAndResolutionTests(unittest.TestCase):
    def test_resolve_dep_dir_bare_sibling_and_file_suffix_skip(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            a = make_module(sub, "a")
            b = make_module(sub, "b")
            self.assertEqual(hygiene.resolve_dep_dir(a, "b"), b.resolve())
            self.assertIsNone(hygiene.resolve_dep_dir(a, "no_such_dep"))
            (a / "defs.svh").write_text("`define W 8\n", encoding="utf-8")
            self.assertIsNone(hygiene.resolve_dep_dir(a, "defs.svh"))
            self.assertEqual(hygiene.resolve_dep_dir(sub, "a"), a.resolve())

    def test_d5_dependency_cycle_reports_single_edge_dedup_error(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            a = make_module(sub, "a")
            b = make_module(sub, "b")
            update_manifest(a, deps=["b"])
            update_manifest(b, deps=["a"])
            report, _rc = doctor_json(sub)
            cycle_issues = [
                i for i in report["issues"]
                if i["code"] == "D5" and "循环依赖" in i["message"]
            ]
            self.assertEqual(len(cycle_issues), 1, report["issues"])
            self.assertEqual(cycle_issues[0]["severity"], "ERROR")
            self.assertIn("a -> b -> a", cycle_issues[0]["message"])

    def test_d5_bare_sibling_dep_clean_and_missing_dep_silent(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            a = make_module(sub, "a")
            b = make_module(sub, "b")
            update_manifest(a, deps=["b"])
            update_manifest(b, deps=["no_such_dep", "../missing_dir"])
            report, _rc = doctor_json(sub)
            d5 = [i for i in report["issues"] if i["code"] == "D5"]
            self.assertEqual(d5, [], report["issues"])

            single_report, _rc2 = doctor_json(a)
            self.assertFalse(
                [i for i in single_report["issues"] if i["code"] == "D5"],
                single_report["issues"],
            )

    def test_d5_cycle_dedup_keeps_rotation_canonical_and_direction_distinct(self):
        base = Path("/tmp/root")
        a = base / "a"
        b = base / "b"
        c = base / "c"
        self.assertEqual(
            doctor._cycle_dedup_key([b, c, a], base),
            doctor._cycle_dedup_key([a, b, c], base),
        )
        self.assertNotEqual(
            doctor._cycle_dedup_key([a, b, c], base),
            doctor._cycle_dedup_key([a, c, b], base),
        )


class PackageConsistencyTests(unittest.TestCase):
    def _make_pkg_module(self, base: Path, name: str = "pkgmod") -> Path:
        sub = make_subsystem(base)
        mod = make_module(sub, name)
        update_manifest(mod, is_package=True, clocks=None)
        (mod / "rtl" / f"{name}.sv").write_text(
            f"package {name};\n    localparam int W = 8;\nendpackage\n",
            encoding="utf-8",
        )
        return mod

    def test_is_package_valid_no_d5_issue(self):
        with TemporaryDirectory() as tmp:
            mod = self._make_pkg_module(Path(tmp).resolve())
            report, _rc = doctor_json(mod)
            d5 = [i for i in report["issues"] if i["code"] == "D5"]
            self.assertEqual(d5, [], report["issues"])

    def test_is_package_missing_package_declaration_and_clocks_warn(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            mod = self._make_pkg_module(base, "pkgbad")
            (mod / "rtl" / "pkgbad.sv").write_text(
                "module pkgbad; endmodule\n", encoding="utf-8"
            )
            report, _rc = doctor_json(mod)
            d5 = [i for i in report["issues"] if i["code"] == "D5"]
            self.assertTrue(
                any(i["severity"] == "ERROR" and "package" in i["message"] for i in d5),
                d5,
            )

            mod2 = self._make_pkg_module(base, "pkgclk")
            path = mod2 / ".fpga-workbench.json"
            data = json.loads(path.read_text(encoding="utf-8"))
            data["clocks"] = {"i_clk": "8"}
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            report2, _rc2 = doctor_json(mod2)
            d5_2 = [i for i in report2["issues"] if i["code"] == "D5"]
            self.assertTrue(
                any(i["severity"] == "WARN" and "clocks" in i["message"] for i in d5_2),
                d5_2,
            )

    def test_is_package_accepts_automatic_and_static_package_declarations(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            for suffix, qualifier in (("auto", "automatic "), ("static", "static ")):
                name = f"pkg{suffix}"
                sub = make_subsystem(base, f"sub_{suffix}")
                mod = make_module(sub, name)
                update_manifest(mod, is_package=True, clocks=None)
                (mod / "rtl" / f"{name}.sv").write_text(
                    f"package {qualifier}{name};\n    localparam int W = 8;\nendpackage\n",
                    encoding="utf-8",
                )
                report, _rc = doctor_json(mod)
                d5 = [i for i in report["issues"] if i["code"] == "D5"]
                self.assertEqual(d5, [], report["issues"])

    def test_is_package_ignores_backup_and_archive_rtl_dirs(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            mod = make_module(sub, "pkgbak")
            update_manifest(mod, is_package=True, clocks=None)
            (mod / "rtl" / "pkgbak.sv").write_text(
                "module pkgbak; endmodule\n", encoding="utf-8"
            )
            for dirname in ("_bak_old", "_archive_old"):
                backup = mod / "rtl" / dirname
                backup.mkdir(parents=True, exist_ok=True)
                (backup / "pkgbak_pkg.sv").write_text(
                    "package pkgbak;\n    localparam int W = 8;\nendpackage\n",
                    encoding="utf-8",
                )
            active_names = {p.name for p in doctor._active_rtl_files(mod / "rtl")}
            self.assertEqual(active_names, {"pkgbak.sv"})
            report, _rc = doctor_json(mod)
            d5 = [i for i in report["issues"] if i["code"] == "D5"]
            self.assertTrue(
                any(
                    i["severity"] == "ERROR" and "未找到" in i["message"]
                    for i in d5
                ),
                d5,
            )

    def test_is_package_synth_wrapper_and_kind_validation(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            mod = self._make_pkg_module(base, "pkgwrap")
            update_manifest(mod, synth_wrapper="synth/no_such_wrapper.sv")
            report, _rc = doctor_json(mod)
            d5 = [i for i in report["issues"] if i["code"] == "D5"]
            self.assertTrue(
                any("synth_wrapper" in i["message"] and i["severity"] == "ERROR" for i in d5),
                d5,
            )

            # Declared wrapper present under synth/ is accepted.
            update_manifest(mod, synth_wrapper="pkgwrap_synth_probe.sv")
            (mod / "synth" / "pkgwrap_synth_probe.sv").write_text(
                "module pkgwrap_synth_probe; endmodule\n", encoding="utf-8"
            )
            report_ok, _rc_ok = doctor_json(mod)
            self.assertFalse(
                [i for i in report_ok["issues"] if i["code"] == "D5"],
                report_ok["issues"],
            )

            sub = make_subsystem(base, "sub_kind")
            board = make_board(sub, "b_kind")
            update_manifest(board, is_package=True)
            report_b, _rc_b = doctor_json(board)
            d5_b = [i for i in report_b["issues"] if i["code"] == "D5"]
            self.assertTrue(
                any("is_package" in i["message"] and i["severity"] == "ERROR" for i in d5_b),
                d5_b,
            )

    def test_is_package_forbidden_on_subsystem_and_board_manifests(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base, "sub_pkg")
            update_manifest(sub, is_package=True)
            report_sub, _rc = doctor_json(sub)
            d5_sub = [
                i for i in report_sub["issues"]
                if i["code"] == "D5"
                and i["severity"] == "ERROR"
                and "is_package" in i["message"]
            ]
            self.assertTrue(d5_sub, report_sub["issues"])
            self.assertTrue(
                any("仅 kind=module 的纯包模块允许设置 is_package: true。" in i["message"] for i in d5_sub),
                d5_sub,
            )

            board = make_board(sub, "b_pkg")
            update_manifest(board, is_package=True)
            report_b, _rc_b = doctor_json(board)
            d5_b = [
                i for i in report_b["issues"]
                if i["code"] == "D5"
                and i["severity"] == "ERROR"
                and "is_package" in i["message"]
            ]
            self.assertTrue(d5_b, report_b["issues"])
            self.assertTrue(
                any("仅 kind=module 的纯包模块允许设置 is_package: true。" in i["message"] for i in d5_b),
                d5_b,
            )

    def test_normal_module_with_only_package_rtl_gets_is_package_hint(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            mod = make_module(sub, "pkghint")
            (mod / "rtl" / "pkghint.sv").unlink()
            (mod / "rtl" / "pkghint_pkg.sv").write_text(
                "package pkghint_pkg;\n    localparam int W = 8;\nendpackage\n",
                encoding="utf-8",
            )
            report, _rc = doctor_json(mod)
            d5 = [i for i in report["issues"] if i["code"] == "D5"]
            self.assertTrue(
                any(i["severity"] == "WARN" and "is_package" in i["message"] for i in d5),
                d5,
            )


class BoardXdcAuditTests(unittest.TestCase):
    def test_board_xdc_normalizes_braces_and_trailing_add_delay(self):
        with TemporaryDirectory() as tmp:
            sub = make_subsystem(Path(tmp).resolve())
            board = make_board(sub, "b_norm")
            (board / "xdc" / "b_norm.xdc").write_text(
                "set_input_delay -clock clk_50m -max 2.0 [get_ports {i_data[*]}] -add_delay\n"
                "set_input_delay -clock clk_50m -min 1.0 [get_ports i_data[*]] -add_delay\n"
                "set_output_delay -clock clk_50m -max 1.5 [get_ports {o_dq[*]}] -add_delay\n",
                encoding="utf-8",
            )
            report, _rc = doctor_json(board)
            warns = [
                i for i in report["issues"]
                if i["code"] == "D4"
                and i["severity"] == "WARN"
                and ("set_input_delay" in i["message"] or "set_output_delay" in i["message"])
            ]
            self.assertEqual(len(warns), 1, report["issues"])
            self.assertIn("o_dq[*]", warns[0]["message"])
            self.assertNotIn("-add_delay", warns[0]["message"])
            self.assertFalse(any("i_data" in i["message"] for i in warns), warns)

    def test_board_xdc_ddr_four_constraints_missing_two_warns(self):
        with TemporaryDirectory() as tmp:
            sub = make_subsystem(Path(tmp).resolve())
            board = make_board(sub, "b_ddr4")
            (board / "xdc" / "b_ddr4.xdc").write_text(
                "set_input_delay -clock clk_ddr -max 2.0 [get_ports i_ddr]\n"
                "set_input_delay -clock clk_ddr -clock_fall -min 1.0 [get_ports i_ddr]\n",
                encoding="utf-8",
            )
            report, _rc = doctor_json(board)
            warns = [
                i for i in report["issues"]
                if i["code"] == "D4"
                and i["severity"] == "WARN"
                and "set_input_delay" in i["message"]
            ]
            self.assertEqual(len(warns), 2, report["issues"])
            self.assertTrue(any("上升沿" in i["message"] and "-min" in i["message"] for i in warns), warns)
            self.assertTrue(any("下降沿" in i["message"] and "-max" in i["message"] for i in warns), warns)

            board2 = make_board(sub, "b_ddr_rise_missing")
            (board2 / "xdc" / "b_ddr_rise_missing.xdc").write_text(
                "set_output_delay -clock clk_ddr -clock_fall -max 2.0 [get_ports o_ddr]\n"
                "set_output_delay -clock clk_ddr -clock_fall -min 1.0 [get_ports o_ddr]\n",
                encoding="utf-8",
            )
            report2, _rc2 = doctor_json(board2)
            ddr_warns = [
                i for i in report2["issues"]
                if i["code"] == "D4"
                and i["severity"] == "WARN"
                and "DDR" in i["message"]
                and "4 条约束" in i["message"]
            ]
            self.assertEqual(len(ddr_warns), 1, report2["issues"])
            self.assertIn("o_ddr", ddr_warns[0]["message"])
            self.assertIn("上升沿", ddr_warns[0]["message"])

    def test_board_xdc_partial_io_delay_warn_and_default_dual_pass(self):
        with TemporaryDirectory() as tmp:
            sub = make_subsystem(Path(tmp).resolve())
            board = make_board(sub, "b_xdc")
            (board / "xdc" / "b_xdc.xdc").write_text(
                "set_input_delay -clock clk_50m -max 2.0 [get_ports {i_data[*]}]\n"
                "set_input_delay -clock clk_50m -max 2.0 [get_ports i_a]\n"
                "set_input_delay -clock clk_50m -min 1.0 [get_ports i_a]\n"
                "set_output_delay -clock clk_50m 1.5 [get_ports o_b]\n"
                "set_output_delay -clock clk_50m \\\n"
                "    -max 1.0 [get_ports o_c]\n"
                "set_false_path -to [get_ports o_led_*]\n",
                encoding="utf-8",
            )
            report, _rc = doctor_json(board)
            warns = [
                i for i in report["issues"]
                if i["code"] == "D4"
                and i["severity"] == "WARN"
                and ("set_input_delay" in i["message"] or "set_output_delay" in i["message"])
            ]
            self.assertEqual(len(warns), 2, report["issues"])
            self.assertTrue(
                any("i_data[*]" in i["message"] and "-min" in i["message"] for i in warns),
                warns,
            )
            self.assertTrue(
                any("o_c" in i["message"] and "-min" in i["message"] for i in warns),
                warns,
            )
            self.assertFalse(any("i_a" in i["message"] for i in warns), warns)
            self.assertFalse(any("o_b" in i["message"] for i in warns), warns)
            self.assertFalse(
                any(
                    i["severity"] == "INFO" and "整对时钟" in i["message"]
                    for i in report["issues"]
                ),
                report["issues"],
            )

    def test_board_xdc_whole_clock_false_path_info_and_ddr_cross_edge_pass(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            board = make_board(sub, "b_fp")
            (board / "xdc" / "b_fp.xdc").write_text(
                "set_false_path -from [get_clocks clk_a] -to [get_clocks clk_b]\n"
                "set_false_path -rise_from [get_clocks clk_a] -fall_to [get_clocks clk_b]\n"
                "set_false_path -from [get_clocks clk_a] -to [get_clocks clk_b] "
                "-through [get_pins u_sync/data_reg*/D]\n",
                encoding="utf-8",
            )
            report, _rc = doctor_json(board)
            infos = [
                i for i in report["issues"]
                if i["code"] == "D4"
                and i["severity"] == "INFO"
                and "整对时钟" in i["message"]
            ]
            self.assertEqual(len(infos), 1, report["issues"])
            self.assertIn("set_max_delay -datapath_only", infos[0]["message"])

            board2 = make_board(sub, "b_ddr")
            (board2 / "xdc" / "b_ddr.xdc").write_text(
                "set_false_path -rise_from [get_clocks clk_a] -fall_to [get_clocks clk_b]\n"
                "set_false_path -fall_from [get_clocks clk_a] -rise_to [get_clocks clk_b]\n"
                "set_false_path -from [get_ports i_a] -to [get_ports o_q]\n",
                encoding="utf-8",
            )
            report2, _rc2 = doctor_json(board2)
            self.assertFalse(
                [
                    i for i in report2["issues"]
                    if i["code"] == "D4"
                    and "整对时钟" in i["message"]
                ],
                report2["issues"],
            )

    def test_board_xdc_clock_normalization_and_multiclock_ddr_no_false_warn(self):
        with TemporaryDirectory() as tmp:
            sub = make_subsystem(Path(tmp).resolve())
            board = make_board(sub, "b_clk_norm")
            (board / "xdc" / "b_clk_norm.xdc").write_text(
                "set_input_delay -clock [get_clocks clk_50m] -max 2.0 [get_ports i_d]\n"
                "set_input_delay -clock clk_50m -min 1.0 [get_ports i_d]\n"
                "set_input_delay -clock clk_a -max 2.0 [get_ports i_mux]\n"
                "set_input_delay -clock clk_a -min 1.0 [get_ports i_mux]\n"
                "set_input_delay -clock clk_b -max 2.0 -add_delay [get_ports i_mux]\n"
                "set_input_delay -clock clk_b -min 1.0 -add_delay [get_ports i_mux]\n"
                "set_input_delay -clock clk_b -clock_fall -max 2.0 -add_delay [get_ports i_mux]\n"
                "set_input_delay -clock clk_b -clock_fall -min 1.0 -add_delay [get_ports i_mux]\n",
                encoding="utf-8",
            )
            report, _rc = doctor_json(board)
            warns = [
                i for i in report["issues"]
                if i["code"] == "D4" and i["severity"] == "WARN"
            ]
            self.assertEqual(warns, [], report["issues"])


class DfvGoldenDirectoryTests(unittest.TestCase):
    def _touch_only_gitkeep(self, mod: Path, subdir: str):
        directory = mod / "verif" / subdir
        directory.mkdir(parents=True, exist_ok=True)
        (directory / ".gitkeep").write_text("", encoding="utf-8")

    def test_single_module_pass_with_empty_dirs_emits_one_info(self):
        with TemporaryDirectory() as tmp:
            sub = make_subsystem(Path(tmp).resolve())
            mod = make_module(sub, "m_dfv")
            for name in ("scripts", "models", "vectors"):
                self._touch_only_gitkeep(mod, name)
            write_verif_pass(mod)

            report, _rc = doctor_json(mod)
            infos = [
                i for i in report["issues"]
                if i["code"] == "D4" and i["severity"] == "INFO" and "三目录全空" in i["message"]
            ]
            self.assertEqual(len(infos), 1, report["issues"])
            self.assertTrue(infos[0]["path"].endswith("verif/verif.md"), infos)

            (mod / "verif" / "verif.md").write_text(
                "# m_dfv — 验证与覆盖率报告\n\n- **结论**：未运行\n\n"
                "## 1. 复现命令\n\n## 2. 仿真结果\n\n## 3. 覆盖率汇总\n\n"
                "## 4. 关键验证场景\n\n## 5. 验证边界与未覆盖项\n",
                encoding="utf-8",
            )
            report2, _rc2 = doctor_json(mod)
            self.assertFalse(
                [
                    i for i in report2["issues"]
                    if i["code"] == "D4" and "三目录全空" in i["message"]
                ],
                report2["issues"],
            )

    def test_empty_dirs_without_verif_pass_ignored_for_module_and_subsystem(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            mod = make_module(sub, "m_notrun")
            for name in ("scripts", "models", "vectors"):
                self._touch_only_gitkeep(mod, name)
            report_mod, _rc = doctor_json(mod)
            self.assertFalse(
                [
                    i for i in report_mod["issues"]
                    if i["code"] == "D4" and "三目录全空" in i["message"]
                ],
                report_mod["issues"],
            )
            report_sub, _rc2 = doctor_json(sub)
            self.assertFalse(
                [
                    i for i in report_sub["issues"]
                    if i["code"] == "D4" and "三目录全空" in i["message"]
                ],
                report_sub["issues"],
            )

    def test_subsystem_aggregates_empty_modules_once_and_skips_package_and_filled(self):
        with TemporaryDirectory() as tmp:
            base = Path(tmp).resolve()
            sub = make_subsystem(base)
            empty_mod = make_module(sub, "m_empty")
            for name in ("scripts", "models", "vectors"):
                self._touch_only_gitkeep(empty_mod, name)
            write_verif_pass(empty_mod)

            full_mod = make_module(sub, "m_models")
            self._touch_only_gitkeep(full_mod, "scripts")
            self._touch_only_gitkeep(full_mod, "vectors")
            (full_mod / "verif" / "models" / "ref_model.py").write_text("# ref\n", encoding="utf-8")
            write_verif_pass(full_mod)

            vector_mod = make_module(sub, "m_vectors")
            self._touch_only_gitkeep(vector_mod, "scripts")
            self._touch_only_gitkeep(vector_mod, "models")
            nested = vector_mod / "verif" / "vectors" / "case1"
            nested.mkdir(parents=True, exist_ok=True)
            (nested / "golden.txt").write_text("0001\n", encoding="utf-8")
            write_verif_pass(vector_mod)

            pkg_mod = make_module(sub, "m_pkg")
            update_manifest(pkg_mod, is_package=True, clocks=None)
            (pkg_mod / "rtl" / "m_pkg.sv").write_text(
                "package m_pkg;\n    localparam int W = 8;\nendpackage\n", encoding="utf-8"
            )
            for name in ("scripts", "models", "vectors"):
                self._touch_only_gitkeep(pkg_mod, name)
            write_verif_pass(pkg_mod)

            report, _rc = doctor_json(sub)
            infos = [
                i for i in report["issues"]
                if i["code"] == "D4" and i["severity"] == "INFO" and "三目录全空" in i["message"]
            ]
            self.assertEqual(len(infos), 1, report["issues"])
            self.assertIn("m_empty", infos[0]["message"])
            self.assertNotIn("m_models", infos[0]["message"])
            self.assertNotIn("m_vectors", infos[0]["message"])
            self.assertNotIn("m_pkg", infos[0]["message"])

    def test_doctor_text_mode_aggregates_info_and_verbose_expands(self):
        with TemporaryDirectory() as tmp:
            sub = make_subsystem(Path(tmp).resolve())
            mod = make_module(sub, "m_info_agg")
            base = (
                PLUGIN_ROOT / "skills/fpga-rtl-rules/assets/templates/rtl_register_template.sv"
            ).read_text(encoding="utf-8")
            # Inject two V20a review items so habits emits two INFO issues under D7
            rtl = base.replace(
                "                logic   [DATA_W-1:0]                                data_d;",
                "                logic                                               init_a = 1'b0;\n"
                "                logic                                               init_b = 1'b1;\n"
                "                logic   [DATA_W-1:0]                                data_d;",
            ).replace(
                "module rtl_register_template",
                "module m_info_agg",
            )
            (mod / "rtl" / "m_info_agg.sv").write_text(rtl, encoding="utf-8", newline="\n")

            p_agg = run_cli("doctor", str(mod))
            self.assertIn("[D7][INFO] [habits:V20a] x2（涉及 1 个文件）", p_agg.stdout)
            self.assertIn("--verbose", p_agg.stdout)
            self.assertNotIn("声明中的赋值需核对类型", p_agg.stdout)

            p_verb = run_cli("doctor", "--verbose", str(mod))
            self.assertEqual(p_verb.stdout.count("[habits:V20a]"), 2, p_verb.stdout)
            self.assertIn("声明中的赋值需核对类型", p_verb.stdout)

    def test_board_xdc_mcp_and_async_group_and_methodology_timing18_29(self):
        import workbench_doc as doc_mod

        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            sub = make_subsystem(root)
            board = make_board(sub, "b_xdc_top_prj")
            (board / "xdc" / "b_xdc_top.xdc").write_text(
                "create_clock -period 10.0 [get_ports i_clk_a]\n"
                "create_clock -period 8.0 [get_ports i_clk_b]\n"
                "set_clock_groups -asynchronous -group [get_clocks i_clk_a] -group [get_clocks i_clk_b]\n"
                "set_max_delay -datapath_only -from [get_clocks i_clk_a] -to [get_clocks i_clk_b] 8.0\n"
                "set_multicycle_path -setup 2 -from [get_cells a] -to [get_cells b]\n",
                encoding="utf-8",
            )
            report, _rc = doctor_json(board)
            d4_errors = [i["message"] for i in report["issues"] if i["code"] == "D4" and i["severity"] == "ERROR"]
            self.assertTrue(any("TIMING-24" in m for m in d4_errors), d4_errors)
            self.assertTrue(any("TIMING-29" in m for m in d4_errors), d4_errors)

            # Intra-group / cell-scoped set_max_delay -datapath_only alongside set_clock_groups
            # should downgrade to INFO (not false-positive ERROR)
            (board / "xdc" / "b_xdc_top.xdc").write_text(
                "create_clock -period 20.0 -name clk_50m [get_ports i_clk_50m]\n"
                "create_clock -period 8.0 -name rgmii_rxc [get_ports rgmii_rxc]\n"
                "set_clock_groups -asynchronous \\\n"
                "    -group [get_clocks -include_generated_clocks clk_50m] \\\n"
                "    -group [get_clocks rgmii_rxc]\n"
                "set_max_delay -datapath_only \\\n"
                "    -from [get_clocks -of_objects [get_pins u_mmcm/CLKOUT0]] \\\n"
                "    -to [get_cells -quiet u_io/sync1_reg*] 5.0\n",
                encoding="utf-8",
            )
            rep_intra, _ = doctor_json(board)
            d4_intra_err = [i["message"] for i in rep_intra["issues"] if i["code"] == "D4" and i["severity"] == "ERROR"]
            d4_intra_info = [i["message"] for i in rep_intra["issues"] if i["code"] == "D4" and i["severity"] == "INFO"]
            self.assertFalse(any("TIMING-24" in m for m in d4_intra_err), d4_intra_err)
            self.assertTrue(any("TIMING-24" in m for m in d4_intra_info), d4_intra_info)

            # Verify OOC blocking IDs include TIMING-29/31 (and NOT TIMING-18)
            self.assertIn("TIMING-29", doc_mod._OOC_BLOCKING_IDS)
            self.assertIn("TIMING-31", doc_mod._OOC_BLOCKING_IDS)
            self.assertNotIn("TIMING-18", doc_mod._OOC_BLOCKING_IDS)

            # Verify board release methodology audit catches TIMING-18 & TIMING-29 Warnings
            rpt_dir = root / "rpts"
            rpt_dir.mkdir()
            (rpt_dir / "methodology_impl.rpt").write_text(
                "+-----------+----------+-------------------------------------+---+\n"
                "| TIMING-18 | Warning  | Missing input or output delay       | 2 |\n"
                "| TIMING-29 | Warning  | Invalid multicycle path             | 1 |\n"
                "+-----------+----------+-------------------------------------+---+\n",
                encoding="utf-8",
            )
            (rpt_dir / "cdc_impl.rpt").write_text("| Unsafe | 0 |\n| Unknown | 0 |\n", encoding="utf-8")
            (rpt_dir / "bus_skew_impl.rpt").write_text("Failing Endpoints: 0\n", encoding="utf-8")
            (rpt_dir / "io_impl.xml").write_text('<report><io><port name="led"/></io></report>', encoding="utf-8")
            (rpt_dir / "debug_audit_impl.rpt").write_text(
                "DEBUG_CORES=0\nMARK_DEBUG_NETS=0\nVIO_ILA_CELLS=0\n", encoding="utf-8"
            )
            audit = doc_mod.evaluate_release_audit(rpt_dir)
            self.assertEqual(audit["verdict"], "FAIL", audit)
            self.assertTrue(any("TIMING-18" in f and "TIMING-29" in f for f in audit["failures"]), audit["failures"])

            # Verify structured MCP pairing catches path-A setup paired only with path-B hold + mismatched -start/-end
            mod_mcp = make_module(sub, "m_mcp_pair")
            (mod_mcp / "synth" / "m_mcp_pair.xdc").write_text(
                "create_clock -period 8.0 [get_ports i_clk]\n"
                "set_multicycle_path -setup 2 -from [get_cells path_a] -to [get_cells dst_a]\n"
                "set_multicycle_path -hold 1 -from [get_cells path_b] -to [get_cells dst_b]\n"
                "set_multicycle_path -setup -start 2 -from [get_cells path_c] -to [get_cells dst_c]\n"
                "set_multicycle_path -hold -end 1 -from [get_cells path_c] -to [get_cells dst_c]\n"
                "set_multicycle_path -setup -end 2 -from [get_cells path_ok] -to [get_cells dst_ok]\n"
                "set_multicycle_path -hold -start 1 -from [get_cells path_ok] -to [get_cells dst_ok]\n"
                "set_multicycle_path -setup 3 -from [get_cells path_m] -to [get_cells dst_m]\n"
                "set_multicycle_path -hold 1 -from [get_cells path_m] -to [get_cells dst_m]\n",
                encoding="utf-8",
            )
            rep_mcp, _ = doctor_json(mod_mcp)
            d4_errs = [i["message"] for i in rep_mcp["issues"] if i["code"] == "D4" and i["severity"] == "ERROR"]
            d4_warns = [i["message"] for i in rep_mcp["issues"] if i["code"] == "D4" and i["severity"] == "WARN"]
            self.assertTrue(any("path_a" in m and "TIMING-29" in m for m in d4_errs), d4_errs)
            self.assertTrue(any("path_c" in m and "TIMING-29" in m for m in d4_warns), d4_warns)
            self.assertFalse(any("path_ok" in m for m in d4_errs + d4_warns), d4_errs + d4_warns)
            self.assertTrue(any("path_m" in m and "TIMING-29" in m for m in d4_warns), d4_warns)

            # Verify backslash-continuation and semicolon-separated MCP commands
            mod_mcp_ext = make_module(sub, "m_mcp_ext")
            (mod_mcp_ext / "synth" / "m_mcp_ext.xdc").write_text(
                "create_clock -period 8.0 [get_ports i_clk]\n"
                "set_multicycle_path -setup -end \\\n"
                "    -from [get_pins cont_a] \\\n"
                "    -to [get_pins cont_b] 3\n"
                "set_multicycle_path -hold -start \\\n"
                "    -from [get_pins cont_c] \\\n"
                "    -to [get_pins cont_d] 2\n"
                "set_multicycle_path -setup -from [get_pins semi_a] -to [get_pins semi_b] 3; "
                "set_multicycle_path -hold -from [get_pins semi_a] -to [get_pins semi_b] 2\n"
                "set_property -filter {NAME =~ *a[0-9*} [get_ports x]; "
                "set_multicycle_path -setup -from [get_pins brace_a] -to [get_pins brace_b] 3\n",
                encoding="utf-8",
            )
            rep_mcp_ext, _ = doctor_json(mod_mcp_ext)
            d4_ext_errs = [i["message"] for i in rep_mcp_ext["issues"] if i["code"] == "D4" and i["severity"] == "ERROR"]
            d4_ext_warns = [i["message"] for i in rep_mcp_ext["issues"] if i["code"] == "D4" and i["severity"] == "WARN"]
            self.assertTrue(any("cont_a" in m and "cont_b" in m and "TIMING-29" in m for m in d4_ext_errs), d4_ext_errs)
            self.assertFalse(any("未限定路径" in m for m in d4_ext_errs), d4_ext_errs)
            self.assertFalse(any("semi_a" in m for m in d4_ext_errs + d4_ext_warns), d4_ext_errs + d4_ext_warns)
            self.assertTrue(any("brace_a" in m and "brace_b" in m and "TIMING-29" in m for m in d4_ext_errs), d4_ext_errs)

            # Verify multiline brace-wrapped set_clock_groups + cross-group set_max_delay is classified as confirmed
            import workbench_doctor as doctor_mod

            multiline_async = (
                "set_clock_groups -asynchronous -group {\n"
                "    clk_a clk_b\n"
                "} -group {\n"
                "    clk_c clk_d\n"
                "}\n"
                "set_max_delay -datapath_only -from [get_clocks clk_a] -to [get_clocks clk_c] 10.0\n"
            )
            status_ml, pair_ml = doctor_mod._classify_board_async_maxdelay(multiline_async)
            self.assertEqual(status_ml, "confirmed", (status_ml, pair_ml))
            self.assertEqual(pair_ml, ("clk_a", "clk_c"))


class DownstreamSkillLinkTests(unittest.TestCase):
    def test_downstream_three_skill_reference_links_exist(self):
        expected = {
            "fpga-synth-audit": ("references/xdc-and-qor-playbook.md",),
            "fpga-verif-flow": ("references/dfv-and-anti-isomorphic.md",),
            "fpga-handoff-release": (
                "references/subsystem-integration-power-reset.md",
                "references/board-bringup-ila-sop.md",
            ),
        }
        for skill, rel_docs in expected.items():
            with self.subTest(skill=skill):
                skill_dir = PLUGIN_ROOT / "skills" / skill
                skill_md = skill_dir / "SKILL.md"
                self.assertTrue(skill_md.is_file(), skill_md)
                for rel_doc in rel_docs:
                    with self.subTest(skill=skill, doc=rel_doc):
                        self.assertTrue((skill_dir / rel_doc).is_file(), skill_dir / rel_doc)
                self.assertEqual(hygiene.find_broken_md_links(skill_md), [])


if __name__ == "__main__":
    unittest.main()
