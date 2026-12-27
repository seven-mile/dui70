"""Synthetic controls and optional checks against a separately obtained DLL."""
from pathlib import Path
import sys
import unittest

from iced_x86 import Register as R

from flow import Value, walk
from properties import Switch, match_cache, recover
from recover import DEFAULT, analyze, signature, summarize

PIN = Path(__file__).resolve().parents[2] / "pinned"


class Controls(unittest.TestCase):
    def last(self, code):
        data = bytes.fromhex(code)
        return list(walk(data, 0, len(data), {R.RCX: Value("this")}))[-1][1]

    def test_switch_limits_and_bypasses(self):
        table = Switch(7, 2, 0, 3, {8})
        data = bytes.fromhex("00 ff 00 34 12 00 00")
        self.assertEqual(table.case(data, 7), 0x1234)
        for selector in (0, 6, 8, 10):
            self.assertIsNone(table.case(data, selector))

    def test_require_two_matching_cache_arms(self):
        # mov ecx,[r13+20h] / ret and mov eax,[rbx+8] / mov [r13+20h],eax
        data = bytes.fromhex("cc 41 8b 4d 20 c3 8b 43 08 41 89 45 20 c3")
        self.assertEqual(match_cache(data, R.R13, 1, 6, 1)["offset"], 32)
        self.assertIsNone(match_cache(data, R.R13, 1, None, 1))
        changed = data[:-2] + bytes.fromhex("24 c3")
        self.assertIsNone(match_cache(changed, R.R13, 1, 6, 1))

    def test_reject_flag_of_non_boolean_property(self):
        data = bytes.fromhex("cc 41 f6 45 20 01 c3 8a 43 08 24 01 41 30 45 20 c3")
        self.assertEqual(match_cache(data, R.R13, 1, 7, 2)["mask"], 1)
        self.assertIsNone(match_cache(data, R.R13, 1, 7, 1))

    def test_alias_survives_call_only_in_nonvolatile_register(self):
        # mov rdi,rcx / mov r8,rcx / call / lea rdx,[rdi+20h] / ret
        state = self.last("48 89 cf 49 89 c8 e8 00 01 00 00 48 8d 57 20 c3")
        self.assertNotIn(R.R8, state)
        self.assertNotIn(R.RCX, state)
        self.assertEqual(state[R.RDX], Value("this", 32, 11))

    def test_partial_write_kills_pointer(self):
        self.assertNotIn(R.RCX, self.last("b1 01 c3"))

    def test_disagreeing_paths_drop_alias(self):
        # One path overwrites ECX, the other reaches the LEA directly.
        state = self.last("74 02 31 c9 4c 8d 41 10 c3")
        self.assertNotIn(R.R8, state)

    def test_indexed_memory_is_not_a_fixed_offset(self):
        self.assertNotIn(R.RAX, self.last("48 8d 44 d1 10 c3"))

    def test_bulk_zero_does_not_widen_a_scalar(self):
        facts = {8: [dict(role="constructor", width=8, value=0),
                     dict(role="getter", type="int", width=4)]}
        result = summarize(facts, [{"request": 16}], [{"offset": 0}])
        self.assertFalse(result["issues"])
        field = result["fields"][0]
        self.assertEqual(field["widths"], [4])
        self.assertEqual(field["bulk_widths"], [8])
        self.assertFalse(field["agreement"])

    def test_conflict_and_out_of_bounds(self):
        facts = {8: [dict(role="getter", type="int", width=4),
                     dict(role="parameter", type="bool", width=1)]}
        result = summarize(facts, [{"request": 10}], [{"offset": 0}])
        self.assertTrue(any("conflicting" in issue for issue in result["issues"]))
        self.assertTrue(any("outside" in issue for issue in result["issues"]))

    def test_comparison_ignores_code_locations_but_detects_layout_changes(self):
        def sig(offset, site):
            facts = {offset: [dict(role="getter", type="int", width=4, site=site)]}
            report = summarize(facts, [{"request": 32}], [{"offset": 0}])
            return signature({"classes": {"Example": report}})
        self.assertEqual(sig(4, 16), sig(4, 24))
        self.assertNotEqual(sig(4, 16), sig(8, 16))


