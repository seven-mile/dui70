"""Offline controls for runtime selection. No archived PE or Windows SDK needed."""
import json
import unittest

from build_runtime import ROOT, METHODS, action_slot, generate, select_method


class RuntimeContracts(unittest.TestCase):
    def test_pinned_methods(self):
        symbols = json.loads((ROOT / "pinned/symbols.json").read_text(encoding="utf-8"))["symbols"]
        names = {select_method(symbols, owner, name, count)[0]
                 for owner, items in METHODS.items() for name, count in items.items()}
        self.assertEqual(len(names), 17)
        self.assertIn("?Click@Button@DirectUI@@SA?AVUID@@XZ", names)

    def test_same_arity_is_not_a_tiebreaker(self):
        method = {"is_exported": True, "class": "Button", "member": "Click", "params": []}
        with self.assertRaisesRegex(SystemExit, "ambiguous"):
            select_method([method, method.copy()], "Button", "Click", 0)

    def test_implementation_cross_check(self):
        folded = ["DefaultAction", "GetBaseClass"]
        slots = [folded, "DefaultAction"]
        self.assertEqual(action_slot(slots, [10, 20], 20), 1)
        for pointers in ([20, 10], [20, 20], [10, 10], [10]):
            with self.assertRaisesRegex(SystemExit, "unambiguous"):
                action_slot(slots, pointers, 20)

    def test_shared_signature_drift(self):
        a = {"calls": {"f": ("symbol", "long", "int")}}
        for changed in [("other", "long", "int"), ("symbol", "void", "int"),
                        ("symbol", "long", "int*")]:
            with self.assertRaisesRegex(SystemExit, "changed"):
                generate([a, {"calls": {"f": changed}}])


if __name__ == "__main__":
    unittest.main()
