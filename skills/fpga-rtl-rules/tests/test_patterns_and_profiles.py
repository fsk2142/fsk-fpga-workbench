from pathlib import Path
import re
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
PATTERNS_DIR = ROOT / "references/patterns"
PROFILES_DIR = ROOT / "references/profiles"
SKILL_MD = ROOT / "SKILL.md"
DOCTOR_PY = ROOT / "scripts/workbench_doctor.py"
XPM_PROFILE = PROFILES_DIR / "cdc_rdc_xpm.md"

EXPECTED_PATTERNS = {
    "p01_binary_tree.md",
    "p02_skid_buffer.md",
    "p03_bram_prefetch.md",
    "p04_dsp_pipe.md",
    "p05_div_round_sat.md",
    "p06_stream_vs_axi_fsm.md",
    "p07_mem_banking_fanout.md",
    "p08_axi4_dma_4kb.md",
    "p09_src_sync_io_xdc.md",
    "p10_atomic_shadow_regs_cdc.md",
    "p11_multiclock_reset_seq_rdc.md",
    "p12_axis_gearbox_sparse_flush.md",
    "p13_csr_regfile.md",
    "p14_axis_arb_bcast.md",
    "p15_stream_parse_crc.md",
    "p16_fixedpt_2d_pad.md",
    "p17_io_debounce_obs.md",
    "p18_ddr_mig_axi4.md",
    "p19_serial_periph_io.md",
}
EXPECTED_PROFILES = {"cdc_rdc_xpm.md", "sys_ipi_ssi_versal.md"}
ALLOWED_PROFILES = {"DATAPATH", "BUS_PROTO", "CTRL_FSM", "MEM_FIFO", "CDC_RDC", "SYS_INT"}
META_RE = re.compile(r"^> profiles: ([A-Z0-9_, ]+) \| 触发：.+$")
RULE_ID_RE = re.compile(r"^(?:R|V|O)\d+[a-z]?$")
V34_BARE_DECIMAL_CAST_RE = re.compile(r"\b[A-Z][A-Z0-9_]*'\(\s*\d+\s*\)")
CODE_FENCE_TAGGED_RE = re.compile(r"```([^\n]*)\n(.*?)```", re.S)
MD_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
SHELL_COMMENT_LANGS = {"tcl", "xdc"}


def _load_rule_ids():
    check_root = ROOT / "tools/format_tidy/fpga_rtl_format_check"
    if str(check_root) not in sys.path:
        sys.path.insert(0, str(check_root))
    scripts_root = ROOT / "scripts"
    if str(scripts_root) not in sys.path:
        sys.path.insert(0, str(scripts_root))
    from fpga_rtl_format_common import load_rules
    return set(load_rules())


def _card_files():
    return sorted(list(PATTERNS_DIR.glob("*.md")) + list(PROFILES_DIR.glob("*.md")))


def _first_non_heading_line(text):
    for line in text.splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            return line.strip()
    return ""


