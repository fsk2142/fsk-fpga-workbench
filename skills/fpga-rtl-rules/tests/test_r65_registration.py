import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest


CHECKER = (Path(__file__).resolve().parents[1] / "tools/format_tidy/fpga_rtl_format_check"
           / "fpga_rtl_format_check_all.py")
GUARD = "sample_needs_positive_width"
RTL = f"""// Author : FSK
module sample;
    if (WIDTH < 1) begin : gen_bad_width
        {GUARD} u_bad_width ();
    end
endmodule
"""


class GuardRegistration(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.module = "network/sample"
        self.rtl = self.write(f"{self.module}/rtl/xilinx7/sample.sv", RTL)

    def write(self, name, content):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
        return path

    def marker(self, spec, module=None, kind="module"):
        return self.write(f"{module or self.module}/.fpga-workbench.json",
                          json.dumps({"kind": kind, "spec": spec}))

    def check(self, *options):
        result = subprocess.run(
            [sys.executable, "-X", "utf8", "-B", str(CHECKER), "--json", "--rule", "R65",
             "--root", str(self.root), str(self.rtl), *options],
            capture_output=True, text=True, encoding="utf-8",
        )
        self.assertTrue(result.stdout, result.stderr)
        record, = json.loads(result.stdout)["files"]
        rule, = record["rules"]
        status = [f["status"] for f in rule["findings"]]
        self.assertEqual(result.returncode, 2 if status else 0, result.stdout)
        return status, record

    def test_nested_rtl_uses_the_nearest_markers_spec_and_complete_identifier(self):
        self.marker("spec/spec.md", module="network")
        self.write(f"network/spec/spec.md", f"`{GUARD}`\n")
        self.marker("docs/guard-spec.md")
        self.write(f"{self.module}/docs/guard-spec.md", f"`{GUARD}_extension`\n")
        self.write(f"network/neighbor/spec/spec.md", f"`{GUARD}`\n")
        self.assertEqual(self.check()[0], ["review"])
        self.write(f"{self.module}/docs/guard-spec.md", f"Invalid width activates `{GUARD}`.\n")
        self.assertEqual(self.check()[0], [])

    def test_marker_and_spec_contents_invalidate_cached_results(self):
        self.marker("docs/one.md")
        self.write(f"{self.module}/docs/one.md", f"`{GUARD}`\n")
        self.write(f"{self.module}/docs/two.md", "No registration.\n")
        self.assertEqual(self.check("--cache")[0], [])
        self.assertTrue(self.check("--cache")[1]["cached"])
        self.marker("docs/two.md")
        status, record = self.check("--cache")
        self.assertEqual(status, ["review"])
        self.assertFalse(record.get("cached"))
        self.write(f"{self.module}/docs/two.md", f"`{GUARD}`\n")
        self.assertEqual(self.check("--cache")[0], [])

    def test_invalid_inner_marker_cannot_credit_a_parent_or_external_spec(self):
        self.marker("spec/spec.md", module="network")
        self.write(f"network/spec/spec.md", f"`{GUARD}`\n")
        for content in ("{broken", '{"kind":"module"}',
                        '{"kind":"module","spec":"../spec/spec.md"}',
                        '{"kind":"module","spec":"missing.md"}'):
            with self.subTest(content=content):
                self.write(f"{self.module}/.fpga-workbench.json", content)
                status, record = self.check()
                self.assertEqual(status, ["unresolved"])
                self.assertIn(".fpga-workbench.json", record["rules"][0]["findings"][0]["reason"])

    def test_project_marker_retains_legacy_module_specs_and_coverage(self):
        self.marker("doc/spec.md", module="network", kind="project")
        self.write(f"network/doc/spec.md", f"`{GUARD}`\n")
        self.assertEqual(self.check()[0], ["review"])
        default_spec = self.write(f"{self.module}/spec/guard.md", f"`{GUARD}`\n")
        self.assertEqual(self.check()[0], [])
        default_spec.unlink()
        self.write(f"{self.module}/verif/coverage.md", f"`{GUARD}`\n")
        self.assertEqual(self.check()[0], [])


if __name__ == "__main__":
    unittest.main()
