"""Conservative x64 register provenance at reachable instruction boundaries."""
from collections import deque
from dataclasses import dataclass

from iced_x86 import (Decoder, FlowControl as Flow, InstructionInfoFactory,
                      MemorySizeExt, Mnemonic as M, OpAccess as Access,
                      OpKind as Op, Register as R, RegisterExt as Reg)

ARGS = (R.RCX, R.RDX, R.R8, R.R9)
VOLATILE = (*ARGS, R.RAX, R.R10, R.R11)
WRITES = {Access.WRITE, Access.COND_WRITE, Access.READ_WRITE, Access.READ_COND_WRITE}
INFO = InstructionInfoFactory()


@dataclass(frozen=True)
class Value:
    kind: str
    value: int = 0
    site: int = 0
    width: int = 0


def full(reg):
    return Reg.full_register(reg) if reg else 0


def address(ins, state):
    if ins.memory_index or ins.segment_prefix or ins.memory_displacement > 0xffff:
        return None
    base = state.get(ins.memory_base)
    if base and base.kind in ("this", "source", "ref", "object"):
        return Value(base.kind, base.value + ins.memory_displacement, base.site, base.width)


def transfer(ins, before, allocators):
    after = before.copy()
    for use in INFO.info(ins).used_registers():
        if use.access in WRITES:
            after.pop(full(use.register), None)
    if ins.flow_control in (Flow.CALL, Flow.INDIRECT_CALL):
        for reg in VOLATILE:
            after.pop(reg, None)
        size = before.get(R.RCX)
        if (ins.flow_control == Flow.CALL and ins.near_branch_target in allocators
                and size and size.kind == "constant" and 0 < size.value < 0x10000):
            after[R.RAX] = Value("object", 0, ins.ip, size.value)
        return after

    dst = ins.op0_register
    if not dst or not Reg.is_gpr(dst) or Reg.size(dst) < 4:
        return after
    val = None
    if ins.mnemonic == M.LEA and Reg.size(dst) == 8:
        if ins.is_ip_rel_memory_operand:
            val = Value("global", ins.ip_rel_memory_address)
        else:
            val = address(ins, before)
            if val and val.kind == "this":
                val = Value("this", val.value, ins.ip)
    elif ins.mnemonic == M.XOR and dst == ins.op1_register:
        val = Value("constant", 0)
    elif ins.mnemonic in (M.MOV, M.MOVZX, M.MOVSX):
        if ins.op1_kind == Op.REGISTER and Reg.size(ins.op1_register) == Reg.size(dst):
            val = before.get(full(ins.op1_register))
            if val and Reg.size(dst) < 8 and val.kind not in ("param", "constant", "copy"):
                val = None
        elif ins.op1_kind in (Op.IMMEDIATE32, Op.IMMEDIATE64, Op.IMMEDIATE32TO64):
            val = Value("constant", ins.immediate(1))
        elif ins.op1_kind == Op.MEMORY:
            src = address(ins, before)
            if src and src.kind == "source":
                val = Value("copy", src.value, ins.ip, MemorySizeExt.size(ins.memory_size))
    if val:
        after[full(dst)] = val
    return after


def walk(image, start, end, initial, allocators=(), *, step=transfer, limit=None):
    """Meet aliases at joins before emitting evidence. Ignore unreachable bytes."""
    pending = deque([start])
    states = {start: initial}
    instructions = {}
    while pending:
        ip = pending.popleft()
        ins = Decoder(64, image[ip:min(end, ip + 15)], ip=ip).decode()
        if ins.is_invalid:
            continue
        instructions[ip] = ins
        if limit is not None and len(instructions) > limit:
            raise ValueError("instruction budget exceeded")
        after = step(ins, states[ip], allocators)
        flow = ins.flow_control
        targets = []
        if flow in (Flow.NEXT, Flow.CALL, Flow.INDIRECT_CALL, Flow.CONDITIONAL_BRANCH):
            targets.append(ins.next_ip)
        if flow in (Flow.CONDITIONAL_BRANCH, Flow.UNCONDITIONAL_BRANCH):
            targets.append(ins.near_branch_target)
        for target in targets:
            if not start <= target < end:
                continue
            if target in states:
                old = states[target]
                merged = {k: v for k, v in old.items() if after.get(k) == v}
                if merged == old:
                    continue
                states[target] = merged
            else:
                states[target] = after
            pending.append(target)
    for ip in sorted(instructions):
        yield instructions[ip], states[ip]
