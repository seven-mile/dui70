"""Target selection, slot drift and insertion branch controls without a system DLL."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dui-pipeline"))
from emit_headers import ELEMENT_PILOT_SLOT_ORDER, assert_element_pilot_migration
from legacy_arrays import ArrayEvidence
from target_abi import BUTTON_CLASSES, WIN7_ABSENT, WIN7_X64, declarations, selected_classes


class LegacyContracts(unittest.TestCase):
    def test_image_selection(self):
        dll = {"sha256": WIN7_X64, "file_version": "6.1.7600.16385"}
        self.assertEqual(selected_classes(dll, BUTTON_CLASSES, None), list(BUTTON_CLASSES))
        self.assertNotIn("initCommctl", declarations(dll)[0])
        with self.assertRaises(SystemExit):
            selected_classes(dll, BUTTON_CLASSES, "Element,TouchButton")
        with self.assertRaises(SystemExit):
            declarations(dict(dll, sha256="0" * 64))

    def test_reordered_slots_with_unchanged_name_set(self):
        order = [name for name in ELEMENT_PILOT_SLOT_ORDER if name not in WIN7_ABSENT]
        slots = ["_EElement", *order]
        members = [dict(member=name, mangled="?" + name, kind="method", is_virtual=True, is_exported=True)
                   for name in order]
        assert_element_pilot_migration("Element", members, slots, True)
        with self.assertRaises(SystemExit):
            assert_element_pilot_migration("Element", members, slots)
        slots[22], slots[23] = slots[23], slots[22]
        with self.assertRaisesRegex(SystemExit, "slot 22"):
            assert_element_pilot_migration("Element", members, slots, True)

    def test_insertion_gate(self):
        # Synthetic masked-count test. Heap and count != capacity skip the call.
        evidence = object.__new__(ArrayEvidence)
        prefix = bytes.fromhex("41 bd ff ff ff 0f 8b 01 0f ba e0 1c 72 0f 44 21 e8 83 f8 02")
        suffix = bytes.fromhex("75 07 89 fa e8 00 00 00 00 c3")
        evidence.image = prefix + suffix
        self.assertEqual(evidence.growth(0), (2, 29, 17))
        evidence.image = prefix + b"\x77" + suffix[1:]
        with self.assertRaisesRegex(ValueError, "full-buffer test"):
            evidence.growth(0)


if __name__ == "__main__":
    unittest.main()
