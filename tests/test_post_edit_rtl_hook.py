import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest
import uuid


PLUGIN = Path(__file__).resolve().parents[1]
OWNER = b"// Author : FSK\n"
SERIOUS = OWNER + b"module bad;  \nendmodule\n"


class PostEditHookTest(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        scratch = Path(temporary.name).resolve()
        self.workspace = scratch / "mounted workspace"
        self.workspace.mkdir()
        self.conversation = str(uuid.uuid4())
        self.artifacts = scratch / "brain" / self.conversation
        self.artifacts.mkdir(parents=True)
        self.transcript = self.artifacts / ".system_generated/logs/transcript.jsonl"
        self.config = json.loads((PLUGIN / "hooks.json").read_text(encoding="utf-8"))
        self.group = self.config["fsk-rtl-post-edit"]
        self.handler = self.group["PostToolUse"][0]

    def write(self, relative_path, contents=SERIOUS):
        path = self.workspace / relative_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(contents)
        return path

    def invocation(self, **metadata):
        return {
            "conversationId": self.conversation,
            "workspacePaths": [str(self.workspace)],
            "artifactDirectoryPath": str(self.artifacts),
            "transcriptPath": str(self.transcript),
            **metadata,
        }

    def event(self, path, tool="write_to_file", **metadata):
        return self.invocation(
            stepIdx=2,
            toolCall={"name": tool, "args": {"TargetFile": str(path)}},
            **metadata,
        )

    def run_hook(self, payload, invocation=False, env=None):
        command = self.group["PreInvocation"][0] if invocation else self.handler["hooks"][0]
        completed = subprocess.run(
            command["command"],
            shell=True,
            cwd=PLUGIN,
            env=env,
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=15,
        )
        self.assertEqual(completed.returncode, 0, completed.stderr)
        return json.loads(completed.stdout), completed.stderr

    def interpreter_env(self, suffix, available=None, broken=None):
        directory = self.workspace.parent / suffix
        directory.mkdir()
        if os.name == "nt":
            if available:
                (directory / f"{available}.cmd").write_text(f'@"{sys.executable}" %*\n', encoding="utf-8")
            if broken:
                (directory / f"{broken}.cmd").write_text(
                    "@echo off\nset /p ignored=\necho broken interpreter 1>&2\nexit /b 1\n", encoding="utf-8")
        else:
            if available:
                (directory / available).symlink_to(sys.executable)
            if broken:
                stub = directory / broken
                stub.write_text("#!/bin/sh\nIFS= read -r ignored\nprintf 'broken interpreter\\n' >&2\nexit 1\n",
                                encoding="utf-8")
                stub.chmod(0o755)
        return {**os.environ, "PATH": str(directory)}

    def assert_feedback_through(self, env):
        source = self.write("module_a/rtl/bad.v")
        self.assertEqual(self.run_hook(self.event(source), env=env), ({}, ""))
        payload, stderr = self.run_hook(self.invocation(), invocation=True, env=env)
        message = payload["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("module_a/rtl/bad.v", message)
        self.assertEqual(stderr, "")

    def test_python3_only_accepts_the_full_hook_payload(self):
        self.assert_feedback_through(self.interpreter_env("python3-only", available="python3"))

    def test_bad_preferred_interpreter_cannot_consume_payload_or_leak_stderr(self):
        preferred, fallback = ("python", "python3") if os.name == "nt" else ("python3", "python")
        self.assert_feedback_through(self.interpreter_env("bad-first", available=fallback, broken=preferred))

    def test_no_interpreter_returns_an_empty_response(self):
        source = self.write("module_a/rtl/bad.v")
        self.assertEqual(self.run_hook(self.event(source), env=self.interpreter_env("no-python")), ({}, ""))

    def test_documented_edit_tools_and_timeout(self):
        for name in ("write_to_file", "replace_file_content", "multi_replace_file_content"):
            self.assertIsNotNone(re.fullmatch(self.handler["matcher"], name))
        for name in ("apply_patch", "run_command", "view_file", "mcp_write_to_file"):
            self.assertIsNone(re.fullmatch(self.handler["matcher"], name))
        self.assertEqual(self.handler["hooks"][0]["timeout"], 25)

    def test_serious_diagnostics_include_workspace_relative_file_and_line(self):
        path = self.write("mod x/rtl/bad.v")
        before = list(self.workspace.rglob("*"))
        payload = self.event(path, "multi_replace_file_content", error="")
        self.assertEqual(self.run_hook(payload), ({}, ""))
        self.assertEqual(self.run_hook({**payload, "stepIdx": 3}), ({}, ""))
        self.assertEqual(
            self.run_hook(self.invocation(conversationId=str(uuid.uuid4())), invocation=True),
            ({}, ""),
        )
        feedback, stderr = self.run_hook(self.invocation(), invocation=True)
        message = feedback["injectSteps"][0]["systemMessage"]["systemMessage"]
        problems = json.loads(message.split("\n", 1)[1])["diagnostics"]
        self.assertTrue(any(
            item["path"] == "mod x/rtl/bad.v" and item["line"] == 2 and item["reason"]
            for item in problems
        ), problems)
        self.assertEqual(len(problems), len({json.dumps(item, sort_keys=True) for item in problems}))
        self.assertEqual(stderr, "")
        self.assertEqual(self.run_hook(self.invocation(), invocation=True), ({}, ""))
        self.assertEqual(path.read_bytes(), SERIOUS)
        self.assertEqual(list(self.workspace.rglob("*")), before)

    def test_clean_and_excluded_edits_are_silent(self):
        # The bundled template conforms to the core profile.
        clean_template = PLUGIN / "skills/fpga-rtl-rules/assets/templates/rtl_register_template.sv"
        good = self.write("mod/rtl/rtl_register_template.sv", clean_template.read_bytes())
        path = self.write("mod/rtl/bad.sv")
        outside = self.workspace.parent / "outside/rtl/bad.sv"
        outside.parent.mkdir(parents=True)
        outside.write_bytes(SERIOUS)
        events = [
            self.event("mod/rtl/rtl_register_template.sv", "replace_file_content"),
            self.event(good),
            self.event(path, error="tool edit failed"),
            self.event(path, "run_command"),
            self.event(path, workspacePaths=[]),
            self.event(path, workspacePaths=["."]),
            self.event(outside),
            self.event("mod/rtl/../../../outside/rtl/bad.sv"),
            self.event(self.write("mod/rtl/unowned.sv", b"module demo;\n" + SERIOUS)),
            self.event(self.write("mod/rtl/duplicate.sv", OWNER + SERIOUS)),
            self.event(self.write("mod/spec/bad.sv")),
            self.event(self.write("mod/rtl/bad.svh")),
            self.event(self.write("mod/rtl/vendor/bad.sv")),
            self.event(self.write("generated/rtl/bad.sv")),
            self.event(self.write("ip/rtl/bad.sv")),
            self.event(self.write("mod/rtl/tb_bad.sv")),
            self.event(self.write("mod/rtl/bad_probe.sv")),
            self.event(self.write("demo_top_prj/rtl/demo_slave.sv", b"module demo_slave;\nendmodule\n")),
        ]
        artifact = self.event(path)
        artifact["toolCall"]["args"]["IsArtifact"] = True
        events.append(artifact)
        for event in events:
            with self.subTest(event=event):
                self.assertEqual(self.run_hook(event), ({}, ""))
        self.assertEqual(list(self.artifacts.iterdir()), [])

    def test_board_fsk_rtl_and_habits_v26_are_reported(self):
        board_bad = self.write("demo_top_prj/rtl/bad.sv")
        self.assertEqual(self.run_hook(self.event(board_bad)), ({}, ""))
        feedback, stderr = self.run_hook(self.invocation(), invocation=True)
        self.assertEqual(stderr, "")
        message = feedback["injectSteps"][0]["systemMessage"]["systemMessage"]
        problems = json.loads(message.split("\n", 1)[1])["diagnostics"]
        self.assertTrue(any(item["path"] == "demo_top_prj/rtl/bad.sv" for item in problems), problems)

        clean_template = (PLUGIN / "skills/fpga-rtl-rules/assets/templates/rtl_register_template.sv").read_text(encoding="utf-8")
        todo_rtl = self.write("mod/rtl/todo_check.sv", clean_template.replace("// DATA: 输入使能、数据与输出端口", "// TODO: 待清理", 1).encode("utf-8"))
        self.assertEqual(self.run_hook(self.event(todo_rtl)), ({}, ""))
        feedback2, _ = self.run_hook(self.invocation(), invocation=True)
        problems2 = json.loads(feedback2["injectSteps"][0]["systemMessage"]["systemMessage"].split("\n", 1)[1])["diagnostics"]
        self.assertTrue(any(item["rule"] == "V26a" and item["path"] == "mod/rtl/todo_check.sv" for item in problems2), problems2)

    def test_report_falls_back_to_stderr_without_scoped_artifact_directory(self):
        path = self.write("mod/rtl/bad.sv")
        for metadata in (
            {"artifactDirectoryPath": ""},
            {"conversationId": "../outside"},
            {"artifactDirectoryPath": str(self.artifacts.parent / "missing" / ".." / self.conversation)},
            {"transcriptPath": str(self.workspace / "transcript.jsonl")},
            {"artifactDirectoryPath": str(self.write(f"{self.conversation}/marker").parent),
             "transcriptPath": ""},
        ):
            with self.subTest(metadata=metadata):
                output, stderr = self.run_hook(self.event(path, **metadata))
                self.assertEqual(output, {})
                self.assertTrue(json.loads(stderr)["diagnostics"])
        self.assertEqual(list(self.artifacts.iterdir()), [])
        self.assertEqual(len(list((self.workspace / self.conversation).iterdir())), 1)

    def test_board_fsk_rtl_and_habits_v26_are_reported(self):
        board_bad = self.write("demo_top_prj/rtl/bad.sv")
        self.assertEqual(self.run_hook(self.event(board_bad)), ({}, ""))
        feedback, stderr = self.run_hook(self.invocation(), invocation=True)
        self.assertEqual(stderr, "")
        message = feedback["injectSteps"][0]["systemMessage"]["systemMessage"]
        problems = json.loads(message.split("\n", 1)[1])["diagnostics"]
        self.assertTrue(any(item["path"] == "demo_top_prj/rtl/bad.sv" for item in problems), problems)

        clean_template = (PLUGIN / "skills/fpga-rtl-rules/assets/templates/rtl_register_template.sv").read_text(encoding="utf-8")
        todo_rtl = self.write("mod/rtl/todo_check.sv", clean_template.replace("// DATA: 输入使能、数据与输出端口", "// TODO: 待清理", 1).encode("utf-8"))
        self.assertEqual(self.run_hook(self.event(todo_rtl)), ({}, ""))
        feedback2, _ = self.run_hook(self.invocation(), invocation=True)
        problems2 = json.loads(feedback2["injectSteps"][0]["systemMessage"]["systemMessage"].split("\n", 1)[1])["diagnostics"]
        self.assertTrue(any(item["rule"] == "V26a" and item["path"] == "mod/rtl/todo_check.sv" for item in problems2), problems2)

    def link_directory(self, linked, target):
        if os.name == "nt":
            completed = subprocess.run(
                ["cmd", "/d", "/c", "mklink", "/j", str(linked), str(target)],
                capture_output=True,
                timeout=5,
            )
            if completed.returncode:
                self.skipTest("Windows directory junctions are unavailable")
            self.addCleanup(linked.rmdir)
        else:
            linked.symlink_to(target, target_is_directory=True)

    def test_link_to_unmounted_directory_is_ignored(self):
        outside = self.workspace.parent / "outside/rtl"
        outside.mkdir(parents=True)
        (outside / "bad.sv").write_bytes(SERIOUS)
        linked = self.workspace / "rtl"
        self.link_directory(linked, outside)
        self.assertEqual(self.run_hook(self.event(linked / "bad.sv")), ({}, ""))

    def test_spool_link_cannot_write_into_workspace(self):
        source = self.write("mod/rtl/bad.sv")
        linked = self.artifacts / ".fsk-fpga-workbench-rtl"
        self.link_directory(linked, self.workspace)
        before = list(self.workspace.rglob("*"))
        output, stderr = self.run_hook(self.event(source))
        self.assertEqual(output, {})
        self.assertTrue(json.loads(stderr)["diagnostics"])
        self.assertEqual(self.run_hook(self.invocation(), invocation=True), ({}, ""))
        self.assertEqual(list(self.workspace.rglob("*")), before)

    def test_hook_folds_auto_tidy_rules_and_prioritizes_hw_critical(self):
        clean_template = (
            PLUGIN / "skills/fpga-rtl-rules/assets/templates/rtl_register_template.sv"
        ).read_text(encoding="utf-8")
        # Introduce 1 HW_CRITICAL error (R16 blocking '=' in always_ff) + multiple auto-tidyable format errors (V16b/R08)
        mixed = clean_template.replace(
            "        data_d <= i_data;",
            "        data_d = i_data;   ",
            1,
        ).replace(
            "assign o_data   =   data_d;",
            "assign o_data=data_d;   ",
            1,
        )
        target = self.write("mod/rtl/mixed_fold.sv", mixed.encode("utf-8"))
        self.assertEqual(self.run_hook(self.event(target)), ({}, ""))
        feedback, stderr = self.run_hook(self.invocation(), invocation=True)
        self.assertEqual(stderr, "")
        problems = json.loads(
            feedback["injectSteps"][0]["systemMessage"]["systemMessage"].split("\n", 1)[1]
        )["diagnostics"]
        rules = [item["rule"] for item in problems]
        self.assertIn("R16", rules, problems)
        self.assertIn("TIDY", rules, problems)
        self.assertNotIn("V16b", rules, problems)
        self.assertNotIn("R08", rules, problems)
        self.assertLess(rules.index("R16"), rules.index("TIDY"), problems)
        self.assertEqual(rules.count("TIDY"), 1, problems)

    def test_hook_uses_mild_info_tone_when_only_tidy_items_remain(self):
        clean_template = (
            PLUGIN / "skills/fpga-rtl-rules/assets/templates/rtl_register_template.sv"
        ).read_text(encoding="utf-8")
        tidy_only = clean_template.replace("assign o_data   =   data_d;", "assign o_data=data_d;   ", 1)
        target = self.write("mod/rtl/tidy_only.sv", tidy_only.encode("utf-8"))
        self.assertEqual(self.run_hook(self.event(target)), ({}, ""))
        feedback, stderr = self.run_hook(self.invocation(), invocation=True)
        self.assertEqual(stderr, "")
        message = feedback["injectSteps"][0]["systemMessage"]["systemMessage"]
        self.assertIn("post-edit note (info)", message)
        self.assertNotIn("found serious violations", message)
        problems = json.loads(message.split("\n", 1)[1])["diagnostics"]
        self.assertEqual([item["rule"] for item in problems], ["TIDY"])


if __name__ == "__main__":
    unittest.main()
