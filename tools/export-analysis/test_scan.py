"""Instruction fixtures independent of product names, DLL and PDB."""
import unittest

from scan import Image


def analyze(code, depth=2):
    image = Image.__new__(Image)
    image.bytes = bytes.fromhex(code)
    image.ranges = [(0, len(image.bytes))]
    return image.analyze(0, depth)


class TestDataFlow(unittest.TestCase):
    def test_no_return_definition(self):
        self.assertEqual(analyze("c3")["return"], "unknown")

    def test_shadow_save_is_not_a_use(self):
        self.assertEqual(analyze("48 89 54 24 10 c3")["highest_slot"], 0)

    def test_byte_result(self):
        self.assertEqual(analyze("85 c9 0f 95 c0 c3")["return"], "gp8")

    def test_stack_alias(self):
        self.assertEqual(analyze("48 8b c4 48 83 ec 38 8b 40 28 c3")["highest_slot"], 5)

    def test_stack_adjust(self):
        self.assertEqual(analyze("53 48 83 ec 20 8b 44 24 58 c3")["highest_slot"], 6)

    def test_output_pointer(self):
        args = analyze("48 89 11 c3")["inputs"]
        self.assertIn("write-address", args[0]["evidence"])
        self.assertNotIn("write-address", args[1]["evidence"])

    def test_forwarding(self):
        code = "e8 01 00 00 00 c3 48 8b 02 c3"
        self.assertEqual(analyze(code, 0)["highest_slot"], 0)
        self.assertEqual(analyze(code)["highest_slot"], 2)

    def test_call_clobber(self):
        self.assertEqual(analyze("ff d0 48 8b c1 c3")["highest_slot"], 0)

    def test_both_paths(self):
        self.assertEqual(analyze("85 c9 74 03 8b c2 c3 49 8b c0 c3")["return"], "unknown")

    def test_xmm(self):
        self.assertEqual(analyze("f3 0f 58 c1 c3")["highest_slot"], 2)


if __name__ == "__main__":
    unittest.main()