class ImageChecks(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not hasattr(cls, "dll"):
            raise unittest.SkipTest("run with a DLL path to check a real image")
        cls.properties = recover(cls.dll, cls.pin)["properties"]
        cls.report = analyze(cls.dll, cls.pin, DEFAULT)["classes"]

    def field(self, cls, offset):
        return next(f for f in self.report[cls]["fields"] if f["offset"] == offset)

    def test_allocation_and_vptr(self):
        for cls, size in dict(Element=0xc8, Button=0xd0, TouchButton=0x170).items():
            result = self.report[cls]
            self.assertFalse(result["issues"])
            self.assertEqual({a["request"] for a in result["allocations"]}, {size})
            self.assertTrue(result["primary_vptr"])

    def test_element_animation_state(self):
        field = self.field("Element", 0x8c)
        self.assertEqual(field["hints"], ["PVLAnimationState"])
        self.assertEqual(field["types"], ["int"])
        self.assertEqual(field["agreement"], ["copy", "getter-parameter"])

    def test_specified_dispatch(self):
        alpha = self.properties["Element::Alpha"]
        self.assertEqual(alpha["image_selector"], 38)
        self.assertEqual(alpha["cache"]["offset"], 0x88)
        self.assertTrue(alpha["cache"]["getter_verified"])
        self.assertEqual(alpha["Set"]["level"], 1)
        self.assertTrue(alpha["Set"]["callee"].startswith("?_SetValue@Element@"))
        self.assertIsNone(self.properties["Element::Animation"]["cache"])
        for name, mask in (("Visible", 8), ("Selected", 16), ("KeyFocused", 32),
                           ("MouseFocused", 64)):
            link = self.properties["Element::" + name]["cache"]
            self.assertEqual((link["offset"], link["mask"]), (0x94, mask))

    def test_button_properties(self):
        for name in ("Pressed", "Captured"):
            row = self.properties["Button::" + name]
            self.assertEqual(row["image_selector"], 0)
            self.assertIsNone(row["cache"])
            self.assertEqual(row["Get"]["level"], 2)
            self.assertEqual(row["Set"]["level"], 1)
            self.assertTrue(row["Get"]["callee"].startswith("?GetValue@Element@"))
            self.assertTrue(row["Set"]["callee"].startswith("?_SetValue@Element@"))

    def test_button_context(self):
        field = self.field("Button", 0xc8)
        self.assertEqual(field["widths"], [4])
        self.assertEqual(field["types"], ["int"])
        self.assertEqual(field["agreement"], ["constructor", "copy", "read-write"])
        facts = {e["role"]: e for e in field["evidence"]}
        self.assertEqual(facts["constructor"]["value"], 0)
        ref = facts["reference"]
        self.assertTrue(ref["symbol"].startswith("?OnInput@Button@"))
        self.assertTrue(ref["callee"].startswith("?CheckContext@"))
        self.assertEqual(ref["argument"], 3)
        self.assertTrue(ref["address_site"] < ref["site"])

    def test_touch_button_enum(self):
        field = self.field("TouchButton", 0x148)
        self.assertEqual(field["widths"], [4])
        self.assertEqual(field["types"], ["enum DirectUI::TouchButton::ClickDevice"])
        self.assertIn("getter-parameter", field["agreement"])


if __name__ == "__main__":
    suite = unittest.defaultTestLoader.loadTestsFromTestCase(Controls)
    if len(sys.argv) > 1:
        ImageChecks.dll = Path(sys.argv[1])
        ImageChecks.pin = Path(sys.argv[2]) if len(sys.argv) > 2 else PIN
        suite.addTests(unittest.defaultTestLoader.loadTestsFromTestCase(ImageChecks))
    raise SystemExit(not unittest.TextTestRunner().run(suite).wasSuccessful())
