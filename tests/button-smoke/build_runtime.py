"""Generate one x64 Button call surface from two independently extracted pins."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

from build import ROOT, WIN7_X64, extract_pin, require
from target_abi import declarations

HERE = Path(__file__).resolve().parent
WIN11_X64 = "BBC649A131309E29AD6886673DF37824F8C9EBB15903A1A10AE0C833361EB24F"
# The sample chooses operations. The model supplies decoration, types and receiver.
METHODS = {
    "NativeHWNDHost": {"Create": 11, "Host": 1, "Destroy": 0, "GetHWND": 0, "ShowWindow": 1},
    "DUIXmlParser": {"Create": 5, "SetXML": 3, "CreateElement": 5, "Destroy": 0},
    "HWNDElement": {"Create": 6},
    "Element": {"FindDescendent": 1, "SetVisible": 1, "EndDefer": 1,
                "AddListener": 1, "RemoveListener": 1},
    "Button": {"Click": 0, "DefaultAction": 0},
}
PLAIN = ("InitThread", "UnInitThread", "UnInitProcessPriv", "RegisterAllControls", "StrToID")
VTABLE = "??_7Button@DirectUI@@6B@"


def select_method(symbols, owner, member, count):
    matches = [s for s in symbols if s["is_exported"] and s["class"] == owner
               and s["member"] == member and len(s["params"] or []) == count]
    require(len(matches) == 1, f"Missing or ambiguous {owner}::{member}/{count}")
    s = matches[0]
    args = list(s["params"] or [])
    if not s["is_static"]:
        require(not s["is_const"], "Unexpected const receiver")
        args.insert(0, f"DirectUI::{owner}*")
    return s["mangled"], s["return_type"], ", ".join(args)


def action_slot(slots, pointers, target):
    # A different slot can contain "DefaultAction" among many folded names.
    # Require the unique exported implementation AND a singleton slot name.
    candidates = [i for i, pointer in enumerate(pointers) if pointer == target]
    require(len(candidates) == 1 and len(slots) == len(pointers)
            and slots[candidates[0]] == "DefaultAction",
            "Need one unambiguous Button::DefaultAction")
    return candidates[0]


def profile(pin, dll, version):
    import pefile

    def read(name):
        return json.loads((pin / (name + ".json")).read_text(encoding="utf-8"))

    info = read("manifest")["dll"]
    require(info["arch"] == "x64" and info["sha256"] == hashlib.sha256(dll.read_bytes()).hexdigest().upper(),
            "Image identity mismatch")
    symbols = read("symbols")["symbols"]
    calls = {f"{owner}_{member}": select_method(symbols, owner, member, count)
             for owner, methods in METHODS.items() for member, count in methods.items()}
    prototypes = {}
    for decl in declarations(info):
        match = re.fullmatch(r"(.+?) WINAPI (\w+)\((.*)\);", decl)
        require(match, "Unrecognized C declaration")
        result, name, params = match.groups()
        prototypes[name] = (name, result, params)
    for name in PLAIN:
        calls[name] = prototypes[name]
    init = prototypes["InitProcessPriv"]
    require(init[1] == "long" and len(init[2].split(",")) == (4 if version == 8 else 5),
            "Unreviewed InitProcessPriv signature")

    table = read("vtable-slots")["classes"]["Button"]
    pe = pefile.PE(data=dll.read_bytes())
    exports = {s.name.decode(): s.address for s in pe.DIRECTORY_ENTRY_EXPORT.symbols if s.name and not s.forwarder}
    for name in [VTABLE, init[0], *(v[0] for v in calls.values())]:
        require(name in exports, f"Missing local export {name}")
    require(int(table["rva"], 16) == exports[VTABLE], "Button table identity mismatch")
    pointers = [pe.get_qword_at_rva(exports[VTABLE] + 8 * i) for i in range(len(table["slots"]))]
    target = pe.OPTIONAL_HEADER.ImageBase + exports[calls["Button_DefaultAction"][0]]
    slot = action_slot(table["slots"], pointers, target)
    return dict(image=info["file_version"], sha256=info["sha256"], version=version,
                slot=slot, init=init, calls=calls)


def generate(profiles):
    calls = profiles[0]["calls"]
    for p in profiles[1:]:
        require(calls == p["calls"], "A shared callable changed name or signature")
    lines = ["// Generated x64 Button call surface.", "struct Calls {"]
    for field, (_, result, params) in calls.items():
        lines.append(f"    {result} (*{field})({params}) = nullptr;")
    lines += ["    FARPROC* table = nullptr;", "    bool bind(HMODULE dll) {"]
    for field, (name, _, _) in calls.items():
        lines.append(f'        if (!resolve(dll, "{name}", {field})) return false;')
    lines += [f'        return resolve(dll, "{VTABLE}", table);', "    }", "};"]
    for p in profiles:
        name, result, params = p["init"]
        args = "nullptr, false, true" + (", true" if p["version"] == 14 else "")
        lines += [f'static HRESULT init{p["version"]}(HMODULE dll) {{',
                  f"    {result} (WINAPI *fn)({params}) = nullptr;",
                  f'    if (!resolve(dll, "{name}", fn)) return E_NOINTERFACE;',
                  f'    return fn({p["version"]}, {args});', "}"]
    lines.append("static const Profile profiles[] = {")
    for p in profiles:
        digest = ", ".join(f"0x{b:02x}" for b in bytes.fromhex(p["sha256"]))
        lines.append(f'    {{"{p["image"]}", {{{digest}}}, {p["slot"]}, init{p["version"]}}},')
    return "\n".join(lines + ["};", ""])


def build(pairs, out):
    import pefile

    out.mkdir(parents=True, exist_ok=True)
    profiles = []
    for (dll, pdb), digest, version in zip(pairs, (WIN7_X64, WIN11_X64), (8, 14), strict=True):
        require(hashlib.sha256(dll.read_bytes()).hexdigest().upper() == digest, "Unreviewed DLL")
        with tempfile.TemporaryDirectory(dir=out) as tmp:
            pin = extract_pin(Path(tmp), dll.resolve(), pdb.resolve())
            profiles.append(profile(pin, dll, version))
    (out / "calls.inc").write_text(generate(profiles), encoding="utf-8")
    (out / "profiles.json").write_text(json.dumps(profiles, indent=2), encoding="utf-8")
    exe = out / "Button.exe"
    flags = ["cl.exe", "/nologo", "/std:c++17", "/O1", "/MT", "/EHsc"]
    subprocess.run([*flags, "/c", HERE / "runtime/app.cpp"], cwd=out, check=True)
    subprocess.run([*flags, "/Zc:wchar_t-", f"/I{ROOT / 'DirectUI/include'}", f"/I{out}", "app.obj",
                    HERE / "runtime/window.cpp", "bcrypt.lib", "user32.lib", "ole32.lib",
                    "/FeButton.exe", "/link", "/subsystem:console,6.01"], cwd=out, check=True)
    pe = pefile.PE(data=exe.read_bytes())
    require(not hasattr(pe, "DIRECTORY_ENTRY_DELAY_IMPORT") and
            {m.dll.lower() for m in pe.DIRECTORY_ENTRY_IMPORT} <=
            {b"kernel32.dll", b"user32.dll", b"ole32.dll", b"bcrypt.dll"}, "Unexpected static dependency")
    print("Button.exe", hashlib.sha256(exe.read_bytes()).hexdigest())


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for arg in ("win7_dll", "win7_pdb", "win11_dll", "win11_pdb"):
        parser.add_argument(arg, type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / ".local" / "button-runtime")
    args = parser.parse_args()
    build([(args.win7_dll, args.win7_pdb), (args.win11_dll, args.win11_pdb)], args.out.resolve())
