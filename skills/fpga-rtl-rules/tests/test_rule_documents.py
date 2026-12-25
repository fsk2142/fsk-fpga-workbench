from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
EXPECTED = set("C1 F1 F2 I1 I2 I3 K1 L1 N1 N2 N3 N4 N5 N6 O01 O02 P1 R01 R02 R03 R04 R05 R06 R07 R08 R09 R10 R11 R12 R13 R14 R15 R16 R17 R18 R19 R20 R21 R22 R23 R24 R25 R26 R27 R28 R29 R30 R31 R32 R33 R34 R35 R36 R37 R38 R39 R40a R40b R40c R40d R41 R42 R43 R44 R45 R46 R47 R48 R49 R50 R51 R52 R53 R54 R55 R56 R57 R58 R59 R60 R61 R62 R63 R64 R65 S1 S2 S3 S4 S5 V1 V10 V10b V10c V10d V11 V11b V11c V11d V11e V12 V13 V14 V15 V16a V16b V17 V18 V19 V2 V20a V20b V21 V22 V22b V22c V23 V24 V25 V26a V26b V27 V28 V29a V29b V3 V30a V30b V30c V30d V31 V32a V32b V33 V34 V35a V35b V35c V4 V5 V6 V6b V7 V8 V9".split())

class RuleDocumentTests(unittest.TestCase):
    def test_six_topics_preserve_each_rule_once(self):
        files = list((ROOT / 'references/rules').glob('*.md'))
        self.assertEqual(len(files), 6)
        ids = [m for p in files for m in re.findall(r'^## ([A-Z]\d+[a-z]?) ', p.read_text(encoding='utf-8'), re.M)]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(set(ids), EXPECTED)

    def test_no_legacy_developer_interfaces_or_dangling_references(self):
        forbidden = r'check\("|fix\("|\*\*分类|\*\*验收|\*\*检查器覆盖|format_check_one|format_check_align|check_named_instances|PROCESS\.md|design_modules\.json|第 [0-9.]+ 节'
        for p in (ROOT / 'references/rules').glob('*.md'):
            self.assertIsNone(re.search(forbidden, p.read_text(encoding='utf-8')), str(p))

    def test_ordinary_comments_in_positive_code_examples_are_chinese(self):
        for p in (ROOT / 'references/rules').glob('*.md'):
            fence = False
            for line in p.read_text(encoding='utf-8').splitlines():
                if line.startswith(('```', '~~~')):
                    fence = not fence
                if fence and re.match(r'\s*//', line):
                    standard = re.match(r'\s*//(?:[= ]| None\.)', line) and not re.search('[A-Za-z]{2}', line)
                    self.assertTrue(standard or re.search(r'[\u3400-\u9fff]', line), str(p) + ': ' + line)

    def test_light_script_rule_count_matches_registry(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools/format_tidy/fpga_rtl_format_check"))
        sys.path.insert(0, str(ROOT / "scripts"))
        from fpga_rtl_format_common import load_rules
        import check_rtl_style
        self.assertEqual(check_rtl_style._TOTAL_RULES, len(load_rules()))

    def test_topic_tier_indices_match_profiles(self):
        import sys
        sys.path.insert(0, str(ROOT / "tools/format_tidy/fpga_rtl_format_check"))
        from fpga_rtl_format_common import CORE_RULES, HABITS_RULES

        doc_core, doc_habits, doc_full = set(), set(), set()
        file_headings = {}
        for p in sorted((ROOT / 'references/rules').glob('*.md')):
            text = p.read_text(encoding='utf-8')
            headings = set(re.findall(r'^## ([A-Z]\d+[a-z]?) ', text, re.M))
            file_headings[p.name] = headings
            m_c = re.search(r"^> - \*\*`core`[^\n]*\*\*：([^\n]+)$", text, re.M)
            m_h = re.search(r"^> - \*\*`habits`[^\n]*\*\*：([^\n]+)$", text, re.M)
            m_f = re.search(r"^> - \*\*`full`[^\n]*\*\*：([^\n]+)$", text, re.M)
            self.assertIsNotNone(m_c, f"missing core index in {p.name}")
            self.assertIsNotNone(m_h, f"missing habits index in {p.name}")
            self.assertIsNotNone(m_f, f"missing full index in {p.name}")
            fc = set(re.findall(r"`([A-Z]\d+[a-z]?)`", m_c.group(1)))
            fh = set(re.findall(r"`([A-Z]\d+[a-z]?)`", m_h.group(1)))
            ff = set(re.findall(r"`([A-Z]\d+[a-z]?)`", m_f.group(1)))
            self.assertEqual(fc | fh | ff, headings, f"tier index mismatch in {p.name}")
            doc_core.update(fc)
            doc_habits.update(fh)
            doc_full.update(ff)
        self.assertEqual(doc_core, set(CORE_RULES))
        self.assertEqual(doc_habits, set(HABITS_RULES))
        self.assertEqual(doc_core | doc_habits | doc_full, EXPECTED)
        self.assertEqual(doc_core & doc_habits, set())
        self.assertEqual((doc_core | doc_habits) & doc_full, set())

        topics_text = (ROOT / 'references/topics.md').read_text(encoding='utf-8')
        seen_files = set()
        for fname, id_str in re.findall(r"^\|\s*\[[^\]]+\]\(rules/([^)]+\.md)\)\s*\|\s*([^|]+)\|$", topics_text, re.M):
            self.assertIn(fname, file_headings, f"topics.md links unknown rule doc {fname}")
            seen_files.add(fname)
            ids = id_str.split()
            self.assertEqual(len(ids), len(set(ids)), f"duplicate rule IDs in topics.md for {fname}")
            self.assertEqual(set(ids), file_headings[fname], f"topics.md mismatch for {fname}")
        self.assertEqual(seen_files, set(file_headings.keys()))


if __name__ == '__main__':
    unittest.main()
