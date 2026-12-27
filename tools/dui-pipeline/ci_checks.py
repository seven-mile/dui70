#!/usr/bin/env python3
"""CI gate helpers for the dui-pipeline (consumer only — never mutates the pipeline).

This module implements the *checkable* parts of the CI gates so that `ci.ps1`
stays a thin orchestrator. It never writes to `pinned/` or `DirectUI/`; the only
file it can create is the sha256 manifest (explicit `--write`).

Subcommands
    hash      verify (or --write) the sha256 manifest of pinned/
    struct    structural consistency: classes.json vs the generated tree
    totals    derive the expected modname / extern-C totals FROM pinned data
    headers   sample N generated headers and syntax-check them with cl.exe
    selftest  self-verification of this script's own verdict logic
    name_order        vtable slot-order diagnostic (report-only, permanently)

Exit codes: 0 = green, 1 = gate failed, 2 = usage / environment error.
All failure detail goes to stderr in the form
    GATE <id>: FAIL  expected=<..>  actual=<..>
so `ci.ps1` can surface "which gate, what was expected, what was seen".
"""
from __future__ import annotations

from mi_schema import MI_EMIT_SCHEMA_OK

import argparse
import hashlib
import json
import os
import random
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
DEFAULT_PINNED = REPO / "pinned"
DEFAULT_OUT = REPO / "DirectUI"
DEFAULT_MANIFEST = HERE / "pinned.sha256"

MANIFEST_HEADER = (
    "# sha256 manifest for pinned/ -- the frozen pipeline contract input.\n"
    "#\n"
    "# Hash covers LF-canonical content (CRLF normalised to LF) so the manifest is\n"
    "# checkout-independent: .gitattributes sets `* text=auto`, which rewrites line\n"
    "# endings on checkout under core.autocrlf=true. Hashing raw bytes would make\n"
    "# this gate pass in one working tree and fail in a fresh clone or on Linux.\n"
    "#\n"
    "# Regenerate ONLY when intentionally re-pinning:\n"
    "#   python tools/dui-pipeline/ci_checks.py hash --write\n"
    "# Format: <sha256>  <path relative to pinned/>  (sorted, LF, lowercase hex)\n"
)


def fail(gate: str, expected: str, actual: str, extra: str = "") -> None:
    print(f"GATE {gate}: FAIL  expected={expected}  actual={actual}", file=sys.stderr)
    if extra:
        print(extra.rstrip(), file=sys.stderr)


def ok(gate: str, msg: str) -> None:
    print(f"[ OK ] {gate}: {msg}")


def sha256_file(path: Path) -> str:
    """sha256 of the file's **LF-canonical** content.

    Why not raw bytes: `.gitattributes` declares `* text=auto`, so a checkout
    rewrites LF to CRLF under `core.autocrlf=true` (Windows default). Hashing raw
    bytes would make the manifest checkout-dependent -- it would pass in this
    working tree and FAIL in a fresh clone or on the Linux CI runner. The gate is
    about *content identity*, so we hash exactly what git considers the content:
    CRLF normalised to LF, which is what git stores and what a Linux checkout has.

    (Verified: this repo's worktree `pinned/manifest.json` is LF/836B while a
    fresh `git clone` on the same machine is CRLF/858B, yet `git diff` reports no
    change for a CRLF->LF rewrite. Normalising here reproduces git's own view.)
    """
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk.replace(b"\r\n", b"\n"))
    return h.hexdigest()


# ----------------------------------------------------------------- capi-evidence
# Each entry records a manually decoded parameter shape. Verify the
# symbol/RVA association before comparing counts and pointer positions.
# Neither the return ABI nor pointer depth follows from these checks.
CAPI_STRONG_EVIDENCE = {
    # export name -> (decorated symbol, param count, pointer param
    # positions as a set of 0-based indices, pointer TYPEDEF names --
    # SDK typedefs that denote pointers without a literal '*')
    "CreateDUIWrapperTouchEx":
        ("?CreateDUIWrapperTouchEx@DirectUI@@YAJPEAVElement@1@"
         "PEAVIXProviderCP@1@PEAPEAUIUnknown@@@Z", 3, {0, 1, 2}, set()),
    "DUI70_DUIXmlParserSetXMLFromResource":
        # long DUIXmlParser::SetXMLFromResource(u32, HINSTANCE, HINSTANCE)
        # -- thiscall member: resId value + 2 HINSTANCE pointer params.
        # The DECL adds the leading `parser` this-pointer and spells
        # the HINSTANCEs via the SDK typedef (a pointer type without
        # a literal '*'), so pointer-ness at decl positions {0, 2, 3}
        # is asserted with the typedef knowledge embedded here:
        # HINSTANCE == HINSTANCE__*.
        ("?SetXMLFromResource@DUIXmlParser@DirectUI@@QEAAJI"
         "PEAUHINSTANCE__@@0@Z", 4, {0, 2, 3}, {"HINSTANCE"}),
    "DUI70_RichTextCreate":
        ("?Create@RichText@DirectUI@@SAJPEAVElement@2@PEAKPEAPEAV32@@Z",
         3, {0, 1, 2}, set()),
    "DuiCreateObject":
        ("?DuiCreateObject@@YAJAEBU_GUID@@0PEAPEAX@Z", 3, {2}, set()),

}


def _decl_parts(decl: str):
    """The parameter texts of a C declaration, split at top-level
    commas. [''] for a void/empty parameter list."""
    m = re.match(r"^[^()]+?\((.*)\)\s*;\s*$", decl, re.S)
    if not m:
        return None
    params = m.group(1).strip()
    if params in ("", "void"):
        return []
    parts, depth, cur = [], 0, []
    for ch in params:
        if ch in "(<[":
            depth += 1
        elif ch in ")>]":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append("".join(cur).strip())
            cur = []
        else:
            cur.append(ch)
    parts.append("".join(cur).strip())
    return parts


def _decl_signature(decl: str):
    """Parse a C declaration like
    'long WINAPI DuiCreateObject(struct _GUID const&, struct _GUID
    const&, void** out);' into (name, param_count, pointer_positions).
    Reference parameters (T&) count as non-pointer positions; T* /
    T** count as pointer positions. Returns None if unparseable."""
    m = re.match(r"^[^()]+?\b(\w+)\s*\((.*)\)\s*;\s*$", decl, re.S)
    if not m:
        return None
    name = m.group(1)
    parts = _decl_parts(decl)
    if parts is None:
        return None
    ptr = {i for i, p in enumerate(parts) if "*" in p}
    return (name, len(parts), ptr)


