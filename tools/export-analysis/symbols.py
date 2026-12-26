"""Conservative x64 parameter counting for unambiguous public C++ functions."""
import re
import subprocess
from uuid import UUID


def check_identity(pe, pdb):
    record, = [item for item in pe.DIRECTORY_ENTRY_DEBUG if item.struct.Type == 2]
    raw = pe.get_data(record.struct.AddressOfRawData, record.struct.SizeOfData)
    summary = subprocess.check_output(["llvm-pdbutil", "dump", "-summary", str(pdb)], text=True)
    if raw[:4] != b"RSDS" or str(UUID(bytes_le=raw[4:20])) not in summary.lower():
        raise ValueError("DLL/PDB GUID mismatch")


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
