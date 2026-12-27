"""Synthetic x64 code and pointer arrays. No symbol server or SDK required."""
from pathlib import Path
import struct
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dui-pipeline"))
from vtable_bounds import anonymous_bounds


class BoundsTests(unittest.TestCase):
    def scan(self, after="", kinds=(), target=0x2010, *, same=False, rex=0x48):
        base = 0x180000000
        blob = bytearray(128)
        struct.pack_into("<BBBi", blob, 0, rex, 0x8d, 5, target - 0x1007)
        code = bytes.fromhex(after)
        blob[7:7 + len(code)] = code
        for i, offset in enumerate((4, 8, 12, 12 if same else 16)):
            struct.pack_into("<Q", blob, 64 + 8 * i, base + 0x1000 + offset)
        symbols = [{"kind": "vftable", "rva": "0x2000"}]
        symbols.extend({"kind": k, "rva": hex(0x1000 + off)} for off, k in kinds)
        return anonymous_bounds(blob, [(0x1000, 64, 0, 64), (0x2000, 64, 64, 64)],
                                [(0x1000, 0x1040)], base, symbols)

    def test_independent_pointer_store(self):
        for code in ("48 89 03", "48 89 73 08 48 89 03", "bf 01 00 00 00 48 89 03",
                     "48 89 5c 24 48 48 89 44 24 20"):
            with self.subTest(code=code):
                self.assertEqual(self.scan(code), {0x2010: ("address-store", 0x1000)})

    def test_no_cut_on_lea_or_clobber(self):
        for code in ("", "48 89 0b", "48 89 c3", "b8 00 00 00 00 48 89 03",
                     "e8 00 00 00 00 48 89 03"):
            with self.subTest(code=code):
                self.assertFalse(self.scan(code))

    def test_extended_register_identity(self):
        self.assertFalse(self.scan("48 89 03", rex=0x4c))
        self.assertTrue(self.scan("4c 89 03", rex=0x4c))

    def test_keep_named_slots_even_after_unknowns(self):
        self.assertFalse(self.scan("48 89 03", [(16, "method")]))

    def test_require_distinct_static_targets_without_mixed_aliases(self):
        kinds = [(12, "static_method"), (16, "static_method")]
        self.assertEqual(self.scan(kinds=kinds), {0x2010: ("static-callbacks", 0x1000)})
        self.assertFalse(self.scan(kinds=kinds, same=True))
        self.assertFalse(self.scan(kinds=kinds + [(16, "method")]))
        self.assertFalse(self.scan(kinds=kinds[:1]))

    def test_skip_unaligned_and_named_starts(self):
        for target in (0x2011, 0x2000):
            self.assertFalse(self.scan("48 89 03", target=target))


if __name__ == "__main__":
    unittest.main()
