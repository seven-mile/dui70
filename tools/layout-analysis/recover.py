"""Recover x64 object layout evidence without changing generated declarations."""
import argparse
from bisect import bisect_right
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from iced_x86 import FlowControl as Flow, MemorySizeExt, Mnemonic as M, OpKind as Op, Register as R
import pefile

from flow import ARGS, Value, address, full, walk

DEFAULT = ("Element", "Button", "TouchButton")


def width_of(name):
    if name.endswith("*"):
        return 8
    return {"int": 4, "unsigned int": 4, "unsigned short": 2, "bool": 1}.get(name)


def pointer_args(symbol):
    # No hidden this or result pointer. Only handle ordinary free functions.
    if symbol["kind"] != "free_function" or symbol["return_type"] not in ("void", "int", "bool"):
        return
    for index, typ in enumerate(symbol["params"][:4]):
        if typ.endswith("*"):
            yield index, typ[:-1].strip()


class Analyzer:
    def __init__(self, pe, symbols):
        self.image = pe.get_memory_mapped_image()
        self.ends = {e.struct.BeginAddress: e.struct.EndAddress
                     for e in getattr(pe, "DIRECTORY_ENTRY_EXCEPTION", [])}
        self.names = defaultdict(list)
        for sym in symbols:
            if sym.get("rva"):
                self.names[int(sym["rva"], 16)].append(sym)
        self.starts = sorted(self.names)
        self.allocators = {a for a, group in self.names.items()
                           if any(s["mangled"].startswith("?AccHAllocAndZero@DirectUI@@")
                                  for s in group)}

    def body(self, start, state):
        idx = bisect_right(self.starts, start)
        limit = self.starts[idx] if idx < len(self.starts) else len(self.image)
        end = min(self.ends.get(start, limit), limit, start + 4096)
        return list(walk(self.image, start, end, state, self.allocators))

    def unique(self, target):
        group = self.names.get(target, ())
        return group[0] if len(group) == 1 else None

    def uses(self, start, index, depth=0):
        """Require an actual dereference. Follow one direct forwarding call."""
        for ins, state in self.body(start, {ARGS[index]: Value("ref")}):
            loc = address(ins, state)
            if loc == Value("ref") and ins.mnemonic in (M.MOV, M.CMP, M.TEST):
                if ins.op0_kind == Op.MEMORY or ins.op1_kind == Op.MEMORY:
                    op = "write" if ins.mnemonic == M.MOV and ins.op0_kind == Op.MEMORY else "read"
                    src = state.get(full(ins.op1_register))
                    constant = src.value if src and src.kind == "constant" else None
                    yield dict(site=ins.ip, op=op, width=MemorySizeExt.size(ins.memory_size),
                               operand_constant=constant, instruction=str(ins))
            if depth == 0 and ins.flow_control == Flow.CALL:
                sym = self.unique(ins.near_branch_target)
                if sym:
                    for slot, _ in pointer_args(sym):
                        if state.get(ARGS[slot]) == Value("ref"):
                            for use in self.uses(ins.near_branch_target, slot, depth + 1):
                                yield dict(use, via=sym["mangled"], forwarded_at=ins.ip, argument=slot + 1)

    def recover(self, cls):
        facts = defaultdict(list)
        allocations = []
        vptrs = []
        for start in self.starts:
            for sym in self.names[start]:
                name = sym["mangled"]
                factory = name.startswith(f"??$CreateAndInit@V{cls}@DirectUI@@")
                if not factory and (sym["class"] != cls or sym["kind"] not in ("method", "ctor")):
                    continue
                ctor = sym["kind"] == "ctor"
                state = {} if factory else {R.RCX: Value("this")}
                if ctor and sym["params"] == [f"class DirectUI::{cls} const &"]:
                    state[R.RDX] = Value("source")
                elif not factory and sym["params"] and sym["return_type"] in ("void", "int", "bool"):
                    state[R.RDX] = Value("param")
                body = self.body(start, state)
                for ins, before in body:
                    site = dict(symbol=name, entry=start, site=ins.ip, aliases=len(self.names[start]),
                                instruction=str(ins))
                    if ins.flow_control == Flow.CALL:
                        dest = ins.near_branch_target
                        arg = before.get(R.RCX)
                        if (factory and arg and arg.kind == "object" and arg.value == 0
                                and any(s["mangled"].startswith(f"??0{cls}@DirectUI@@")
                                        for s in self.names.get(dest, ()))):
                            allocations.append(dict(site, request=arg.width, call=arg.site, proof="ctor"))
                        callee = self.unique(dest)
                        if callee and not factory:
                            for slot, typ in pointer_args(callee):
                                arg = before.get(ARGS[slot])
                                if not arg or arg.kind != "this" or not arg.value:
                                    continue
                                uses = list(self.uses(dest, slot))
                                widths = {u["width"] for u in uses}
                                if widths:
                                    facts[arg.value].append(dict(
                                        site, role="reference", type=typ, argument=slot + 1,
                                        callee=callee["mangled"], uses=uses, address_site=arg.site,
                                        hint=callee["member"],
                                        width=next(iter(widths)) if len(widths) == 1 else None))
                        continue

                    loc = address(ins, before)
                    if not loc or loc.kind not in ("object", "this"):
                        continue
                    off = loc.value
                    width = MemorySizeExt.size(ins.memory_size)
                    src = before.get(full(ins.op1_register))
                    if ins.mnemonic == M.MOV and ins.op0_kind == Op.MEMORY:
                        if src and src.kind == "global" and width == 8 and off == 0:
                            if any(s["mangled"] == f"??_7{cls}@DirectUI@@6B@"
                                   for s in self.names.get(src.value, ())):
                                vptrs.append(dict(site, table=src.value, offset=off))
                                if factory and loc.kind == "object":
                                    allocations.append(dict(site, request=loc.width, call=loc.site,
                                                            proof="vptr"))
                        elif ctor:
                            if src and src.kind == "copy" and (src.value, src.width) == (off, width):
                                facts[off].append(dict(site, role="copy", width=width, load=src.site))
                            elif not sym["params"]:
                                value = src.value if src and src.kind == "constant" else None
                                facts[off].append(dict(site, role="constructor", width=width, value=value))
                        elif src == Value("param") and not factory:
                            typ = sym["params"][0]
                            if width_of(typ) == width or typ.startswith("enum "):
                                facts[off].append(dict(site, role="parameter", width=width, type=typ))
                    if (not factory and not ctor and not sym["params"] and len(body) == 2
                            and body[1][0].mnemonic == M.RET and ins.op1_kind == Op.MEMORY
                            and full(ins.op0_register) == R.RAX and sym["member"].startswith("Get")):
                        if ins.mnemonic in (M.MOV, M.MOVZX, M.MOVSX):
                            facts[off].append(dict(site, role="getter", width=width,
                                                   type=sym["return_type"], hint=sym["member"][3:]))
                        elif ins.mnemonic == M.LEA:
                            facts[off].append(dict(site, role="address", width=None,
                                                   hint=sym["member"][3:]))
        return summarize(facts, allocations, vptrs)


