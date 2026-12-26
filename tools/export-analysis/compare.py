"""Reveal export names only after checking the sealed prediction files."""
import argparse
from collections import Counter
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess

import pefile

from symbols import reader_digest

HERE = Path(__file__).resolve().parent
REVIEWS = {
    "reviewed": ("eeb9c1b431522df809c200b6bb014e39144ee092", "DirectUI/include/DirectUI.h"),
    "original": ("eb8dc6ad39f6504d947d3728a4dadb4047b22844", "DirectUI/DirectUI.h"),
    "draft": ("f6ba82a3dd16765b1bdf6a9ec718391fedac0f9f", "DirectUI/include/DirectUI.h"),
}


def prototype_set(commit, path, names):
    src = subprocess.check_output(["git", "show", f"{commit}:{path}"], cwd=HERE).decode("utf8")
    result = {}
    for line in src.splitlines():
        match = re.fullmatch(r"(.+?)\s+WINAPI\s+(\w+)\s*\((.*)\)\s*;", line.strip())
        if not match:
            continue
        ret, name, params = match.groups()
        if name not in names:
            continue
        if name in result:
            raise ValueError(f"Duplicate declaration: {name}")
        if any(c in params for c in "<>()"):
            raise ValueError(f"Nested declaration requires manual parsing: {line}")
        count = 0 if params.strip() in ("", "void") else len(params.split(","))
        result[name] = count, ret
    return result


def width(t):
    if "*" in t or "&" in t:
        return "gp64"
    return {"int": "gp32", "long": "gp32", "bool": "gp8", "unsigned short": "gp16",
            "void": "void"}.get(t, "unknown")


def fmt(n):
    return "–" if n is None else str(n)


def score(rows, refs):
    for label, ref in refs.items():
        subset = [(name, r) for name, r in rows if name in ref]
        print(label, "overlap", len(subset))
        for mode in ("local", "calls", "symbols"):
            tested = correct = 0
            differences = []
            for name, r in subset:
                if mode == "symbols" and not r["symbol_shape"]:
                    continue
                predicted = (r["symbol_shape"]["slots"] if mode == "symbols"
                             else r[mode]["highest_slot"])
                actual = ref[name][0]
                tested += 1
                correct += predicted == actual
                if predicted != actual:
                    differences.append(f"{name}({predicted}/{actual})")
            print(mode, correct, "/", tested, *differences)
    tally = Counter()
    for name, r in rows:
        if name not in refs["reviewed"]:
            continue
        expected = width(refs["reviewed"][name][1])
        if expected == "void":
            continue
        for key in ("local", "calls"):
            predicted = r[key]["return"]
            tally[key, "match" if predicted == expected else
                  "unknown" if predicted == "unknown" else "conflict"] += 1
    print("reviewed return widths", dict(tally))


def table(rows, refs):
    lines = [
        "# C export observations",
        "",
        "Each row is a Windows x64 export. Numbers are argument positions, "
        "including the receiver for member targets. Zero means no input observed. "
        "A dash means no matching declaration or no usable symbol. "
        "Return shows the last register write agreed on by the explored exits, "
        "in bits for general-purpose registers. See [method and limits](README.md).",
        "",
        "| Ordinal | Export | RVA | Local | Calls | Symbol | Reviewed | Original | Draft | Return |",
        "|---:|---|---|---:|---:|---:|---:|---:|---:|---|",
    ]
    signatures = []
    for name, r in rows:
        symbol = r["symbol_shape"]
        fields = [r["ordinal"], name, hex(r["chain"][0]), r["local"]["highest_slot"],
                  r["calls"]["highest_slot"], symbol["slots"] if symbol else None]
        fields.extend(ref.get(name, (None,))[0] for ref in refs.values())
        fields.append(r["calls"]["return"])
        lines.append("| " + " | ".join(map(fmt, fields)) + " |")
        if symbol:
            signatures.append(f"- {name} → {hex(r['symbols'][0]['rva'])} "
                              f"· {chr(96)}{symbol['signature']}{chr(96)}")
    lines.extend(["", "## Candidate C++ targets", "",
                  "These are decorated targets or same-address aliases, not C prototypes.", ""])
    return "\n".join(lines + signatures) + "\n"


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("dll", type=Path)
    p.add_argument("code", type=Path)
    p.add_argument("predictions", type=Path)
    p.add_argument("--table", type=Path)
    p.add_argument("--lea", type=Path)
    p.add_argument("--memory", type=Path)
    p.add_argument("--pure", type=Path)
    args = p.parse_args()
    baseline = json.loads((HERE / "baseline.json").read_text(encoding="utf8"))
    if sha256(args.dll.read_bytes()).hexdigest() != baseline["dll_sha256"]:
        raise SystemExit("DLL differs from the frozen run")

    def load(path, control=None):
        data = json.loads(path.read_bytes())
        if data["dll_sha256"] != baseline["dll_sha256"]:
            raise SystemExit(f"{path}: DLL mismatch")
        # Archived and current readers must both reproduce the frozen rows below.
        if data["symbol_reader_sha256"] not in (baseline["symbol_reader_sha256"], reader_digest()):
            raise SystemExit(f"{path}: unknown symbol reader")
        if data.get("control") != control:
            raise SystemExit(f"{path}: wrong experiment")
        return data

    def frozen(path, kind):
        data = load(path)
        if kind == "predictions" and data["pdb_sha256"] != baseline["pdb_sha256"]:
            raise SystemExit("PDB mismatch")
        digest = sha256(json.dumps(data["rows"], sort_keys=True).encode()).hexdigest()
        if digest != baseline[kind + "_rows_sha256"]:
            raise SystemExit(f"{path}: observations differ from the frozen run")
        return data["rows"]

    pure = frozen(args.code, "code")
    enriched = frozen(args.predictions, "predictions")
    names = {e.ordinal: e.name.decode("ascii") for e in pefile.PE(str(args.dll)).DIRECTORY_ENTRY_EXPORT.symbols
             if e.name and not e.name.startswith(b"?") and not e.forwarder}
    if [r["ordinal"] for r in enriched] != sorted(names):
        raise ValueError("export set mismatch")
    for a, b in zip(pure, enriched, strict=True):
        if any(b[k] != v for k, v in a.items()):
            raise ValueError("machine-code observations changed after symbol enrichment")
    rows = [(names[r["ordinal"]], r) for r in enriched]
    refs = {k: prototype_set(*rev, set(names.values())) for k, rev in REVIEWS.items()}
    score(rows, refs)
    for path, control in [(args.lea, "exclude-lea"), (args.memory, "memory-reads"),
                          (args.pure, "pure-reads")]:
        if not path:
            continue
        counts = {}
        for original, trial in zip(pure, load(path, control)["rows"], strict=True):
            if any(original[k] != trial[k] for k in ("ordinal", "chain")):
                raise ValueError("control export mismatch")
            name = names[trial["ordinal"]]
            before = original["calls"]["highest_slot"]
            after = counts[name] = trial["calls"]["highest_slot"]
            if before != after:
                print(control, name, before, "->", after)
        for label, ref in refs.items():
            hits = sum(counts[name] == decl[0] for name, decl in ref.items())
            print(control, label, hits, "/", len(ref))
    text = table(rows, refs)
    if args.table:
        args.table.write_text(text, encoding="utf8", newline="\n")


if __name__ == "__main__":
    main()
