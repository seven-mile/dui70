"""Synthetic MSF 7 fixtures. No SDK, LLVM, network or archived binaries required."""
from pathlib import Path
import struct
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch
import unittest
from uuid import UUID

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "tools" / "dui-pipeline"))
from extract import build, collect_publics, open_publics, parse_dumpbin_exports, pdb_msdl_slot
from repro import pdb_slot_from_rsds

GUID = UUID("ab009900-6754-4812-bfa7-1b89031d1e24")
PE = dict(pdb_guid=str(GUID), pdb_age=2, size_of_image=0x5000,
          sections=[dict(virtual_address="0x2000", virtual_size="0x2000", raw_size="0")])
PAGE = 512


class ExportNames(unittest.TestCase):
    def test_symbol_annotations_do_not_rename_folded_exports(self):
        plain = """1 0 00001100 ?A@@YAXXZ
2 1 00001100 ?B@@YAXXZ
3 2 00002200 Init
4 3 00003300 State"""
        annotated = """1 0 00001100 ?A@@YAXXZ = ?B@@YAXXZ (void B(void))
2 1 00001100 ?B@@YAXXZ = ?B@@YAXXZ (void B(void))
3 2 00002200 Init = Init
4 3 00003300 State = ?State@@3HA (int State)"""
        self.assertEqual(parse_dumpbin_exports(plain)[0], parse_dumpbin_exports(annotated)[0])
        exports, stats = parse_dumpbin_exports("5 4 00004400 Alias = Other.Target")
        self.assertEqual(exports[0]["forwarded"], "Other.Target")
        self.assertEqual(stats["forwarded"], 1)


def msf(streams):
    # Deliberately non-contiguous stream pages.
    pages = [bytearray(PAGE) for _ in range(5)]
    directory = struct.pack("<I", len(streams))
    directory += b"".join(struct.pack("<I", len(s)) for s in streams)
    for stream in streams:
        for start in range(0, len(stream), PAGE):
            directory += struct.pack("<I", len(pages))
            pages.extend([stream[start:start + PAGE].ljust(PAGE, b"\0"), bytes(PAGE)])
    pages[0][:32] = b"Microsoft C/C++ MSF 7.00\r\n\x1aDS\0\0\0"
    struct.pack_into("<6I", pages[0], 32, PAGE, 1, len(pages), len(directory), 0, 3)
    struct.pack_into("<I", pages[3], 0, 4)
    pages[4][:len(directory)] = directory
    return b"".join(pages)


def public(name, offset, section=1):
    payload = struct.pack("<HIIH", 0x110e, 2, offset, section) + name + b"\0"
    payload += bytes(-(len(payload) + 2) % 4)
    return struct.pack("<H", len(payload)) + payload


def pdb(records, *, mapping=None, reverse=False, original=True, age=2, guid=GUID):
    info = struct.pack("<III16s", 20000404, 0, 7, guid.bytes_le)
    dbi = bytearray(64)
    struct.pack_into("<III", dbi, 0, 0xffffffff, 19990903, age)
    struct.pack_into("<H", dbi, 20, 4)
    debug = [0xffff] * 11
    if mapping is not None:
        debug[3 if reverse else 4] = 5
        if original:
            debug[10] = 6
    # Nonempty DBI substreams ensure the reader cannot assume a fixed offset.
    struct.pack_into("<I", dbi, 24, 8)
    struct.pack_into("<II", dbi, 48, 22, 4)
    dbi += bytes(12) + struct.pack("<11H", *debug)
    return msf([b"", info, b"", dbi, records, mapping or b"",
                struct.pack("<8sIII20x", b".text", 0x400, 0x1000, 0x400)])


class PdbTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / "test.pdb"

    def read(self, data):
        self.path.write_bytes(data)
        return open_publics(PE, self.path)

    def test_symbol_server_age_is_hexadecimal(self):
        for slot in (pdb_msdl_slot, pdb_slot_from_rsds):
            self.assertEqual(slot(str(GUID), 26), GUID.hex.upper() + "1A")

    def test_identity_and_discontiguous_records(self):
        records = struct.pack("<HH", 498, 0x110f) + bytes(496)
        records += public(b"a", 8) + public(b"b", 8) + public(b"a", 9)
        reader = self.read(pdb(records))
        self.assertEqual((reader.info_age, reader.age), (7, 2))
        self.assertEqual([(p.name, p.rva) for p in reader],
                         [("a", 0x2008), ("b", 0x2008), ("a", 0x2009)])

    def test_reject_wrong_guid_and_dbi_even_if_info_age_matches(self):
        with self.assertRaisesRegex(ValueError, "GUID"):
            self.read(pdb(b"", guid=UUID(int=0)))
        self.path.write_bytes(pdb(b"", age=3))
        with self.assertRaisesRegex(ValueError, "DBI age"):
            open_publics(dict(PE, pdb_age=7), self.path)

    def test_original_coordinates_boundaries_holes_and_reordering(self):
        mapping = struct.pack("<8I", 0x1010, 0x3000, 0x1020, 0, 0x1030, 0x2010, 0x1040, 0)
        records = b"".join(public(b"test", x) for x in (0, 16, 31, 32, 47, 48, 49, 64))
        reader = self.read(pdb(records, mapping=mapping))
        self.assertEqual([p.rva for p in reader],
                         [None, 0x3000, 0x300f, None, None, 0x2010, 0x2011, None])
        rows, _, _, meta = collect_publics(PE, self.path)
        self.assertTrue(meta["omap_from_src"])
        self.assertIsNone(rows[3]["rva"])
        self.assertEqual(rows[5]["rva"], "0x00002010")

    def test_invalid_addresses_do_not_wrap(self):
        reader = self.read(pdb(public(b"abs", 1, 0xffff) + public(b"past", 0xffffffff)))
        self.assertEqual([p.rva for p in reader], [None, None])

    def test_section_end_and_image_gaps(self):
        reader = self.read(pdb(public(b"end", 0x2000)))
        self.assertIsNone(next(iter(reader)).rva)
        mapping = struct.pack("<II", 0x1000, 0x1800)
        reader = self.read(pdb(public(b"gap", 1), mapping=mapping))
        self.assertIsNone(next(iter(reader)).rva)

    def test_bad_maps_do_not_fall_back_to_pe(self):
        for options in (dict(mapping=b"x"), dict(mapping=b""),
                        dict(mapping=bytes(16)), dict(mapping=bytes(8), original=False),
                        dict(mapping=bytes(8), reverse=True)):
            with self.subTest(options=options), self.assertRaises(ValueError):
                self.read(pdb(b"", **options))

    def test_truncated_file_and_invalid_stream(self):
        image = bytearray(pdb(public(b"test", 0)))
        with self.assertRaises(ValueError):
            self.read(image[:-1])
        struct.pack_into("<I", image, PAGE * 4 + 32, 0xfffffffe)
        with self.assertRaises(ValueError):
            self.read(image)

    def test_bad_records(self):
        for record in (b"\0", bytes(4), public(b"name", 1)[:-1],
                       struct.pack("<HH", 2, 0x110e), public(b"name", 1).rstrip(b"\0") + b"x"):
            with self.subTest(record=record), self.assertRaises(ValueError):
                list(self.read(pdb(record)))

    def test_new_pin_cannot_override_a_conflicting_address(self):
        self.path.write_bytes(pdb(public(b"function", 8)))
        dest = self.path.parent / "pin"
        args = SimpleNamespace(dll=str(self.path), pdb=self.path, pdb_publics=None,
                               build=str(self.path.parent), pinned=str(dest),
                               no_refresh=False, new_pin=True)
        export = {"mangled": "function", "rva": "0x00002009"}
        with patch("extract.pe_info", return_value=PE), \
                patch("extract.dumpbin_exports", return_value=("", "fixture")), \
                patch("extract.parse_dumpbin_exports", return_value=([export], {})):
            with self.assertRaisesRegex(ValueError, "address mismatch"):
                build(args)
        self.assertFalse(dest.exists())

    def test_text_is_not_an_address_source(self):
        dump = self.path.with_suffix(".txt")
        dump.write_text("4 | S_PUB32 [size = 16] " + chr(96) + "a" + chr(96)
                        + "\n flags = function, addr = 0001:8\n", encoding="utf8")
        self.assertIsNone(collect_publics(PE, None, dump)[0][0]["rva"])
        self.path.write_bytes(pdb(public(b"b", 8)))
        with self.assertRaisesRegex(ValueError, "names differ"):
            collect_publics(PE, self.path, dump)


if __name__ == "__main__":
    unittest.main()
