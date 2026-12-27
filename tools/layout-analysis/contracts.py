"""Read x64 startup and listener evidence from a PE, without loading it."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import struct

from iced_x86 import (Decoder, FlowControl as Flow, MemorySizeExt, Mnemonic as M,
                      OpKind as Op, Register as R)
import pefile

from flow import Value, address, transfer, walk
from slots import solve


def dispatch_rvas(config, base, size):
    # Both dispatchers take the virtual target in RAX. XFG adds a type
    # identifier in R10. Do not infer dispatch from that constant alone.
    slots = set()
    for field in ("GuardCFDispatchFunctionPointer", "GuardXFGDispatchFunctionPointer"):
        pointer = getattr(config, field, 0)
        if pointer and base <= pointer <= base + size - 8:
            slots.add(pointer - base)
    return slots


class Image:
    def __init__(self, data):
        pe = pefile.PE(data=data, fast_load=True)
        if pe.FILE_HEADER.Machine != 0x8664 or pe.OPTIONAL_HEADER.Magic != 0x20b:
            raise ValueError("expected x64 PE32+")
        pe.parse_data_directories(directories=[0, 3, 10])
        self.base = pe.OPTIONAL_HEADER.ImageBase
        self.data = pe.get_memory_mapped_image()
        self.code = [(s.VirtualAddress, s.VirtualAddress + s.Misc_VirtualSize)
                     for s in pe.sections if s.IMAGE_SCN_MEM_EXECUTE]
        self.exports = {s.name.decode(): s.address for s in pe.DIRECTORY_ENTRY_EXPORT.symbols
                        if s.name and not s.forwarder}
        self.ends = {e.struct.BeginAddress: e.struct.EndAddress
                     for e in getattr(pe, "DIRECTORY_ENTRY_EXCEPTION", [])}
        config = getattr(pe, "DIRECTORY_ENTRY_LOAD_CONFIG", None)
        self.dispatch = dispatch_rvas(getattr(config, "struct", None), self.base, len(self.data))

    def code_end(self, rva):
        return next((end for start, end in self.code if start <= rva < end), None)

    def follow(self, rva):
        for _ in range(5):
            end = self.code_end(rva)
            if not end:
                return None
            ins = Decoder(64, self.data[rva:min(end, rva + 15)], ip=rva).decode()
            if ins.flow_control != Flow.UNCONDITIONAL_BRANCH:
                return ins
            rva = ins.near_branch_target

    def guarded(self, ins):
        # Some compilers put two jump thunks between the call and the
        # indirect jump through the PE load-config dispatch pointer.
        if ins.flow_control == Flow.CALL:
            ins = self.follow(ins.near_branch_target)
            if not ins or ins.flow_control != Flow.INDIRECT_BRANCH:
                return False
        elif ins.flow_control != Flow.INDIRECT_CALL:
            return False
        return ins.is_ip_rel_memory_operand and ins.ip_rel_memory_address in self.dispatch


def stack_step(ins, before, allocators):
    after = transfer(ins, before, allocators)
    sp = before.get(R.RSP)
    if sp:
        if ins.mnemonic in (M.PUSH, M.POP) and ins.op0_register != R.RSP:
            after[R.RSP] = Value("stack", sp.value + ins.stack_pointer_increment)
        elif (ins.mnemonic in (M.ADD, M.SUB) and ins.op0_register == R.RSP
              and ins.op1_kind in (Op.IMMEDIATE8TO64, Op.IMMEDIATE32TO64)):
            sign = 1 if ins.mnemonic == M.ADD else -1
            after[R.RSP] = Value("stack", sp.value + sign * ins.immediate(1))
        elif ins.flow_control in (Flow.CALL, Flow.INDIRECT_CALL):
            after[R.RSP] = sp
    return after


def startup(data, start, end):
    initial = {R.RSP: Value("stack"), R.RCX: Value("param")}
    versions, reads = [], []
    for ins, state in walk(data, start, end, initial, step=stack_step, limit=1024):
        if (ins.mnemonic == M.CMP and ins.op0_register == R.ECX
                and state.get(R.RCX) == initial[R.RCX]
                and ins.op1_kind in (Op.IMMEDIATE8TO32, Op.IMMEDIATE32)):
            versions.append(dict(site=ins.ip, value=ins.immediate(1)))
        sp = state.get(R.RSP)
        if (sp and ins.memory_base == R.RSP and not ins.memory_index and not ins.segment_prefix
                and sp.value + ins.memory_displacement == 0x28
                and ((ins.mnemonic in (M.MOV, M.MOVZX) and ins.op1_kind == Op.MEMORY)
                     or ins.mnemonic in (M.CMP, M.TEST))):
            reads.append(dict(site=ins.ip, width=MemorySizeExt.size(ins.memory_size),
                              instruction=str(ins)))
    return dict(entry_comparisons=versions, argument5_reads=reads)


# Reviewed method inventory, independent of the order in Interfaces.h.
METHODS = ("OnListenedEvent", "OnListenedInput", "OnListenedPropertyChanged",
           "OnListenedPropertyChanging", "OnListenerAttach", "OnListenerDetach")
CALLERS = {
    "AddListener": ("OnListenerAttach", "argument"),
    "RemoveListener": ("OnListenerDetach", "argument"),
    "OnInput": ("OnListenedInput", "collection"),
    "OnEvent": ("OnListenedEvent", "collection"),
}


def listener_step(ins, before, allocators):
    after = transfer(ins, before, allocators)
    if (ins.mnemonic != M.MOV or ins.op1_kind != Op.MEMORY or ins.segment_prefix
            or MemorySizeExt.size(ins.memory_size) != 8):
        return after
    base = before.get(ins.memory_base)
    dst, offset = ins.op0_register, ins.memory_displacement
    field = address(ins, before)
    if field and field.kind == "this" and field.value:
        after[dst] = Value("array", field.value)
    elif (base and base.kind == "array" and ins.memory_index
          and ins.memory_index_scale == 8 and offset <= 0x100 and offset % 8 == 0):
        after[dst] = Value("collection", base.value, ins.ip)
    elif base and not ins.memory_index:
        if base.kind in ("argument", "collection") and not offset:
            after[dst] = Value("vptr", site=base.site)
        elif base.kind == "vptr" and offset % 8 == 0:
            after[dst] = Value("slot", offset // 8, base.site)
    return after


def dispatch_slot(image, ins, state):
    if ins.flow_control == Flow.INDIRECT_CALL:
        if ins.op0_kind == Op.REGISTER:
            return state.get(ins.op0_register)
        vptr = state.get(ins.memory_base)
        if (vptr and vptr.kind == "vptr" and not ins.memory_index
                and not ins.segment_prefix and ins.memory_displacement % 8 == 0):
            return Value("slot", ins.memory_displacement // 8, vptr.site)
    if image.guarded(ins):
        return state.get(R.RAX)


def calls(image, start, receiver):
    initial = {R.RCX: Value("this"), R.RDX: Value("argument" if receiver == "argument" else "event")}
    for ins, state in walk(image.data, start, image.code_end(start), initial,
                           step=listener_step, limit=2048):
        slot = dispatch_slot(image, ins, state)
        obj = state.get(R.RCX)
        if (slot and slot.kind == "slot" and obj and obj.kind == receiver
                and obj.site == slot.site and state.get(R.RDX) == Value("this")):
            if receiver == "collection" and state.get(R.R8) != Value("event"):
                continue
            yield dict(site=ins.ip, slot=slot.value, collection_offset=obj.value or None)


def tables(image, interface, methods):
    pattern = re.compile(r"\?\?_7(\w+)@DirectUI@@6B" + re.escape(interface) + r"@1@@")
    for name, addr in sorted(image.exports.items()):
        match = pattern.fullmatch(name)
        if not match:
            continue
        owner = match[1]
        slots = [p - image.base for p in struct.unpack_from(f"<{len(methods)}Q", image.data, addr)]
        if not all(image.code_end(v) for v in slots):
            raise ValueError(f"invalid listener table for {owner}")
        implementations = {}
        for method in methods:
            entries = [v for n, v in image.exports.items()
                       if n.startswith(f"?{method}@{owner}@DirectUI@@")]
            if len(entries) == 1:
                implementations[method] = entries[0]
        yield dict(owner=owner, rva=addr, slots=slots, implementations=implementations)


def analyze(data):
    image = Image(data)
    entry = image.follow(image.exports["InitProcessPriv"])
    if not entry or entry.ip not in image.ends or image.ends[entry.ip] > image.code_end(entry.ip):
        raise ValueError("no bounded InitProcessPriv implementation")
    init = dict(implementation=entry.ip, **startup(image.data, entry.ip, image.ends[entry.ip]))
    evidence = list(tables(image, "IElementListener", METHODS))
    sites = []
    for name, (method, source) in CALLERS.items():
        roots = [v for n, v in image.exports.items() if n.startswith(f"?{name}@Element@DirectUI@@")]
        if len(roots) == 1 and image.code_end(roots[0]):
            sites.extend(dict(caller=name, method=method, **site)
                         for site in calls(image, roots[0], source))
    offsets = {s["collection_offset"] for s in sites if s["collection_offset"] is not None}
    if len(offsets) > 1:
        raise ValueError("inconsistent callback collection offsets")
    listener = dict(tables=evidence, calls=sites,
                    tables_only=solve(METHODS, evidence, []),
                    combined=solve(METHODS, evidence, sites))
    return dict(sha256=hashlib.sha256(data).hexdigest(), InitProcessPriv=init,
                IElementListener=listener)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll", type=Path)
    args = parser.parse_args()
    print(json.dumps(analyze(args.dll.read_bytes()), indent=2))
