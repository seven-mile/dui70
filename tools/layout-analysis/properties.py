"""Recover PropertyInfo descriptors and conservative x64 specified-cache links."""
import argparse
from collections import defaultdict
from dataclasses import dataclass
import json
from pathlib import Path
import struct

from iced_x86 import (Decoder, FlowControl as Flow, MemorySizeExt, Mnemonic as M,
                      OpKind as Op, Register as R)

from flow import Value, full
from recover import Analyzer, load_image


def decode(image, rva, count):
    if not 0 < rva < len(image):
        raise ValueError(f"invalid instruction RVA {rva:#x}")
    decoder = Decoder(64, image[rva:rva + count * 15], ip=rva)
    for _ in range(count):
        ins = decoder.decode()
        if ins.is_invalid:
            break
        yield ins


@dataclass
class Switch:
    first: int
    limit: int
    indices: int
    jumps: int
    bypass: set

    def case(self, image, selector):
        index = selector - self.first
        if selector in self.bypass or not 0 <= index <= self.limit:
            return None
        slot = image[self.indices + index]
        return struct.unpack_from("<I", image, self.jumps + 4 * slot)[0]


def switches(image, entry):
    """Recognize the two compressed RVA switches, including pre-switch exceptions."""
    # The runtime function entry can cover only the prologue of a split function.
    code = list(decode(image, entry, 300))
    this = next((i.op0_register for i in code[:24] if i.mnemonic == M.MOV
                 and i.op1_register == R.RCX and i.op0_register), None)
    if not this:
        raise ValueError("unrecognized receiver in _GetSpecifiedValue")
    tables = []
    for n, jump in enumerate(code):
        if n < 11 or jump.mnemonic != M.JMP or jump.op0_kind != Op.REGISTER:
            continue
        index, target, add = code[n-3:n]
        if not (index.mnemonic == M.MOVZX and target.mnemonic == M.MOV
                and MemorySizeExt.size(index.memory_size) == 1
                and target.memory_index_scale == 4 and add.mnemonic == M.ADD
                and full(index.op0_register) == target.memory_index
                and full(target.op0_register) == jump.op0_register == add.op0_register
                and index.memory_base == target.memory_base == add.op1_register
                and any(i.mnemonic == M.LEA and i.op0_register == add.op1_register
                        and i.is_ip_rel_memory_operand and i.ip_rel_memory_address == 0
                        for i in code[:n])):
            continue
        guard = next((j for j in range(n-4, n-10, -1) if code[j].mnemonic == M.JA), None)
        if guard is None:
            continue
        adjust, bound = code[guard-2:guard]
        if not (adjust.mnemonic in (M.SUB, M.ADD) and bound.mnemonic == M.CMP
                and adjust.op0_register == bound.op0_register == R.ECX):
            continue
        first = (adjust.immediate(1) * (1 if adjust.mnemonic == M.SUB else -1)) & 0xffffffff
        # Follow the selector load through PropertyInfo + 0x28, then + 0x0c.
        window = code[max(0, guard-14):guard-2]
        # A selector exception may jump over the entire slow path.
        incoming = [j for j, ins in enumerate(code[:guard-2])
                    if ins.mnemonic == M.JNE and ins.near_branch_target == adjust.ip]
        if len(incoming) == 1:
            window = code[incoming[0]-3:incoming[0]+1]
        for j in range(len(window)-1, 0, -1):
            load, ext = window[j], window[j-1]
            if (load.mnemonic == ext.mnemonic == M.MOV and load.op0_register == R.ECX
                    and load.memory_base == ext.op0_register == R.RAX
                    and load.memory_displacement == 12 and ext.memory_displacement == 40):
                skip = {i.immediate(1) for i in window[j+1:] if i.mnemonic == M.CMP
                        and i.op0_register == R.ECX and i.op1_kind == Op.IMMEDIATE8TO32}
                tables.append(Switch(first, bound.immediate(1), index.memory_displacement,
                                     target.memory_displacement, skip))
                break
        if len(tables) == 2:
            return this, tables
    raise ValueError("unsupported _GetSpecifiedValue switch encoding")


