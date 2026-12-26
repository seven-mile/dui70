"""Infer x64 ABI observations from an image. No project metadata or C names."""
import argparse
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import subprocess

from iced_x86 import (Decoder, FlowControl as Flow, InstructionInfoFactory,
                      Mnemonic as M, OpAccess as Access, OpKind as Op,
                      Register as R, RegisterExt as Reg)
import pefile
from symbols import check_identity, infer

GPR = (R.RCX, R.RDX, R.R8, R.R9)
SIMD = tuple(R.ZMM0 + i for i in range(4))
VOLATILE = GPR + (R.RAX, R.R10, R.R11) + tuple(R.ZMM0 + i for i in range(6))
READS = {Access.READ, Access.COND_READ, Access.READ_WRITE, Access.READ_COND_WRITE}
WRITES = {Access.WRITE, Access.COND_WRITE, Access.READ_WRITE, Access.READ_COND_WRITE}
DIRECT = (Op.NEAR_BRANCH16, Op.NEAR_BRANCH32, Op.NEAR_BRANCH64)
COPIES = (M.MOV, M.MOVZX, M.MOVSX, M.MOVSXD, M.MOVSS, M.MOVSD)
MAX_INSNS = 600
MAX_DEPTH = 2
INFO = InstructionInfoFactory()


def signed(value):
    return value - (1 << 64) if value >= 1 << 63 else value


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def inputs(pe):
    if pe.FILE_HEADER.Machine != 0x8664:
        raise ValueError("Only Windows x64 is supported")
    # Names distinguish decorated from plain exports, then are discarded.
    return sorted((e.ordinal, e.address) for e in pe.DIRECTORY_ENTRY_EXPORT.symbols
                  if e.name and not e.name.startswith(b'?') and not e.forwarder)


@dataclass(frozen=True)
class Origin:
    slot: int
    bank: str


@dataclass(frozen=True)
class Stack:
    offset: int


def initial():
    state = {R.RSP: Stack(0)}
    for bank, regs in (("gp", GPR), ("fp", SIMD)):
        state.update({r: Origin(i, bank) for i, r in enumerate(regs, 1)})
    return state


