import sys
import unittest
from pathlib import Path

CHECKER = Path(__file__).resolve().parents[1] / "tools/format_tidy/fpga_rtl_format_check"
sys.path.insert(0, str(CHECKER))

from fpga_rtl_format_common import Source, inspect, load_rules


def findings(rule, rtl):
    source = Source(("// Author : FSK\n" + rtl).encode(), ".sv")
    return inspect(source, load_rules()[rule])["findings"]


class AttributeLayoutTests(unittest.TestCase):
    def test_standalone_attributed_declarations(self):
        rtl = ('module demo;\n'
               '                (* DONT_TOUCH = "has *) and (* inside" *)\n'
               '                (* max_fanout = 64 *)\n'
               '                logic   [7:0]                                       data = 0;\n'
               'endmodule\n')
        for rule in ("R05", "R06", "R46"):
            with self.subTest(rule=rule):
                self.assertEqual(findings(rule, rtl), [])

    def test_module_signal_attributes_need_column_17_and_adjacent_line(self):
        rtl = ('module demo;\n'
               '    (* DONT_TOUCH *)\n'
               '                logic                                               first;\n'
               '                (* max_fanout = 2 *)\n'
               '\n'
               '                wire                                                second;\n'
               '                (* keep *)  logic                                   third;\n'
               'endmodule\n')
        self.assertEqual([item["start"]["line"] for item in findings("R05", rtl)], [3, 5, 8])

    def test_attributed_signal_uses_module_declaration_columns(self):
        rtl = ('module demo;\n'
               '                (* max_fanout = 2 *)\n'
               '                    logic [7:0] data = 0;\n'
               'endmodule\n')
        self.assertEqual([(item["start"]["line"], item["start"]["column"])
                          for item in findings("R06", rtl)], [(4, 21), (4, 27), (4, 33)])

    def test_generate_attributes_follow_nested_declaration_indent(self):
        rtl = ('module demo;\n'
               'generate\n'
               '    if (1) begin : outer\n'
               '        (* keep *)\n'
               '        logic a;\n'
               '        if (1) begin : inner\n'
               '                (* keep = "nested" *)\n'
               '            wire b;\n'
               '        end\n'
               '    end\n'
               'endgenerate\n'
               'endmodule\n')
        self.assertEqual([item["start"]["line"] for item in findings("R05", rtl)], [8])
        self.assertEqual(findings("R06", rtl), [])

    def test_port_and_instance_attributes_stay_with_their_targets(self):
        rtl = ('module demo (\n'
               '    (* port_hint = "(*)" *)\n'
               '    input       wire                                                i_data\n'
               '    );\n'
               '(* instance_hint *)\n'
               'child u_child (\n'
               '    .i_data (i_data)\n'
               '    );\n'
               '(* instance_hint = "quoted *)" *) child u_other (\n'
               '    .i_data (i_data)\n'
               '    );\n'
               '                logic                                               state;\n'
               'endmodule\n')
        self.assertEqual(findings("R05", rtl), [])
        self.assertEqual(findings("R06", rtl), [])

    def test_r46_uses_lexical_attribute_delimiters_and_arbitrary_names(self):
        rtl = ('module demo;\n'
               '    // (*max_fanout*)\n'
               '    /* (*DONT_TOUCH*) */\n'
               '    localparam TEXT = "(*max_fanout*)";\n'
               '    always @(*) ;\n'
               '    always @(* ) ;\n'
               '    (*DONT_TOUCH = "quoted *)" *) logic a;\n'
               '    (* max_fanout = 2*) wire b;\n'
               '    (* \\vendor.hint  *) wire c;\n'
               '    (* any_attribute = "escaped \\" and *)" *) logic d;\n'
               'endmodule\n')
        self.assertEqual([item["start"]["line"] for item in findings("R46", rtl)], [8, 9, 10])


class DeclarationGroupTests(unittest.TestCase):
    def test_s5_prefix_heuristic_reports_located_advisory_in_every_module(self):
        for module in ("demo", "eth_tcp_top"):
            with self.subTest(module=module):
                rtl = (f"module {module};\n"
                       "//=======================//\n"
                       "// Registers             //\n"
                       "//=======================//\n"
                       "// CTRL: 定时与控制状态\n"
                       "                logic rto_count;\n"
                       "                logic rto_run;\n"
                       "                logic ack_count;\n"
                       "                logic ack_run;\n"
                       "endmodule\n")
                (item,) = findings("S5", rtl)
                self.assertEqual((item["status"], item["warning_level"]), ("advisory", None))
                self.assertEqual(item["start"]["line"], 6)
                self.assertIn("rto_*", item["reason"])
                self.assertIn("ack_*", item["reason"])


if __name__ == "__main__":
    unittest.main()
