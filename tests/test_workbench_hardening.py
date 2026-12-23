import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

PLUGIN_ROOT = Path(__file__).resolve().parents[1]
SCRIPTS_DIR = PLUGIN_ROOT / "skills/fpga-rtl-rules/scripts"
CLI = SCRIPTS_DIR / "fsk_wb.py"
sys.path.insert(0, str(SCRIPTS_DIR))

import workbench_doc  # noqa: E402
import workbench_hygiene  # noqa: E402
import workbench_run  # noqa: E402


class WorkbenchHardeningTests(unittest.TestCase):
    def test_doctor_allows_git_meta_scans_ref_and_runs_habits(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "demo_sub"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m1", "--clock", "i_clk=10"],
                check=True,
            )
            (sub / ".gitignore").write_text("build/\n", encoding="utf-8")
            (sub / ".gitattributes").write_text("* text=auto\n", encoding="utf-8")
            (sub / "m1/.gitignore").write_text("*.tmp\n", encoding="utf-8")

            # Add broken link under ref/ -> doctor must catch it
            (sub / "ref/proto.md").write_text("# Proto\n[missing](missing.md)\n", encoding="utf-8")
            doc_res = subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(sub), "--strict", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(doc_res.returncode, 0)
            issues = json.loads(doc_res.stdout)["issues"]
            self.assertFalse(any(".gitignore" in i["message"] for i in issues), issues)
            self.assertTrue(any("missing.md" in i["message"] for i in issues), issues)

            # Fix broken link, then inject an unwaived V22 habit error (data_r <= i_data) -> D7 must catch it
            (sub / "ref/proto.md").write_text("# Proto\n", encoding="utf-8")
            sv_path = sub / "m1/rtl/m1.sv"
            sv_txt = sv_path.read_text(encoding="utf-8")
            sv_bad = (
                sv_txt.replace(
                    "                logic   [DATA_W-1:0]                                data_d;",
                    "                logic   [DATA_W-1:0]                                data_d;\n"
                    "                logic   [DATA_W-1:0]                                data_r;",
                )
                .replace(
                    "endmodule",
                    "always_ff @( posedge i_clk ) begin\n"
                    "    if ( !i_rst_n ) begin\n"
                    "        data_r <= '0;\n"
                    "    end else begin\n"
                    "        data_r <= i_data;\n"
                    "    end\n"
                    "end\n"
                    "endmodule",
                )
            )
            sv_path.write_text(sv_bad, encoding="utf-8", newline="\n")
            doc_habit = subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(sub), "--strict", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            )
            self.assertNotEqual(doc_habit.returncode, 0)
            habit_issues = json.loads(doc_habit.stdout)["issues"]
            self.assertTrue(any(i["code"] == "D7" and "habits:V22" in i["message"] for i in habit_issues), habit_issues)

            # Doctor D1 arbitrary .log must be cleanable by clean --apply
            leftover = sub / "m1/leftover.log"
            leftover.write_text("log\n", encoding="utf-8")
            doc_log = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(sub), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)["issues"]
            self.assertTrue(any("leftover.log" in i["path"] for i in doc_log), doc_log)
            subprocess.run([sys.executable, "-B", str(CLI), "clean", str(sub), "--apply"], check=True)
            self.assertFalse(leftover.exists())

    def test_scaffold_board_and_synth_templates_and_bom(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "demo_sub"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m_cdc", "--clock", "i_clk_a=10", "--clock", "i_clk_b=8"],
                check=True,
            )
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "board", "--subsystem", str(sub), "--name", "demo_prj"],
                check=True,
            )
            # Board rtl/board/.gitkeep created & run_all.ps1 is not exit 0 stub
            self.assertTrue((sub / "demo_prj/rtl/board/.gitkeep").is_file())
            board_runner = (sub / "demo_prj/verif/run_all.ps1").read_bytes()
            self.assertTrue(board_runner.startswith(b"\xef\xbb\xbf"))
            self.assertNotIn(b"# PowerShell board verification runner\nexit 0", board_runner)

            # Module default part non-empty, CDC report path fixed, XDC has clock groups, .ps1 has BOM
            synth_tcl = (sub / "m_cdc/synth/run_synth.tcl").read_text(encoding="utf-8")
            self.assertIn("set part {xc7a100tfgg484-2}", synth_tcl)
            cdc_tcl = (sub / "m_cdc/synth/report_cdc.tcl").read_text(encoding="utf-8")
            self.assertIn("build @@MODULE@@ synth @@MODULE@@.dcp".replace("@@MODULE@@", "m_cdc"), cdc_tcl)
            self.assertIn("reports", cdc_tcl)
            self.assertTrue((sub / "m_cdc/verif/run_all.ps1").read_bytes().startswith(b"\xef\xbb\xbf"))

    def test_workbench_doc_boundary_cases(self):
        self.assertIsNone(workbench_doc._extract_util_metric("| SomethingElse | 5 |", ("Slice LUTs",)))
        with TemporaryDirectory() as tmp:
            mod = Path(tmp) / "pkg_mod"
            (mod / "synth/reports").mkdir(parents=True)
            (mod / ".fpga-workbench.json").write_text('{"kind":"module","top":"pkg_mod","is_package":true,"part":"xc7a100tfgg484-2"}', encoding="utf-8")
            (mod / "rtl").mkdir()
            (mod / "rtl/pkg_mod.sv").write_text("package pkg_mod;\nendpackage\n", encoding="utf-8")
            (mod / "synth/reports/utilization.rpt").write_text("| Slice LUTs* | 275 | 0 | 0 | 63400 | 0.43 |\n", encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(CLI), "doc", "update-synth", str(mod)], check=True)
            synth_md = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", synth_md)
            self.assertIn("`275 / - / - / - / -`", synth_md)
            # _parse_synth_snapshot must not raise IndexError on single-token value
            (mod / "synth/synth.md").write_text("- **结论**：PASS ｜ **工具**：Vivado\n| 资源 | LUT / FF | 100 |\n| 时序 | WNS | 1.0 |\n", encoding="utf-8")
            st, metric, _ = workbench_doc._parse_synth_snapshot(mod / "synth/synth.md")
            self.assertEqual(st, "PASS")
            self.assertIn("100/-", metric)

    def test_round2_audit_fixes(self):
        # 1) --version & package.json includes rules/ at 0.2.0
        ver_out = subprocess.run(
            [sys.executable, "-B", str(CLI), "--version"],
            capture_output=True, text=True, encoding="utf-8", check=True,
        ).stdout
        self.assertIn("0.2.0", ver_out)
        pkg = json.loads((PLUGIN_ROOT / "package.json").read_text(encoding="utf-8"))
        self.assertIn("rules", pkg["files"])
        self.assertEqual(pkg["version"], "0.2.0")

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            # 2) .vh changes compute_rtl_sha256
            rtl_dir = root / "rtl"
            rtl_dir.mkdir()
            (rtl_dir / "defs.vh").write_text("`define W 8\n", encoding="utf-8")
            h1 = workbench_hygiene.compute_rtl_sha256(rtl_dir, short=True)
            (rtl_dir / "defs.vh").write_text("`define W 16\n", encoding="utf-8")
            h2 = workbench_hygiene.compute_rtl_sha256(rtl_dir, short=True)
            self.assertNotEqual(h1, h2)

            # 3) resolve_build_root rejects standalone module outside subsystem
            standalone = root / "alone_mod"
            standalone.mkdir()
            (standalone / ".fpga-workbench.json").write_text('{"kind":"module"}', encoding="utf-8")
            with self.assertRaises(ValueError):
                workbench_run.resolve_build_root(standalone)

            # 4) sync-lint without --check cannot emit PASS; fake PASS triggers doctor D2
            sub = root / "sub"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m1", "--clock", "i_clk=8"],
                check=True,
            )
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "board", "--subsystem", str(sub), "--name", "b_prj"],
                check=True,
            )
            self.assertTrue((sub / "b_prj/prj/run_board_synth.tcl").is_file())

            m1 = sub / "m1"
            (m1 / "verif/verif.md").write_text(
                "# m1 — 验证与覆盖率报告\n\n- **结论**：PASS ｜ **日期**：2026-12-09 ｜ **工具**：QuestaSim\n\n"
                "## 1. 复现命令\n\n## 2. 仿真结果\n\n## 3. 覆盖率汇总\n\n## 4. 关键验证场景\n\n## 5. 验证边界与未覆盖项\n",
                encoding="utf-8",
            )
            (m1 / "synth/synth.md").write_text(
                "# m1 — OOC 综合与时序报告\n\n- **结论**：PASS ｜ **日期**：2026-12-09 ｜ **工具**：Vivado\n"
                "- **器件**：`未声明` ｜ **顶层**：`m1` ｜ **时钟约束**：`i_clk` (8 ns)\n\n"
                "## 1. 复现命令\n\n## 2. 资源与时序汇总\n\n| 类别 | 指标 | 实测值 | 原始报告 |\n| --- | --- | --- | --- |\n"
                "| 资源 | LUT | `10 / 5` | - |\n| 时序 | WNS | `1.0` | - |\n\n## 3. CDC 与告警说明\n\n## 4. 阶段限制\n",
                encoding="utf-8",
            )
            subprocess.run([sys.executable, "-B", str(CLI), "doc", "sync-lint", str(m1)], check=True)
            lint_txt = (m1 / "spec/lint.md").read_text(encoding="utf-8")
            self.assertIn("**总结论**：PARTIAL", lint_txt)

            # Force fake PASS in lint.md + break OOC/XDC + drift board hash -> doctor must catch D2, D4, D5, D6
            (m1 / "spec/lint.md").write_text(lint_txt.replace("**总结论**：PARTIAL", "**总结论**：PASS"), encoding="utf-8")
            (m1 / "synth/run_synth.tcl").write_text("synth_design -part xc7a100tfgg484-2 -top m1\n", encoding="utf-8")
            (m1 / "synth/m1.xdc").write_text(
                "# comment mentioning LOC/IOSTANDARD must be ignored\n"
                "create_clock -period 20 -name i_clk [get_ports {i_clk}]\n"
                "set_property PACKAGE_PIN R4 [get_ports i_clk]\n",
                encoding="utf-8",
            )
            (sub / "b_prj/rtl/b_top.sv").write_text("module b_top; endmodule\n", encoding="utf-8")
            (sub / "b_prj/verif/verif.md").write_text(
                "# b_prj — 板级联合验证报告\n\n- **结论**：PASS ｜ `rtl_sha256: deadbeef0000`\n\n"
                "## 1. 复现命令\n\n## 2. 仿真结果\n\n## 3. 覆盖率汇总\n\n## 4. 关键验证场景\n\n## 5. 验证边界与未覆盖项\n",
                encoding="utf-8",
            )
            doc_res = subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(sub), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            )
            issues = json.loads(doc_res.stdout)["issues"]
            msgs = "\n".join(f"{i['code']}:{i['message']}" for i in issues)
            self.assertIn("D2:lint.md 总结论为 PASS", msgs)
            self.assertIn("D4:run_synth.tcl 缺少 synth_design -mode out_of_context", msgs)
            self.assertIn("D4:模块 XDC 只允许时钟约束", msgs)
            self.assertIn("D4:XDC 周期 20 与 manifest clocks['i_clk']=8 不一致", msgs)
            self.assertIn("D5:报告未声明目标器件", msgs)
            self.assertIn("D6:板级 RTL 已变更", msgs)

            # 5) WO-03/WO-04/WO-04b: habits R57 review -> lint.md 待确认/PARTIAL, fake PASS -> D2, doctor logs D7 INFO
            sub2 = root / "sub2"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub2)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub2), "--name", "m2", "--clock", "i_clk=8"],
                check=True,
            )
            m2 = sub2 / "m2"
            (m2 / "verif/verif.md").write_text(
                "# m2 — 验证与覆盖率报告\n\n- **结论**：PASS ｜ **日期**：2026-12-09 ｜ **工具**：QuestaSim\n\n"
                "## 1. 复现命令\n\n## 2. 仿真结果\n\n## 3. 覆盖率汇总\n\n## 4. 关键验证场景\n\n## 5. 验证边界与未覆盖项\n",
                encoding="utf-8",
            )
            (m2 / "synth/synth.md").write_text(
                "# m2 — OOC 综合与时序报告\n\n- **结论**：PASS ｜ **日期**：2026-12-09 ｜ **工具**：Vivado\n"
                "- **器件**：`xc7a100tfgg484-2` ｜ **顶层**：`m2` ｜ **时钟约束**：`i_clk` (8 ns)\n\n"
                "## 1. 复现命令\n\n## 2. 资源与时序汇总\n\n| 类别 | 指标 | 实测值 | 原始报告 |\n| --- | --- | --- | --- |\n"
                "| 资源 | LUT | `10 / 5` | - |\n| 时序 | WNS | `1.0` | - |\n\n## 3. CDC 与告警说明\n\n## 4. 阶段限制\n",
                encoding="utf-8",
            )
            m2_sv = (m2 / "rtl/m2.sv").read_text(encoding="utf-8")
            (m2 / "rtl/m2.sv").write_text(
                m2_sv.replace(
                    "// CFG: 数据位宽",
                    "// CFG: 时钟频率\n"
                    "                parameter   integer                                 CLK_FREQ_HZ =   125_000_000,\n\n"
                    "// CFG: 数据位宽",
                ),
                encoding="utf-8", newline="\n",
            )
            subprocess.run([sys.executable, "-B", str(CLI), "doc", "sync-lint", str(m2), "--check"], check=True)
            m2_lint = (m2 / "spec/lint.md").read_text(encoding="utf-8")
            self.assertIn("**总结论**：PARTIAL", m2_lint)
            self.assertIn("| RTL 习惯 (`habits`) | 待确认 |", m2_lint)

            doc2 = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(sub2), "--strict", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            self.assertTrue(doc2["passed"])
            self.assertGreaterEqual(doc2["infos"], 1)
            self.assertTrue(any(i["code"] == "D7" and i["severity"] == "INFO" and "habits:R57" in i["message"] for i in doc2["issues"]))

            # Hand-crafted PASS with 待确认 1 -> D2 ERROR
            (m2 / "spec/lint.md").write_text(m2_lint.replace("**总结论**：PARTIAL", "**总结论**：PASS"), encoding="utf-8")
            doc2_fake = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(sub2), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            self.assertFalse(doc2_fake["passed"])
            self.assertTrue(any(i["code"] == "D2" and "待确认项" in i["message"] for i in doc2_fake["issues"]))

            # WO-09: status --check reports habits.status == "pending" for review-only module
            st2 = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "status", str(sub2), "--check", "--json"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            ).stdout)
            self.assertEqual(st2["modules"][0]["habits"]["status"], "pending")

            # WO-10: prose containing "待确认 3 项" outside RTL table rows must NOT trigger D2
            clean_lint = (
                "# m2 — 质量快照\n\n"
                "- **总结论**：PASS ｜ **更新日期**：2026-12-09 ｜ `rtl_sha256: 000000000000`\n\n"
                "| 检查项 | 结论 | 关键指标 | 工具 | 证据 |\n"
                "| --- | --- | --- | --- | --- |\n"
                "| RTL 格式 (`core`) | PASS | 严重 0 / 待确认 0（1 文件） | fsk_wb | [rtl/](../rtl/) |\n"
                "| RTL 习惯 (`habits`) | PASS | 严重 0 / 待确认 0（1 文件） | fsk_wb | [rtl/](../rtl/) |\n\n"
                "## 4. 备注\n\n- 待确认 3 项服务端口响应时间\n"
            )
            (m2 / "spec/lint.md").write_text(clean_lint, encoding="utf-8")
            doc2_prose = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(sub2), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            self.assertFalse(any(i["code"] == "D2" for i in doc2_prose["issues"]), doc2_prose["issues"])

            # P1-2 & P2-7: single-module doctor strips Tcl inline '; # ...', parses quoted get_ports, and avoids './' prefix
            m3 = sub2 / "m3"
            m3_xdc = m3 / "synth/m3.xdc"
            # Reuse m2 skeleton layout quickly
            import shutil
            shutil.copytree(m2, m3)
            shutil.move(str(m3 / "synth/m2.xdc"), str(m3_xdc))
            m3_xdc.write_text(
                'create_clock -name i_clk -period 10.0 [get_ports "i_clk"] ; # no PACKAGE_PIN or LOC here\n',
                encoding="utf-8",
            )
            doc_m3 = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(m3), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            d4_m3 = [i for i in doc_m3["issues"] if i["code"] == "D4"]
            self.assertTrue(any("不一致" in i["message"] for i in d4_m3), d4_m3)
            self.assertFalse(any("PACKAGE_PIN" in i["message"] for i in d4_m3), d4_m3)
            self.assertFalse(any(i["path"].startswith("./") for i in doc_m3["issues"]), doc_m3["issues"])

            # WO-16: missing manifest.part + synth.md '未声明' must emit only 1 D5 ERROR (no duplicate WARN)
            m3_manifest = json.loads((m3 / ".fpga-workbench.json").read_text(encoding="utf-8"))
            m3_manifest.pop("part", None)
            (m3 / ".fpga-workbench.json").write_text(json.dumps(m3_manifest), encoding="utf-8")
            (m3 / "synth/synth.md").write_text(
                "# m3 — OOC 综合与时序报告\n\n- **结论**：PASS ｜ **日期**：2026-12-09 ｜ **工具**：Vivado\n"
                "- **器件**：`未声明` ｜ **顶层**：`m3` ｜ **时钟约束**：`i_clk` (8 ns)\n\n"
                "## 1. 复现命令\n\n## 2. 资源与时序汇总\n\n## 3. CDC 与告警说明\n\n## 4. 阶段限制\n",
                encoding="utf-8",
            )
            doc_m3_nopart = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(m3), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            d5_m3_nopart = [i for i in doc_m3_nopart["issues"] if i["code"] == "D5"]
            self.assertEqual(len(d5_m3_nopart), 1, d5_m3_nopart)
            self.assertEqual(d5_m3_nopart[0]["severity"], "ERROR")

    def test_clean_protects_source_dirs_and_allows_real_build(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_clean"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m1", "--clock", "i_clk=8"], check=True)
            m1 = sub / "m1"

            # Protected directories that MUST NOT be deleted
            keep_files = [
                m1 / "rtl/work/deep_sub.sv",
                m1 / "doc/work/notes.md",
                m1 / "work/precious.sv",
                m1 / "covstore/keep.sv",
                m1 / "covstore/legacy.vhd",
                m1 / ".xil/keep.md",
                m1 / "work/random.txt",  # no QuestaSim _info/.qdb markers
            ]
            for kf in keep_files:
                kf.parent.mkdir(parents=True, exist_ok=True)
                kf.write_text("keep\n", encoding="utf-8")

            # Legitimate build/EDA directories that MUST be deleted (even with deep IP README.md)
            clean_files = [
                sub / "build/m1/verif/summary.json",
                sub / "build/m1/vivado/ip.sv",
                sub / "build/c2d_top_prj/vivado/ip_core/README.md",
                m1 / "verif/work/_info",
                sub / ".format-tidy/cache.json",
            ]
            for cf in clean_files:
                cf.parent.mkdir(parents=True, exist_ok=True)
                cf.write_text("artifact\n", encoding="utf-8")

            dry = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "clean", str(sub), "--dry-run", "--json"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            ).stdout)
            skipped_paths = {item["path"] for item in dry["skipped"]}
            self.assertIn("m1/rtl/work", skipped_paths)
            self.assertIn("m1/work", skipped_paths)
            self.assertIn("m1/covstore", skipped_paths)
            self.assertIn("m1/.xil", skipped_paths)
            self.assertIn("build", dry["targets"])
            self.assertIn("m1/verif/work", dry["targets"])
            self.assertIn(".format-tidy", dry["targets"])

            apply_proc = subprocess.run(
                [sys.executable, "-B", str(CLI), "clean", str(sub), "--apply"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertIn("[跳过]", apply_proc.stdout)
            for kf in keep_files:
                self.assertTrue(kf.exists(), f"Protected file deleted: {kf}")
            for cf in clean_files:
                self.assertFalse(cf.exists(), f"Cleanable artifact survived: {cf}")

            # Top-level build/README.md (depth 0) must still protect build/
            top_doc = sub / "build/README.md"
            top_doc.parent.mkdir(parents=True, exist_ok=True)
            top_doc.write_text("manual doc\n", encoding="utf-8")
            apply_top = subprocess.run(
                [sys.executable, "-B", str(CLI), "clean", str(sub), "--apply"],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertIn("[跳过] build", apply_top.stdout)
            self.assertTrue(top_doc.exists())

    def test_update_verif_rejects_malformed_summary_json(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_json"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m1", "--clock", "i_clk=8"], check=True)
            m1 = sub / "m1"
            summary = sub / "build/m1/verif/summary.json"
            summary.parent.mkdir(parents=True, exist_ok=True)
            for bad in ("[]", "null", "{bad json", '{"benches": "not_a_list"}'):
                summary.write_text(bad, encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, "-B", str(CLI), "doc", "update-verif", str(m1)],
                    capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(proc.returncode, 2)
                self.assertIn("error:", proc.stderr)
                self.assertNotIn("Traceback", proc.stderr)
                self.assertNotIn("AttributeError", proc.stderr)

    def test_ooc_shift_left_audit_and_xdc_warnings(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_ooc"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m1", "--clock", "i_clk=5"],
                check=True,
            )
            m1 = sub / "m1"
            # New run_synth.tcl template includes isolated catch OOC audit reports without invalid -json on high_fanout
            tcl_txt = (m1 / "synth/run_synth.tcl").read_text(encoding="utf-8")
            self.assertIn("rda_logic_levels.json", tcl_txt)
            self.assertIn("high_fanout.rpt", tcl_txt)
            self.assertNotIn("report_high_fanout_nets -timing -load_types -max_nets 25 -json", tcl_txt)

            # Populate OOC reports + synthetic run_synth.log with URAM/BRAM/DSP degradation
            rep = m1 / "synth/reports"
            rep.mkdir(parents=True, exist_ok=True)
            (rep / "utilization.rpt").write_text(
                "| CLB LUTs* | 500 | 0 | 100000 |\n| CLB Registers | 600 | 0 | 200000 |\n"
                "| Register as Latch | 0 |\n| Block RAM Tile | 2 |\n| DSPs | 4 |\n",
                encoding="utf-8",
            )
            (rep / "timing_summary.rpt").write_text(
                "Design Timing Summary\n---------------------\n"
                "  0.500  0.000  0  500  0.050  0.000  0  500  1.500  0.000  0  100\n"
                "Logic Levels: 8\n",
                encoding="utf-8",
            )
            (rep / "rda_logic_levels.json").write_text('{"distribution": {"0-3": 100, "4-8": 20, "9-12": 0}}\n', encoding="utf-8")
            (rep / "control_sets.rpt").write_text("Number of unique control sets: 14\n", encoding="utf-8")
            (rep / "methodology.rpt").write_text(
                "| TIMING-14 | Critical Warning | LUT on clock tree | 1 |\n"
                "| SYNTH-6   | Warning          | BRAM no output reg | 2 |\n",
                encoding="utf-8",
            )
            log_dir = sub / "build/m1/synth"
            log_dir.mkdir(parents=True, exist_ok=True)
            (log_dir / "run_synth.log").write_text(
                "WARNING: [Synth 8-6057] Memory: \"u_buf\" merged into block (URAM288) with 0 pipeline\n"
                "INFO: [Synth 8-7052] The timing for the instance u_ram can be improved\n"
                "DSP: Preliminary Mapping Report\n"
                "| Module Name | Mapping | A Size | B Size | C Size | D Size | P Size | AREG | BREG | CREG | DREG | ADREG | MREG | PREG |\n"
                "| m1          | A*B     | 18     | 18     | -      | -      | 36     | 1    | 1    | -    | -    | -     | 0    | 1    |\n"
                "10 Infos, 2 Warnings, 0 Critical Warnings and 0 Errors encountered.\n",
                encoding="utf-8",
            )
            upd = subprocess.run(
                [sys.executable, "-B", str(CLI), "doc", "update-synth", str(m1)],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertIn("OOC 左移审计发现需核查项", upd.stderr)
            self.assertIn("[Synth 8-6057]", upd.stderr)
            self.assertIn("DSP48 映射 MREG=0 或 PREG=0", upd.stderr)
            synth_md = (m1 / "synth/synth.md").read_text(encoding="utf-8")
            # TIMING-14 is a blocking OOC violation -> synth.md verdict must be FAIL
            self.assertIn("**结论**：FAIL", synth_md)
            self.assertIn("OOC 左移审计", synth_md)
            self.assertIn("唯一控制集 14 个", synth_md)
            self.assertIn("`TIMING-14`×1", synth_md)

            # Removing blocking TIMING-14 while keeping advisory SYNTH-6 -> verdict returns to PASS
            (rep / "methodology.rpt").write_text("| SYNTH-6 | Warning | BRAM no output reg | 2 |\n", encoding="utf-8")
            subprocess.run([sys.executable, "-B", str(CLI), "doc", "update-synth", str(m1)], check=True, capture_output=True)
            synth_md_pass = (m1 / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", synth_md_pass)
            self.assertIn("`SYNTH-6`×2", synth_md_pass)

            # Doctor D4 XDC-02 & XDC-04 are now ERROR; plus verif anti-false-pass checks
            xdc = m1 / "synth/m1.xdc"
            xdc.write_text(
                "create_clock -period 5.0 -name i_clk [get_ports i_clk]\n"
                "set_clock_groups -asynchronous -group [get_clocks i_clk] -group [get_clocks i_clk_b]\n"
                "set_max_delay -datapath_only -from [get_cells a] -to [get_cells b] 5.0\n"
                "set_multicycle_path 2 -setup -from [get_cells c] -to [get_cells d]\n",
                encoding="utf-8",
            )
            bad_tb = m1 / "verif/tb_m1_cov.sv"
            bad_tb.write_bytes(
                b"\xef\xbb\xbfmodule tb_m1_cov;\n"
                b"covergroup cg; cp: coverpoint x { bins bad = default; } endgroup\n"
                b"initial @(posedge i_clk) i_vld = 1'b1;\n"
                b"endmodule\n"
            )
            doc_xdc = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(m1), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            d4_errs = [i["message"] for i in doc_xdc["issues"] if i["code"] == "D4" and i["severity"] == "ERROR"]
            d4_joined = "\n".join(d4_errs)
            self.assertIn("TIMING-24", d4_joined)
            self.assertIn("set_multicycle_path -setup", d4_joined)
            self.assertIn("UTF-8 BOM", d4_joined)
            self.assertIn("bins ... = default", d4_joined)
            self.assertIn("delta-cycle 竞争", d4_joined)

            # Adding matching -hold clears XDC errors, and fixing tb clears verif errors
            xdc.write_text(
                "create_clock -period 5.0 -name i_clk [get_ports i_clk]\n"
                "set_multicycle_path 2 -setup -from [get_cells c] -to [get_cells d]\n"
                "set_multicycle_path 1 -hold -from [get_cells c] -to [get_cells d]\n",
                encoding="utf-8",
            )
            bad_tb.write_text("module tb_m1_cov;\ninitial @(negedge i_clk) i_vld = 1'b1;\nendmodule\n", encoding="utf-8")
            doc_xdc_ok = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(m1), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            d4_ok_msgs = "\n".join(i["message"] for i in doc_xdc_ok["issues"] if i["code"] == "D4")
            self.assertNotIn("set_multicycle_path", d4_ok_msgs)
            self.assertNotIn("TIMING-24", d4_ok_msgs)
            self.assertNotIn("UTF-8 BOM", d4_ok_msgs)
            self.assertNotIn("bins ... = default", d4_ok_msgs)

    def test_synth_template_auto_detect_xpm_before_synth(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_xpm_tcl"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m_xpm", "--clock", "i_clk=10"],
                check=True,
            )
            tcl = (sub / "m_xpm/synth/run_synth.tcl").read_text(encoding="utf-8")
            self.assertIn("catch { auto_detect_xpm }", tcl)
            self.assertLess(tcl.index("read_verilog"), tcl.index("catch { auto_detect_xpm }"))
            self.assertLess(tcl.index("catch { auto_detect_xpm }"), tcl.index("read_xdc"))
            self.assertLess(tcl.index("catch { auto_detect_xpm }"), tcl.index("synth_design"))

    def test_update_synth_fails_on_xpm_missing_synth_8_439(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_xpm_doc"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m_xpm_miss", "--clock", "i_clk=10"],
                check=True,
            )
            mod = sub / "m_xpm_miss"
            rep = mod / "synth/reports"
            rep.mkdir(parents=True, exist_ok=True)
            (rep / "utilization.rpt").write_text(
                "| CLB LUTs* | 500 | 0 | 100000 |\n| CLB Registers | 600 | 0 | 200000 |\n"
                "| Register as Latch | 0 |\n| Block RAM Tile | 2 |\n| DSPs | 4 |\n",
                encoding="utf-8",
            )
            (rep / "timing_summary.rpt").write_text(
                "Design Timing Summary\n---------------------\n"
                "  0.500  0.000  0  500  0.050  0.000  0  500  1.500  0.000  0  100\n"
                "Logic Levels: 8\n",
                encoding="utf-8",
            )
            log_path = sub / "build/m_xpm_miss/synth/run_synth.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("ERROR: [Synth 8-439] module 'xpm_fifo_async' not found\n", encoding="utf-8")
            audit = workbench_doc.parse_ooc_audit_findings(rep, log_path)
            self.assertEqual(audit["xpm_missing_count"], 1)
            upd = subprocess.run(
                [sys.executable, "-B", str(CLI), "doc", "update-synth", str(mod)],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertIn("[Synth 8-439]", upd.stderr)
            synth_md = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", synth_md)
            self.assertIn("[Synth 8-439]", synth_md)

    def test_update_synth_fails_on_synth_log_errors_without_utilization_rpt(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_xpm_doc_nr"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m_xpm_nr", "--clock", "i_clk=10"],
                check=True,
            )
            mod = sub / "m_xpm_nr"
            log_path = sub / "build/m_xpm_nr/synth/run_synth.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text(
                "ERROR: [Synth 8-439] module 'xpm_fifo_async' not found\n"
                "1 Warnings, 0 Critical Warnings and 1 Errors encountered\n",
                encoding="utf-8",
            )
            upd = subprocess.run(
                [sys.executable, "-B", str(CLI), "doc", "update-synth", str(mod)],
                capture_output=True, text=True, encoding="utf-8", check=True,
            )
            self.assertIn("[Synth 8-439]", upd.stderr)
            synth_md = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", synth_md)
            self.assertIn("[Synth 8-439]", synth_md)

    def test_doctor_d4_ignores_xpm_macros_in_string_literals(self):
        inject = (
            "    localparam string S_DESC = \"xpm_fifo_async xpm_cdc_gray\";\n"
            "    localparam string S_ESC = \"say \\\"xpm_fifo_axis\\\"\";\n"
            "    // 注释中的 xpm_cdc_handshake 同样不应误报"
        )
        with TemporaryDirectory() as tmp:
            mod = self._make_xpm_clock_module(
                Path(tmp), "m_xpm_str", ["i_clk_a=10", "i_clk_b=8"], inject
            )
            doc = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(mod), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            d4_messages = "\n".join(i["message"] for i in doc["issues"] if i["code"] == "D4")
            self.assertNotIn("TIMING-24", d4_messages)
            self.assertNotIn("xpm_fifo_async", d4_messages)
            self.assertNotIn("xpm_fifo_axis", d4_messages)
            self.assertNotIn("xpm_cdc_gray", d4_messages)

    def _make_xpm_clock_module(self, tmp: Path, name: str, clocks: list[str], inject: str) -> Path:
        sub = tmp / f"sub_{name}"
        subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
        cmd = [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", name]
        for clk in clocks:
            cmd.extend(["--clock", clk])
        subprocess.run(cmd, check=True)
        mod = sub / name
        sv_path = mod / "rtl" / f"{name}.sv"
        sv_txt = sv_path.read_text(encoding="utf-8")
        self.assertIn("endmodule", sv_txt)
        sv_path.write_text(sv_txt.replace("endmodule", inject + "\nendmodule"), encoding="utf-8", newline="\n")
        clock_lines = [
            f"create_clock -period {clk.split('=')[1]}.0 -name {clk.split('=')[0]} [get_ports {clk.split('=')[0]}]"
            for clk in clocks
        ]
        clock_lines.append(
            "set_clock_groups -asynchronous "
            + " ".join(f"-group [get_clocks {clk.split('=')[0]}]" for clk in clocks)
        )
        (mod / "synth" / f"{name}.xdc").write_text("\n".join(clock_lines) + "\n", encoding="utf-8")
        return mod

    def test_doctor_d4_xpm_clock_groups_severity(self):
        xpm_inst = (
            "    xpm_fifo_async #(.FIFO_MEMORY_TYPE(\"block\")) u_xpm (\n"
            "        .wr_clk(i_clk_a),\n"
            "        .rd_clk(i_clk_b)\n"
            "    );"
        )
        with TemporaryDirectory() as tmp:
            mod2 = self._make_xpm_clock_module(Path(tmp), "m_xpm2", ["i_clk_a=10", "i_clk_b=8"], xpm_inst)
            doc2 = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(mod2), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            xpm2 = [i for i in doc2["issues"] if i["code"] == "D4" and "xpm_fifo_async" in i["message"]]
            self.assertTrue(xpm2, doc2["issues"])
            self.assertTrue(any(i["severity"] == "ERROR" and "TIMING-24" in i["message"] for i in xpm2), xpm2)
            self.assertTrue(any("set_false_path" in i["message"] for i in xpm2), xpm2)
        with TemporaryDirectory() as tmp:
            xpm_inst3 = (
                "    xpm_fifo_async #(.FIFO_MEMORY_TYPE(\"block\")) u_xpm (\n"
                "        .wr_clk(i_clk_a),\n"
                "        .rd_clk(i_clk_b)\n"
                "    );"
            )
            mod3 = self._make_xpm_clock_module(Path(tmp), "m_xpm3", ["i_clk_a=10", "i_clk_b=8", "i_clk_c=6"], xpm_inst3)
            doc3 = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(mod3), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            xpm3 = [i for i in doc3["issues"] if i["code"] == "D4" and "xpm_fifo_async" in i["message"]]
            self.assertTrue(xpm3, doc3["issues"])
            self.assertTrue(all(i["severity"] == "WARN" for i in xpm3), xpm3)
            self.assertFalse(any(i["severity"] == "ERROR" and "TIMING-24" in i["message"] for i in xpm3), xpm3)
        with TemporaryDirectory() as tmp:
            mod_c = self._make_xpm_clock_module(
                Path(tmp), "m_xpmc", ["i_clk_a=10", "i_clk_b=8"], "    // 仅在注释中提及 xpm_fifo_async 不应误报"
            )
            doc_c = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(mod_c), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            d4_c = [i for i in doc_c["issues"] if i["code"] == "D4"]
            self.assertFalse(any("TIMING-24" in i["message"] or "xpm_fifo_async" in i["message"] for i in d4_c), d4_c)

    def test_doctor_d4_xpm_scan_skips_arch_and_tb_probe_files(self):
        with TemporaryDirectory() as tmp:
            mod = self._make_xpm_clock_module(
                Path(tmp), "m_xpm_scope", ["i_clk_a=10", "i_clk_b=8"], ""
            )
            arch_dir = mod / "rtl/arch"
            arch_dir.mkdir(parents=True, exist_ok=True)
            (arch_dir / "alt.sv").write_text(
                "module alt(input logic i_clk_a, input logic i_clk_b);\n"
                "    xpm_fifo_async #(.FIFO_MEMORY_TYPE(\"block\")) u_xpm (\n"
                "        .wr_clk(i_clk_a), .rd_clk(i_clk_b)\n"
                "    );\n"
                "endmodule\n",
                encoding="utf-8",
            )
            (mod / "rtl/tb_xpm_probe.sv").write_text(
                "module tb_xpm_probe;\n"
                "    xpm_fifo_async u_xpm (.wr_clk(1'b0), .rd_clk(1'b0));\n"
                "endmodule\n",
                encoding="utf-8",
            )
            (mod / "rtl/vcd_probe.sv").write_text(
                "module vcd_probe;\n"
                "    xpm_cdc_gray u_xpm (.src_clk(1'b0), .dest_clk(1'b0));\n"
                "endmodule\n",
                encoding="utf-8",
            )
            doc = json.loads(subprocess.run(
                [sys.executable, "-B", str(CLI), "doctor", str(mod), "--skip-core", "--json"],
                capture_output=True, text=True, encoding="utf-8",
            ).stdout)
            d4_msgs = [i["message"] for i in doc["issues"] if i["code"] == "D4"]
            self.assertFalse(
                any("TIMING-24" in msg or "xpm_fifo_async" in msg or "xpm_cdc_gray" in msg for msg in d4_msgs),
                d4_msgs,
            )

    def test_update_synth_fails_on_raw_error_line_without_summary_line(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_raw_err"
            subprocess.run([sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)], check=True)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub), "--name", "m_raw_err", "--clock", "i_clk=10"],
                check=True,
            )
            mod = sub / "m_raw_err"
            log_path = sub / "build/m_raw_err/synth/run_synth.log"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            log_path.write_text("ERROR: [Synth 8-439] module 'foo_missing' not found\n", encoding="utf-8")
            audit = workbench_doc.parse_ooc_audit_findings(mod / "synth/reports", log_path)
            self.assertTrue(audit["has_raw_error_line"])
            subprocess.run(
                [sys.executable, "-B", str(CLI), "doc", "update-synth", str(mod)],
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            synth_md = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", synth_md)
            self.assertIn("ERROR:", synth_md)

            # Even when stale passing reports exist, a fresh raw ERROR: log must force FAIL.
            reports = mod / "synth/reports"
            reports.mkdir(parents=True, exist_ok=True)
            (reports / "utilization.rpt").write_text(
                "| Slice LUTs* | 12 | 0 | 0 | 63400 | 0.02 |\n", encoding="utf-8",
            )
            (reports / "timing_summary.rpt").write_text(
                "Design Timing Summary\n"
                "---------------------\n"
                "  1.200   0.000   0   10   0.100   0.000   0   10   1.000   0.000   0   10\n",
                encoding="utf-8",
            )
            subprocess.run(
                [sys.executable, "-B", str(CLI), "doc", "update-synth", str(mod)],
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            synth_md_stale = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：FAIL", synth_md_stale)
            self.assertIn("ERROR:", synth_md_stale)

            # When synth_design completed with 0 Errors encountered, a caught optional report ERROR:
            # after synth_design must NOT falsely flip a passing OOC synthesis to FAIL.
            log_path.write_text(
                "0 Infos, 1 Warnings, 0 Critical Warnings and 0 Errors encountered.\n"
                "synth_design completed successfully\n"
                "ERROR: [Common 17-170] Unknown option '-json', please type 'report_design_analysis -help'\n",
                encoding="utf-8",
            )
            subprocess.run(
                [sys.executable, "-B", str(CLI), "doc", "update-synth", str(mod)],
                check=True, capture_output=True, text=True, encoding="utf-8",
            )
            synth_md_caught = (mod / "synth/synth.md").read_text(encoding="utf-8")
            self.assertIn("**结论**：PASS", synth_md_caught)


    def test_update_verif_anti_false_pass_and_run_do_coverage_flags(self):
        with TemporaryDirectory() as tmp:
            sub = Path(tmp) / "sub_verif_gate"
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "subsystem", "--subsystem", str(sub)],
                check=True,
            )
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "module", "--subsystem", str(sub),
                 "--name", "m1", "--clock", "i_clk=8"],
                check=True,
            )
            m1 = sub / "m1"
            summary = sub / "build/m1/verif/summary.json"
            summary.parent.mkdir(parents=True, exist_ok=True)

            def update(payload):
                summary.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                proc = subprocess.run(
                    [sys.executable, "-B", str(CLI), "doc", "update-verif", str(m1)],
                    capture_output=True, text=True, encoding="utf-8",
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                return (m1 / "verif/verif.md").read_text(encoding="utf-8")

            # 缺少 status：无 bench 记未运行，有 bench 记 FAIL，绝不默认 PASS
            self.assertIn("**结论**：未运行", update({"benches": []}))
            self.assertIn(
                "**结论**：FAIL",
                update({"benches": [{"name": "tb_m1", "status": "PASS", "checks": "10", "errors": "0", "warnings": "0"}]}),
            )
            # 显式 PASS 但 benches 为空 / bench 非 PASS / bench errors > 0 均覆盖为 FAIL
            self.assertIn("**结论**：FAIL", update({"status": "PASS", "benches": []}))
            self.assertIn(
                "**结论**：FAIL",
                update({"status": "PASS", "benches": [
                    {"name": "tb_m1", "status": "FAIL", "checks": "10", "errors": "0", "warnings": "0"},
                ]}),
            )
            self.assertIn(
                "**结论**：FAIL",
                update({"status": "PASS", "benches": [
                    {"name": "tb_m1", "status": "PASS", "checks": "10", "errors": 3, "warnings": 0},
                ]}),
            )
            self.assertIn(
                "**结论**：PASS",
                update({"status": "PASS", "benches": [
                    {"name": "tb_m1", "status": "PASS", "checks": "10", "errors": 0, "warnings": 0},
                ]}),
            )
            for bad_errors in ("3 errors", None, -1, {"count": 1}, "3", 1.5):
                with self.subTest(errors=bad_errors):
                    self.assertIn(
                        "**结论**：FAIL",
                        update({"status": "PASS", "benches": [
                            {"name": "tb_m1", "status": "PASS", "checks": "10",
                             "errors": bad_errors, "warnings": 0},
                        ]}),
                    )

            module_run_do = (m1 / "verif/run.do").read_text(encoding="utf-8")
            self.assertIn("-cover sbceft", module_run_do)
            self.assertIn("coverage report -cvg -details -output", module_run_do)
            self.assertNotIn("coverage report -cvg -details -file", module_run_do)
            subprocess.run(
                [sys.executable, "-B", str(CLI), "new", "--kind", "board", "--subsystem", str(sub),
                 "--name", "b_prj"],
                check=True,
            )
            board_run_do = (sub / "b_prj/verif/run.do").read_text(encoding="utf-8")
            self.assertIn("-cover sbceft", board_run_do)


if __name__ == "__main__":
    unittest.main()
