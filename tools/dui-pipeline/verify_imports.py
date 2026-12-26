"""Check the x64 import archive or independently verify PE section kinds."""
import argparse
import hashlib
import json
from pathlib import Path
import struct
import subprocess


PIN = Path(__file__).resolve().parents[2] / "pinned"


def imports(path):
    """Read short import records emitted by MSVC lib.exe for this def."""
    archive = path.read_bytes()
    if not archive.startswith(b"!<arch>\n"):
        raise ValueError("not a COFF archive")
    pos = 8
    result = {}
    while pos < len(archive):
        header = archive[pos:pos + 60]
        if header[58:] != b'`\n':
            raise ValueError(f"invalid archive member at {pos}")
        size = int(header[48:58])
        pos += 60
        data = archive[pos:pos + size]
        if len(data) != size:
            raise ValueError("truncated archive")
        pos += size + size % 2
        if not data.startswith(b"\0\0\xff\xff"):
            continue
        _, _, version, machine, _, length, _, flags = struct.unpack_from("<HHHHIIHH", data)
        if version or machine != 0x8664 or length != len(data) - 20:
            raise ValueError("invalid x64 short import header")
        name, dll, tail = data[20:].split(b"\0", 2)
        name = name.decode("ascii")
        if dll.lower() != b"dui70.dll" or tail or name in result:
            raise ValueError(f"unexpected or duplicate import {name}")
        # IMPORT_NAME (bits 2..4), and IMPORT_CODE or IMPORT_DATA (bits 0..1).
        if flags not in (4, 5):
            raise ValueError(f"unsupported import flags for {name}: {flags}")
        result[name] = flags == 5
    return result


def image(path):
    """Classify exports independently using the containing PE section."""
    blob = path.read_bytes()
    manifest = json.loads((PIN / "manifest.json").read_text(encoding="utf8"))
    if hashlib.sha256(blob).hexdigest() != manifest["dll"]["sha256"].lower():
        raise ValueError("unexpected DLL digest")
    pe, = struct.unpack_from("<I", blob, 60)
    machine, count, optional = struct.unpack_from("<HH12xH", blob, pe + 4)
    if machine != 0x8664:
        raise ValueError("expected AMD64 image")
    sections = []
    for i in range(count):
        size, start, flags = struct.unpack_from("<II20xI", blob, pe + 24 + optional + 40*i + 8)
        sections.append((start, start + size, bool(flags & 0x20000000)))
    result = {}
    for export in json.loads((PIN / "exports.json").read_text(encoding="utf8"))["exports"]:
        rva = int(export["rva"], 16)
        executable, = [x for lo, hi, x in sections if lo <= rva < hi]
        result[export["name"]] = not executable
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--lib", type=Path)
    source.add_argument("--dll", type=Path)
    args = parser.parse_args()
    rows = json.loads((PIN / "symbols.json").read_text(encoding="utf8"))["symbols"]
    expected = {s["mangled"]: s["kind"] in ("data", "vftable")
                for s in rows if s["is_exported"]}
    actual = imports(args.lib) if args.lib else image(args.dll)
    wrong = sorted(n for n in expected.keys() | actual.keys() if actual.get(n) != expected.get(n))
    if wrong:
        raise SystemExit(f"{len(wrong)} missing, extra or misclassified exports: {wrong[:5]}")
    if args.lib:
        # Also check the linker index rather than trusting archive members alone.
        output = subprocess.check_output(["dumpbin.exe", "/nologo", "/linkermember:1", args.lib])
        symbols = {line.split()[-1].decode("ascii", "replace")
                   for line in output.splitlines() if line.strip()}
        missing = {"__imp_" + n for n in expected} - symbols
        if missing:
            raise SystemExit(f"missing import pointers: {sorted(missing)[:5]}")
    print(f"Matched {len(expected)} exports including {sum(expected.values())} data imports")


if __name__ == "__main__":
    main()