def summarize(facts, allocations, vptrs):
    sizes = {a["request"] for a in allocations}
    issues = []
    if len(sizes) != 1:
        issues.append("missing or conflicting allocation requests")
    if not vptrs:
        issues.append("no primary vptr store")
    fields = []
    for offset, evidence in sorted(facts.items()):
        # A single initialization or copy may span several logical values.
        spans = {e["width"] for e in evidence if e["role"] in ("copy", "constructor")}
        widths = {e["width"] for e in evidence if e["role"] in ("getter", "parameter")}
        types = {e["type"] for e in evidence if "type" in e}
        hints = {e["hint"] for e in evidence if "hint" in e}
        for e in evidence:
            widths.update(u["width"] for u in e.get("uses", []))
        if len(widths) > 1 or len(types) > 1:
            issues.append(f"{offset:#x}: conflicting observations")
        if any(width_of(t) not in (None, w) for t in types for w in widths):
            issues.append(f"{offset:#x}: incompatible type and access width")
        if sizes and offset + max(widths | spans, default=1) > min(sizes):
            issues.append(f"{offset:#x}: outside allocation")
        # Report agreement separately from an isolated type suggestion.
        roles = {e["role"] for e in evidence}
        agreement = []
        if len(widths) == 1 and len(types) == 1:
            width = next(iter(widths))
            if "getter" in roles and "parameter" in roles:
                agreement.append("getter-parameter")
            for role in ("copy", "constructor"):
                if any(e["role"] == role and e["width"] == width for e in evidence):
                    agreement.append(role)
            for e in evidence:
                if e["role"] == "reference" and {u["op"] for u in e["uses"]} == {"read", "write"}:
                    agreement.append("read-write")
        fields.append(dict(offset=offset, widths=sorted(widths), bulk_widths=sorted(spans),
                           agreement=sorted(set(agreement)),
                           types=sorted(types), hints=sorted(hints), evidence=evidence))
    return dict(allocations=allocations, primary_vptr=vptrs, fields=fields, issues=issues)