def cmd_capi_evidence(args: argparse.Namespace) -> int:
    """Check the reviewed set and the same-address subset independently."""
    exports_p: Path = args.exports
    inc: Path = args.include
    hdr = inc / "DirectUI.h"
    if not exports_p.is_file():
        fail("CDeclarations", f"{exports_p}", "missing")
        return 2
    if not hdr.is_file():
        fail("CDeclarations", f"{hdr}", "missing")
        return 2
    try:
        exports = json.loads(exports_p.read_text(encoding="utf-8"))["exports"]
        src = hdr.read_text(encoding="utf-8")
    except (json.JSONDecodeError, OSError) as exc:
        fail("CDeclarations", "inputs parse", f"{exc}")
        return 2

    # plain-name exports and their RVAs
    plain = {e["name"]: int(e["rva"], 16) for e in exports
             if not e["name"].startswith("?")}
    # decorated symbols by RVA (to re-confirm the evidence table's
    # symbol really sits at the export RVA -- the table itself must
    # not drift from the pinned facts)
    syms = json.loads((args.pinned / "symbols.json").read_text(
        encoding="utf-8"))["symbols"]
    rva_map: dict[int, list[str]] = {}
    for s in syms:
        r = s.get("rva")
        if r:
            rva_map.setdefault(int(r, 16), []).append(s["mangled"])

    # extract the extern-C decl block from DirectUI.h
    m = re.search(r'extern "C" \{(.*?)\} // extern "C"', src, re.S)
    if not m:
        fail("CDeclarations", "DirectUI.h extern-C block found", "absent")
        return 2
    block = m.group(1)
    decls = {}
    for d in block.splitlines():
        d = d.strip()
        if not d or d.startswith("//"):
            continue
        sig = _decl_signature(d)
        if sig:
            decls[sig[0]] = (d, sig[1], sig[2])

    problems = []
    from c_api import C_API_DECLS
    if [d.strip() for d in block.splitlines() if d.strip()] != C_API_DECLS:
        problems.append("public C declarations differ from the reviewed list")
    for name in CAPI_STRONG_EVIDENCE.keys() - decls.keys():
        problems.append(f"missing declaration for {name}")
    unknown = 0
    checked = 0
    for name, (decl, pcount, ptr) in sorted(decls.items()):
        if name not in plain:
            problems.append(f"{name}: declared but NOT exported "
                            f"(stale decl?)")
            continue
        ev = CAPI_STRONG_EVIDENCE.get(name)
        if ev is None:
            unknown += 1
            continue
        sym, ev_count, ev_ptr, ptr_typedefs = ev
        checked += 1
        # confirm the evidence symbol is really at the export RVA
        if sym not in rva_map.get(plain[name], []):
            problems.append(
                f"{name}: evidence symbol not at export RVA "
                f"0x{plain[name]:X} -- evidence table drifted from "
                f"pinned symbols.json")
            continue
        if pcount != ev_count:
            problems.append(
                f"{name}: param count decl={pcount} evidence={ev_count} "
                f"({sym[:60]}...)")
        # effective pointer positions: literal '*' OR a pointer
        # typedef name in the parameter text
        eff_ptr = set()
        for i, part in enumerate(_decl_parts(decl)):
            if "*" in part or any(t in part for t in ptr_typedefs):
                eff_ptr.add(i)
        if eff_ptr != ev_ptr:
            problems.append(
                f"{name}: pointer positions decl={sorted(eff_ptr)} "
                f"evidence={sorted(ev_ptr)} ({sym[:60]}...)")

    n_total = len(decls)
    if problems:
        detail = "\n".join(f"  - {p}" for p in problems)
        fail("CDeclarations",
             f"{checked} strong-evidence decls consistent; "
             f"{unknown} UNKNOWN (no evidence, counted not failed)",
             f"{len(problems)} problem(s)", detail)
        return 1
    ok("CDeclarations", f"C API decl-evidence: {checked}/{checked} strong-"
                 f"evidence decls consistent; {unknown}/{n_total} "
                 f"decls UNKNOWN (no same-RVA signature evidence -- "
                 f"counted, never failed); {n_total} total decls")
    return 0


# --------------------------------------------------------------------------- hash
def pinned_files(pinned: Path) -> list[Path]:
    """Every regular file under pinned/, recursively, sorted by relative posix path."""
    return sorted((p for p in pinned.rglob("*") if p.is_file()),
                  key=lambda p: p.relative_to(pinned).as_posix())


def cmd_hash(args: argparse.Namespace) -> int:
    pinned: Path = args.pinned
    if not pinned.is_dir():
        fail("Inputs", "pinned/ exists", f"missing: {pinned}")
        return 2
    files = pinned_files(pinned)

    if args.write:
        lines = [MANIFEST_HEADER]
        for p in files:
            lines.append(f"{sha256_file(p)}  {p.relative_to(pinned).as_posix()}\n")
        args.manifest.parent.mkdir(parents=True, exist_ok=True)
        args.manifest.write_text("".join(lines), encoding="utf-8", newline="\n")
        print(f"wrote {args.manifest} ({len(files)} entries)")
        return 0

    if not args.manifest.is_file():
        fail("Inputs", f"manifest exists: {args.manifest}", "missing",
             "        fix: python tools/dui-pipeline/ci_checks.py hash --write")
        return 2

    recorded: dict[str, str] = {}
    for raw in args.manifest.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        parts = line.split(None, 1)
        if len(parts) != 2:
            fail("Inputs", "parseable manifest line", f"bad line: {raw!r}")
            return 2
        recorded[parts[1].strip().lstrip("*")] = parts[0].lower()

    actual_names = {p.relative_to(pinned).as_posix() for p in files}
    mismatched: list[str] = []
    for rel in sorted(recorded):
        p = pinned / rel
        if not p.is_file():
            mismatched.append(f"  MISSING  {rel}  (recorded {recorded[rel][:12]}...)")
            continue
        got = sha256_file(p)
        if got != recorded[rel]:
            mismatched.append(f"  CHANGED  {rel}\n"
                              f"           expected sha256 {recorded[rel]} (LF-canonical)\n"
                              f"           actual   sha256 {got}")
    for rel in sorted(actual_names - set(recorded)):
        mismatched.append(f"  UNTRACKED  {rel}  (present but not in manifest)")

    if mismatched:
        fail("Inputs", f"{len(files)} pinned files match the sha256 manifest",
             f"{len(mismatched)} discrepanc{'y' if len(mismatched) == 1 else 'ies'}",
             "\n".join(mismatched))
        return 1

    print(f"Inputs OK  {len(files)} pinned files match {args.manifest.name} "
          f"(sha256, LF-canonical)")
    for p in files:
        print(f"        {recorded[p.relative_to(pinned).as_posix()][:16]}  "
              f"{p.relative_to(pinned).as_posix()}")
    return 0