def stack_read(state, offset):
    if ("mem", offset) in state:
        return state["mem", offset]
    if 40 <= offset < 40 + 8 * 20 and offset % 8 == 0:
        return Origin(offset // 8, "stack")
    return None


def slot_value(state, slot, bank, tail):
    if slot <= 4:
        return state.get((SIMD if bank == "fp" else GPR)[slot - 1])
    stack = state.get(R.RSP)
    if isinstance(stack, Stack):
        return stack_read(state, stack.offset + 8 * (slot if tail else slot - 1))


class Image:
    exclude_lea = False
    memory_reads = False
    pure_reads = False

    def __init__(self, pe):
        self.bytes = pe.get_memory_mapped_image()
        self.ranges = [(s.VirtualAddress, s.VirtualAddress + s.Misc_VirtualSize)
                       for s in pe.sections if s.Characteristics & 0x20000000]

    @lru_cache(None)
    def decode(self, pc):
        if not any(lo <= pc < hi for lo, hi in self.ranges):
            return None
        ins = Decoder(64, self.bytes[pc:pc + 15], ip=pc).decode()
        return None if ins.is_invalid else ins

    def jump_chain(self, pc):
        chain = [pc]
        for _ in range(8):
            ins = self.decode(pc)
            if not ins or ins.flow_control != Flow.UNCONDITIONAL_BRANCH:
                break
            pc = ins.near_branch_target
            if pc in chain:
                break
            chain.append(pc)
        return chain

    @lru_cache(None)
    def analyze(self, entry, depth):
        # Abstract values are original argument slots and frame-relative aliases.
        # Each path also carries the width of the last return-register definition.
        todo = [(entry, initial(), None)]
        seen = set()
        visits = Counter()
        evidence, returns, limits = {}, set(), set()

        def observe(value, tag, site):
            if isinstance(value, Origin):
                key = value.slot, value.bank
                evidence.setdefault(key, {}).setdefault(tag, hex(site))

        while todo and len(seen) < MAX_INSNS:
            pc, state, result = todo.pop()
            key = pc, frozenset(state.items()), result
            if key in seen:
                continue
            seen.add(key)
            visits[pc] += 1
            if visits[pc] > 5:
                limits.add("path-budget")
                continue
            ins = self.decode(pc)
            if not ins:
                limits.add("undecodable")
                continue
            flow = ins.flow_control
            if flow == Flow.RETURN:
                returns.add(result or "unknown")
                continue
            if flow in (Flow.EXCEPTION, Flow.INTERRUPT):
                continue
            if flow in (Flow.CONDITIONAL_BRANCH, Flow.UNCONDITIONAL_BRANCH):
                todo.append((ins.near_branch_target, state.copy(), result))
                if flow == Flow.UNCONDITIONAL_BRANCH:
                    continue
            if flow in (Flow.CALL, Flow.INDIRECT_CALL, Flow.INDIRECT_BRANCH):
                target = ins.near_branch_target if ins.op0_kind in DIRECT else None
                result = None
                if target and depth and self.decode(target):
                    inner = self.analyze(target, depth - 1)
                    for arg in inner["inputs"]:
                        actual = slot_value(state, arg["slot"], arg["bank"], False)
                        observe(actual, "forwarded", pc)
                        for tag in ("read-address", "write-address"):
                            if tag in arg["evidence"]:
                                observe(actual, tag, pc)
                    result = inner["return"]
                    if inner["limits"]:
                        limits.add("partial-callee")
                else:
                    limits.add("call-depth" if target else "indirect-transfer")
                    for reg in INFO.info(ins).used_registers():
                        if reg.access in READS:
                            observe(state.get(Reg.full_register(reg.register)), "call-target", pc)
                if flow == Flow.INDIRECT_BRANCH:
                    returns.add("unknown")
                    continue
                for reg in VOLATILE:
                    state.pop(reg, None)
                todo.append((ins.next_ip, state, result))
                continue

            info = INFO.info(ins)
            dest, src = ins.op0_register, ins.op1_register
            dst = Reg.full_register(dest)
            value = state.get(Reg.full_register(src)) if ins.op1_kind == Op.REGISTER else None
            base = state.get(Reg.full_register(ins.memory_base))
            offset = signed(ins.memory_displacement)
            addr = (base.offset + offset if isinstance(base, Stack)
                    and ins.memory_index == R.NONE else None)
            is_spill = addr is not None and ins.op0_kind == Op.MEMORY and ins.mnemonic in COPIES
            # Sensitivity test: LEA computes an address without reading the slot.
            if (ins.op1_kind == Op.MEMORY and addr is not None
                    and not (self.exclude_lea and ins.mnemonic == M.LEA)):
                value = stack_read(state, addr)
                observe(value, "stack-read", pc)
            for mem in info.used_memory():
                origin = state.get(Reg.full_register(mem.base))
                if mem.access in READS:
                    observe(origin, "read-address", pc)
                    if (self.memory_reads and addr is not None and ins.op0_kind == Op.MEMORY
                            and mem.base == ins.memory_base
                            and (not self.pure_reads or mem.access == Access.READ)):
                        observe(stack_read(state, addr), "stack-read", pc)
                if mem.access in WRITES:
                    observe(origin, "write-address", pc)
            for reg in info.used_registers():
                full = Reg.full_register(reg.register)
                if reg.access in READS and not (is_spill and full == Reg.full_register(src)):
                    observe(state.get(full), "read", pc)
            old_sp = state.get(R.RSP)
            old_dst = state.get(dst)
            if addr is not None and ins.op0_kind == Op.MEMORY:
                state["mem", addr] = value if is_spill else None
            for reg in info.used_registers():
                full = Reg.full_register(reg.register)
                if reg.access not in WRITES:
                    continue
                state.pop(full, None)
                if full == R.RAX:
                    width = Reg.size(dest if dst == full else reg.register)
                    result = "gp" + str(width * 8)
                elif full == R.ZMM0:
                    result = "vector"
            if ins.op0_kind == Op.REGISTER:
                if ins.mnemonic in COPIES and value is not None:
                    state[dst] = value
                elif ins.mnemonic == M.LEA and ins.memory_index == R.NONE:
                    if addr is not None:
                        state[dst] = Stack(addr)
                    elif isinstance(base, Origin):
                        state[dst] = base
                elif (ins.mnemonic in (M.ADD, M.SUB) and isinstance(old_dst, Stack)
                      and ins.op1_kind in (Op.IMMEDIATE8TO64, Op.IMMEDIATE32TO64)):
                    delta = signed(ins.immediate(1))
                    state[dst] = Stack(old_dst.offset + (delta if ins.mnemonic == M.ADD else -delta))
            if ins.stack_pointer_increment and isinstance(old_sp, Stack):
                state[R.RSP] = Stack(old_sp.offset + ins.stack_pointer_increment)
            todo.append((ins.next_ip, state, result))
        if todo:
            limits.add("instruction-budget")
        args = [{"slot": k, "bank": bank, "evidence": v}
                for (k, bank), v in sorted(evidence.items())]
        return {"inputs": args, "highest_slot": max([a["slot"] for a in args], default=0),
                "return": next(iter(returns)) if len(returns) == 1 else "unknown",
                "exit_writes": sorted(returns), "limits": sorted(limits)}


def publics(pe, pdb, wanted):
    text = subprocess.check_output(["llvm-pdbutil", "dump", "-publics", str(pdb)],
                                   encoding="utf8", errors="replace")
    entries = {}
    for name, section, offset in re.findall(
            r"S_PUB32 [^\n]*\x60(\?[^\x60]+)\x60\s+flags = function, addr = (\d+):(\d+)", text):
        if 1 <= int(section) <= len(pe.sections):
            rva = pe.sections[int(section) - 1].VirtualAddress + int(offset)
            if rva in wanted:
                entries.setdefault(rva, set()).add(name)
    return {rva: sorted(names) for rva, names in entries.items()}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dll", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--pdb", type=Path)
    parser.add_argument("--exclude-lea", action="store_true",
                        help="Post hoc control: do not read stack contents for LEA")
    parser.add_argument("--memory-reads", action="store_true",
                        help="Also count reads of stack operand zero, implies --exclude-lea")
    parser.add_argument("--pure-reads", action="store_true",
                        help="Restrict extra memory observations to read-only operands")
    args = parser.parse_args()
    pe = pefile.PE(str(args.dll))
    image = Image(pe)
    image.pure_reads = args.pure_reads
    image.memory_reads = args.memory_reads or image.pure_reads
    image.exclude_lea = args.exclude_lea or image.memory_reads
    rows = []
    for ordinal, entry in inputs(pe):
        chain = image.jump_chain(entry)
        rows.append({"ordinal": ordinal, "chain": chain,
                     "local": image.analyze(entry, 0), "calls": image.analyze(entry, MAX_DEPTH)})
    report = {"dll_sha256": digest(args.dll), "scanner_sha256": digest(Path(__file__)), "rows": rows}
    report["symbol_reader_sha256"] = digest(Path(__file__).with_name("symbols.py"))
    if args.pure_reads:
        report["control"] = "pure-reads"
    elif args.memory_reads:
        report["control"] = "memory-reads"
    elif args.exclude_lea:
        report["control"] = "exclude-lea"
    if args.pdb:
        # This pass runs only after all machine-code predictions have been made.
        check_identity(pe, args.pdb)
        names = publics(pe, args.pdb, {rva for row in rows for rva in row["chain"]})
        report["pdb_sha256"] = digest(args.pdb)
        for row in rows:
            row["symbols"] = [{"rva": rva, "names": names[rva]}
                              for rva in row["chain"] if rva in names]
            row["symbol_shape"] = infer(row["symbols"])
    with args.out.open("x", encoding="utf8", newline="\n") as f:
        json.dump(report, f, sort_keys=True, indent=2)
        f.write("\n")
    print(len(rows), digest(args.out))


if __name__ == "__main__":
    main()
