"""x64 direct-HeapAlloc DynamicArray bodies. Loaded only for the reviewed legacy pin."""

from iced_x86 import Decoder, Mnemonic as M, Register as R, OpKind as K
import pefile


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


class ArrayEvidence:
    def __init__(self, blob, symbols):
        pe = pefile.PE(data=blob)
        self.image = pe.get_memory_mapped_image()
        self.imports = {i.address - pe.OPTIONAL_HEADER.ImageBase: i.name
                        for mod in pe.DIRECTORY_ENTRY_IMPORT for i in mod.imports}
        self.symbols = [(s["mangled"], int(s["rva"], 16)) for s in symbols
                        if s.get("rva") and "@?$DynamicArrayBase@" in s["mangled"]]

    def code(self, rva, count):
        decoder = Decoder(64, self.image[rva:rva + 192], ip=rva)
        result = []
        for ins in decoder:
            require(not ins.is_invalid, "invalid instruction")
            result.append(ins)
            if len(result) == count or ins.mnemonic == M.RET:
                break
        return result

    def allocation(self, rva):
        code = self.code(rva, 40)
        calls = [i for i, op in enumerate(code) if op.mnemonic == M.CALL]
        require(len(calls) >= 3, "missing allocation or growth call")
        first, second, third = calls[:3]
        for i, name in [(first, b"GetProcessHeap"), (second, b"HeapAlloc")]:
            op = code[i]
            require(op.is_ip_rel_memory_operand and self.imports.get(op.ip_rel_memory_address) == name,
                    "allocator identity")
        require(first > 0 and second == first + 4 and str(code[first - 1]) == "xor ebp,ebp"
                and str(code[first + 1]) == "lea edx,[rbp+8]"
                and str(code[first + 3]) == "mov rcx,rax", "heap call shape")
        size = code[first + 2]
        require(size.mnemonic == M.LEA and size.op0_register == R.R8D
                and size.memory_base == R.RBP and size.memory_index == R.NONE,
                "allocation size")
        return size.memory_displacement, code[third].near_branch_target

    def growth(self, rva):
        # The old count is read from the low 28 bits. BT tests heap storage.
        # Either the inline branch or the full-buffer branch can be out of line.
        code = self.code(rva, 32)
        pos = next((i for i, op in enumerate(code) if op.mnemonic == M.BT), None)
        require(pos is not None and 0 < pos < len(code) - 1
                and str(code[pos - 1]) == "mov eax,[rcx]"
                and str(code[pos]) == "bt eax,1Ch"
                and any(str(op) == "mov r13d,0FFFFFFFh" for op in code[:pos]), "storage test")
        branch = code[pos + 1]
        require(branch.mnemonic in (M.JAE, M.JB), "heap branch")
        inline = branch.near_branch_target if branch.mnemonic == M.JAE else branch.next_ip
        mask, cmp, full = self.code(inline, 3)
        require(str(mask) == "and eax,r13d" and cmp.mnemonic == M.CMP
                and cmp.op0_register == R.EAX and cmp.op1_kind == K.IMMEDIATE8TO32
                and full.mnemonic in (M.JE, M.JNE), "full-buffer test")
        grow = full.near_branch_target if full.mnemonic == M.JE else full.next_ip
        arg, call = self.code(grow, 2)
        require(arg.mnemonic == M.MOV and arg.op0_register == R.EDX
                and call.mnemonic == M.CALL, "growth call")
        return cmp.immediate8to32, call.near_branch_target, cmp.ip

    def stride(self, rva):
        code = self.code(rva, 16)
        for i, op in enumerate(code[1:-1], 1):
            if (op.mnemonic == M.SHL and op.op0_register == R.RCX
                    and op.op1_kind == K.IMMEDIATE8 and str(code[i + 1]) == "cmp rcx,rax"):
                factor = {"mov ecx,ebp": 1, "lea rcx,[rbp+rbp*2]": 3}.get(str(code[i - 1]))
                require(factor and op.immediate8 <= 6
                        and any(str(x) == "cmovne ebp,edx" for x in code[:i]), "stride input")
                return factor << op.immediate8
        raise ValueError("missing growth stride")

    def recover(self, rva, targs):
        size, target = self.allocation(rva)
        gates = []
        for t in sorted(targs):
            suffix = "@?$DynamicArrayBase@" + t + "V?$DoubleAllocationPolicy@"
            require(any(a == target and m.startswith("?SwitchToHeap" + suffix)
                        for m, a in self.symbols), "unmatched growth target")
            prefixes = tuple("?" + op + suffix for op in ("Add", "AddPtr", "Insert"))
            mutations = {a for m, a in self.symbols if m.startswith(prefixes)}
            require(mutations, "no insertion body")
            for a in sorted(mutations):
                capacity, callee, site = self.growth(a)
                require(callee == target, "different growth targets")
                gates.append((capacity, site))
        require(len({g for g, _ in gates}) == 1, "conflicting capacities")
        return size, gates[0][0], self.stride(target), {
            "provenance": "heapalloc+insertion-gate+growth-stride",
            "gate_rvas": sorted({hex(site) for _, site in gates}),
            "switch_rva": hex(target),
        }