# ------------------------------------------------------------------------- totals
def load_pinned(pinned: Path) -> tuple[list, list, dict]:
    try:
        exports = json.loads((pinned / "exports.json").read_text(encoding="utf-8"))["exports"]
        symbols = json.loads((pinned / "symbols.json").read_text(encoding="utf-8"))["symbols"]
        classes = json.loads((pinned / "classes.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, KeyError) as exc:
        raise SystemExit(f"Structure/Symbols: cannot read pinned contract data ({exc})")
    return exports, symbols, classes


def in_directui_scope(sym: dict) -> bool:
    """Byte-for-byte the same predicate `emit_headers.in_directui_scope` uses.

    Imported rather than re-implemented when available, so CI cannot drift from
    the generator's own definition of "this symbol belongs to DirectUI".
    """
    try:
        sys.path.insert(0, str(HERE))
        from emit_headers import in_directui_scope as impl  # noqa: PLC0415
        return bool(impl(sym))
    except Exception:  # pragma: no cover - fallback for a bare checkout
        m = sym.get("mangled") or ""
        cls = sym.get("class") or ""
        if not m.startswith("?"):
            return True
        import re
        m2 = re.match(r"^\?\??\w+@" + re.escape(cls) + r"@([^@]+)@", m)
        if not m2:
            return True
        return m2.group(1) == "DirectUI"


def expected_totals(pinned: Path) -> dict:
    """Derive the two headline fidelity numbers FROM pinned data (never hardcoded).

    modname_total = sum over classes.json classes of |exported & DirectUI-scope
    symbols attributed to that class|  -- exactly verify_codegen.py's `total`.
    capi_total    = number of public C declarations.
    """
    exports, symbols, classes = load_pinned(pinned)
    cls_list = classes["classes"]
    by_class: dict[str, set[str]] = {}
    for s in symbols:
        if s.get("is_exported") and in_directui_scope(s):
            by_class.setdefault(s.get("class"), set()).add(s["mangled"])
    modname_total = sum(len(by_class.get(c, set())) for c in cls_list)
    from c_api import C_API_DECLS
    capi_total = len(C_API_DECLS)
    return {
        "modname_total": modname_total,
        "capi_total": capi_total,
        "class_count": len(cls_list),
        "inheritance_count": len(classes.get("inheritance", {})),
        "exports_total": len(exports),
        "symbols_total": len(symbols),
        "classes": cls_list,
    }


def cmd_totals(args: argparse.Namespace) -> int:
    t = expected_totals(args.pinned)
    if args.json:
        t.pop("classes", None)
        print(json.dumps(t, indent=2))
    else:
        print(f"modname_total      = {t['modname_total']}  (from classes.json x symbols.json)")
        print(f"capi_total         = {t['capi_total']}  (public C declarations)")
        print(f"class_count        = {t['class_count']}")
        print(f"inheritance_count  = {t['inheritance_count']}")
        print(f"exports_total      = {t['exports_total']}")
        print(f"symbols_total      = {t['symbols_total']}")
    return 0


# ------------------------------------------------------------------------- struct
# Headers in DirectUI/include/ that classes.json does not imply, split by origin.
#
#   GENERATED_EXTRA -- written by emit_headers.py next to the per-class headers.
#       Reproducible from pinned/, so regen must produce them.
#   HANDWRITTEN     -- maintained by hand and NOT derivable from pinned/: dui70's
#       runtime reflection is the only source. Being in this set means Structure demands
#       the file EXISTS and Headers compiles it -- an entry added here is a deliberate
#       widening of what "the generated tree" contains and must be reviewed as one.
#
# Kept at module scope so Structure (existence) and Headers (compile) read one registry.
# Vtable layout: the 13 synthesized UIA pattern interface headers
# (IInvokeProvider.h etc.) are GENERATED from pinned mi-tables.json
# (schema 2) by the provider-MI emission path -- reproducible from
# pinned/, exactly like the other GENERATED_EXTRA entries. The set is
# data-derived in the same place the emitter decides membership (see
# emit_headers.load_mi_tables / mi_provider_shape), never hardcoded
# per class: a provider family that stops qualifying stops emitting
# its interface header and this registry follows.
def _mi_pattern_interfaces() -> set:
    """The pattern interface names the provider-MI path will emit,
    derived from pinned/mi-tables.json + classes.json the same way
    emit_headers.py derives them (same validators, same inputs).

    Schema 2 and schema 3 are both accepted: schema 3 is a strict
    superset of schema 2 for everything this validator reads (same
    derived structure, same provenance values). Rejecting schema 3
    here would desynchronize this registry from the emitter (which
    accepts both) and redden Structure while the emitter is healthy."""
    import json
    pinned = Path(__file__).resolve().parent.parent.parent / "pinned"
    doc_path = pinned / "mi-tables.json"
    if not doc_path.is_file():
        return set()
    try:
        doc = json.loads(doc_path.read_text(encoding="utf-8"))
    except Exception:
        return set()
    if doc.get("schema") not in MI_EMIT_SCHEMA_OK:
        return set()
    out: set = set()
    for cls, entry in (doc.get("derived") or {}).items():
        if cls.startswith("?$") or not isinstance(entry, dict):
            continue
        pri = entry.get("primary")
        secs = entry.get("secondaries") or {}
        ip = secs.get("IProvider")
        rb = secs.get("RefcountBase")
        if not (isinstance(pri, dict) and isinstance(ip, dict)
                and isinstance(rb, dict)):
            continue
        slots = pri.get("slots")
        if (pri.get("length_provenance") == "next-vftable"
                and isinstance(slots, list) and len(slots) >= 3
                and slots[0] == "QueryInterface" and slots[1] == "AddRef"
                and slots[2] == "Release"
                and ip.get("length_provenance") == "manual"
                and ip.get("slots") == ["GetProxyCreator"]
                and rb.get("length_provenance") == "manual"
                and isinstance(rb.get("slots"), list)
                and len(rb["slots"]) == 2):
            out.add("I" + cls)
    return out


GENERATED_EXTRA = {"DirectUI", "Interfaces", "dui_abi_types", "dui_imports"} | _mi_pattern_interfaces()
# ChildrenView is hand-written for the same reason DuiEnums is: it cannot be
# derived from pinned/. It encodes the measured DynamicArray<Element*,0> borrow
# contract (GetChildren returns a Value* the caller must Release) as a type, so
# the raw Value*/DynamicArray* never reach a caller. Adding it here is a
# deliberate widening of "the generated tree" and Structure/Headers both read this one
# registry (Headers force-compiles it so it cannot silently rot).
HANDWRITTEN = {"DuiEnums", "ChildrenView"}


def cmd_struct(args: argparse.Namespace) -> int:
    """Structure: the generated tree must agree with the pinned contract on class count.

    The expected count is READ from classes.json, never hardcoded -- this is the
    regression guard for the `model.py` overwrote-classes.json incident.

    "Materialised" means: a class gets its own header + TU **unless** the
    pipeline declares it a nested type (nested pseudo-class such as
    ACCESSIBLEROLE, or a `FunctionDefinition<T>` specialization nested in
    DUIXmlParser). Those are emitted inside their host's TU. We reuse the
    generator's own predicates so CI cannot invent a second definition of
    "nested".
    """
    pinned: Path = args.pinned
    out: Path = args.out
    t = expected_totals(pinned)
    cls_list = t["classes"]
    expected = len(cls_list)

    inc = out / "include"
    src = out / "src"
    if not inc.is_dir():
        fail("Structure", f"generated include dir {inc}", "missing")
        return 2
    if not src.is_dir():
        fail("Structure", f"generated src dir {src}", "missing")
        return 2

    try:
        sys.path.insert(0, str(HERE))
        from emit_headers import (is_duixml_nested, is_nested_pseudo_class,  # noqa: PLC0415
                                  nested_host_of, safe_name)
    except Exception as exc:  # pragma: no cover
        fail("Structure", "import emit_headers helpers", f"{exc}")
        return 2

    headers = {p.stem for p in inc.glob("*.h")}
    tus = {p.stem for p in src.glob("*.cpp")}
    class_tus = tus - {"CApi"}          # CApi.cpp is the extern-C TU, not a class

    nested = {c for c in cls_list if is_duixml_nested(c) or is_nested_pseudo_class(c)}
    standalone = [c for c in cls_list if c not in nested]
    want = {safe_name(c) for c in standalone}


    problems: list[str] = []

    # EXACT equality, not a subset test. A subset test would accept a *shrunk*
    # classes.json (195 -> 12) against a full tree -- precisely the "model.py
    # overwrote classes.json" incident this gate exists to catch. Requiring
    # equality means both directions fail: a missing artefact AND a stale extra.
    missing_hdr = sorted(want - headers)
    extra_hdr = sorted(headers - want - GENERATED_EXTRA - HANDWRITTEN)
    if missing_hdr:
        problems.append(f"{len(missing_hdr)} class header(s) missing from include/: "
                        f"{missing_hdr[:6]}")
    if extra_hdr:
        problems.append(f"{len(extra_hdr)} header(s) present but not implied by "
                        f"classes.json: {extra_hdr[:6]}")

    # A registered hand-written header must exist. Exact equality cannot see its
    # absence: it is subtracted from the "extra" set, so deleting it would leave
    # nothing behind to complain about.
    missing_hand = sorted(HANDWRITTEN - headers)
    if missing_hand:
        problems.append(f"{len(missing_hand)} registered hand-written header(s) "
                        f"missing from include/: {missing_hand[:6]}")

    missing_tu = sorted(want - class_tus)
    extra_tu = sorted(class_tus - want)
    if missing_tu:
        problems.append(f"{len(missing_tu)} class TU(s) missing from src/: "
                        f"{missing_tu[:6]}")
    if extra_tu:
        problems.append(f"{len(extra_tu)} class TU(s) present but not implied by "
                        f"classes.json: {extra_tu[:6]}")

    # nested types must still be accounted for by their host
    orphan_nested: list[str] = []
    for c in sorted(nested):
        host = nested_host_of(c)
        if is_duixml_nested(c):
            host = "DUIXmlParser"
        if host and safe_name(host) not in headers:
            orphan_nested.append(f"{c} (host {host} has no header)")
    if orphan_nested:
        problems.append(f"nested types without a host: {orphan_nested}")

    # the class count must actually come from classes.json, not a constant
    if expected != t["class_count"]:
        problems.append("internal: class_count drift")

    print(f"Structure      classes.json declares {expected} classes "
          f"({t['inheritance_count']} inheritance edges)")
    print(f"        standalone classes      : {len(standalone)} "
          f"-> expect {len(standalone)} headers + {len(standalone)} TUs")
    print(f"        nested types (no own TU) : {len(nested)} "
          f"{sorted(nested)[:3]}{' ...' if len(nested) > 3 else ''}")
    print(f"        generated               : {len(headers)} .h "
          f"(={len(want)} class + {sorted(headers - want)}), "
          f"{len(class_tus)} class .cpp (+CApi)")

    if problems:
        fail("Structure", f"generated tree == classes.json exactly "
                   f"({len(standalone)} standalone + {len(nested)} nested)",
             "; ".join(problems))
        return 1
    print(f"Structure OK   {expected} classes = {len(standalone)} standalone "
          f"(header+TU each) + {len(nested)} nested (host-embedded); "
          f"no stale/extra artefacts")
    return 0


# ------------------------------------------------------------------------ headers
def _run(cmd: list[str], cwd: Path | None = None) -> tuple[int, str]:
    p = subprocess.run(cmd, cwd=str(cwd) if cwd else None,
                       stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    return p.returncode, p.stdout


def cmd_headers(args: argparse.Namespace) -> int:
    """Headers: syntax-check a *reproducible random sample* of generated headers.

    A fixed seed keeps CI deterministic while still sampling rather than
    compiling all ~192 headers. The aggregate DirectUI.h is always included
    because it is the public entry point.
    """
    inc: Path = args.include
    if not inc.is_dir():
        fail("Headers", f"include dir {inc}", "missing")
        return 2
    cl = Path(args.cl)
    if not cl.is_file():
        fail("Headers", f"cl.exe at {cl}", "missing")
        return 2

    all_h = sorted(p.name for p in inc.glob("*.h"))
    if not all_h:
        fail("Headers", "at least one generated header", "0 headers found")
        return 1

    rng = random.Random(args.seed)
    sample = set(rng.sample(all_h, min(args.sample, len(all_h))))
    sample.add("DirectUI.h")            # public aggregate: always checked
    # Force-add the hand-written registry too: they are 1-of-N in a 12-header
    # sample, so leaving them to the draw means they would usually NOT be
    # compiled -- and these are the files most likely to drift.
    #
    # HANDWRITTEN holds header STEMS (Structure compares `p.stem`); `all_h` holds file
    # NAMES, so the suffix must be added here. Without it the membership test is
    # silently always false and this loop adds nothing.
    for must in ("dui_abi_types.h", *(f"{h}.h" for h in sorted(HANDWRITTEN))):
        if must in all_h:
            sample.add(must)
    # A rename/move would make the membership test above silently false: the
    # force-add would vanish, these files would fall back into a 12-of-194 draw,
    # and the gate would report OK while never compiling them. Structure catches a
    # registered header that was DELETED; this catches one that is still in the
    # registry but no longer matches any real file name. Assert only -- no extra
    # compilation, so the sample set is unchanged.
    missing_reg = sorted(m for m in (f"{h}.h" for h in HANDWRITTEN)
                         if m not in all_h)
    if missing_reg:
        fail("Headers", "every registered hand-written header is present in include/",
             f"registry/file mismatch: {missing_reg}")
        return 1
    sample = sorted(sample)

    # SDK-style include set; explicit so this works outside a dev prompt.
    inc_flags: list[str] = []
    for d in (inc, Path(args.vc_include), Path(args.sdk_root) / "ucrt",
              Path(args.sdk_root) / "shared", Path(args.sdk_root) / "um",
              Path(args.sdk_root) / "winrt"):
        inc_flags += ["/I", str(d)]

    tmp = Path(args.workdir)
    tmp.mkdir(parents=True, exist_ok=True)
    # C linkage hides parameter drift from the linker.
    consumer = Path(__file__).resolve().parents[2] / "tests" / "abi" / "consumer.cpp"
    for mode, options, diagnostic in (
        ("consumer", ["/Zc:wchar_t-"], None),
        ("native wchar_t", ["/Zc:wchar_t"], "DirectUI requires /Zc:wchar_t-"),
        ("unknown export", ["/Zc:wchar_t-", "/DTEST_UNKNOWN_EXPORT"], "CreateDUIWrapper"),
    ):
        rc, out = _run([str(cl), "/nologo", "/Zs", "/std:c++20", "/EHsc",
                        *options, *inc_flags, str(consumer)])
        if (rc != 0 if diagnostic is None else rc == 0 or diagnostic not in out):
            fail("consumer", mode, f"compiler rc={rc}", out[:1500])
            return 1
        print(f"consumer: {mode} {'accepted' if diagnostic is None else 'rejected as expected'}")

    bad: list[str] = []
    warn_total = 0
    for name in sample:
        tu = tmp / f"hdrcheck_{name.replace('.', '_')}.cpp"
        tu.write_text(f"#include <{name}>\n", encoding="ascii", newline="\n")
        # /Zc:wchar_t- matches the provider ABI compile mode (SDK interface selection:
        # the SDK UIA interfaces' wchar_t params mangle PEBG == the
        # pinned exports only in this mode; default wchar_t diverges
        # and ValueProvider.h C3668s on SetValue/get_Value).
        rc, out = _run([str(cl), "/nologo", "/Zs", "/std:c++17", "/EHsc", "/W3",
                        "/Zc:wchar_t-", *inc_flags, str(tu)])
        warn_total += out.count("warning C")
        if rc != 0:
            first = "\n".join(out.strip().splitlines()[:12])
            bad.append(f"  {name}  (cl rc={rc})\n{first}")

    print(f"Headers      sample {len(sample)}/{len(all_h)} headers "
          f"(seed={args.seed}, +DirectUI.h always), cl /Zs syntax-only")
    print(f"        warnings seen: {warn_total} (non-fatal)")
    for name in sample:
        print(f"        ok   {name}")
    if bad:
        fail("Headers", f"all {len(sample)} sampled headers parse (cl /Zs rc=0)",
             f"{len(bad)} failed", "\n".join(bad))
        return 1
    print(f"Headers OK   {len(sample)} sampled headers parse cleanly")
    return 0


# ----------------------------------------------------------------------- selftest
def cmd_selftest(args: argparse.Namespace) -> int:
    """Prove the gate verdict logic actually fails when it should."""
    import tempfile

    ok = True
    with tempfile.TemporaryDirectory() as td:
        root = Path(td)
        pin = root / "pinned"
        pin.mkdir()
        (pin / "a.json").write_text('{"x":1}\n', encoding="utf-8")
        (pin / "b.bin").write_bytes(b"\x00\x01\x02")
        man = root / "pinned.sha256"

        ns = argparse.Namespace(pinned=pin, manifest=man, write=True)
        if cmd_hash(ns) != 0:
            print("selftest: hash --write failed", file=sys.stderr)
            ok = False

        ns.write = False
        # 1) untouched inputs must PASS
        if cmd_hash(ns) != 0:
            print("selftest: clean inputs reported FAIL (false positive)", file=sys.stderr)
            ok = False

        # 2) a single flipped byte must FAIL
        (pin / "b.bin").write_bytes(b"\x00\x01\x03")
        if cmd_hash(ns) == 0:
            print("selftest: corrupted input reported PASS (false negative!)", file=sys.stderr)
            ok = False
        (pin / "b.bin").write_bytes(b"\x00\x01\x02")

        # 3) an added untracked file must FAIL
        (pin / "c.extra").write_text("x\n", encoding="utf-8")
        if cmd_hash(ns) == 0:
            print("selftest: untracked pinned file reported PASS", file=sys.stderr)
            ok = False
        (pin / "c.extra").unlink()

        # 4) a removed file must FAIL
        (pin / "a.json").unlink()
        if cmd_hash(ns) == 0:
            print("selftest: missing pinned file reported PASS", file=sys.stderr)
            ok = False
        (pin / "a.json").write_text('{"x":1}\n', encoding="utf-8")

        # 5) totals must be derived, and identical across two runs (deterministic)
        if not args.pinned.is_dir():
            print(f"selftest: real pinned/ not found at {args.pinned}", file=sys.stderr)
            return 2
        t1 = expected_totals(args.pinned)
        t2 = expected_totals(args.pinned)
        if t1 != t2:
            print("selftest: expected_totals is non-deterministic", file=sys.stderr)
            ok = False
        if t1["modname_total"] <= 0 or t1["capi_total"] <= 0:
            print(f"selftest: implausible totals {t1}", file=sys.stderr)
            ok = False
        # the metric must move if a class is dropped from the contract
        if t1["class_count"] > 1:
            cls = t1["classes"][:-1]
            shrunk = pin / "classes.json"
            shrunk.write_text(json.dumps({"classes": cls, "inheritance": {}}),
                              encoding="utf-8")
            (pin / "exports.json").write_text(
                (args.pinned / "exports.json").read_text(encoding="utf-8"),
                encoding="utf-8")
            (pin / "symbols.json").write_text(
                (args.pinned / "symbols.json").read_text(encoding="utf-8"),
                encoding="utf-8")
            t3 = expected_totals(pin)
            if t3["class_count"] != t1["class_count"] - 1:
                print("selftest: class_count does not track classes.json", file=sys.stderr)
                ok = False
            if t3["modname_total"] >= t1["modname_total"] and t1["class_count"] > 1:
                print("selftest: modname_total did not shrink when a class was removed "
                      f"({t3['modname_total']} vs {t1['modname_total']})", file=sys.stderr)
                ok = False
            print(f"        metric sensitivity: dropping 1 class moved modname_total "
                  f"{t1['modname_total']} -> {t3['modname_total']}")

    if ok:
        print("SELFTEST PASS  gate logic detects corruption, addition, deletion, and "
              "tracks the contract file")
        return 0


# ------------------------------------------------------------------------ name_order
# NameOrder: vtable slot-order gate (report-only in CI for now).
#
# Ground truth: pinned/vtable-slots.json -- a pure function of dui70.dll bytes
# + pinned/symbols.json (see extract-vtable-slots.py), re-derived and
# byte-compared by repro.py. It is NOT a hand table.
#
# Judgement (alias-neutral, ICF-proof):
#   slot_names[k] = every symbol member name whose rva equals slot k's pointer
#                   (a UNION over candidates -- ICF folds many names onto one
#                   RVA; taking names[0] produced the earlier biased 63/104)
#   allnames      = union over the class's slots
#   hdr_own       = the class's own virtual declarations, in header order,
#                   excluding ~C destructors
#   resolvable    = [x in hdr_own if x in allnames]   # synthetic injections
#                                                   # drop out automatically
#   real_own      = resolvable names in real slot order (first occurrence)
#   verdict       = (real_own == resolvable) and len(resolvable) >= 2
#
# A declaration NOT present in the class's own real slots is a generator
# injection (IProvider::AddRef, On<cls>Virt) or a genuine omission -- either
# way it cannot be order-checked. It is counted and reported (never silently
# dropped), and NO hardcoded synthetic-name table is used: names like AddRef
# are REAL members of other classes (ClassInfoBase), so a name-based exclusion
# list would delete real members and shrank judged coverage 103 -> 42 when
# prototyped.
#
# Closure invariant (anti-tamper): the table's class set must EQUAL the set of
# primary vftables in symbols.json. symbols.json is reproduced, so the table
# cannot silently omit or invent classes.
#
# Exit codes: 0 PASS, 1 FAIL (real verdict), 2 input/usage error.
# --report-only: keep the true verdict in output/JSON but always exit 0. This is
# the PERMANENT mode for NameOrder: the first-occurrence name heuristic
# cannot resolve ICF folds, so its disagreements are diagnostic only; identity
# is adjudicated by the full-mangled SlotIdentity/VTableLayout gates. The FAIL is printed as
# "REPORT-ONLY: FAIL", never as PASS.
VRE_NameOrder = re.compile(r"^\s*virtual\s+[^;{]*?([~]?\w+)\s*\(", re.M)
PRIM_RE_NameOrder = re.compile(r"^\?\?_7([A-Za-z_]\w*)@DirectUI@@6B@$")


def _name_order_die(msg: str) -> int:
    print(f"NameOrder: ERROR  {msg}", file=sys.stderr)
    return 2


def cmd_name_order(args: argparse.Namespace) -> int:
    slots_path: Path = args.slots
    inc: Path = args.include
    for p, what in ((slots_path, "slots table"), (args.symbols, "symbols.json")):
        if not p.is_file():
            return _name_order_die(f"{what} missing: {p}")
    if not inc.is_dir():
        return _name_order_die(f"include dir missing: {inc}")

    try:
        doc = json.loads(slots_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return _name_order_die(f"slots table is not valid JSON: {exc}")
    try:
        sym = json.loads(args.symbols.read_text(encoding="utf-8"))["symbols"]
    except (json.JSONDecodeError, KeyError, TypeError) as exc:
        return _name_order_die(f"symbols.json unusable: {exc}")

    classes = doc.get("classes")
    if not isinstance(classes, dict):
        return _name_order_die('slots table has no "classes" object')

    # ---- closure invariant: table covers EXACTLY the primary vftables
    truth = set()
    for s in sym:
        if s.get("kind") == "vftable":
            m = PRIM_RE_NameOrder.match(s.get("mangled") or "")
            if m:
                truth.add(m.group(1))
    got = set(classes)
    missing = sorted(truth - got)
    extra = sorted(got - truth)
    if missing or extra:
        print("NameOrder      FAIL  table/symbols mismatch")
        if missing:
            print(f"        missing from table ({len(missing)}): {missing[:10]}")
        if extra:
            print(f"        not a primary vftable ({len(extra)}): {extra[:10]}")
        print("GATE NameOrder: FAIL")
        if args.json_out:
            _name_order_write_json(args, "FAIL", judged=0, total=len(classes), same=0,
                           differ=0, icf=0, no_header=0, lowvirt=0,
                           dropped_total=0,
                           problems=["table/symbols mismatch"], diffs=[],
                           funnel=None)
        return (0 if args.report_only else 1)

    # ICF exclusion DERIVED from the table's own rva grouping (no exemption table)
    by_rva: dict[str, list[str]] = {}
    for c, v in classes.items():
        rva = v.get("rva")
        if not isinstance(rva, str):
            return _name_order_die(f"class {c} has no rva string")
        by_rva.setdefault(rva, []).append(c)
    icf_classes = {c for v in by_rva.values() if len(v) > 1 for c in v}

    judged = same = differ = 0
    no_header = icf = lowvirt = 0
    dropped_total = 0
    dropped_detail: list[str] = []
    diffs: list[dict] = []

    for cls in sorted(classes):
        hp = inc / f"{cls}.h"
        if not hp.is_file():
            no_header += 1
            continue
        if cls in icf_classes:
            icf += 1
            continue
        hdr = [m.group(1) for m in VRE_NameOrder.finditer(hp.read_text(encoding="utf-8"))]
        own = [x for x in hdr if not x.startswith("~") and x != cls]

        slot_lists = classes[cls]["slots"]
        if not isinstance(slot_lists, list):
            return _name_order_die(f"class {cls}: slots is not a list")
        allnames: set[str] = set()
        for s in slot_lists:
            if isinstance(s, str):
                allnames.add(s)
            elif isinstance(s, list):
                allnames.update(s)
            else:
                return _name_order_die(f"class {cls}: bad slot entry {s!r}")

        kept = [x for x in own if x in allnames]
        if len(kept) < len(own) and len(dropped_detail) < 12:
            gone = [x for x in own if x not in allnames]
            dropped_detail.append(f"{cls}: {', '.join(gone[:4])}"
                                  + (" ..." if len(gone) > 4 else ""))
        dropped_total += len(own) - len(kept)

        if len(kept) < 2:
            lowvirt += 1
            continue

        seen: set[str] = set()
        real: list[str] = []
        for s in slot_lists:
            cand = [s] if isinstance(s, str) else s
            for nm in kept:
                if nm in cand and nm not in seen:
                    seen.add(nm)
                    real.append(nm)
        judged += 1
        if real == kept:
            same += 1
        else:
            differ += 1
            if len(diffs) < args.max_report:
                diffs.append({"class": cls, "real": real, "header": kept})

    total = len(classes)
    accounted = judged + no_header + icf + lowvirt
    problems: list[str] = []
    if accounted != total:
        problems.append(f"{total - accounted} entries unaccounted")
    if judged < args.min_judged:
        problems.append(f"judged {judged} < floor {args.min_judged} "
                        "(coverage shrank)")

    funnel = {"total": total, "no_header": no_header, "icf": icf,
              "lowvirt": lowvirt, "judged": judged}
    print(f"NameOrder      judged {judged}/{total}  (icf-excluded {icf}, "
          f"no-header {no_header}, <2-own {lowvirt})")
    print(f"        funnel: {total} primary vftables - {no_header} no-header "
          f"-> {total - no_header} - {icf} icf -> {total - no_header - icf} "
          f"- {lowvirt} <2-own -> {judged} judged")
    print(f"        same-order {same}   DIFFERENT-ORDER {differ}")
    print(f"        declarations absent from own real slots "
          f"(not order-checkable, incl. synthetic): {dropped_total}")
    for d in dropped_detail[:12]:
        print(f"          {d}")
    print(f"        icf groups derived from table: "
          f"{sum(1 for v in by_rva.values() if len(v) > 1)}")
    if differ:
        print(f"        first {len(diffs)} divergences:")
        for d in diffs:
            print(f"          {d['class']:<24} real={d['real'][:4]}")
            print(f"          {'':<24} hdr ={d['header'][:4]}")
    for p in problems:
        print(f"        PROBLEM: {p}", file=sys.stderr)

    verdict = "PASS" if (differ == 0 and not problems) else "FAIL"
    if args.json_out:
        _name_order_write_json(args, verdict, judged=judged, total=total, same=same,
                       differ=differ, icf=icf, no_header=no_header,
                       lowvirt=lowvirt, dropped_total=dropped_total,
                       problems=problems, diffs=diffs, funnel=funnel)
    if args.report_only:
        # Permanent diagnostic mode: record the verdict, never
        # mask it as PASS, never fail the run.
        print(f"GATE NameOrder: REPORT-ONLY: {verdict}")
        return 0
    print(f"GATE NameOrder: {verdict}")
    return 0 if verdict == "PASS" else 1


def _name_order_write_json(args, verdict: str, *, judged: int, total: int, same: int,
                   differ: int, icf: int, no_header: int, lowvirt: int,
                   dropped_total: int, problems: list, diffs: list,
                   funnel) -> None:
    Path(args.json_out).write_text(
        json.dumps({"gate": "NameOrder", "mode": "report-only" if args.report_only
                    else "enforced", "verdict": verdict, "judged": judged,
                   "total": total, "same": same, "differ": differ, "icf": icf,
                   "no_header": no_header, "lowvirt": lowvirt,
                   "dropped_total": dropped_total, "problems": problems,
                   "diffs": diffs, "funnel": funnel},
                  ensure_ascii=False, indent=1) + "\n",
        encoding="utf-8", newline="\n")


# ClassInfo: IClassInfo interface contract gate (single-point, ENFORCED).
#
# Ground truth: pinned/vtable-slots.json classes.ClassInfoBase -- the
# real dui70.dll ClassInfoBase primary vftable IS the IClassInfo
# interface contract (reproduced data; no hand table here).
#
# The gate checks the GENERATED Interfaces.h IClassInfo struct against
# that table:
#   * 19 slots total: business methods 0-17 + vector-deleting dtor at
#     the TAIL (slot 18)
#   * slot order of the business pure-virtual declarations == table
#     slot order (declaration order == slot order)
#   * slots 2 and 7 (CreateInstance / GetBaseClass) are _purecall in
#     the real DLL -> the interface must keep them pure virtual (no
#     invented signatures); the gate checks the declaration IS pure
#   * slot 17 (AssertPIZeroRef) lives inside an ICF fold in the table
#     -> fold-membership tolerance: the declared name must be A member
#     of the fold at its slot, not necessarily the fold's first entry
#   * the dtor is declared LAST and protected
#
# Negative controls (documented; exercised before this gate shipped):
# the old header (dtor first) fails the slot-order check; a header
# with slot2/7 implemented (non-pure) fails the purecall check; moving
# the dtor out of the protected tail breaks the dtor check.
def _class_info_die(msg: str) -> int:
    print(f"ClassInfo: ERROR  {msg}", file=sys.stderr)
    return 2


# pure-virtual declarations carrying a trailing // N slot annotation
_IF_DECL_RE = re.compile(
    r"^\s*virtual\s+([^;={]*?)\)\s*(const)?\s*(=\s*0)?\s*;\s*"
    r"//\s*(\d+)\s*$", re.M)


def _if_decl_name(sig: str) -> str:
    """Function name from the captured declaration head: the last
    identifier BEFORE the parameter list. The head is everything the
    regex captured up to the closing ')' of the LAST parameter list,
    so identifiers inside '(params' must not win -- cut at the FIRST
    '(' of the head."""
    head = sig.split("(", 1)[0]
    ids = re.findall(r"\w+", head)
    return ids[-1] if ids else "?"


def cmd_class_info(args: argparse.Namespace) -> int:
    slots_path: Path = args.slots
    if not slots_path.is_file():
        return _class_info_die(f"slots table missing: {slots_path}")
    hdr_path: Path = args.include / "Interfaces.h"
    if not hdr_path.is_file():
        return _class_info_die(f"Interfaces.h missing: {hdr_path}")

    try:
        doc = json.loads(slots_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        return _class_info_die(f"slots table is not valid JSON: {exc}")
    entry = (doc.get("classes") or {}).get("ClassInfoBase")
    if not isinstance(entry, dict) or not isinstance(entry.get("slots"), list):
        return _class_info_die("slots table has no ClassInfoBase entry")

    text = hdr_path.read_text(encoding="utf-8")
    m = re.search(
        r"struct\s+__declspec\(novtable\)\s+IClassInfo\s*\{(.*?)\n\s*\};",
        text, re.S)
    if not m:
        return _class_info_die("Interfaces.h has no IClassInfo struct")
    body = m.group(1)

    problems: list[str] = []

    # --- dtor: LAST virtual, protected, inline-empty -----------------
    dtor_m = re.search(r"virtual\s+~IClassInfo\s*\(\s*\)\s*\{\s*\}", body)
    if not dtor_m:
        problems.append("IClassInfo dtor missing or not inline-empty")
    else:
        tail = body[dtor_m.end():]
        if re.search(r"virtual\s+\w", tail):
            problems.append("IClassInfo dtor is not the LAST virtual "
                            "(a virtual follows it)")
        pre = body[:dtor_m.start()]
        # the protected: label may be separated from the dtor by
        # comment lines -- strip them before matching
        pre_nc = re.sub(r"//[^\n]*", "", pre)
        if not re.search(r"protected\s*:\s*$", pre_nc):
            problems.append("IClassInfo dtor is not in a protected section")

    # --- business pure virtuals in slot order ------------------------
    decls = []
    for g in _IF_DECL_RE.finditer(body):
        sig = g.group(1).strip()
        fname = _if_decl_name(sig)
        decls.append((fname, sig, g.group(2), g.group(3), int(g.group(4))))

    if not decls:
        return _class_info_die("no slot-annotated pure virtuals found in IClassInfo")

    table = entry["slots"]

    # 1) slot annotations are exactly 0..17 in order
    ann = [d[4] for d in decls]
    if ann != list(range(18)):
        problems.append(f"slot annotations not 0..17 in order: {ann[:20]}")

    # 2) each declared name matches its table slot (fold-tolerant);
    #    purecall slots must stay pure
    for fname, sig, is_const, pure, slot in decls:
        if slot >= len(table):
            problems.append(f"slot {slot} beyond table length {len(table)}")
            continue
        entry_slot = table[slot]
        if entry_slot == "_purecall":
            if pure is None:
                problems.append(
                    f"slot {slot} is _purecall in the DLL but the header "
                    f"declares a non-pure virtual ({fname})")
        elif isinstance(entry_slot, list):
            if fname not in entry_slot:
                problems.append(
                    f"slot {slot}: declared {fname} is not a member of the "
                    f"ICF fold at that slot")
        else:
            if fname != entry_slot:
                problems.append(
                    f"slot {slot}: declared {fname} != table entry "
                    f"{entry_slot}")

    # 3) table shape: 19 slots, _E marker at 18 (the data itself)
    if len(table) != 19:
        problems.append(f"table length {len(table)} != 19 (contract changed?)")
    else:
        if table[18] != "_EClassInfoBase":
            problems.append(f"slot 18 is not the _EClassInfoBase vdtor "
                            f"marker: {table[18]!r}")

    verdict = "PASS" if not problems else "FAIL"
    print("ClassInfo   IClassInfo interface contract "
          f"(ClassInfoBase table, {len(table)} slots)")
    print(f"        business pure-virtuals annotated: {len(decls)}")
    for p in problems:
        print(f"        PROBLEM: {p}")
    if args.json_out:
        Path(args.json_out).write_text(
            json.dumps({"gate": "ClassInfo", "verdict": verdict,
                        "problems": problems, "slots": len(table),
                        "business_decls": len(decls)},
                       ensure_ascii=False, indent=1) + "\n",
            encoding="utf-8", newline="\n")
    print(f"GATE ClassInfo: {verdict}")
    return 0 if verdict == "PASS" else 1


def cmd_dynarray(args: argparse.Namespace) -> int:
    """ChildrenLayout: machine-compare ChildrenView.h source constants against
    the tracked DynamicArray contract (pinned/dynarray-contracts.json).

    ChildrenView is HANDWRITTEN and stays that way (it encodes the
    BORROW contract, not the layout itself) -- but its five layout
    constants must agree with the machine-derived per-instance
    contract for DynamicArray<Element*,0>:

      kDataOffset    == 0x08        (data/inline base)
      kCapacityOffset== 0x10        (capacity field)
      kCountMask     == 0x0FFFFFFF  (header bits 0..27)
      kOnHeapBit     == 0x10000000  (header bit 28)
      Element* stride== sizeof(void*) == contract element_stride
      sizeof law     == contract sizeof == 24 for Element*,0

    Static source parse failure is rc 2 (structural error: the
    parser drifted from the header's shape -- never a silent pass).
    A constant/value disagreement is rc 1 (drift between the
    hand-written view and the tracked contract).
    """
    inc: Path = args.include
    contract_p: Path = args.contract
    hdr = inc / "ChildrenView.h"
    if not hdr.is_file():
        fail("ChildrenLayout", f"{hdr}", "missing")
        return 2
    if not contract_p.is_file():
        fail("ChildrenLayout", f"{contract_p}", "missing",
             "regenerate with extract-dynarray-contracts.py")
        return 2
    try:
        doc = json.loads(contract_p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError) as exc:
        fail("ChildrenLayout", "dynarray-contracts.json parses", f"{exc}")
        return 2
    derived = doc.get("derived") or {}
    el = None
    for key, entry in derived.items():
        if key == "PEAVElement@DirectUI@@":
            el = entry
            break
    if el is None:
        fail("ChildrenLayout",
             "contract carries the DynamicArray<Element*,0> instance",
             "instance absent from derived set",
             "the extractor dropped it -- re-run with the pinned DLL "
             "and check the dropped[] diagnostics")
        return 2

    src = hdr.read_text(encoding="utf-8")

    def const(name: str) -> str:
        m = re.search(rf"constexpr\s+unsigned\s+{name}\s*=\s*(0x[0-9A-Fa-f]+|\d+)u?", src)
        if not m:
            fail("ChildrenLayout", f"ChildrenView.h declares {name}",
                 "constant not found (source parse failed -- parser or "
                 "header shape drifted)")
            raise SystemExit(2)
        return m.group(1)

    checks = []
    try:
        checks.append(("kDataOffset", int(const("kDataOffset"), 0), 0x08))
        checks.append(("kCapacityOffset", int(const("kCapacityOffset"), 0), 0x10))
        checks.append(("kCountMask", int(const("kCountMask"), 0), 0x0FFFFFFF))
        checks.append(("kOnHeapBit", int(const("kOnHeapBit"), 0), 0x10000000))
    except SystemExit:
        return 2
    # stride: the header multiplies by sizeof(Element*) in ElementAt;
    # the contract's element_stride for the Element* instance must be
    # pointer-sized on this target.
    stride = el.get("element_stride")
    if stride != 8:
        checks.append(("contract element_stride (Element* instance)",
                       stride, 8))
    # sizeof law for Element* (pointer T): 8 + max(16, 8*cap)
    cap = el.get("inline_capacity")
    size = el.get("sizeof")
    expected_size = 8 + max(16, 8 * cap) if cap is not None else None
    if expected_size is not None and size != expected_size:
        checks.append(("contract sizeof law (Element* instance)", size,
                       expected_size))
    # header sizeof reference in the static_assert message
    m = re.search(r"sizeof\(DynamicArray<Element\*,0>\)\s*==\s*(\d+)", src)
    if not m:
        fail("ChildrenLayout",
             "ChildrenView.h static_assert cites the DynamicArray sizeof",
             "citation not found (source parse failed)")
        return 2
    if size is not None and int(m.group(1)) != size:
        checks.append(("static_assert cited sizeof", int(m.group(1)), size))
    m = re.search(r"inline capacity (\d+)", src)
    if not m:
        fail("ChildrenLayout",
             "ChildrenView.h static_assert cites the inline capacity",
             "citation not found (source parse failed)")
        return 2
    if cap is not None and int(m.group(1)) != cap:
        checks.append(("static_assert cited capacity", int(m.group(1)), cap))

    bad = [(n, a, b) for n, a, b in checks if a != b]
    if bad:
        detail = "; ".join(f"{n}: source={a} contract={b}" for n, a, b in bad)
        fail("ChildrenLayout",
             "ChildrenView.h constants match dynarray-contracts.json",
             "drift", detail)
        return 1
    n_all = len(derived)
    ok("ChildrenLayout", f"ChildrenView.h constants match the tracked contract "
                 f"(Element* instance: sizeof={size}, cap={cap}, "
                 f"stride={stride}; {n_all} instances tracked)")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)

    h = sub.add_parser("hash", help="verify/sha256 manifest of pinned/")
    h.add_argument("--pinned", type=Path, default=DEFAULT_PINNED)
    h.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    h.add_argument("--write", action="store_true", help="(re)generate the manifest")
    h.set_defaults(func=cmd_hash)

    t = sub.add_parser("totals", help="derive expected fidelity totals from pinned/")
    t.add_argument("--pinned", type=Path, default=DEFAULT_PINNED)
    t.add_argument("--json", action="store_true")
    t.set_defaults(func=cmd_totals)

    s = sub.add_parser("struct", help="classes.json vs generated tree")
    s.add_argument("--pinned", type=Path, default=DEFAULT_PINNED)
    s.add_argument("--out", type=Path, default=DEFAULT_OUT)
    s.set_defaults(func=cmd_struct)

    hd = sub.add_parser("headers", help="sample + cl /Zs syntax-check headers")
    hd.add_argument("--include", type=Path, default=DEFAULT_OUT / "include")
    hd.add_argument("--cl", required=True)
    hd.add_argument("--vc-include", required=True)
    hd.add_argument("--sdk-root", required=True)
    hd.add_argument("--sample", type=int, default=12)
    hd.add_argument("--seed", type=int, default=20261002)
    hd.add_argument("--workdir", default=str(REPO / ".local" / "build" / "ci-hdrcheck"))
    hd.set_defaults(func=cmd_headers)

    st = sub.add_parser("selftest", help="verify this script's own verdict logic")
    st.add_argument("--pinned", type=Path, default=DEFAULT_PINNED)
    st.set_defaults(func=cmd_selftest)

    da = sub.add_parser(
        "dynarray",
        help="ChildrenLayout: ChildrenView.h constants vs pinned/dynarray-contracts.json")
    da.add_argument("--include", type=Path, default=DEFAULT_OUT / "include")
    da.add_argument("--contract", type=Path,
                    default=DEFAULT_PINNED / "dynarray-contracts.json")
    da.set_defaults(func=cmd_dynarray)

    ce = sub.add_parser(
        "capi-evidence",
        help="CDeclarations: C API declarations vs same-RVA strong evidence "
             "(reject declaration drift and inconsistent same-address evidence)")
    ce.add_argument("--include", type=Path, default=DEFAULT_OUT / "include")
    ce.add_argument("--exports", type=Path,
                    default=DEFAULT_PINNED / "exports.json")
    ce.add_argument("--pinned", type=Path, default=DEFAULT_PINNED)
    ce.set_defaults(func=cmd_capi_evidence)

    name_order = sub.add_parser(
        "name_order", help="vtable slot-order diagnostic (report-only, permanently)")
    name_order.add_argument("--slots", type=Path, default=DEFAULT_PINNED / "vtable-slots.json",
                    help="ground-truth table (pinned/vtable-slots.json)")
    name_order.add_argument("--symbols", type=Path, default=DEFAULT_PINNED / "symbols.json")
    name_order.add_argument("--include", type=Path, default=DEFAULT_OUT / "include")
    name_order.add_argument("--min-judged", type=int, default=103,
                    help="coverage floor; a drop means the table shrank")
    name_order.add_argument("--max-report", type=int, default=25,
                    help="cap on per-class divergence entries in the report")
    name_order.add_argument("--report-only", action="store_true",
                    help="diagnostic mode: print REPORT-ONLY: <verdict> and "
                         "always exit 0 (the FAIL is recorded, never masked)")
    name_order.add_argument("--json-out", default=None,
                    help="write the full report (funnel, ICF, divergences) as JSON")
    name_order.set_defaults(func=cmd_name_order)

    class_info = sub.add_parser(
        "class-info", help="IClassInfo interface contract gate (single-point, enforced)")
    class_info.add_argument("--slots", type=Path,
                      default=DEFAULT_PINNED / "vtable-slots.json",
                      help="ground-truth table (pinned/vtable-slots.json)")
    class_info.add_argument("--include", type=Path, default=DEFAULT_OUT / "include")
    class_info.add_argument("--json-out", default=None)
    class_info.set_defaults(func=cmd_class_info)

    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())
