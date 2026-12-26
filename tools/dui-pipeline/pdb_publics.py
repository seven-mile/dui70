"""Read CodeView S_PUB32 records from MSF 7 PDBs in final PE coordinates.

This reader uses only the Info, DBI, symbol record and optional debug streams.
It does not need type information, a debugger, or an LLVM text dump.
"""
from bisect import bisect_right
from dataclasses import dataclass
from pathlib import Path
import struct
from uuid import UUID


def require(condition, message):
    if not condition:
        raise ValueError(message)


class _Streams:
    """Resolve the MSF directory and gather non-contiguous stream pages."""
    def __init__(self, data):
        self.data = data
        require(len(data) >= 56 and data.startswith(
            b"Microsoft C/C++ MSF 7.00\r\n\x1aDS\0\0\0"), "Expected an MSF 7 PDB")
        size, _, total, length, _, block_map = struct.unpack_from("<6I", data, 32)
        require(size in (512, 1024, 2048, 4096, 8192, 16384, 32768) and
                total * size == len(data), "Invalid MSF page size or file length")
        self.size = size
        count = self.pages(length)
        require(0 < count <= size // 4 and block_map < total, "Invalid MSF directory map")
        blocks = struct.unpack_from(f"<{count}I", data, block_map * size)
        directory = self.gather(blocks, length)
        require(len(directory) >= 4, "Truncated MSF directory")
        number, = struct.unpack_from("<I", directory)
        pos = 4 + 4 * number
        require(pos <= len(directory), "Truncated MSF stream sizes")
        self.streams = []
        for length, in struct.iter_unpack("<I", directory[4:pos]):
            count = 0 if length == 0xffffffff else self.pages(length)
            require(pos + count * 4 <= len(directory), "Truncated MSF stream map")
            blocks = struct.unpack_from(f"<{count}I", directory, pos)
            self.streams.append((blocks, length))
            pos += count * 4

    def pages(self, length):
        return (length + self.size - 1) // self.size

    def gather(self, blocks, length):
        require(length <= len(self.data), "Oversized MSF stream")
        size = self.size
        require(all(0 < b < len(self.data) // size for b in blocks), "Invalid MSF page")
        return b"".join(self.data[b * size:(b + 1) * size] for b in blocks)[:length]

    def __getitem__(self, index):
        require(0 <= index < len(self.streams) and index != 0xffff,
                f"Missing PDB stream {index}")
        return self.gather(*self.streams[index])


@dataclass(frozen=True)
class Public:
    name: str
    rva: int | None
    flags: int
    section: int
    offset: int
    record_offset: int


class Publics:
    """Iterate validated records. Sections are (RVA, extent) in PE table order."""

    def __init__(self, path, *, guid, age, sections, image_size):
        streams = _Streams(Path(path).read_bytes())
        info, dbi = streams[1], streams[3]
        require(len(info) >= 28 and len(dbi) >= 64, "Truncated PDB Info or DBI")
        require(dbi[:4] == b"\xff" * 4, "Unsupported DBI header")
        self.guid = UUID(bytes_le=info[12:28])
        self.info_age, = struct.unpack_from("<I", info, 8)
        self.age, = struct.unpack_from("<I", dbi, 8)
        # Public/stripped PDBs can have a larger Info age. DBI describes the image.
        require(guid and self.guid == UUID(str(guid)), "DLL/PDB GUID mismatch")
        require(self.age == age, f"DLL/PDB DBI age mismatch: RSDS={age}, DBI={self.age}")
        self.image_size = image_size
        self.sections = tuple(sections)
        require(self.sections and image_size, "Missing PE section information")
        self.source_sections = self.sections
        self.sources = ()
        # DBI optional debug stream indices follow the module, section contribution,
        # section map, source, type server and EC substreams. MFC is an index.
        sizes = struct.unpack_from("<5I", dbi, 24)
        length, ec = struct.unpack_from("<II", dbi, 48)
        pos = 64 + sum(sizes) + ec
        require(length % 2 == 0 and pos + length <= len(dbi), "Invalid DBI debug header")
        debug = struct.unpack_from(f"<{length // 2}H", dbi, pos)
        if len(debug) > 4 and debug[4] != 0xffff:
            require(len(debug) > 10 and debug[10] != 0xffff,
                    "OMAP_FROM_SRC requires original section headers")
            original = streams[debug[10]]
            require(original and len(original) % 40 == 0, "Invalid original section headers")
            self.source_sections = tuple((base, max(virtual, raw)) for virtual, base, raw in
                                         struct.iter_unpack("<8xIII20x", original))
            omap = streams[debug[4]]
            require(omap and len(omap) % 8 == 0, "Invalid OMAP_FROM_SRC size")
            self.sources, self.targets = zip(*struct.iter_unpack("<II", omap))
            require(all(a < b for a, b in zip(self.sources, self.sources[1:])),
                    "OMAP source addresses must increase")
        elif len(debug) > 3 and debug[3] != 0xffff:
            raise ValueError("OMAP_TO_SRC alone cannot map public symbols to the image")
        self.records = streams[struct.unpack_from("<H", dbi, 20)[0]]

    def resolve(self, section, offset):
        if not 1 <= section <= len(self.source_sections):
            return None
        base, size = self.source_sections[section - 1]
        if offset >= size:
            return None
        address = base + offset
        if address > 0xffffffff:
            return None
        if self.sources:
            index = bisect_right(self.sources, address) - 1
            if index < 0 or not self.targets[index]:
                return None
            address = self.targets[index] + (address - self.sources[index])
        if not 0 < address < self.image_size:
            return None
        if self.sources and not any(start <= address < start + size for start, size in self.sections):
            return None
        return address

    def __iter__(self):
        # Walk the record stream, not just unique names. Aliases and repeated
        # names carry information even when the downstream model merges them.
        pos = 0
        data = self.records
        while pos < len(data):
            require(pos + 4 <= len(data), "Truncated CodeView record header")
            length, kind = struct.unpack_from("<HH", data, pos)
            end = pos + 2 + length
            require(length >= 2 and end <= len(data), "Invalid CodeView record length")
            if kind == 0x110e:  # S_PUB32
                require(length >= 13, "Truncated S_PUB32")
                flags, offset, section = struct.unpack_from("<IIH", data, pos + 4)
                stop = data.find(b"\0", pos + 14, end)
                require(stop >= 0, "Unterminated S_PUB32 name")
                name = data[pos + 14:stop].decode("utf-8")
                yield Public(name, self.resolve(section, offset), flags, section, offset, pos)
            pos = end
