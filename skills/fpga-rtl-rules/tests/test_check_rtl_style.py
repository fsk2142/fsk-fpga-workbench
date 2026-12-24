import importlib.util
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / 'scripts/check_rtl_style.py'
GOOD = b'// Author : FSK\nmodule demo;\nendmodule\n'


class HygieneTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.checker = None
        if SCRIPT.is_file():
            spec = importlib.util.spec_from_file_location('check_rtl_style', SCRIPT)
            cls.checker = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cls.checker)

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)

    def check(self, raw=GOOD, name='demo.sv', excludes=()):
        self.assertIsNotNone(self.checker, 'Standalone checker has not been implemented')
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(raw)
        result = self.checker.check_file(path, excludes)
        self.assertEqual(path.read_bytes(), raw, 'Checker must never modify RTL')
        return result

    def test_clean_file_is_only_pass_for_covered_rules(self):
        r = self.check()
        self.assertEqual(r['status'], 'pass_checked_rules')
        self.assertEqual(set(r['checked_rules']), {'R01', 'R02', 'R61', 'V16a', 'V16b'})
        self.assertNotIn('V15', r['checked_rules'])

    def test_bom_does_not_hide_fsk_author(self):
        r = self.check(b'\xef\xbb\xbf' + GOOD)
        self.assertEqual(r['status'], 'fail')
        self.assertEqual({x['rule_id'] for x in r['findings']}, {'R61'})

    def test_invalid_utf8_after_eligible_header_is_reported(self):
        r = self.check(GOOD + b'// \xff\n')
        hit = next(x for x in r['findings'] if x['rule_id'] == 'R01')
        self.assertEqual(hit['byte_offset'], len(GOOD) + 3)
        self.assertNotEqual(r['status'], 'pass_checked_rules')

    def test_invalid_author_bytes_remain_unresolved(self):
        self.assertEqual(self.check(b'// Author : FS\xff\nmodule m;\n')['status'], 'unresolved')

    def test_crlf_and_cr_are_not_lf(self):
        for ending in [b'\r\n', b'\r']:
            with self.subTest(ending=ending):
                r = self.check(GOOD.replace(b'\n', ending))
                self.assertIn('R02', {x['rule_id'] for x in r['findings']})

    def test_missing_and_extra_final_newlines(self):
        for raw in [GOOD.rstrip(b'\n'), GOOD + b'\n', GOOD + b' \n']:
            with self.subTest(raw=raw):
                self.assertIn('R02', {x['rule_id'] for x in self.check(raw)['findings']})

    def test_tabs_and_trailing_spaces_have_locations(self):
        r = self.check(GOOD.replace(b'module demo;', b'\tmodule demo; '))
        hits = [x for x in r['findings'] if x['rule_id'] in {'V16a', 'V16b'}]
        self.assertEqual([x['rule_id'] for x in hits], ['V16a', 'V16b'])
        self.assertTrue(all(x['line'] == 2 for x in hits))
        self.assertEqual(hits[0]['column'], 1)

    def test_chinese_and_escaped_strings_are_not_encoding_errors(self):
        raw = '// Author : FSK\n// 中文功能说明\nmodule m;\nstring x = "\\\"// Author : ALICE";\nendmodule\n'.encode()
        self.assertEqual(self.check(raw)['status'], 'pass_checked_rules')

    def test_unsupported_rule_is_not_silently_claimed_as_checked(self):
        r = self.check(GOOD + ('// ' + '字' * 100 + '\n').encode())
        self.assertEqual(r['status'], 'pass_checked_rules')
        self.assertIn('V15', r['not_checked'])

    def test_literal_tabs_are_preserved(self):
        r = self.check(GOOD + b'string x = "a\tb";\n')
        self.assertEqual(r['status'], 'pass_checked_rules')

    def test_protected_block_comments_and_tool_comments_are_not_ordinary_layout(self):
        for body in [b'/* protected\tcontent */\n', b'// verilator lint_off\tWIDTH\n']:
            with self.subTest(body=body):
                self.assertEqual(self.check(GOOD + body)['status'], 'pass_checked_rules')

    def test_unclosed_literal_with_tab_is_not_claimed_as_checked(self):
        self.assertEqual(self.check(GOOD + b'string x = "a\tb\n')['status'], 'unresolved')

    def test_macro_tabs_are_preserved_and_trailing_continuation_is_unresolved(self):
        self.assertEqual(self.check(GOOD + b'`define X\t1\n')['status'], 'pass_checked_rules')
        r = self.check(GOOD + b'`define X 1\\  \n')
        self.assertEqual(r['status'], 'unresolved')
        self.assertTrue(any(x['status'] == 'unresolved' for x in r['findings']))

    def test_escaped_identifier_required_separator_is_preserved(self):
        self.assertEqual(self.check(GOOD + b'wire \\flag\t;\n')['status'], 'pass_checked_rules')
        self.assertEqual(self.check(GOOD + b'wire \\flag\t\n')['status'], 'unresolved')

    def test_ordinary_comment_tab_is_still_a_violation(self):
        self.assertEqual(self.check(GOOD + b'// ordinary\tcomment\n')['status'], 'fail')

    def test_protected_tab_does_not_hide_later_ordinary_tab(self):
        self.assertEqual(self.check(GOOD + b'string x = "a\tb";\t\n')['status'], 'fail')

    def test_chinese_location_distinguishes_codepoint_and_display_columns(self):
        r = self.check(GOOD + '// 中文 \n'.encode())
        hit = next(x for x in r['findings'] if x['rule_id'] == 'V16b')
        self.assertEqual(hit['column'], 6)
        self.assertEqual(hit['display_column'], 8)

    def test_author_gate_skips_alice_missing_multiauthor_and_duplicate(self):
        samples = [GOOD.replace(b'FSK', b'ALICE'), GOOD.replace(b'FSK', b'fsk'),
                   GOOD.replace(b'FSK', b'FSK, ALICE'), GOOD.split(b'\n', 1)[1],
                   b'// Author : FSK\n' + GOOD]
        for raw in samples:
            with self.subTest(raw=raw):
                self.assertEqual(self.check(raw)['status'], 'skipped')

    def test_author_in_body_or_string_does_not_create_eligibility(self):
        for raw in [b'module m;\n// Author : FSK\nendmodule\n',
                    b'"// Author : FSK"\nmodule m;\nendmodule\n',
                    b'`resetall\n// Author : FSK\nmodule m;\nendmodule\n']:
            with self.subTest(raw=raw):
                self.assertEqual(self.check(raw)['status'], 'skipped')

    def test_block_comment_author_and_closed_header_frame(self):
        for raw in [b'/*\n * Author : FSK\n */\nmodule m;\nendmodule\n',
                    b'// Author : FSK                         //\nmodule m;\nendmodule\n']:
            with self.subTest(raw=raw):
                self.assertEqual(self.check(raw)['status'], 'pass_checked_rules')

    def test_unterminated_header_is_unresolved(self):
        self.assertEqual(self.check(b'/* Author : FSK\nmodule m;\n')['status'], 'unresolved')

    def test_known_external_and_test_paths_are_skipped_even_with_fsk(self):
        for directory in ['vendor', 'generated', 'tb', 'backup']:
            with self.subTest(directory=directory):
                self.assertEqual(self.check(name=directory + '/demo.sv')['status'], 'skipped')

    def test_explicit_exclusion_and_extension(self):
        self.assertEqual(self.check(name='legacy/demo.sv', excludes=('*legacy/*',))['status'], 'skipped')
        self.assertEqual(self.check(name='demo.txt')['status'], 'skipped')

    def test_header_fragments_are_checked_without_inventing_modules(self):
        self.assertEqual(self.check(b'// Author : FSK\nlocalparam X = 1;\n', name='defs.svh')['status'], 'pass_checked_rules')

    def test_missing_or_directory_input_is_unresolved(self):
        self.assertIsNotNone(self.checker)
        self.assertEqual(self.checker.check_file(self.root / 'missing.sv')['status'], 'unresolved')
        self.assertEqual(self.checker.check_file(self.root)['status'], 'unresolved')

    def cli(self, *args):
        return subprocess.run([sys.executable, '-X', 'utf8', '-B', str(SCRIPT), *map(str, args)],
                              capture_output=True, text=True, encoding='utf-8')

    def test_cli_json_and_zero_exit_mean_only_checked_rules(self):
        path = self.root / 'demo.sv'
        path.write_bytes(GOOD)
        p = self.cli('--json', path, path)
        self.assertEqual(p.returncode, 0, p.stderr)
        r = json.loads(p.stdout)
        self.assertEqual(r['status'], 'pass_checked_rules')
        self.assertEqual(len(r['files']), 1)
        self.assertEqual(r['coverage']['supported_rules'], ['R01', 'R02', 'R61', 'V16a', 'V16b'])

    def test_cli_known_style_violation_is_nonzero(self):
        path = self.root / 'demo.sv'
        path.write_bytes(GOOD + b'\n')
        p = self.cli('--json', path)
        self.assertEqual(p.returncode, 1)
        self.assertEqual(json.loads(p.stdout)['status'], 'fail')

    def test_cli_all_skipped_is_not_success(self):
        path = self.root / 'demo.sv'
        path.write_bytes(GOOD.replace(b'FSK', b'ALICE'))
        p = self.cli('--json', path)
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)['status'], 'not_checked')

    def test_cli_read_failure_is_not_success(self):
        p = self.cli('--json', self.root / 'missing.sv')
        self.assertEqual(p.returncode, 2)
        self.assertEqual(json.loads(p.stdout)['status'], 'unresolved')

    def test_cli_known_failure_and_unresolved_both_remain_visible(self):
        path = self.root / 'demo.sv'
        path.write_bytes(GOOD + b'\n')
        p = self.cli('--json', path, self.root / 'missing.sv')
        r = json.loads(p.stdout)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(r['counts']['fail'], 1)
        self.assertEqual(r['counts']['unresolved'], 1)


if __name__ == '__main__':
    unittest.main()
