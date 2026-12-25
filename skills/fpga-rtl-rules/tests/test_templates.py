from pathlib import Path
import re
import unittest

ROOT = Path(__file__).resolve().parents[1]
RTL_TEMPLATES = sorted(path for path in (ROOT / 'assets/templates').iterdir()
                       if path.suffix in {'.sv', '.v'} and path.is_file())


class TemplateRulesTests(unittest.TestCase):
    def test_module_description_closes_at_first_directive(self):
        self.assertEqual(len(RTL_TEMPLATES), 4)
        border = '//' + '=' * 82 + '//'
        for path in RTL_TEMPLATES:
            with self.subTest(template=path.name):
                lines = path.read_text(encoding='utf-8').splitlines()
                footer = lines.index(border, 1)
                reset = lines.index('`resetall')
                self.assertEqual(lines[reset - 1], border)
                description = lines[footer + 1:reset - 1]
                self.assertTrue(description)
                self.assertTrue(all(row.startswith('// ') for row in description))
                self.assertRegex(''.join(description), r'[\u3400-\u9fff]')

    def test_custom_type_module_signals_belong_to_registers(self):
        checked = 0
        for path in RTL_TEMPLATES:
            section = None
            for number, line in enumerate(path.read_text(encoding='utf-8').splitlines(), 1):
                title = re.match(r'//    ([A-Za-z ]+?)\s+//$', line)
                if title:
                    section = title[1]
                if re.match(r'\s*\w+_t\s+\w+\s*;', line):
                    checked += 1
                    self.assertEqual(section, 'Registers', str(path) + ':' + str(number))
        self.assertGreater(checked, 0)

    def test_strict_nettype_templates_use_explicit_input_net_kinds(self):
        for path in RTL_TEMPLATES:
            text = path.read_text(encoding='utf-8')
            self.assertIn('`default_nettype none', text)
            for line in text.splitlines():
                if re.match(r'\s*input\b', line):
                    self.assertRegex(line, r'^\s*input\s+(?:wire|tri|var)\b', str(path))

    def test_templates_have_required_interface_box_above_module(self):
        import json
        import subprocess
        import sys
        cli = ROOT / 'scripts/fsk_wb.py'
        for path in RTL_TEMPLATES:
            lines = path.read_text(encoding='utf-8').splitlines()
            net_idx = lines.index('`default_nettype none')
            self.assertEqual(lines[net_idx + 1], '', str(path))
            self.assertIn('//    Interface', lines[net_idx + 3], str(path))
            self.assertRegex(lines[net_idx + 5], r'^module\s+', str(path))
            res = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'core', '--json', '--root', str(ROOT), str(path)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

    def test_interface_box_rules_n1_n3_r03_r22(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        cli = ROOT / 'scripts/fsk_wb.py'
        base = (ROOT / 'assets/templates/rtl_register_template.sv').read_text(encoding='utf-8')
        iface = (
            '//==================================================================================//\n'
            '//    Interface                                                                     //\n'
            '//==================================================================================//\n'
        )
        with TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            def run_rules(fname, text, rules):
                p = tdir / fname
                p.write_text(text, encoding='utf-8', newline='\n')
                res = subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', '--json', '--root', tmp,
                     *[arg for r in rules for arg in ('--rule', r)], str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                )
                rep = json.loads(res.stdout)
                return {r['rule_id']: r['findings'] for r in rep['files'][0]['rules'] if r['findings']}

            # Missing Interface -> N1
            f1 = run_rules('rtl_register_template.sv', base.replace(iface, ''), ['N1'])
            self.assertIn('N1', f1)
            # Zero blank lines before Interface -> R03
            f2 = run_rules('rtl_register_template.sv', base.replace('`default_nettype none\n\n//====', '`default_nettype none\n//===='), ['R03'])
            self.assertIn('R03', f2)
            # Blank line between Interface and module -> R22
            f3 = run_rules('rtl_register_template.sv', base.replace('module rtl_register_template', '\nmodule rtl_register_template'), ['R22'])
            self.assertIn('R22', f3)
            # Interface placed below module -> N3
            f4 = run_rules('rtl_register_template.sv', base.replace(iface, '').replace('    );\n', '    );\n\n' + iface), ['N3'])
            self.assertIn('N3', f4)

    def test_habits_profile_passes_templates_and_catches_v9_r16(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        cli = ROOT / 'scripts/fsk_wb.py'
        for path in RTL_TEMPLATES:
            res = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', str(ROOT), str(path)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(res.returncode, 0, res.stdout + res.stderr)

        base = (ROOT / 'assets/templates/rtl_register_template.sv').read_text(encoding='utf-8')
        bad = base.replace(
            'data_d <= i_data;',
            'data_d = i_data;\n        other_r <= i_en;',
        )
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / 'rtl_register_template.sv'
            p.write_text(bad, encoding='utf-8', newline='\n')
            res_h = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', tmp, str(p)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertNotEqual(res_h.returncode, 0)
            rep_h = json.loads(res_h.stdout)
            hit_h = {r['rule_id'] for r in rep_h['files'][0]['rules'] if r['findings']}
            self.assertIn('V9', hit_h)
            res_hw = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'hw', '--json', '--root', tmp, str(p)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertNotEqual(res_hw.returncode, 0)
            rep_hw = json.loads(res_hw.stdout)
            hit_hw = {r['rule_id'] for r in rep_hw['files'][0]['rules'] if r['findings']}
            self.assertIn('R16', hit_hw)

    def test_block_and_group_waivers_plus_p1_v22_habits(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        cli = ROOT / 'scripts/fsk_wb.py'
        base = (ROOT / 'assets/templates/rtl_register_template.sv').read_text(encoding='utf-8')
        # 1) Block waiver on always_ff + group waiver on 2-line declaration init
        waived_sv = (
            base.replace(
                '                logic   [DATA_W-1:0]                                data_d;',
                '// WAIVE[V20a]: 上电复位扇出初值\n'
                '                logic                                               rst_a = 1\'b1;\n'
                '                logic                                               rst_b = 1\'b1;\n\n'
                '                logic   [DATA_W-1:0]                                data_d;',
            )
            .replace(
                '        data_d <= i_data;',
                '        rst_a  <= 1\'b0;\n        rst_b  <= 1\'b0;\n        data_d <= i_data;',
            )
            .replace(
                'always_ff @( posedge i_clk ) begin',
                '// WAIVE[V9]: 复位扇出寄存器同拍更新\nalways_ff @( posedge i_clk ) begin',
            )
        )
        # 2) Multi-bit shift register _r allowed by V22; AXI/AXIL ports allowed by P1; var custom_t without i_ flagged
        ports_sv = (
            base.replace(
                '    input       wire    [DATA_W-1:0]                                i_data,',
                '    input       wire    [DATA_W-1:0]                                i_data,\n'
                '    input       wire    [3:0]                                       s_axil_awaddr,\n'
                '    input       var     logic                                       bad_custom,',
            )
            .replace(
                '                logic   [DATA_W-1:0]                                data_d;',
                '                logic   [DATA_W-1:0]                                data_d;\n'
                '                logic   [2:0]                                       en_r;',
            )
            .replace(
                '        data_d <= \'0;',
                '        data_d <= \'0;',
            )
            .replace(
                'endmodule',
                '// CTRL: 移位打拍\n'
                '// 多拍控制打拍合并为多位宽移位寄存器。\n'
                'always_ff @( posedge i_clk ) begin\n'
                '    en_r <= {en_r[1:0], i_en};\n'
                'end\n'
                'endmodule',
            )
        )
        with TemporaryDirectory() as tmp:
            p1 = Path(tmp) / 'rtl_register_template.sv'
            p1.write_text(waived_sv, encoding='utf-8', newline='\n')
            res1 = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', tmp, str(p1)],
                capture_output=True, text=True, encoding='utf-8',
            )
            # V9 warning is waived; V20a review is NOT swallowed into pass
            self.assertEqual(res1.returncode, 2, res1.stdout + res1.stderr)
            rep1 = {r['rule_id']: r for r in json.loads(res1.stdout)['files'][0]['rules']}
            self.assertEqual(rep1['V9'].get('waived'), 1)
            self.assertIsNone(rep1['V20a'].get('waived'))
            self.assertEqual(rep1['V20a']['status'], 'review')

            # Empty reason should NOT waive V9
            p1.write_text(waived_sv.replace('复位扇出寄存器同拍更新', ''), encoding='utf-8', newline='\n')
            res_empty = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'V9', '--json', '--root', tmp, str(p1)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertNotEqual(res_empty.returncode, 0)

            p2 = Path(tmp) / 'rtl_register_template.sv'
            p2.write_text(ports_sv, encoding='utf-8', newline='\n')
            res2 = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', tmp, str(p2)],
                capture_output=True, text=True, encoding='utf-8',
            )
            rep2 = {r['rule_id']: r['findings'] for r in json.loads(res2.stdout)['files'][0]['rules']}
            self.assertEqual(rep2['V22'], [])
            self.assertEqual(len(rep2['P1']), 1)
            self.assertEqual(rep2['P1'][0]['start']['line'], 36)

    def test_audit_hardening_core_waiver_interface_p1_v22_and_profiles(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        sys.path.insert(0, str(ROOT / 'tools/format_tidy/fpga_rtl_format_check'))
        from fpga_rtl_format_common import CORE_RULES, HABITS_RULES, HW_CRITICAL_RULES

        self.assertEqual(len(HW_CRITICAL_RULES), 20)
        self.assertEqual(len(CORE_RULES), 75)
        self.assertEqual(len(HABITS_RULES), 26)

        cli = ROOT / 'scripts/fsk_wb.py'
        base = (ROOT / 'assets/templates/rtl_register_template.sv').read_text(encoding='utf-8')
        iface_box = (
            '//==================================================================================//\n'
            '//    Interface                                                                     //\n'
            '//==================================================================================//\n'
        )
        with TemporaryDirectory() as tmp:
            # 1) Waiver above module cannot waive body layout rule R05
            waive_mod = base.replace('module rtl_register_template', '// WAIVE[R05]: bad waiver\nmodule rtl_register_template')
            waive_mod = waive_mod.replace('    input       wire', '  input       wire')
            p_w = Path(tmp) / 'waive_mod.sv'
            p_w.write_text(waive_mod, encoding='utf-8', newline='\n')
            r_w = json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'core', '--json', '--root', tmp, str(p_w)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']
            r05 = next(r for r in r_w if r['rule_id'] == 'R05')
            self.assertTrue(r05['findings'])
            self.assertIsNone(r05.get('waived'))

            # 2) Interface box placed BEFORE `default_nettype none -> N3 error
            before_pro = base.replace(iface_box, '').replace('`resetall\n', iface_box + '`resetall\n')
            p_b = Path(tmp) / 'before_pro.sv'
            p_b.write_text(before_pro, encoding='utf-8', newline='\n')
            r_b = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'core', '--json', '--root', tmp, str(p_b)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertTrue(r_b['N3'])

            # 3) Comment between `default_nettype none and Interface box -> R03 error
            mid_cmt = base.replace('`default_nettype none\n\n', '`default_nettype none\n// stray comment\n')
            p_c = Path(tmp) / 'mid_cmt.sv'
            p_c.write_text(mid_cmt, encoding='utf-8', newline='\n')
            r_c = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'core', '--json', '--root', tmp, str(p_c)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertTrue(r_c['R03'])

            # 4) P1 typeless/default ports + V22 multi-bit addr_r flagged
            p1_v22 = (
                base.replace(
                    '    input       wire    [DATA_W-1:0]                                i_data,',
                    '    input       wire    [DATA_W-1:0]                                i_data,\n'
                    '    input       wire    [DATA_W-1:0]                                i_addr,\n'
                    '    input                                                           bad_clk,\n'
                    '    input               [7:0]                                       bad_bus,\n'
                    '    input       logic   [7:0]                                       i_cfg = 8\'h00,',
                )
                .replace(
                    '                logic   [DATA_W-1:0]                                data_d;',
                    '                logic   [DATA_W-1:0]                                data_d;\n'
                    '                logic   [DATA_W-1:0]                                addr_r;',
                )
                .replace(
                    '        data_d <= \'0;',
                    '        data_d <= \'0;\n        addr_r <= \'0;',
                )
                .replace(
                    '        data_d <= i_data;',
                    '        data_d <= i_data;\n        addr_r <= i_addr;',
                )
            )
            p_pv = Path(tmp) / 'p1_v22.sv'
            p_pv.write_text(p1_v22, encoding='utf-8', newline='\n')
            r_pv = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', tmp, str(p_pv)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertEqual(len(r_pv['P1']), 2)
            self.assertTrue(any('addr_d' in f['reason'] for f in r_pv['V22']))

            # 5) /* */ block comment box ignored -> N1 flags missing section
            blk_box = base.replace(
                '//==================================================================================//\n'
                '//    Debug core                                                                    //\n'
                '//==================================================================================//',
                '/*\n'
                '//==================================================================================//\n'
                '//    Debug core                                                                    //\n'
                '//==================================================================================//\n'
                '*/',
            )
            p_blk = Path(tmp) / 'blk_box.sv'
            p_blk.write_text(blk_box, encoding='utf-8', newline='\n')
            from fpga_rtl_format_common import Source
            src_blk = Source(p_blk.read_bytes(), '.sv', p_blk)
            self.assertFalse(any(lbl == 'Debug core' for _, lbl in src_blk.boxes))

            # 6) module automatic parses unit name properly
            auto_sv = base.replace('module rtl_register_template', 'module automatic rtl_register_template')
            src_auto = Source(auto_sv.encode('utf-8'), '.sv')
            self.assertEqual(src_auto.units[0][1], 'rtl_register_template')

            # 7) V14 (in WAIVABLE_RULES) can be waived by WAIVE[V14], while FSK_WAIVE/fmt: ignore are rejected
            v14_sv = base.replace(
                'endmodule',
                '// WAIVE[V14]: 保留综合期仿真检查\n'
                'assert property (@(posedge i_clk) 1\'b1);\n'
                'endmodule',
            )
            p_v14 = Path(tmp) / 'v14_waived.sv'
            p_v14.write_text(v14_sv, encoding='utf-8', newline='\n')
            res_v14 = subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', tmp, str(p_v14)],
                capture_output=True, text=True, encoding='utf-8',
            )
            r_v14 = {r['rule_id']: r for r in json.loads(res_v14.stdout)['files'][0]['rules']}
            self.assertEqual(r_v14['V14']['status'], 'pass')
            self.assertEqual(r_v14['V14'].get('waived'), 1)

            legacy_waive_sv = base.replace(
                'endmodule',
                '// FSK_WAIVE[V14]: 保留综合期仿真检查\n'
                'assert property (@(posedge i_clk) 1\'b1);\n'
                'endmodule',
            )
            p_lw = Path(tmp) / 'v14_legacy_waive.sv'
            p_lw.write_text(legacy_waive_sv, encoding='utf-8', newline='\n')
            r_lw = {r['rule_id']: r for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', tmp, str(p_lw)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertTrue(r_lw['V14']['findings'])
            self.assertTrue(r_lw['V26b']['findings'])

    def test_comment_tag_spec_v6_v10_r33_v17_v26_and_waive(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        cli = ROOT / 'scripts/fsk_wb.py'
        base = (ROOT / 'assets/templates/rtl_register_template.sv').read_text(encoding='utf-8')
        with TemporaryDirectory() as tmp:
            # 1) New // TAG: style passes V10 & V26, primary // WAIVE[V9] works, official tags pass
            tag_sv = (
                base.replace(
                    '                logic   [DATA_W-1:0]                                data_d;',
                    '// REG: 保留两路同步复位寄存。\n'
                    '                logic   [DATA_W-1:0]                                rst_a;\n'
                    '                logic   [DATA_W-1:0]                                rst_b;\n'
                    '                logic   [DATA_W-1:0]                                data_d;',
                )
                .replace(
                    '//==================================================================================//\n'
                    '//    Functions Module                                                              //',
                    '// RST: 同步寄存外部复位，降低下游扇出。\n'
                    '// WAIVE[V9]: 同源复位扇出寄存\n'
                    'always_ff @( posedge i_clk ) begin\n'
                    '    rst_a <= \'0;\n'
                    '    rst_b <= \'0;\n'
                    'end\n\n'
                    '//==================================================================================//\n'
                    '//    Functions Module                                                              //',
                )
            )
            p_ok = Path(tmp) / 'tag_ok.sv'
            p_ok.write_text(tag_sv, encoding='utf-8', newline='\n')
            for prof in ('core', 'habits'):
                res = subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', '--profile', prof, '--json', '--root', tmp, str(p_ok)],
                    capture_output=True, text=True, encoding='utf-8',
                )
                self.assertEqual(res.returncode, 0, f'{prof}: {res.stdout}\n{res.stderr}')

            # 2) V6 bans /* */ block comments; V10 flags bare always_ff; R33 flags 0-blank-line adjacent always_ff
            bad_core = base.replace(
                'endmodule',
                '/* block comment forbidden */\n'
                'always_ff @( posedge i_clk ) begin\n'
                '    data_d <= i_data;\n'
                'end\n'
                '// CTRL: 紧贴上块无空行。\n'
                'always_ff @( posedge i_clk ) begin\n'
                '    o_valid <= 1\'b0;\n'
                'end\n'
                'endmodule',
            )
            p_bc = Path(tmp) / 'bad_core.sv'
            p_bc.write_text(bad_core, encoding='utf-8', newline='\n')
            r_bc = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'core', '--json', '--root', tmp, str(p_bc)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertTrue(r_bc['V6'])
            self.assertTrue(r_bc['V10'])
            self.assertTrue(r_bc['R33'])

            # 3) V26 catches blocking tags across ALL comments (trailing/block/header), unknown tags, and strict `: ` spacing
            bad_hab = (
                '// TODO: 头注释待补\n' + base
            ).replace(
                '        data_d <= i_data;',
                '        data_d <= i_data; // TODO: 行尾待补',
            ).replace(
                'endmodule',
                '/* FIXME: 块注释待修 */\n'
                '// NEC: 紧急避险临时限幅\n'
                '// DEBUG: 临时屏蔽\n'
                '// INFO: 未登记标签\n'
                '// RST：全角冒号\n'
                '// DATA:无空格\n'
                '// DATA:  双空格\n'
                '// DATA : 冒号前空格\n'
                '// DATA:\t制表符\n'
                '// verilator lint_off WIDTH\n'
                '// PIPE: 合法流水注释\n'
                '// SAFE: 合法安全门控\n'
                '// REG: 合法寄存器注释\n'
                '// IO: 合法端口注释\n'
                '// INST: 合法例化注释\n'
                'endmodule',
            )
            p_bh = Path(tmp) / 'bad_hab.sv'
            p_bh.write_text(bad_hab, encoding='utf-8', newline='\n')
            r_bh = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'habits', '--json', '--root', tmp, str(p_bh)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertEqual(len(r_bh['V26a']), 5, r_bh['V26a'])
            self.assertEqual(len(r_bh['V26b']), 6, r_bh['V26b'])
            self.assertTrue(r_bh['V17'])

            # 4) WO-08: CRLF file with bare TODO / indented FIXME inside /* ... */ block comment (also verifies --rule V26 group alias)
            crlf_sv = base.replace(
                '// DATA: 输入使能、数据与输出端口',
                '/*\nTODO\n*/\n/*\n   FIXME\n*/\n// DATA: 输入使能、数据与输出端口',
            ).replace('\n', '\r\n')
            p_crlf = Path(tmp) / 'crlf_blk.sv'
            p_crlf.write_bytes(crlf_sv.encode('utf-8'))
            r_crlf = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'V26', '--json', '--root', tmp, str(p_crlf)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertEqual(len(r_crlf['V26a']), 2, r_crlf['V26a'])
            self.assertEqual(r_crlf['V26b'], [])

            # 5) V26b catches malformed // WAIVE: and // FSK_WAIVE: missing [RULE_ID]
            bad_waive_sv = base.replace(
                '// DATA: 输入使能、数据与输出端口',
                '// WAIVE: missing bracket\n    // FSK_WAIVE: missing bracket\n    // DATA: 输入使能、数据与输出端口',
            )
            p_bw = Path(tmp) / 'bad_waive.sv'
            p_bw.write_text(bad_waive_sv, encoding='utf-8', newline='\n')
            r_bw = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'V26', '--json', '--root', tmp, str(p_bw)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertEqual(r_bw['V26a'], [])
            self.assertEqual(len(r_bw['V26b']), 2, r_bw['V26b'])

            # 6) Abolished //---- subtitle is rejected by BOTH V5 and V10, while //==== section boxes remain exempt
            legacy_sub_sv = base.replace(
                '// CTRL: 使能与数据采样寄存器',
                '//---- 使能采样 ----',
            )
            p_sub = Path(tmp) / 'legacy_sub.sv'
            p_sub.write_text(legacy_sub_sv, encoding='utf-8', newline='\n')
            r_sub = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--profile', 'core', '--json', '--root', tmp, str(p_sub)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertEqual(len(r_sub['V5']), 1, r_sub['V5'])
            self.assertEqual(len(r_sub['V10']), 1, r_sub['V10'])

    def test_r59_ternary_same_level_and_nested_alignment(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        sys.path.insert(0, str(ROOT / 'tools/format_tidy/fpga_rtl_format_cleanup'))
        from fpga_rtl_format_cleanup_layout_r59 import fix as fix_r59

        cli = ROOT / 'scripts/fsk_wb.py'
        header = (
            "// Author : FSK\n"
            "module m (input logic a, input logic b, input logic c, output logic y0, output logic y1, output logic y2, output logic y3);\n"
        )
        # 1) Flat 4-branch ternary aligned -> PASS
        flat_ok = header + (
            "assign y0   =   (a) ? 1'b1\n"
            "            :   (b) ? 1'b0\n"
            "            :   (c) ? 1'b1\n"
            "            :   1'b0;\n"
            "endmodule\n"
        )
        # 2) Stair-stepped flat ternary -> FAIL R59 (both ':' stair-steps and '?' drifts)
        flat_bad = header + (
            "assign y0   = (a) ? 1'b1\n"
            "            : (b) ? 1'b0\n"
            "                : (c) ? 1'b1\n"
            "                    : 1'b0;\n"
            "endmodule\n"
        )
        # 3) 2-level nested ternary (true branch +4, parenthesized false-branch keeps level) -> PASS
        nested_ok = header + (
            "assign y1   =   (a) ? (b ? 1'b1 : 1'b0)\n"
            "            :   (c) ? (a ? 1'b1\n"
            "                :   1'b0)\n"
            "            :   (b ? 1'b0\n"
            "            :   1'b1);\n"
            "endmodule\n"
        )
        # 4) Continuation '?' + ':' both aligned at base + 4 (4-space tab stop after '?' / ':') -> PASS
        cont_ok = header + (
            "assign y2   =   (a)\n"
            "                ?   1'b1\n"
            "                :   1'b0;\n"
            "endmodule\n"
        )
        with TemporaryDirectory() as tmp:
            def run_r59(name, text):
                p = Path(tmp) / name
                p.write_text(text, encoding='utf-8', newline='\n')
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', '--rule', 'R59', '--json', '--root', tmp, str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return out['files'][0]['rules'][0]['findings']

            self.assertEqual(run_r59('flat_ok.sv', flat_ok), [])
            bad_hits = run_r59('flat_bad.sv', flat_bad)
            self.assertTrue(len(bad_hits) >= 2, bad_hits)
            self.assertEqual(run_r59('nested_ok.sv', nested_ok), [])
            self.assertEqual(run_r59('cont_ok.sv', cont_ok), [])

            fixed = fix_r59(flat_bad.encode('utf-8'), '.sv').decode('utf-8')
            self.assertEqual(run_r59('fixed.sv', fixed), [])

    def test_r59_top_level_ternary_split_assign_and_procedural(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        sys.path.insert(0, str(ROOT / 'tools/format_tidy/fpga_rtl_format_cleanup'))
        from fpga_rtl_format_cleanup_layout_r59 import fix as fix_r59

        cli = ROOT / 'scripts/fsk_wb.py'
        header = (
            "// Author : FSK\n"
            "module m (input logic clk, input logic rst_n, input logic a, input logic b, input logic c, "
            "output logic y0, output logic y1, output logic y2);\n"
            "typedef enum logic [1:0] {ST_A = 2'd0} state_t;\n"
            "state_t st;\n"
        )
        # 1) Single-line assign ternary -> FAIL R59, fix -> PASS R59 & R63 & R08
        assign_1line = header + (
            "assign y0   = a ? 1'b1 : 1'b0;\n"
            "endmodule\n"
        )
        # 2) Single-line always_ff (<=) and always_comb (=) with off-4-grid '=' columns -> FAIL R59, fix -> PASS R59 & R63
        proc_1line = header + (
            "always_ff @(posedge clk or negedge rst_n) begin\n"
            "    if (!rst_n) begin\n"
            "        y1 <= 1'b0;\n"
            "    end else begin\n"
            "        y1 <= a ? 1'b1 : 1'b0;\n"
            "    end\n"
            "end\n"
            "always_comb begin\n"
            "    y2 = b ? 1'b1 : 1'b0;\n"
            "end\n"
            "endmodule\n"
        )
        # 3) Trailing ':' multi-line ternary -> FAIL R59, fix -> PASS R59
        trailing_colon = header + (
            "assign y0   = (a == 1'b1) ? 1'b1 :\n"
            "            (b == 1'b1) ? 1'b0 :\n"
            "            1'b0;\n"
            "endmodule\n"
        )
        # 4) Continuation line ending with inline ': false;' -> FAIL R59, fix -> PASS R59
        inline_end_colon = header + (
            "assign y0   = (a) ? 1'b1\n"
            "            : (b) ? 1'b0 : 1'b1;\n"
            "endmodule\n"
        )
        # 5) Inner parenthesized ternary & single-line case item & multi-assign comma -> PASS R59 (no crash)
        exempt_ok = header + (
            "assign y0   =   (a)\n"
            "            ?   (b ? 1'b1 : 1'b0)\n"
            "            :   1'b0;\n"
            "assign y1 = 1'b0, y2 = 1'b1;\n"
            "always_comb begin\n"
            "    case (st)\n"
            "        ST_A : y2 = a ? 1'b1 : 1'b0;\n"
            "        default : y2 = 1'b0;\n"
            "    endcase\n"
            "end\n"
            "endmodule\n"
        )
        # 6) Scheme C: always_ff '<=' stays in place, ':' snaps to next 4-space tab stop (col 20) & RHS to col 20/24
        scheme_c_bad = header + (
            "logic [4:0] div_cnt;\n"
            "always_ff @(posedge clk or negedge rst_n) begin\n"
            "    if (!rst_n) begin\n"
            "        div_cnt <= 5'd0;\n"
            "    end else begin\n"
            "        div_cnt <= (a != 1'b0) ? 5'd20\n"
            "                 : 5'd0;\n"
            "    end\n"
            "end\n"
            "endmodule\n"
        )
        with TemporaryDirectory() as tmp:
            def run_rules(name, text, rules):
                p = Path(tmp) / name
                p.write_text(text, encoding='utf-8', newline='\n')
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', *sum([['--rule', r] for r in rules], []),
                     '--json', '--root', tmp, str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return {r['rule_id']: r['findings'] for r in out['files'][0]['rules']}

            self.assertTrue(run_rules('a1.sv', assign_1line, ['R59'])['R59'])
            a1_fixed = fix_r59(assign_1line.encode('utf-8'), '.sv').decode('utf-8')
            self.assertEqual(run_rules('a1_fix.sv', a1_fixed, ['R59', 'R63', 'R08', 'V18']), {'R59': [], 'R63': [], 'R08': [], 'V18': []})

            plain_2line = header + (
                "assign y0   = a\n"
                "            && b;\n"
                "endmodule\n"
            )
            self.assertTrue(run_rules('plain_2line.sv', plain_2line, ['V18'])['V18'])

            self.assertEqual(len(run_rules('p1.sv', proc_1line, ['R59'])['R59']), 4)
            p1_fixed = fix_r59(proc_1line.encode('utf-8'), '.sv').decode('utf-8')
            self.assertEqual(run_rules('p1_fix.sv', p1_fixed, ['R59', 'R63']), {'R59': [], 'R63': []})

            self.assertEqual(len(run_rules('tc.sv', trailing_colon, ['R59'])['R59']), 4)
            tc_fixed = fix_r59(trailing_colon.encode('utf-8'), '.sv').decode('utf-8')
            self.assertEqual(run_rules('tc_fix.sv', tc_fixed, ['R59']), {'R59': []})

            self.assertTrue(len(run_rules('iec.sv', inline_end_colon, ['R59'])['R59']) >= 1)
            iec_fixed = fix_r59(inline_end_colon.encode('utf-8'), '.sv').decode('utf-8')
            self.assertEqual(run_rules('iec_fix.sv', iec_fixed, ['R59']), {'R59': []})

            self.assertEqual(run_rules('ex.sv', exempt_ok, ['R59']), {'R59': []})

            self.assertTrue(run_rules('sc_bad.sv', scheme_c_bad, ['R59'])['R59'])
            sc_fixed = fix_r59(scheme_c_bad.encode('utf-8'), '.sv').decode('utf-8')
            self.assertIn("        div_cnt <=  (a != 1'b0) ? 5'd20\n                :   5'd0;\n", sc_fixed)
            self.assertEqual(run_rules('sc_fix.sv', sc_fixed, ['R59', 'R63']), {'R59': [], 'R63': []})

    def test_r34_case_colon_comma_and_body_tab_stop(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        sys.path.insert(0, str(ROOT / 'tools/format_tidy/fpga_rtl_format_cleanup'))
        from fpga_rtl_format_cleanup_layout_r34 import fix as fix_r34

        cli = ROOT / 'scripts/fsk_wb.py'
        header = (
            "// Author : FSK\n"
            "module m (input logic clk, input logic rst_n, input logic [7:0] addr, "
            "input logic a, input logic b, output logic rd_hit, output logic y);\n"
            "typedef enum logic [1:0] {ST_IDLE = 2'd0, ST_RUN = 2'd1} state_t;\n"
            "state_t state, nxt_state;\n"
            "localparam logic [7:0] REG_CTRL = 8'h00;\n"
            "localparam logic [7:0] REG_STAT_TRIG_CNT = 8'h54;\n"
        )
        # 1) Multi-label comma + ':' table -> FAIL before fix, PASS after fix_r34
        table_bad = header + (
            "always_comb begin\n"
            "    rd_hit = 1'b0;\n"
            "    unique case (addr)\n"
            "        REG_CTRL,\n"
            "        REG_STAT_TRIG_CNT: rd_hit = 1'b1;\n"
            "        default : rd_hit = 1'b0;\n"
            "    endcase\n"
            "end\n"
            "endmodule\n"
        )
        # 2) FSM case with ': begin ... end' and nested if/else -> FAIL before fix, PASS R34/F1 after fix_r34
        fsm_bad = header + (
            "always_comb begin\n"
            "    nxt_state = state;\n"
            "    case (state)\n"
            "        ST_IDLE : begin\n"
            "            if (a) begin\n"
            "                nxt_state = ST_RUN;\n"
            "            end else begin\n"
            "                nxt_state = ST_IDLE;\n"
            "            end\n"
            "        end\n"
            "        ST_RUN : begin\n"
            "            nxt_state = ST_IDLE;\n"
            "        end\n"
            "        default : begin\n"
            "            nxt_state = ST_IDLE;\n"
            "        end\n"
            "    endcase\n"
            "end\n"
            "endmodule\n"
        )
        # 3) Multi-line header, EOL colon, multi-line single stmt, empty stmt, wider uniform 4-space tab stop -> PASS
        edge_cases = header + (
            "always_comb begin\n"
            "    y = 1'b0;\n"
            "    case ({\n"
            "        a,\n"
            "        b\n"
            "    })\n"
            "        2'b01       :\n"
            "            y = a\n"
            "              && b;\n"
            "        2'b10       :   y   =   a\n"
            "                            &&  b;\n"
            "        default     :   ;\n"
            "    endcase\n"
            "end\n"
            "endmodule\n"
        )
        with TemporaryDirectory() as tmp:
            def run_rules(name, text, rules):
                p = Path(tmp) / name
                p.write_text(text, encoding='utf-8', newline='\n')
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', *sum([['--rule', r] for r in rules], []),
                     '--json', '--root', tmp, str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return {r['rule_id']: r['findings'] for r in out['files'][0]['rules']}

            self.assertTrue(run_rules('tbl_bad.sv', table_bad, ['R34'])['R34'])
            tbl_fixed = fix_r34(table_bad.encode('utf-8'), '.sv').decode('utf-8')
            self.assertEqual(run_rules('tbl_fix.sv', tbl_fixed, ['R34', 'R41', 'R59', 'R63', 'V16']),
                             {'R34': [], 'R41': [], 'R59': [], 'R63': [], 'V16a': [], 'V16b': []})

            p_tidy = Path(tmp) / 'tbl_tidy.sv'
            p_tidy.write_text(table_bad, encoding='utf-8', newline='\n')
            tidy_proc = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R34', '--apply', '--root', tmp, str(p_tidy)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(tidy_proc.returncode, 0, tidy_proc.stdout + tidy_proc.stderr)
            self.assertEqual(run_rules('tbl_tidy.sv', p_tidy.read_text(encoding='utf-8'), ['R34']), {'R34': []})

            self.assertTrue(run_rules('fsm_bad.sv', fsm_bad, ['R34'])['R34'])
            fsm_fixed = fix_r34(fsm_bad.encode('utf-8'), '.sv').decode('utf-8')
            self.assertEqual(run_rules('fsm_fix.sv', fsm_fixed, ['R34', 'F1']), {'R34': [], 'F1': []})

            self.assertEqual(run_rules('edge_ok.sv', edge_cases, ['R34']), {'R34': []})

    def test_r08_assign_4space_tab_stop(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory

        cli = ROOT / 'scripts/fsk_wb.py'
        header = "// Author : FSK\nmodule m (input logic a, input logic b, output logic o_cmd_50_pulse_us, output logic o_rx_err_pulse);\n"
        # 1) max_lhs=24 ("assign o_cmd_50_pulse_us") -> 1 tab stop = col 28, RHS at col 32 (=   rhs) -> PASS
        tab_exact = header + (
            "assign o_cmd_50_pulse_us    =   a;\n"
            "assign o_rx_err_pulse       =   b;\n"
            "endmodule\n"
        )
        # 2) Over-padded tab stop (col 36 instead of exact next tab stop col 28) -> FAIL R08
        tab_wider = header + (
            "assign o_cmd_50_pulse_us            =   a;\n"
            "assign o_rx_err_pulse               =   b;\n"
            "endmodule\n"
        )
        # 2b) Single & grouped localparam over-padded -> FAIL R08, tidy -> exact 1 tab stop
        param_over = header + (
            "                localparam  int     unsigned                        CLK_FREQ_HZ             = 125_000_000;\n"
            "\n"
            "                localparam  logic   [7:0]                           CFG_ID          =   8'h08;\n"
            "                localparam  logic   [7:0]                           CFG_SUBID       =   8'h02;\n"
            "endmodule\n"
        )
        # 3) Off-grid (col 25 -> 1 space after name) -> FAIL R08
        off_grid = header + (
            "assign o_cmd_50_pulse_us = a;\n"
            "assign o_rx_err_pulse    = b;\n"
            "endmodule\n"
        )
        # 4) '=' on grid but RHS 1 space after '=' -> FAIL R08
        rhs_1space = header + (
            "assign o_cmd_50_pulse_us    = a;\n"
            "assign o_rx_err_pulse       = b;\n"
            "endmodule\n"
        )
        with TemporaryDirectory() as tmp:
            def run_r08(name, text):
                p = Path(tmp) / name
                p.write_text(text, encoding='utf-8', newline='\n')
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', '--rule', 'R08', '--json', '--root', tmp, str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return out['files'][0]['rules'][0]['findings']

            self.assertEqual(run_r08('tab_exact.sv', tab_exact), [])
            self.assertEqual(len(run_r08('tab_wider.sv', tab_wider)), 2)
            self.assertEqual(len(run_r08('param_over.sv', param_over)), 3)
            p_po = Path(tmp) / 'param_over_tidy.sv'
            p_po.write_text(param_over, encoding='utf-8', newline='\n')
            proc_po = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--apply', '--root', tmp, str(p_po)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_po.returncode, 0, proc_po.stdout + proc_po.stderr)
            po_text = p_po.read_text(encoding='utf-8')
            self.assertIn("CLK_FREQ_HZ =   125_000_000;\n", po_text)
            self.assertIn("CFG_ID      =   8'h08;\n", po_text)
            self.assertIn("CFG_SUBID   =   8'h02;\n", po_text)
            self.assertEqual(run_r08('param_over_ok.sv', po_text), [])

            # 2c) WAIVE line between assigns does not split group, and single assign aligns to exact 1 tab stop
            waive_assign = header + (
                "assign o_cmd_50_pulse_us            = a;\n"
                "// WAIVE[R20]: 同组无环依赖\n"
                "assign o_rx_err_pulse   =   b;\n"
                "\n"
                "assign single_sig                   = a;\n"
                "endmodule\n"
            )
            p_wa = Path(tmp) / 'waive_assign.sv'
            p_wa.write_text(waive_assign, encoding='utf-8', newline='\n')
            proc_wa = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--apply', '--root', tmp, str(p_wa)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_wa.returncode, 0, proc_wa.stdout + proc_wa.stderr)
            wa_text = p_wa.read_text(encoding='utf-8')
            self.assertIn("assign o_cmd_50_pulse_us    =   a;\n", wa_text)
            self.assertIn("assign o_rx_err_pulse       =   b;\n", wa_text)
            self.assertIn("assign single_sig   =   a;\n", wa_text)
            self.assertEqual(run_r08('waive_assign_ok.sv', wa_text), [])

            # 2d) Multi-line localparam continuations stay in the same group so '=' aligns across them
            ml_param = header + (
                "                localparam  int     unsigned                        RX_BYTE_TMO_CYC =\n"
                "                    (1 == 0) ? 0 : 1;\n"
                "                localparam  int     unsigned                        TMO_W   =\n"
                "                    (RX_BYTE_TMO_CYC <= 1) ? 1 : $clog2(RX_BYTE_TMO_CYC);\n"
                "endmodule\n"
            )
            p_ml = Path(tmp) / 'ml_param.sv'
            p_ml.write_text(ml_param, encoding='utf-8', newline='\n')
            proc_ml = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--apply', '--root', tmp, str(p_ml)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_ml.returncode, 0, proc_ml.stdout + proc_ml.stderr)
            ml_text = p_ml.read_text(encoding='utf-8')
            self.assertIn("RX_BYTE_TMO_CYC =\n", ml_text)
            self.assertIn("TMO_W           =\n", ml_text)
            self.assertEqual(run_r08('ml_param_ok.sv', ml_text), [])
            bad_hits = run_r08('off_grid.sv', off_grid)
            self.assertEqual(len(bad_hits), 2, bad_hits)
            self.assertEqual(len(run_r08('rhs_1space.sv', rhs_1space)), 2)

            p_tidy = Path(tmp) / 'tidy_r08.sv'
            p_tidy.write_text(off_grid, encoding='utf-8', newline='\n')
            proc = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--apply', '--root', tmp, str(p_tidy)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            self.assertEqual(run_r08('tidy_r08.sv', p_tidy.read_text(encoding='utf-8')), [])

    def test_r08_params_r06_r03_fixers_and_no_v5_fixer(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory
        sys.path.insert(0, str(ROOT / 'tools/format_tidy/fpga_rtl_format_cleanup'))
        from fpga_rtl_format_cleanup_common import load_fixers
        from fpga_rtl_format_cleanup import ORDER

        self.assertNotIn('V5', load_fixers())
        self.assertNotIn('V5', ORDER)

        cli = ROOT / 'scripts/fsk_wb.py'
        # 1) R08 on localparam group (including folded V15 line)
        param_bad = (
            "// Author : FSK\n"
            "module m (input logic a, output logic b);\n"
            "localparam int SHORT_P = 8'd1;\n"
            "localparam int LONGER_P = 8'd2;\n"
            "localparam int FOLDED_P =\n"
            "                    8'd3;\n"
            "endmodule\n"
        )
        # 2) R06 on ordinary misaligned ports, localparam, and internal register
        r06_bad = (
            "// Author : FSK\n"
            "`resetall\n"
            "`timescale 1ns/1ps\n"
            "`default_nettype none\n\n"
            "//==================================================================================//\n"
            "//    Interface                                                                     //\n"
            "//==================================================================================//\n"
            "module m (\n"
            "  input wire i_clk,\n"
            "  input wire [7:0] i_data,\n"
            "  output logic o_vld\n"
            ");\n"
            "//==================================================================================//\n"
            "//    Local Parameters                                                              //\n"
            "//==================================================================================//\n"
            "                localparam int P_W = 8;\n"
            "//==================================================================================//\n"
            "//    Registers                                                                     //\n"
            "//==================================================================================//\n"
            "                logic [7:0] data_r;\n"
            "endmodule\n"
        )
        # 3) R03 on prologue gap + Interface box gap
        r03_bad = (
            "// Author : FSK\n"
            "`resetall\n\n"
            "`timescale 1ns/1ps\n"
            "`default_nettype none\n"
            "//==================================================================================//\n"
            "//    Interface                                                                     //\n"
            "//==================================================================================//\n"
            "module m (input logic i_clk);\n"
            "endmodule\n"
        )
        with TemporaryDirectory() as tmp:
            def run_check(name, text, rule):
                p = Path(tmp) / name
                p.write_text(text, encoding='utf-8', newline='\n')
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', '--rule', rule, '--json', '--root', tmp, str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return out['files'][0]['rules'][0]['findings']

            def run_tidy(name, text, rule):
                p = Path(tmp) / name
                p.write_text(text, encoding='utf-8', newline='\n')
                proc = subprocess.run(
                    [sys.executable, '-B', str(cli), 'tidy', '--rule', rule, '--apply', '--root', tmp, str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                return p.read_text(encoding='utf-8')

            self.assertTrue(run_check('p_bad.sv', param_bad, 'R08'))
            p_fixed = run_tidy('p_tidy.sv', param_bad, 'R08')
            self.assertIn('localparam int FOLDED_P =\n', p_fixed)
            self.assertIn("localparam int SHORT_P  =   8'd1;\n", p_fixed)
            self.assertEqual(run_check('p_ok.sv', p_fixed, 'R08'), [])

            self.assertTrue(run_check('r06_bad.sv', r06_bad, 'R06'))
            r06_fixed = run_tidy('r06_tidy.sv', r06_bad, 'R06')
            self.assertEqual(run_check('r06_ok.sv', r06_fixed, 'R06'), [])

            self.assertTrue(run_check('r03_bad.sv', r03_bad, 'R03'))
            r03_fixed = run_tidy('r03_tidy.sv', r03_bad, 'R03')
            self.assertEqual(run_check('r03_ok.sv', r03_fixed, 'R03'), [])

    def test_r07_instance_port_4space_tab_stop(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory

        cli = ROOT / 'scripts/fsk_wb.py'
        header = (
            "// Author : FSK\n"
            "module m (input logic i_rst, input logic tx_lite_fill_done_valid, output logic lite_tx_heartbeat_enable);\n"
        )
        # ')' at col 95 (not 4-space tab stop) -> FAIL R07; tidy -> ')' at col 96 (0-based) -> PASS R07 & R27
        inst_bad = header + (
            "sub u_sub (\n"
            "    .i_cfg_reset                                                    ( i_rst                    ),\n"
            "    .i_tx_fill_done_valid                                           ( tx_lite_fill_done_valid  ),\n"
            "    .o_hb_enable                                                    ( lite_tx_heartbeat_enable )\n"
            ");\n"
            "endmodule\n"
        )
        inst_wider_ok = header + (
            "sub u_sub (\n"
            "    .i_cfg_reset                                                    ( i_rst                         ),\n"
            "    .i_tx_fill_done_valid                                           ( tx_lite_fill_done_valid       ),\n"
            "    .o_hb_enable                                                    ( lite_tx_heartbeat_enable      )\n"
            ");\n"
            "endmodule\n"
        )
        with TemporaryDirectory() as tmp:
            def run_rules(name, text, rules):
                p = Path(tmp) / name
                p.write_text(text, encoding='utf-8', newline='\n')
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', *sum([['--rule', r] for r in rules], []),
                     '--json', '--root', tmp, str(p)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return {r['rule_id']: r['findings'] for r in out['files'][0]['rules']}

            self.assertEqual(len(run_rules('bad.sv', inst_bad, ['R07'])['R07']), 3)
            p_tidy = Path(tmp) / 'tidy.sv'
            p_tidy.write_text(inst_bad, encoding='utf-8', newline='\n')
            proc = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R07', '--apply', '--root', tmp, str(p_tidy)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            fixed_text = p_tidy.read_text(encoding='utf-8')
            self.assertIn('( lite_tx_heartbeat_enable  )\n', fixed_text)
            self.assertEqual(run_rules('fixed.sv', fixed_text, ['R07', 'R27']), {'R07': [], 'R27': []})
            # Over-padded ')' at col 100 instead of exact next tab stop col 96 -> FAIL R07
            self.assertEqual(len(run_rules('wider.sv', inst_wider_ok, ['R07'])['R07']), 3)

    def test_batch2_fixers_and_v27_v28_guardrails(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory

        cli = ROOT / 'scripts/fsk_wb.py'
        box_hdr = (
            "//==================================================================================//\n"
            "//    Sequential Logic                                                              //\n"
            "//==================================================================================//\n"
        )
        dirty = (
            "// Author : FSK\n"
            "module m #(parameter int DEPTH = 8) (input logic i_clk, input logic i_rst, input logic [7:0] i_a, output logic [7:0] o_b);\n"
            + box_hdr + "\n"
            "// DATA: 同步器与边界测试\n"
            "logic [7 : 0] tmp;\n"
            "logic [7:0] slice_v;\n"
            "assign slice_v = i_a[0+:4];\n"
            "always_ff @ (posedge i_clk) begin\n"
            "    if(i_rst) begin\n"
            "        tmp <= 8'd0;\n"
            "    end else begin\n"
            "        tmp <= i_a;\n"
            "    end\n"
            "end\n"
            "// DATA: 第二过程块缺少空行\n"
            "always_comb begin\n"
            "    o_b = tmp;\n"
            "end\n"
            "sub u_sub (\n"
            "    .i_a(i_a) ,\n"
            "    .o_b(o_b)\n"
            ");\n"
            "endmodule\n"
        )
        guard_src = (
            "// Author : FSK\n"
            "module g #(parameter int DEPTH = 8, parameter int MIN2 = 4) (input logic i_clk);\n"
            "localparam int W_BAD = $clog2(DEPTH);\n"
            "localparam int W_OK1 = (DEPTH <= 1) ? 1 : $clog2(DEPTH);\n"
            "localparam int W_OK2 = $clog2(DEPTH) + 1;\n"
            "// WAIVE[V28]: 架构保证 MIN2 >= 2\n"
            "localparam int W_WAIVE = $clog2(MIN2);\n"
            "logic sig_meta;\n"
            "(* ASYNC_REG = \"TRUE\" *)\n"
            "logic ok_sync;\n"
            "// WAIVE[V27]: 非跨时钟域普通标志\n"
            "logic local_sync;\n"
            "endmodule\n"
        )
        with TemporaryDirectory() as tmp:
            p_dirty = Path(tmp) / 'dirty.sv'
            p_dirty.write_text(dirty, encoding='utf-8', newline='\n')
            rules = ['R22', 'R23', 'R24', 'R27', 'R28', 'R33']
            before = json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', *sum([['--rule', r] for r in rules], []),
                 '--json', '--root', tmp, str(p_dirty)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']
            for r in before:
                self.assertTrue(r['findings'], f"expected finding before tidy for {r['rule_id']}")

            proc = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', *sum([['--rule', r] for r in rules], []),
                 '--apply', '--root', tmp, str(p_dirty)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            after = json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', *sum([['--rule', r] for r in rules], []),
                 '--json', '--root', tmp, str(p_dirty)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']
            for r in after:
                self.assertEqual(r['findings'], [], f"expected 0 findings after tidy for {r['rule_id']}")

            p_g = Path(tmp) / 'guard.sv'
            p_g.write_text(guard_src, encoding='utf-8', newline='\n')
            g_out = {r['rule_id']: r for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'V27', '--rule', 'V28',
                 '--json', '--root', tmp, str(p_g)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertEqual(len(g_out['V27']['findings']), 1)
            self.assertIn('sig_meta', g_out['V27']['findings'][0]['reason'])
            self.assertEqual(len(g_out['V28']['findings']), 1)
            self.assertIn('DEPTH', g_out['V28']['findings'][0]['reason'])

            # Custom typedef internal declaration in Registers indented at col 5 -> FAIL R06, tidy -> col 17 & col 69
            r06_custom = (
                "// Author : FSK\n"
                "module m (input logic i_clk);\n"
                "//==================================================================================//\n"
                "//    Registers                                                                     //\n"
                "//==================================================================================//\n"
                "// PROTO: 锁存的 AXI-Lite 子系统数据类型\n"
                "    c2d_axil_type_t                                                 axil_type;\n"
                "endmodule\n"
            )
            p_r06 = Path(tmp) / 'r06_custom.sv'
            p_r06.write_text(r06_custom, encoding='utf-8', newline='\n')
            r06_before = json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'R06', '--json', '--root', tmp, str(p_r06)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules'][0]['findings']
            self.assertEqual(len(r06_before), 1)
            proc_r06 = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R06', '--apply', '--root', tmp, str(p_r06)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_r06.returncode, 0, proc_r06.stdout + proc_r06.stderr)
            r06_after_text = p_r06.read_text(encoding='utf-8')
            self.assertIn("                c2d_axil_type_t                                     axil_type;\n", r06_after_text)
            r06_after = json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'R06', '--json', '--root', tmp, str(p_r06)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules'][0]['findings']
            self.assertEqual(r06_after, [])

            # Stranded logical continuation '||' must snap to '=' col (R59), and bare blank line between assigns fails V10
            r59_v10_src = (
                "// Author : FSK\n"
                "module m (input logic a, input logic b, output logic o_arvalid, output logic o_y);\n"
                "//==================================================================================//\n"
                "//    Combinational Logic                                                           //\n"
                "//==================================================================================//\n"
                "// DATA: 逻辑续行与裸空行测试\n"
                "assign o_arvalid    =   a && b && (a || b)\n"
                "                                    ||  (a && b && (a || b) && (a || b) && (a || b) && (a || b) && (a || b) && (a || b));\n"
                "\n"
                "assign o_y  =   a;\n"
                "endmodule\n"
            )
            p_rv = Path(tmp) / 'r59_v10.sv'
            p_rv.write_text(r59_v10_src, encoding='utf-8', newline='\n')
            rv_before = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'R59', '--rule', 'V10', '--json', '--root', tmp, str(p_rv)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertEqual(len(rv_before['R59']), 1)
            self.assertEqual(len(rv_before['V10']), 1)
            proc_rv = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R59', '--apply', '--root', tmp, str(p_rv)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_rv.returncode, 0, proc_rv.stdout + proc_rv.stderr)
            self.assertIn("                    ||  (a && b", p_rv.read_text(encoding='utf-8'))

            # R29 enum member '=' alignment + fixer, and V12 vio_/ila_ board-only prefix check
            r29_src = (
                "// Author : FSK\n"
                "module m (input logic i_clk);\n"
                "//==================================================================================//\n"
                "//    Types                                                                         //\n"
                "//==================================================================================//\n"
                "                typedef enum logic [1:0] {\n"
                "                    ST_IDLE = 2'd0,\n"
                "                    ST_SEND_DATA = 2'd1\n"
                "                } state_t;\n"
                "//==================================================================================//\n"
                "//    Registers                                                                     //\n"
                "//==================================================================================//\n"
                "                logic                                               vio_bad_sig;\n"
                "endmodule\n"
            )
            p_r29 = Path(tmp) / 'r29_v12.sv'
            p_r29.write_text(r29_src, encoding='utf-8', newline='\n')
            r29_before = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'R29', '--rule', 'V12', '--json', '--root', tmp, str(p_r29)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            self.assertTrue(len(r29_before['R29']) >= 2)
            self.assertEqual(len(r29_before['V12']), 1)
            self.assertIn('vio_bad_sig', r29_before['V12'][0]['reason'])
            proc_r29 = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R29', '--apply', '--root', tmp, str(p_r29)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_r29.returncode, 0, proc_r29.stdout + proc_r29.stderr)
            r29_fixed = p_r29.read_text(encoding='utf-8')
            self.assertIn("                    ST_IDLE         =   2'd0,\n", r29_fixed)
            self.assertIn("                    ST_SEND_DATA    =   2'd1\n", r29_fixed)
            self.assertIn("                }   state_t;\n", r29_fixed)

    def test_review_hardening_r06_attr_r08_width_v27_v28(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory

        cli = ROOT / 'scripts/fsk_wb.py'
        with TemporaryDirectory() as tmp:
            # 1. R06 same-line attribute check + tidy
            src_r06 = (
                "// Author : FSK\n"
                "module m (\n"
                "    input       logic                                               i_clk\n"
                ");\n"
                "//==================================================================================//\n"
                "//    Registers                                                                     //\n"
                "//==================================================================================//\n"
                "// CDC: 两级同步\n"
                "    (* ASYNC_REG = \"TRUE\" *) logic req_meta;\n"
                "endmodule\n"
            )
            p_r06 = Path(tmp) / 'r06_attr.sv'
            p_r06.write_text(src_r06, encoding='utf-8', newline='\n')
            proc = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R06', '--apply', '--root', tmp, str(p_r06)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            out_r06 = json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'R06', '--json', '--root', tmp, str(p_r06)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)
            self.assertEqual(out_r06['files'][0]['rules'][0]['findings'], [])

            # 2. R08 fixer must not push <=128-col line past 128 cols (V15)
            long_lhs = 'o_' + 'a' * 112
            src_r08 = f"// Author : FSK\nmodule m;\nassign {long_lhs} = x;\nendmodule\n"
            p_r08 = Path(tmp) / 'r08_w.sv'
            p_r08.write_text(src_r08, encoding='utf-8', newline='\n')
            proc_r08 = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--dry-run', '--root', tmp, str(p_r08)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_r08.returncode, 0, proc_r08.stdout + proc_r08.stderr)
            self.assertNotIn('V15', proc_r08.stdout + proc_r08.stderr)

            # 3. V27 comment/multiline attribute + initializer/multi-decl & V28 comma/clog2 guard
            src_v = (
                "// Author : FSK\n"
                "module m # (\n"
                "                parameter   int                                     N   =   8\n"
                ") (\n"
                "    input       logic   [$clog2(N)-1:0]                             i_a,\n"
                "    input       logic   [(N > 1) ? $clog2(N) : 1 - 1:0]             i_b\n"
                ");\n"
                "                localparam  int                                     W   =   ($clog2(N) > 0) ? $clog2(N) : 1;\n"
                "    (* ASYNC_REG = \"TRUE\",\n"
                "       KEEP = \"TRUE\" *)\n"
                "    // CDC: 多行属性与注释间隔\n"
                "                logic                                               ok_meta;\n"
                "                logic                                               init_meta = 1'b0;\n"
                "                logic                                               a_meta, b_sync;\n"
                "endmodule\n"
            )
            p_v = Path(tmp) / 'v27_v28.sv'
            p_v.write_text(src_v, encoding='utf-8', newline='\n')
            out_v = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'V27', '--rule', 'V28', '--json', '--root', tmp, str(p_v)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            v27_msgs = ' '.join(f['reason'] for f in out_v['V27'])
            self.assertNotIn('ok_meta', v27_msgs)
            self.assertIn('init_meta', v27_msgs)
            self.assertIn('a_meta', v27_msgs)
            self.assertIn('b_sync', v27_msgs)
            self.assertEqual(len(out_v['V28']), 1)

            # 4. Round-2 P2/P3 edge cases:
            #    (a) R08 guard uses code width (ignores trailing comment)
            #    (b) V28 param-list $clog2(N) does not leak into single-port guard
            #    (c) V27 compact dim `logic [3:0]a_meta;` and scoped `pkg::state_t st_meta;`
            src_r08_cmt = f"// Author : FSK\nmodule m;\nassign {long_lhs} = x; // trailing comment pushes raw > 128\nendmodule\n"
            p_r08_cmt = Path(tmp) / 'r08_cmt.sv'
            p_r08_cmt.write_text(src_r08_cmt, encoding='utf-8', newline='\n')
            proc_cmt = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--dry-run', '--root', tmp, str(p_r08_cmt)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_cmt.returncode, 0, proc_cmt.stdout + proc_cmt.stderr)
            self.assertNotIn('V15', proc_cmt.stdout + proc_cmt.stderr)

            # Positive path: short code + long trailing comment (>128 raw, <=128 code) MUST still be aligned
            long_cmt = "c" * 120
            src_r08_pos = (
                "// Author : FSK\n"
                "module m;\n"
                f"assign o_short = x; // {long_cmt}\n"
                "endmodule\n"
            )
            p_r08_pos = Path(tmp) / 'r08_pos.sv'
            p_r08_pos.write_text(src_r08_pos, encoding='utf-8', newline='\n')
            proc_pos = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--apply', '--root', tmp, str(p_r08_pos)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_pos.returncode, 0, proc_pos.stdout + proc_pos.stderr)
            self.assertIn(f"assign o_short  =   x; // {long_cmt}\n", p_r08_pos.read_text(encoding='utf-8'))
            chk_pos = json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'R08', '--json', '--root', tmp, str(p_r08_pos)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)
            self.assertEqual(chk_pos['files'][0]['rules'][0]['findings'], [])

            # Discriminating R08 cases: (1) tab before '=' at 128-col boundary skipped; (2) already >128 line narrowed
            src_r08_tab = f"// Author : FSK\nmodule m;\nassign acd\t= {'x' * 113};\nendmodule\n"
            p_r08_tab = Path(tmp) / 'r08_tab.sv'
            p_r08_tab.write_text(src_r08_tab, encoding='utf-8', newline='\n')
            proc_tab = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--dry-run', '--root', tmp, str(p_r08_tab)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_tab.returncode, 0, proc_tab.stdout + proc_tab.stderr)
            self.assertNotIn('V15', proc_tab.stdout + proc_tab.stderr)

            src_r08_narrow = f"// Author : FSK\nmodule m;\nassign o_{'b' * 119}        = x;\nendmodule\n"
            p_r08_narrow = Path(tmp) / 'r08_narrow.sv'
            p_r08_narrow.write_text(src_r08_narrow, encoding='utf-8', newline='\n')
            proc_narrow = subprocess.run(
                [sys.executable, '-B', str(cli), 'tidy', '--rule', 'R08', '--apply', '--root', tmp, str(p_r08_narrow)],
                capture_output=True, text=True, encoding='utf-8',
            )
            self.assertEqual(proc_narrow.returncode, 0, proc_narrow.stdout + proc_narrow.stderr)
            self.assertIn(f"assign o_{'b' * 119}    =   x;\n", p_r08_narrow.read_text(encoding='utf-8'))

            src_v_edge = (
                "// Author : FSK\n"
                "module m # (\n"
                "                parameter   int                                     N   =   8,\n"
                "                parameter   int                                     W   =   $clog2(N)\n"
                ") (\n"
                "    input       logic   [(N > 1) ? 1 : 0]                           i_a\n"
                ");\n"
                "                localparam  int                                     W1  =   (N <= 1) ? 1 : ($clog2(N));\n"
                "                localparam  int                                     W2  =   (N <= 1) ? 1 : int'($clog2(N));\n"
                "                logic   [3:0]a_meta;\n"
                "                pkg::state_t                                        st_meta;\n"
                "sub #(.N(N), .W((N > 1) ? 1 : 0)) u_sub (.a($clog2(N)));\n"
                "endmodule\n"
            )
            p_ve = Path(tmp) / 'v_edge.sv'
            p_ve.write_text(src_v_edge, encoding='utf-8', newline='\n')
            out_ve = {r['rule_id']: r['findings'] for r in json.loads(subprocess.run(
                [sys.executable, '-B', str(cli), 'check', '--rule', 'V27', '--rule', 'V28', '--json', '--root', tmp, str(p_ve)],
                capture_output=True, text=True, encoding='utf-8',
            ).stdout)['files'][0]['rules']}
            ve_v27 = ' '.join(f['reason'] for f in out_ve['V27'])
            self.assertIn('a_meta', ve_v27)
            self.assertIn('st_meta', ve_v27)
            self.assertEqual(len(out_ve['V28']), 2)

    def test_v29_to_v33_and_r09_wildcard(self):
        import json
        import subprocess
        import sys
        from tempfile import TemporaryDirectory

        cli = ROOT / 'scripts/fsk_wb.py'
        with TemporaryDirectory() as tmp:
            bad_sv = (
                "// Author : FSK\n"
                "module m # (\n"
                "                parameter   int                                     CLK_FREQ_HZ =   100_000_000\n"
                ") (\n"
                "    input       logic                                               i_clk,\n"
                "    input       logic                                               i_en,\n"
                "    input       logic   [7:0]                                       i_a,\n"
                "    input       logic   [7:0]                                       i_b,\n"
                "    output      logic                                               o_clk_gated,\n"
                "    output      logic   [7:0]                                       o_q\n"
                ");\n"
                "                localparam  int                                     TICK_CYC    =   CLK_FREQ_HZ / 50;\n"
                "                logic   [7:0]                                       q_r;\n"
                "                logic   [7:0]                                       bcd_d;\n"
                "assign o_clk_gated  =   i_clk & i_en;\n"
                "assign bcd_d        =   i_a % 10;\n"
                "assign o_q          =   (i_a / i_b) + CNT_W'(1);\n"
                "function logic [7:0] bad_fn (input logic [7:0] x);\n"
                "    return x;\n"
                "endfunction\n"
                "initial begin\n"
                "    q_r = 8'd0;\n"
                "end\n"
                "always_comb begin\n"
                "    casex (i_a) // synopsys full_case\n"
                "        8'b1xxxxxxx: q_r = 8'd1;\n"
                "        default:     q_r = (i_a === 8'd0) ? 8'd2 : 8'd3;\n"
                "    endcase\n"
                "end\n"
                "always_ff @( posedge i_clk ) begin\n"
                "    q_r <= #1 i_a;\n"
                "end\n"
                "always_ff @( negedge i_clk ) begin\n"
                "    q_r <= i_b;\n"
                "end\n"
                "sub u_sub (.*);\n"
                "endmodule\n"
            )
            good_sv = (
                "// Author : FSK\n"
                "module m # (\n"
                "                parameter   int                                     CLK_FREQ_HZ =   100_000_000\n"
                ") (\n"
                "    input       logic                                               i_clk,\n"
                "    input       logic   [7:0]                                       i_a,\n"
                "    output      logic                                               o_clk,\n"
                "    output      logic   [7:0]                                       o_q\n"
                ");\n"
                "                localparam  int                                     TICK_CYC    =   CLK_FREQ_HZ / 50;\n"
                "                logic   [7:0]                                       q_r;\n"
                "                logic   [7:0]                                       mem [0:3];\n"
                "                logic   [7:0]                                       profile_clk_val;\n"
                "assign o_clk            =   i_clk;\n"
                "assign profile_clk_val  =   i_a & 8'h0F;\n"
                "assign o_q              =   (i_a % 10) + CNT_W'(1'b1) + int'(1);\n"
                "function automatic logic [7:0] good_fn (input logic [7:0] x);\n"
                "    return x;\n"
                "endfunction\n"
                "`ifdef SIM_INIT_X\n"
                "initial begin\n"
                "    mem[0] = 8'hxx;\n"
                "end\n"
                "`endif\n"
                "initial begin\n"
                "    $readmemh(\"rom.hex\", mem);\n"
                "end\n"
                "always_comb begin\n"
                "    casez (i_a)\n"
                "        8'b1???????: q_r = 8'd1;\n"
                "        default:     q_r = 8'd0;\n"
                "    endcase\n"
                "end\n"
                "always_ff @( posedge i_clk ) begin\n"
                "    q_r <= i_a;\n"
                "end\n"
                "// WAIVE[V32b]: 经评审的半周期外设采样路径\n"
                "always_ff @( negedge i_clk ) begin\n"
                "    q_r <= i_a;\n"
                "end\n"
                "`ifndef SYNTHESIS\n"
                "assert property (@(posedge i_clk) (o_q === 8'd0));\n"
                "`endif\n"
                "endmodule\n"
            )
            rules = ['R09', 'V29', 'V30', 'V31', 'V32', 'V33', 'V34']
            expected_atomic = [
                'R09', 'V29a', 'V29b', 'V30a', 'V30b', 'V30c', 'V30d',
                'V31', 'V32a', 'V32b', 'V33', 'V34',
            ]
            p_bad = Path(tmp) / 'bad.sv'
            p_good = Path(tmp) / 'good.sv'
            p_bad.write_text(bad_sv, encoding='utf-8', newline='\n')
            p_good.write_text(good_sv, encoding='utf-8', newline='\n')

            def run_set(path):
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', *sum([['--rule', r] for r in rules], []),
                     '--json', '--root', tmp, str(path)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return {r['rule_id']: r['findings'] for r in out['files'][0]['rules']}

            bad_res = run_set(p_bad)
            self.assertEqual(len(bad_res['R09']), 1)
            self.assertEqual(bad_res['R09'][0]['warning_level'], 'serious')
            self.assertEqual(len(bad_res['V29a']), 1)  # casex
            self.assertEqual(len(bad_res['V29b']), 1)  # full_case
            self.assertEqual(len(bad_res['V30a']), 1)  # #1
            self.assertEqual(len(bad_res['V30b']), 1)  # ===
            self.assertEqual(len(bad_res['V30c']), 0)  # no force/release in this fixture
            self.assertEqual(len(bad_res['V30d']), 1)  # initial
            self.assertEqual(len(bad_res['V31']), 1)  # static function
            self.assertEqual(len(bad_res['V32a']), 1)  # gated clk
            self.assertEqual(len(bad_res['V32b']), 1)  # mixed negedge
            self.assertEqual(len(bad_res['V33']), 1)  # i_a / i_b (NOT % 10, NOT CLK_FREQ_HZ / 50)
            self.assertEqual(len(bad_res['V34']), 1)  # CNT_W'(1) bare signed decimal size-cast

            good_res = run_set(p_good)
            for rid in expected_atomic:
                self.assertEqual(good_res[rid], [], f'{rid} unexpected findings: {good_res[rid]}')

    def test_v28_v33_v34_audit_edge_cases_and_rule_doc_examples(self):
        import json
        import subprocess
        import sys
        import tempfile
        cli = ROOT / 'scripts/fsk_wb.py'
        with tempfile.TemporaryDirectory() as tmp:
            v33_sv = (
                "// Author : FSK\n"
                "module m_v33_edge #(\n"
                "    parameter int n_lanes = 4\n"
                ") (\n"
                "    input  logic [7:0] i_a,\n"
                "    input  logic [7:0] i_b,\n"
                "    output logic [7:0] o_bad1,\n"
                "    output logic [7:0] o_bad2,\n"
                "    output logic [7:0] o_ok1,\n"
                "    output logic [7:0] o_ok2,\n"
                "    output logic [7:0] o_gen [0:1]\n"
                ");\n"
                "localparam int width = 8;\n"
                "assign o_bad1 = $unsigned(i_a) / i_b;\n"
                "assign o_bad2 = $unsigned(i_a / i_b);\n"
                "assign o_ok1  = i_a / width;\n"
                "assign o_ok2  = i_a / (width + n_lanes);\n"
                "genvar g;\n"
                "generate\n"
                "    for (g = 0; g < n_lanes / 2; g = g + 1) begin : g_lane\n"
                "        assign o_gen[g] = i_a / i_b;\n"
                "    end\n"
                "endgenerate\n"
                "always_comb begin\n"
                "    $display(\"%0d\", i_a / i_b);\n"
                "end\n"
                "endmodule\n"
            )
            v28_sv = (
                "// Author : FSK\n"
                "module m_v28_edge #(\n"
                "    parameter int D1 = 4,\n"
                "    parameter int D2 = 4,\n"
                "    parameter int D3 = 4,\n"
                "    parameter int D4 = 4,\n"
                "    parameter int OK1 = 4,\n"
                "    parameter int OK2 = 4,\n"
                "    parameter int OK3 = 4\n"
                ") ();\n"
                "localparam int W_BAD1 = (D1 >= 1) ? $clog2(D1) : 1;\n"
                "localparam int W_BAD2 = (1 <= D2) ? $clog2(D2) : 1;\n"
                "localparam int W_BAD3 = (D3 < 2) ? $clog2(D3) : 1;\n"
                "localparam int W_BAD4 = (D4 > 1) ? 1 : $clog2(D4);\n"
                "localparam int W_OK1  = (OK1 <= 1) ? 1 : $clog2(OK1);\n"
                "localparam int W_OK2  = (OK2 >= 2) ? $clog2(OK2) : 1;\n"
                "localparam int W_OK3  = ($clog2(OK3) > 0) ? $clog2(OK3) : 1;\n"
                "endmodule\n"
            )
            v34_sv = (
                "// Author : FSK\n"
                "module m_v34_edge ();\n"
                "typedef logic [7:0] byte8;\n"
                "typedef enum logic [1:0] { S0 = 2'd0, S1 = 2'd1 } my_state;\n"
                "localparam int CNT_W = 8;\n"
                "logic [7:0] a, b;\n"
                "my_state st;\n"
                "assign a  = byte8'(1);\n"
                "assign st = my_state'(1);\n"
                "assign b  = CNT_W'(1);\n"
                "endmodule\n"
            )
            for name, content in (('v33.sv', v33_sv), ('v28.sv', v28_sv), ('v34.sv', v34_sv)):
                (Path(tmp) / name).write_text(content, encoding='utf-8', newline='\n')

            def run_one(fname, rule):
                out = json.loads(subprocess.run(
                    [sys.executable, '-B', str(cli), 'check', '--rule', rule,
                     '--json', '--root', tmp, str(Path(tmp) / fname)],
                    capture_output=True, text=True, encoding='utf-8',
                ).stdout)
                return out['files'][0]['rules'][0]['findings']

            f_v33 = run_one('v33.sv', 'V33')
            self.assertEqual(len(f_v33), 3, f_v33)  # $unsigned(i_a)/i_b, $unsigned(i_a/i_b), generate body i_a/i_b

            f_v28 = run_one('v28.sv', 'V28')
            self.assertEqual(len(f_v28), 4, f_v28)
            reasons = ' '.join(f['reason'] for f in f_v28)
            for p in ('D1', 'D2', 'D3', 'D4'):
                self.assertIn(p, reasons)
            for p in ('OK1', 'OK2', 'OK3'):
                self.assertNotIn(p, reasons)

            f_v34 = run_one('v34.sv', 'V34')
            self.assertEqual(len(f_v34), 1, f_v34)
            self.assertIn("CNT_W'(1)", f_v34[0]['reason'])

        # Rule docs must not keep deprecated //---- or legacy 3-field assert comments in examples
        for rel in ('references/rules/naming.md', 'references/rules/rtl-constructs.md'):
            txt = (ROOT / rel).read_text(encoding='utf-8')
            self.assertNotIn('//---- ', txt, f'{rel} still contains deprecated //---- example')
        ag_txt = (ROOT / 'references/rules/assertions-and-guards.md').read_text(encoding='utf-8')
        self.assertNotIn('// 用途 :', ag_txt)
        self.assertIn('// ASSERT:', ag_txt)


if __name__ == '__main__':
    unittest.main()