class PatternAndProfileTests(unittest.TestCase):
    def test_skill_md_relative_links_resolve(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        links = MD_LINK_RE.findall(text)
        self.assertTrue(links, "SKILL.md 缺少路由链接")
        for target in links:
            if target.startswith(("http://", "https://", "mailto:", "#")):
                continue
            path_part = target.split("#", 1)[0].strip()
            self.assertTrue(path_part, f"SKILL.md 存在空链接: {target}")
            resolved = (SKILL_MD.parent / path_part).resolve()
            self.assertTrue(resolved.exists(), f"SKILL.md 断链: {target} -> {resolved}")

    def test_patterns_and_profiles_exact_file_sets(self):
        self.assertEqual({p.name for p in PATTERNS_DIR.iterdir() if p.is_file()}, EXPECTED_PATTERNS)
        self.assertEqual({p.name for p in PROFILES_DIR.iterdir() if p.is_file()}, EXPECTED_PROFILES)

    def test_card_metadata_line_count_and_rule_ids(self):
        rule_ids = _load_rule_ids()
        cards = _card_files()
        self.assertEqual(len(cards), len(EXPECTED_PATTERNS) + len(EXPECTED_PROFILES))
        for path in cards:
            with self.subTest(card=path.name):
                text = path.read_text(encoding="utf-8")
                self.assertLessEqual(len(text.splitlines()), 155, f"{path.name} 超过 155 行")
                meta = _first_non_heading_line(text)
                match = META_RE.match(meta)
                self.assertIsNotNone(match, f"{path.name} 首行 metadata 不合规: {meta!r}")
                tags = [tag.strip() for tag in match.group(1).split(",") if tag.strip()]
                self.assertTrue(tags, f"{path.name} 未标注 profiles")
                self.assertTrue(set(tags) <= ALLOWED_PROFILES, f"{path.name} 含非法画像标签: {tags}")
                for token in re.findall(r"`([^`\n]+)`", text):
                    token = token.strip()
                    if RULE_ID_RE.match(token):
                        self.assertIn(token, rule_ids, f"{path.name} 引用了不存在的规则 ID: {token}")

    def test_pattern_cards_sections_and_positive_snippets(self):
        for path in sorted(PATTERNS_DIR.glob("*.md")):
            with self.subTest(pattern=path.name):
                text = path.read_text(encoding="utf-8")
                for heading in ("## 1.", "## 2.", "## 3.", "## 4."):
                    self.assertIn(heading, text, f"{path.name} 缺少章节 {heading}")
                self.assertIn("fsk_wb.py new", text, f"{path.name} 未提示先执行 fsk_wb.py new")
                positive = text.split("## 3.", 1)[0]
                blocks = CODE_FENCE_TAGGED_RE.findall(positive)
                self.assertTrue(blocks, f"{path.name} 缺少正面代码块")
                for lang, block in blocks:
                    comment_lang = lang.strip().lower()
                    if comment_lang in SHELL_COMMENT_LANGS:
                        has_cn_comment = False
                        for line in block.splitlines():
                            if line.lstrip().startswith("#"):
                                self.assertRegex(line, r"[\u3400-\u9fff]", f"{path.name} 正面注释缺少中文: {line}")
                                has_cn_comment = True
                        self.assertTrue(
                            has_cn_comment,
                            f"{path.name} 正面 {comment_lang} 代码块缺少中文注释",
                        )
                        continue
                    self.assertIsNone(
                        V34_BARE_DECIMAL_CAST_RE.search(block),
                        f"{path.name} 正面代码含裸十进制位宽强转 (V34)",
                    )
                    has_cn_comment = False
                    for line in block.splitlines():
                        if line.lstrip().startswith("//"):
                            self.assertRegex(line, r"[\u3400-\u9fff]", f"{path.name} 正面注释缺少中文: {line}")
                            has_cn_comment = True
                            continue
                        code_part = line.split("//", 1)[0]
                        if "//" in line and code_part.strip():
                            self.fail(f"{path.name} 正面代码含行尾注释 (V7): {line}")
                        self.assertIsNone(
                            re.search(r"\b[a-z][a-z0-9_]*(?:_q|_reg\d*|_e)\b", code_part),
                            f"{path.name} 正面代码含禁用命名后缀 (_q/_reg/_e): {line}",
                        )
                        self.assertIsNone(
                            re.search(r"\bbegin\s*:\s*gen_\w+\b", code_part),
                            f"{path.name} 正面代码含非 g_ 生成块标签 (R40c): {line}",
                        )
                    self.assertTrue(has_cn_comment, f"{path.name} 正面代码块缺少中文注释")

    def test_pattern_cards_fsk_wb_new_commands_are_complete(self):
        for path in sorted(PATTERNS_DIR.glob("*.md")):
            text = path.read_text(encoding="utf-8")
            commands = re.findall(r"fsk_wb\.py new\b[^\n`]*", text)
            self.assertTrue(commands, f"{path.name} 缺少 fsk_wb.py new 命令")
            for command in commands:
                with self.subTest(pattern=path.name, command=command):
                    self.assertRegex(
                        command,
                        r"--kind\s+module\b",
                        f"{path.name} 的 fsk_wb.py new 缺少 --kind module: {command}",
                    )
                    self.assertRegex(
                        command,
                        r"--subsystem\s+\S+",
                        f"{path.name} 的 fsk_wb.py new 缺少 --subsystem: {command}",
                    )
                    self.assertRegex(
                        command,
                        r"--name\s+\S+",
                        f"{path.name} 的 fsk_wb.py new 缺少 --name: {command}",
                    )
                    self.assertRegex(
                        command,
                        r"--clock\s+\S+",
                        f"{path.name} 的 fsk_wb.py new 缺少 --clock: {command}",
                    )
                    self.assertRegex(
                        command,
                        r"--template\s+(?:register|fsm|axis)\b",
                        f"{path.name} 的 fsk_wb.py new 缺少合法 --template: {command}",
                    )
                    self.assertNotRegex(
                        command,
                        r"--template(?!\s+(?:register|fsm|axis)\b)",
                        f"{path.name} 存在裸 --template: {command}",
                    )

    def test_skill_profile_routing_table_has_at_most_six_rows(self):
        text = SKILL_MD.read_text(encoding="utf-8")
        in_section = False
        rows = []
        for line in text.splitlines():
            if line.startswith("## "):
                in_section = "模块画像" in line
                continue
            if in_section and re.match(r"^\|\s*`[A-Z0-9_]+`\s*\|", line):
                rows.append(line)
        self.assertTrue(rows, "SKILL.md 缺少模块画像路由表")
        self.assertLessEqual(len(rows), 6, f"SKILL.md 画像路由表超过 6 行: {len(rows)}")

    def test_doctor_xpm_macro_list_matches_profile_card(self):
        doctor_text = DOCTOR_PY.read_text(encoding="utf-8")
        m_doctor = re.search(r"XPM_SCOPED_MAXDELAY_MACROS\s*=\s*\(([^)]*)\)", doctor_text)
        self.assertIsNotNone(m_doctor, "workbench_doctor.py 缺少 XPM_SCOPED_MAXDELAY_MACROS")
        doctor_macros = tuple(re.findall(r'"([^"]+)"', m_doctor.group(1)))
        self.assertEqual(
            doctor_macros,
            ("xpm_fifo_async", "xpm_fifo_axis", "xpm_cdc_gray", "xpm_cdc_handshake"),
        )
        profile_text = XPM_PROFILE.read_text(encoding="utf-8")
        m_profile = re.search(r"XPM_SCOPED_MAXDELAY_MACROS\s*=\s*\(([^)]*)\)", profile_text)
        self.assertIsNotNone(m_profile, "cdc_rdc_xpm.md 未记录 XPM_SCOPED_MAXDELAY_MACROS 清单")
        profile_macros = tuple(re.findall(r'"([^"]+)"', m_profile.group(1)))
        self.assertEqual(profile_macros, doctor_macros)
        for macro in doctor_macros:
            self.assertIn(macro, profile_text, f"cdc_rdc_xpm.md 未覆盖宏 {macro}")


if __name__ == "__main__":
    unittest.main()