def load_image(dll, pinned):
    data = dll.read_bytes()
    manifest = json.loads((pinned / "manifest.json").read_text(encoding="utf-8"))["dll"]
    digest = hashlib.sha256(data).hexdigest()
    if digest != manifest["sha256"].lower():
        raise ValueError("image does not match the pinned DLL digest")
    pe = pefile.PE(data=data)
    if pe.FILE_HEADER.Machine != 0x8664:
        raise ValueError("only Windows x64 is supported")
    raw = (pinned / "symbols.json").read_bytes()
    identity = dict(version=manifest["file_version"], sha256=digest,
                    symbols_sha256=hashlib.sha256(raw).hexdigest())
    return identity, pe, json.loads(raw)["symbols"]


def analyze(dll, pinned, classes):
    identity, pe, symbols = load_image(dll, pinned)
    analyzer = Analyzer(pe, symbols)
    return dict(identity, classes={cls: analyzer.recover(cls) for cls in classes})


def signature(result):
    """Compare evidence by class and byte offset, independent of code placement."""
    rows = {}
    for cls, report in result["classes"].items():
        rows[cls] = sorted({a["request"] for a in report["allocations"]})
        for f in report["fields"]:
            key = f"{cls}+{f['offset']:#x}"
            rows[key] = {k: f[k] for k in ("widths", "bulk_widths", "types", "hints", "agreement")}
            rows[key]["initializers"] = sorted({e["value"] for e in f["evidence"]
                                                 if e.get("value") is not None})
            rows[key]["roles"] = sorted({e["role"] for e in f["evidence"]})
    return rows


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--pinned", type=Path, default=Path("pinned"))
    parser.add_argument("--classes", nargs="+", default=DEFAULT)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--compare", type=Path, help="previous report to compare after extraction")
    args = parser.parse_args()
    if args.compare and args.compare.resolve() == args.out.resolve():
        parser.error("the comparison input and output must be separate files")
    result = analyze(args.dll, args.pinned, args.classes)
    changes = []
    if args.compare:
        baseline = json.loads(args.compare.read_text(encoding="utf-8"))
        old, new = signature(baseline), signature(result)
        for key in sorted(old.keys() | new.keys()):
            if old.get(key) != new.get(key):
                changes.append(dict(key=key, before=old.get(key), after=new.get(key)))
        result["comparison"] = dict(sha256=baseline["sha256"], differences=changes)
        print(len(changes), "layout evidence changes")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for cls, report in result["classes"].items():
        print(cls, len(report["fields"]), "offsets", report["issues"])
    raise SystemExit(int(bool(changes) or any(r["issues"] for r in result["classes"].values())))
