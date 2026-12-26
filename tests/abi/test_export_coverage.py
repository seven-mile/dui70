"""Check the shipped PE inventory and simulate dropped model routes."""
import json
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools" / "dui-pipeline"))
from c_api import C_API_DECLS
import verify_codegen as verify


def load(key):
    return json.loads((ROOT / "pinned" / f"{key}.json").read_text(encoding="utf-8"))[key]


class CoverageTests(unittest.TestCase):
    def setUp(self):
        self.exports = load("exports")
        self.symbols = load("symbols")
        self.classes = set(load("classes"))
        self.declared = [d.split("WINAPI ")[1].split("(")[0] for d in C_API_DECLS]

    def check(self):
        return verify.check_coverage(self.exports, self.symbols, self.classes, self.declared)

    def test_inventory(self):
        self.check()

    def test_lost_owner(self):
        create = next(s for s in self.symbols if s["mangled"].startswith("?Create@AcceleratorBehavior@@"))
        create.update({"class": None, "kind": "free_function"})
        with self.assertRaisesRegex(ValueError, "Create@AcceleratorBehavior"):
            self.check()

    def test_missing_model_row(self):
        self.symbols.remove(next(s for s in self.symbols if s["is_exported"]))
        with self.assertRaisesRegex(ValueError, "model=0"):
            self.check()

    def test_missing_declaration(self):
        self.declared.pop()
        with self.assertRaisesRegex(ValueError, "routes=0"):
            self.check()

    def test_duplicate_pe_name(self):
        self.exports.append(self.exports[0])
        with self.assertRaisesRegex(ValueError, "PE=2"):
            self.check()

    def test_undefined_reference_is_not_a_definition(self):
        output = "000 0000 UNDEF notype External | ?missing\n001 0000 SECT1 notype External | ?defined"
        with patch.object(verify, "run", return_value=SimpleNamespace(stdout=output)):
            self.assertEqual(verify.obj_symbols(SimpleNamespace(dumpbin="dumpbin"), Path("x.obj")),
                             {"?defined"})


if __name__ == "__main__":
    unittest.main()
