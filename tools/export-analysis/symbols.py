"""Conservative x64 parameter counting for unambiguous public C++ functions."""
import re
import subprocess
import sys
from hashlib import sha256
from pathlib import Path
from uuid import UUID


# Isolated replays copy the binary reader beside this script.
READER = Path(__file__).with_name("pdb_publics.py")
if not READER.exists():
    READER = Path(__file__).resolve().parents[1] / "dui-pipeline" / "pdb_publics.py"


def reader_digest():
    digest = sha256()
    for source in (Path(__file__), READER):
        digest.update(source.read_bytes().replace(b"\r\n", b"\n"))
    return digest.hexdigest()


def publics(pe, pdb, wanted):
    sys.path.insert(0, str(READER.parent))
    try:
        from pdb_publics import Publics
    finally:
        sys.path.pop(0)

    record, = [item for item in pe.DIRECTORY_ENTRY_DEBUG if item.struct.Type == 2]
    raw = pe.get_data(record.struct.AddressOfRawData, record.struct.SizeOfData)
    if len(raw) < 24 or raw[:4] != b"RSDS":
        raise ValueError("Expected an RSDS record")
    reader = Publics(pdb, guid=UUID(bytes_le=raw[4:20]), age=int.from_bytes(raw[20:24], "little"),
                     sections=[(s.VirtualAddress, max(s.Misc_VirtualSize, s.SizeOfRawData))
                               for s in pe.sections],
                     image_size=pe.OPTIONAL_HEADER.SizeOfImage)
    entries = {}
    for symbol in reader:
        if symbol.rva in wanted and symbol.flags & 2 and symbol.name.startswith("?"):
            entries.setdefault(symbol.rva, set()).add(symbol.name)
    return {rva: sorted(names) for rva, names in entries.items()}


def shape(name):
    result = subprocess.run(["llvm-undname", name], text=True, capture_output=True)
    lines = result.stdout.strip().splitlines()
    if result.returncode or len(lines) != 2 or lines[0] != name:
        return None
    text = lines[1]
    prefix, sep, rest = text.partition(" __cdecl ")
    if not sep or "(" not in rest or ")" not in rest:
        return None
    args = rest.split("(", 1)[1].rsplit(")", 1)[0]
    if any(token in args for token in ("(", ")", "...")):
        return None
    member = prefix.startswith(("public:", "private:", "protected:")) and "static " not in prefix
    ret = re.sub(r"^(?:public: |private: |protected: |static |virtual )+", "", prefix)
    if ret.startswith(("class ", "struct ", "union ")) and "*" not in ret and "&" not in ret:
        return None  # potential hidden return buffer
    params = []
    level = start = 0
    if args not in ("", "void"):
        for i, char in enumerate(args + ","):
            level += (char == "<") - (char == ">")
            if char == "," and not level:
                params.append(args[start:i].strip())
                start = i + 1
        if level or start != len(args) + 1:
            return None
    if member:
        params.insert(0, "this*")
    return {"signature": text, "slots": len(params), "parameters": params, "result": ret}


def infer(matches):
    candidates = {symbol for group in matches for symbol in group["names"]}
    if len(candidates) != 1:
        return None
    return shape(next(iter(candidates)))
