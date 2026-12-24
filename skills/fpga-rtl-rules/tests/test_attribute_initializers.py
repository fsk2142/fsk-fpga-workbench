from pathlib import Path
import sys
import unittest


CHECK_DIR = Path(__file__).resolve().parents[1] / "tools/format_tidy/fpga_rtl_format_check"
sys.path.insert(0, str(CHECK_DIR))
from fpga_rtl_format_common import Source
from fpga_rtl_format_check_construct_v20a import check


class AttributeInitializersTest(unittest.TestCase):
    def test_exemption_includes_initializers_with_their_own_attached_attributes(self):
        rtl = """// DECL_INIT_EXEMPT: 时钟尚未启动时保持复位。
                (* DONT_TOUCH = "TRUE" *)
                logic q = 1'b1;
                (* ASYNC_REG = "TRUE" *)
                logic [1:0] sync = 2'b11;
                (* DONT_TOUCH = "TRUE" *) logic other = 1'b1;
"""
        hits = list(check(Source(rtl.encode(), ".sv")))
        self.assertEqual([h.status for h in hits], ["info", "info", "info"])

    def test_blank_lines_and_directives_end_an_exemption(self):
        for boundary in ("\n", "`ifdef RESET\n"):
            with self.subTest(boundary=boundary):
                rtl = ('// DECL_INIT_EXEMPT: 时钟尚未启动时保持复位。\n'
                       '                (* ASYNC_REG = "TRUE" *)\n'
                       + boundary + "                logic q = 1'b1;\n")
                hits = list(check(Source(rtl.encode(), ".sv")))
                self.assertEqual([h.status for h in hits], ["review"])


if __name__ == "__main__":
    unittest.main()
