"""Synthetic controls and optional checks against a separately obtained DLL."""
from pathlib import Path
import re
import sys
import unittest
from types import SimpleNamespace

from iced_x86 import Register as R

import contracts
import profiles
from slots import solve
from flow import Value, walk
from properties import Switch, match_cache, recover
from recover import DEFAULT, analyze, signature, summarize

PIN = Path(__file__).resolve().parents[2] / "pinned"


class Controls(unittest.TestCase):
    def last(self, code):
        data = bytes.fromhex(code)
        return list(walk(data, 0, len(data), {R.RCX: Value("this")}))[-1][1]

    def test_stack_argument_evidence(self):
        def reads(code):
            data = bytes.fromhex(code)
            return contracts.startup(data, 0, len(data))["argument5_reads"]

        # push rbx / sub rsp,30h / mov dl,[rsp+60h]
        self.assertEqual(reads("53 48 83 ec 30 8a 54 24 60 c3")[0]["width"], 1)
        self.assertFalse(reads("88 54 24 28 c3"))  # store
        self.assertFalse(reads("eb 04 8a 54 24 28 c3"))  # unreachable
        self.assertFalse(reads("75 01 53 8a 54 24 28 c3"))  # disagreeing stack deltas

    def test_folded_targets(self):
        methods = ["b", "a", "c"]
        tables = [dict(slots=[10, 10, 20], implementations=dict(a=10, b=10, c=20))]
        self.assertEqual(solve(methods, tables, [])["status"], "ambiguous")
        calls = [dict(method="a", slot=0)]
        self.assertEqual(solve(methods, tables, calls)["order"], ["a", "b", "c"])
        for method, slot in [("a", 1), ("b", 0), ("c", 3)]:
            bad = calls + [dict(method=method, slot=slot)]
            self.assertEqual(solve(methods, tables, bad)["status"], "conflict")
        tables.append(dict(slots=[3, 4, 5], implementations=dict(a=4, b=3)))
        self.assertEqual(solve(methods, tables, [])["order"], ["b", "a", "c"])

    # Exchange sender and listener, then load the listener vptr.
    listener_setup = "48 89 cb 48 89 d1 48 89 da 48 8b 01 "

    @staticmethod
    def listener_sites(code, dispatch=()):
        image = contracts.Image.__new__(contracts.Image)
        image.data = bytes.fromhex(code)
        image.code = [(0, len(image.data))]
        image.dispatch = dispatch
        return list(contracts.calls(image, 0, "argument"))

    def test_receiver_provenance(self):
        sites, setup = self.listener_sites, self.listener_setup
        self.assertEqual(sites(setup + "ff 50 38 c3")[0]["slot"], 7)
        self.assertFalse(sites(setup + "48 89 d1 ff 50 38 c3"))  # wrong receiver
        self.assertFalse(sites(setup + "ff 50 39 c3"))  # unaligned
        self.assertFalse(sites(setup + "48 8b 00 e8 00 00 00 00 c3"))  # unrelated call

    def test_xfg_dispatch(self):
        sites, setup = self.listener_sites, self.listener_setup
        # XFG carries an extra type identifier. Only a declared dispatch
        # slot with the correct receiver, sender and target counts.
        base = 0x180000000
        cfg = SimpleNamespace(GuardCFDispatchFunctionPointer=base + 0x80,
                              GuardXFGDispatchFunctionPointer=base + 0x90,
                              GuardXFGTableDispatchFunctionPointer=base + 0xa0)
        slots = contracts.dispatch_rvas(cfg, base, 0x100)
        self.assertEqual(slots, {0x80, 0x90})
        self.assertFalse(contracts.dispatch_rvas(None, base, 0x100))
        cfg.GuardXFGDispatchFunctionPointer = None
        self.assertEqual(contracts.dispatch_rvas(cfg, base, 0x100), {0x80})
        self.assertFalse(contracts.dispatch_rvas(cfg, base, 0x84))
        indirect = "49 ba 01 02 03 04 05 06 07 08 48 8b 40 08 ff 15 70 00 00 00 c3"
        self.assertEqual(sites(setup + indirect, slots)[0]["slot"], 1)
        self.assertFalse(sites(setup + indirect, {0x80}))
        self.assertFalse(sites(setup + indirect.replace("70 00", "80 00"), slots))
        wrong = setup.replace("48 89 da", "48 89 ca")
        self.assertFalse(sites(wrong + indirect, slots))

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

    def test_runtime_profile(self):
        # Regenerate the pin in isolation. Both table identities and the complete
        # per-family row must be present, even when the runner uses Exact.
        generated = "\n".join(profiles.render([self.dll]))
        header = (PIN.parent / "DirectUI.Runtime/src/profiles.inc").read_text(encoding="utf-8")
        tables, row = generated.split("constexpr profile profiles[] = {\n")
        self.assertTrue(header.startswith(tables))
        self.assertIn(row.removesuffix("\n};"), header)

    def test_offline_contracts(self):
        report = contracts.analyze(self.dll.read_bytes())
        init = report["InitProcessPriv"]
        self.assertEqual([c["value"] for c in init["entry_comparisons"]], [14])
        self.assertEqual([r["width"] for r in init["argument5_reads"]], [1])
        listener = report["IElementListener"]
        self.assertEqual(listener["tables_only"]["status"], "ambiguous")
        self.assertEqual([c["slot"] for c in listener["calls"]], [0, 1, 4, 5])
        header = (PIN.parent / "DirectUI/include/Interfaces.h").read_text(encoding="utf-8")
        body = header.split("struct __declspec(novtable) IElementListener", 1)[1].split("};", 1)[0]
        order = re.findall(r"virtual \w+ (\w+)\(", body)
        self.assertEqual(listener["combined"]["order"], order)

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
