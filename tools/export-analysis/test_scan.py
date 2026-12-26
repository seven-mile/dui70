"""Instruction fixtures independent of product names, DLL and PDB."""
import unittest

from scan import Image


def analyze(code, depth=2, exclude_lea=False, memory_reads=False, pure_reads=False):
    image = Image.__new__(Image)
    image.pure_reads = pure_reads
    image.memory_reads = memory_reads or pure_reads
    image.exclude_lea = exclude_lea or image.memory_reads
    image.bytes = bytes.fromhex(code)
    image.ranges = [(0, len(image.bytes))]
    return image.analyze(0, depth)


class TestDataFlow(unittest.TestCase):
    def test_address_of_save_slot(self):
        code = "4c 89 44 24 18 48 8d 44 24 18 c3"
        self.assertEqual(analyze(code)["highest_slot"], 3)
        self.assertEqual(analyze(code, exclude_lea=True)["highest_slot"], 0)

    def test_compare_stack_operand(self):
        code = "44 39 64 24 58 c3"
        self.assertEqual(analyze(code)["highest_slot"], 0)
        self.assertEqual(analyze(code, memory_reads=True)["highest_slot"], 11)
        self.assertEqual(analyze("44 89 64 24 58 c3", memory_reads=True)["highest_slot"], 0)

    def test_zeroing_saved_slot(self):
        code = "4c 89 44 24 18 48 83 64 24 18 00 c3"
        self.assertEqual(analyze(code, memory_reads=True)["highest_slot"], 3)
        self.assertEqual(analyze(code, pure_reads=True)["highest_slot"], 0)
        self.assertEqual(analyze("80 7c 24 28 00 c3", pure_reads=True)["highest_slot"], 5)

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