def block(image, start):
    for ins in decode(image, start, 12):
        if ins.flow_control != Flow.NEXT:
            break
        yield ins


def match_cache(image, this, read, write, value_type):
    """A table hit alone proves nothing. Pair accesses to the same receiver."""
    if read is None or write is None:
        return None
    src = list(block(image, read))
    dst = list(block(image, write))
    for load in src:
        if load.memory_base != this or load.memory_index:
            continue
        offset = load.memory_displacement
        width = MemorySizeExt.size(load.memory_size)
        for k, store in enumerate(dst):
            if (store.op0_kind != Op.MEMORY or store.memory_base != this or store.memory_index
                    or store.memory_displacement != offset or MemorySizeExt.size(store.memory_size) != width):
                continue
            link = dict(offset=offset, width=width, read=load.ip, write=store.ip)
            if (load.mnemonic in (M.MOV, M.MOVZX) and load.op1_kind == Op.MEMORY
                    and (value_type, width) in ((1, 4), (14, 2))  # Int, Atom
                    and store.mnemonic == M.MOV and k == 1
                    and dst[0].mnemonic in (M.MOV, M.MOVZX)
                    and dst[0].memory_base == R.RBX and dst[0].memory_displacement == 8
                    and MemorySizeExt.size(dst[0].memory_size) == width
                    and full(dst[0].op0_register) == full(store.op1_register)):
                return link
            if (value_type == 2 and load.mnemonic == M.TEST and load.op1_kind == Op.IMMEDIATE8 and width == 1
                    and store.mnemonic in (M.MOV, M.XOR)):
                mask = load.immediate(1)
                if (mask and not mask & (mask - 1)
                        and any(i.memory_base == R.RBX and i.memory_displacement == 8 for i in dst[:k])
                        and any(i.mnemonic == M.AND and i.op0_register == store.op1_register
                                and i.op1_kind == Op.IMMEDIATE8 and i.immediate(1) == mask
                                for i in dst[:k])):
                    return dict(link, mask=mask)
    return None



def descriptor(image, base, accessor):
    lea, ret = decode(image, accessor, 2)
    if not (lea.mnemonic == M.LEA and lea.op0_register == R.RAX
            and lea.is_ip_rel_memory_operand and ret.mnemonic == M.RET):
        raise ValueError(f"unsupported property accessor {accessor:#x}")

    def rva(pointer):
        if not base <= pointer < base + len(image):
            raise ValueError(f"invalid image pointer {pointer:#x}")
        return pointer - base

    record = lea.ip_rel_memory_address
    name, flags, cap, _, default, ext = struct.unpack_from("<6Q", image, record)
    text = image[rva(name):rva(name) + 512].decode("utf-16-le", errors="replace")
    kind = struct.unpack_from("<I", image, rva(cap))[0] & 63
    selector = struct.unpack_from("<I", image, rva(ext) + 12)[0]
    return dict(accessor=accessor, record=record, name=text.split("\0")[0], flags=flags,
                value_type=kind, default=rva(default) if default else None,
                extension=rva(ext), image_selector=selector)


