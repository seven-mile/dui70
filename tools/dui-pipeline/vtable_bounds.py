"""Additional x64 scan limits for adjacent, unnamed pointer arrays.

A RIP-relative LEA alone can address an interior slot. Require either
publication of the address as a pointer or a run of static callbacks.
These are upper bounds, not proof of the preceding table's exact length.
"""
from bisect import bisect_right
from collections import defaultdict
import re
import struct


_LEA = re.compile(rb"[\x48\x4c]\x8d[\x05\x0d\x15\x1d\x25\x2d\x35\x3d]")


def _store(code, pos):
    """Recognize mov [base + optional disp8], r64. Return source and end."""
    if pos + 3 > len(code):
        return None
    rex, op, modrm = code[pos:pos + 3]
    mode, base = modrm >> 6, modrm & 7
    if rex not in (0x48, 0x49, 0x4c, 0x4d) or op != 0x89 or mode > 1:
        return None
    if mode == 0 and base == 5:  # RIP-relative
        return None
    end = pos + 3
    if base == 4:
        if code[end:end + 1] != b"\x24":  # simple stack/base SIB only
            return None
        end += 1
    end += mode
    if end <= len(code):
        return ((rex & 4) << 1) | ((modrm >> 3) & 7), end
    return None


def _published(code, pos, reg):
    # Permit one unrelated store or a mov r32, imm32. Never skip an
    # arbitrary byte window that could clobber the LEA result.
    store = _store(code, pos)
    if store:
        src, pos = store
        if src == reg:
            return True
    elif pos < len(code) and 0xb8 <= code[pos] <= 0xbf and code[pos] - 0xb8 != reg:
        pos += 5
    else:
        return False
    store = _store(code, pos)
    return bool(store and store[0] == reg)


def anonymous_bounds(blob, sections, executable, image_base, symbols):
    """Return candidate start RVA -> (evidence, instruction RVA)."""
    static = defaultdict(set)
    for sym in symbols:
        if sym.get("rva"):
            static[int(sym["rva"], 16)].add(sym.get("kind") == "static_method")

    named = sorted(int(s["rva"], 16) for s in symbols
                   if s.get("kind") == "vftable" and s.get("rva"))

    def suffix(addr):
        # Keep the whole suffix if even one code pointer could be a
        # named virtual method. Never infer a cut from missing names alone.
        idx = bisect_right(named, addr)
        if not idx or named[idx - 1] == addr or addr - named[idx - 1] >= 400 * 8:
            return None
        limit = named[idx] if idx < len(named) else None
        for va, size, raw, length in sections:
            if not va <= addr < va + min(size, length):
                continue
            if any(lo <= va < hi for lo, hi in executable):
                return None
            targets = set()
            for slot in range(400):
                cell = addr + slot * 8
                if limit is not None and cell >= limit:
                    break
                pos = raw + cell - va
                if cell + 8 > va + min(size, length) or pos + 8 > len(blob):
                    return None
                target = struct.unpack_from("<Q", blob, pos)[0] - image_base
                if not any(lo <= target < hi for lo, hi in executable):
                    break
                targets.add(target)
            else:
                return None  # unbounded
            if targets and targets.isdisjoint(static):
                return "unnamed"
            if len(targets) >= 2 and all(static.get(x) == {True} for x in targets):
                return "static-callbacks"
            return None
        return None

    result = {}
    for va, size, raw, length in sections:
        if not any(lo <= va < hi for lo, hi in executable):
            continue
        code = blob[raw:raw + min(size, length)]
        for match in _LEA.finditer(code):
            pos = match.start()
            if pos + 7 > len(code):
                continue
            target = va + pos + 7 + struct.unpack_from("<i", code, pos + 3)[0]
            if target % 8 or target in result:
                continue
            reg = ((code[pos] & 4) << 1) | (code[pos + 2] >> 3)
            kind = suffix(target)
            if kind == "unnamed" and _published(code, pos + 7, reg):
                result[target] = ("address-store", va + pos)
            elif kind == "static-callbacks":
                result[target] = ("static-callbacks", va + pos)
    return result
