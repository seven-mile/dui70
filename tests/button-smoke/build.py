"""Build a Win7 x64 Button probe from an offline DLL/PDB pair. Never load the input DLL."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
TOOLS = ROOT / "tools" / "dui-pipeline"
sys.path.insert(0, str(TOOLS))
from target_abi import WIN7_X64


def require(condition, reason):
    if not condition:
        raise SystemExit(reason)


def check_layout(report, slots):
    rows = re.findall(r"^\s*(\d+)\s*\|\s*&DirectUI::(?:Button|Element)::(\S+)", report, re.M)
    require(len(rows) == len(slots), "MSVC Button table length mismatch")
    for index, (number, name) in enumerate(rows):
        entry = slots[index]
        expected = "_EButton" if name == "{dtor}" else name
        require(int(number) == index and expected in ([entry] if isinstance(entry, str) else entry),
                f"MSVC Button slot {index} does not match {entry}: {name}")


def check_binary(path, dll):
    from iced_x86 import Decoder, Mnemonic, OpKind
    import pefile

    image = pefile.PE(data=path.read_bytes())
    imports = {mod.dll.lower(): mod.imports for mod in image.DIRECTORY_ENTRY_IMPORT}
    require(set(imports) <= {b"kernel32.dll", b"user32.dll", b"ole32.dll", b"dui70.dll"},
            "unexpected dependency")
    names = {s.name for s in imports[b"dui70.dll"]}
    exports = {s.name for s in pefile.PE(data=dll.read_bytes()).DIRECTORY_ENTRY_EXPORT.symbols}
    require(None not in names and not names - exports, "ordinal or missing dui70 import")
    require(len(names) >= 6 and b"InitProcessPriv" in names and b"?Click@Button@DirectUI@@SA?AVUID@@XZ" in names,
            "missing Button probe imports")
    text = next(s for s in image.sections if s.Name.rstrip(b"\0") == b".text")
    hits = [hex(i.ip) for i in Decoder(64, text.get_data(), ip=text.VirtualAddress)
            if i.mnemonic == Mnemonic.CALL and i.op0_kind == OpKind.MEMORY
            and i.memory_displacement == 34 * 8]
    require(hits, "missing indirect call at Button slot 34")
    print(f"{len(names)} named dui70 imports verified; slot 34 call candidates: {hits}")


def stage(work, name, *args):
    subprocess.run([sys.executable, TOOLS / (name + ".py"), *args], check=True, cwd=work)


def extract_pin(work, dll, pdb):
    pin = work / "pinned"
    pin.mkdir()
    inventory = pin / "class-names.txt"
    shutil.copyfile(ROOT / "pinned" / inventory.name, inventory)

    stage(work, "extract", "--dll", dll, "--pdb", pdb, "--pinned", pin, "--build", work / "raw", "--new-pin")
    stage(work, "model", "--raw", work / "raw" / "extract-raw.json", "--inventory", inventory, "--pinned", pin)
    inputs = ["--dll", dll, "--symbols", pin / "symbols.json"]
    tables = pin / "vtable-slots.json"
    stage(work, "extract-vtable-slots", *inputs, "--slots", tables)
    return pin


def build(dll, pdb, out):
    require(hashlib.sha256(dll.read_bytes()).hexdigest().upper() == WIN7_X64,
            "Expected the reviewed x64 6.1.7600.16385 image")
    out.mkdir(parents=True, exist_ok=True)
    require(not (out / "dui70.dll").exists(), "Do not place the DLL alongside the executable")
    with tempfile.TemporaryDirectory(dir=out) as tmp:
        work = Path(tmp)
        pin = extract_pin(work, dll, pdb)
        tables = pin / "vtable-slots.json"
        arrays = pin / "dynarray-contracts.json"
        inputs = ["--dll", dll, "--symbols", pin / "symbols.json"]
        stage(work, "extract-dynarray-contracts", *inputs, "--out", arrays)
        doc = json.loads(arrays.read_text(encoding="utf-8"))
        require(len(doc["derived"]) == 6 and not doc["dropped"], "incomplete array evidence")
        stage(work, "regen", "--pinned", pin, "--out", work / "binding")
        inc = work / "binding" / "include"
        flags = ["cl.exe", "/nologo", "/std:c++17", "/O1", "/MT", "/EHsc", "/Zc:wchar_t-", f"/I{inc}"]
        subprocess.run([*flags, "/c", *sorted((work / "binding" / "src").glob("*.cpp"))], cwd=work, check=True)
        subprocess.run(["lib.exe", "/nologo", "/machine:x64", "/def:binding/dui70.def",
                        "/out:dui70.lib"], cwd=work, check=True)
        exe = "ButtonWin7.exe"
        result = subprocess.run([*flags, "/DDUI_LEGACY", "/d1reportSingleClassLayoutButton",
                                 Path(__file__).resolve().with_name("main.cpp"), "dui70.lib", "user32.lib",
                                 "ole32.lib", "/Fe" + exe, "/link", "/subsystem:console,6.01"],
                                cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        report = result.stdout.decode(errors="replace")
        require(result.returncode == 0, report)
        check_layout(report, json.loads(tables.read_text())["classes"]["Button"]["slots"])
        check_binary(work / exe, dll)
        (out / "layout.txt").write_text(report, encoding="utf-8")
        shutil.copyfile(arrays, out / arrays.name)
        shutil.copyfile(work / exe, out / exe)
        shutil.copyfile(Path(__file__).with_name("run.ps1"), out / "run.ps1")
        print("Built", out / exe)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll", type=Path)
    parser.add_argument("pdb", type=Path)
    parser.add_argument("--out", type=Path, default=ROOT / ".local" / "button-win7")
    args = parser.parse_args()
    build(args.dll.resolve(), args.pdb.resolve(), args.out.resolve())