def wrapper(analyzer, start, prop):
    """Look for a linked property argument, not just a Get/Set name match."""
    body = analyzer.body(start, {R.RCX: Value("this")})
    if len(body) == 2 and body[1][0].mnemonic == M.RET:
        ins = body[0][0]
        if (ins.mnemonic in (M.MOV, M.MOVZX) and full(ins.op0_register) == R.RAX
                and ins.memory_base == R.RCX and not ins.memory_index):
            return dict(entry=start, direct=ins.memory_displacement,
                        width=MemorySizeExt.size(ins.memory_size))
    for n, (ins, state) in enumerate(body):
        if ins.flow_control != Flow.CALL:
            continue
        target = analyzer.unique(ins.near_branch_target)
        if not target or target["class"] != "Element" or target["member"] not in ("GetValue", "_SetValue"):
            continue
        arg = state.get(R.RDX)
        linked = arg in (Value("global", prop["accessor"]), Value("global", prop["record"]))
        # Some wrappers directly call the accessor and use its return value.
        seq = [i for i, _ in body[max(0, n-5):n]]
        if not linked and len(seq) == 5:
            call, clear, move, restore, level = seq
            linked = (call.flow_control == Flow.CALL and call.near_branch_target == prop["accessor"]
                      and clear.mnemonic == M.XOR and clear.op0_register == clear.op1_register == R.R9D
                      and move.mnemonic == M.MOV and move.op0_register == R.RDX and move.op1_register == R.RAX
                      and restore.mnemonic == M.MOV and restore.op0_register == R.RCX
                      and level.mnemonic == M.LEA and level.op0_register == R.R8D)
        if not linked:
            continue
        arg = state.get(R.R8)
        mode = arg.value if arg and arg.kind == "constant" else None
        if seq and seq[-1].mnemonic == M.LEA and seq[-1].op0_register == R.R8D:
            if state.get(seq[-1].memory_base) == Value("constant", 0) and not seq[-1].memory_index:
                mode = seq[-1].memory_displacement
        return dict(entry=start, site=ins.ip, callee=target["mangled"], level=mode)


def recover(dll, pinned):
    identity, pe, symbols = load_image(dll, pinned)
    analyzer = Analyzer(pe, symbols)
    image = analyzer.image
    entry, = [int(s["rva"], 16) for s in symbols if s["class"] == "Element"
              and s["member"] == "_GetSpecifiedValue"]
    this, tables = switches(image, entry)
    methods = defaultdict(list)
    for sym in symbols:
        if sym["kind"] == "method" and sym.get("rva"):
            methods[sym["class"], sym["member"]].append(int(sym["rva"], 16))
    result = {}
    for sym in symbols:
        if (sym["kind"] != "static_method" or sym["params"] or not sym["member"].endswith("Prop")
                or sym["return_type"] != "struct DirectUI::PropertyInfo const *"):
            continue
        owner, stem = sym["class"], sym["member"][:-4]
        prop = descriptor(image, pe.OPTIONAL_HEADER.ImageBase, int(sym["rva"], 16))
        selector = prop["image_selector"]
        read, write = [t.case(image, selector) for t in tables]
        link = match_cache(image, this, read, write, prop["value_type"])
        if link:
            link.update(read_case=read, write_case=write)
        for verb in ("Get", "Set"):
            starts = methods[owner, verb + stem]
            if len(starts) == 1:
                prop[verb] = wrapper(analyzer, starts[0], prop)
        getter = prop.get("Get") or {}
        if link and "direct" in getter:
            if (link["offset"], link["width"]) != (getter["direct"], getter["width"]):
                raise ValueError(f"getter disagrees with dispatch for {owner}::{stem}")
            link["getter_verified"] = True
        prop["cache"] = link
        key = f"{owner}::{stem}"
        if key in result:
            raise ValueError(f"duplicate property {key}")
        result[key] = prop
    if not result:
        raise ValueError("no property accessors found")
    return dict(identity, specified=entry, properties=result,
                switches=[dict(first=t.first, last=t.first + t.limit, indices=t.indices,
                               jumps=t.jumps, bypass=sorted(t.bypass)) for t in tables])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dll", type=Path, required=True)
    parser.add_argument("--pinned", type=Path, default=Path("pinned"))
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    result = recover(args.dll, args.pinned)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(result, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    rows = result["properties"]
    print(len(rows), "properties,", sum(bool(p["cache"]) for p in rows.values()), "paired cache links")
