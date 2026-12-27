#pragma once

#include <dui/session.h>
#include <dui_imports.h>
#include <cstring>
#include <memory>
#include <string_view>

#pragma comment(lib, "version.lib")

namespace dui::detail {

inline WORD family(const wchar_t* path) noexcept {
    DWORD size = GetFileVersionInfoSizeW(path, nullptr);
    if (!size) return 0;
    std::unique_ptr<BYTE[]> data(new (std::nothrow) BYTE[size]);
    if (!data || !GetFileVersionInfoW(path, 0, size, data.get())) return 0;
    VS_FIXEDFILEINFO* info = nullptr;
    UINT length = 0;
    if (!VerQueryValueW(data.get(), L"\\", reinterpret_cast<void**>(&info), &length)
        || length < sizeof(*info) || info->dwSignature != VS_FFI_SIGNATURE
        || info->dwFileVersionMS != MAKELONG(0, 10)) return 0;
    return HIWORD(info->dwFileVersionLS);
}

struct listener_table {
    const char* name;
    const char* methods[6];
};

struct dispatch {
    const char* name;
    unsigned jne; // zero for inline dispatch
    unsigned distance;
    unsigned length;
};

struct profile {
    WORD build;
    unsigned prefix;
    unsigned relative[8]; // offsets of disp32/rel32, zero padded
    dispatch calls[4];
    std::string_view digest;
};

#include "profiles.inc"

inline bool reviewed(WORD build) noexcept {
    for (const auto& p : profiles) if (p.build == build) return true;
    return false;
}

struct mapped_image {
    HMODULE module;

    uintptr_t lookup(const char* name) const noexcept {
        return reinterpret_cast<uintptr_t>(GetProcAddress(module, name));
    }

    bool read(uintptr_t address, void* dest, size_t length, bool code = true) const noexcept {
        auto source = reinterpret_cast<const void*>(address);
        MEMORY_BASIC_INFORMATION page{};
        if (!VirtualQuery(source, &page, sizeof(page)) || page.AllocationBase != module
            || page.State != MEM_COMMIT || page.Type != MEM_IMAGE || (page.Protect & PAGE_GUARD)
            || (page.Protect != PAGE_EXECUTE_READ && (code || page.Protect != PAGE_READONLY))
            || length > page.RegionSize - (address - reinterpret_cast<uintptr_t>(page.BaseAddress)))
            return false;
        std::memcpy(dest, source, length);
        return true;
    }
};

inline bool listener_matches(const auto& image) noexcept {
    for (const auto& table : witnesses) {
        uintptr_t slots[6];
        if (!image.read(image.lookup(table.name), slots, sizeof(slots), false)) return false;
        for (unsigned i = 0; i < 6; ++i)
            if (!slots[i] || slots[i] != image.lookup(table.methods[i])) return false;
        // ICF can fold empty methods. Keep the property-change pair distinguishable.
        if (slots[2] == slots[3]) return false;
    }
    return true;
}

inline uintptr_t follow(const auto& image, uintptr_t address, bool conditional) noexcept {
    BYTE bytes[6];
    const unsigned size = conditional ? 6 : 5;
    if (!image.read(address, bytes, size)) return 0;
    if (conditional ? (bytes[0] != 0x0f || bytes[1] != 0x85) : bytes[0] != 0xe9) return 0;
    LONG delta;
    std::memcpy(&delta, bytes + size - sizeof(delta), sizeof(delta));
    return address + size + delta;
}

struct evidence {
    BYTE bytes[128 + 4 * 15];
    unsigned size = 0;

    bool collect(const auto& image, const profile& p) noexcept {
        auto init = follow(image, image.lookup("InitProcessPriv"), false);
        if (!init || p.prefix > 128 || !image.read(init, bytes, p.prefix)) return false;
        size = p.prefix;
        for (unsigned offset : p.relative) {
            if (!offset) break;
            if (offset + 4 > size) return false;
            std::memset(bytes + offset, 0, 4);
        }
        for (const auto& call : p.calls) {
            auto base = image.lookup(call.name);
            if (!base) return false;
            if (call.jne) base = follow(image, base + call.jne, true);
            if (!base || call.length > 15
                || !image.read(base + call.distance - 13, bytes + size, call.length)) return false;
            size += call.length;
        }
        return true;
    }
};

inline HRESULT check_button_imports(const session& ui) noexcept {
    imports::host hosts;
    imports::xml xml;
    imports::element elements;
    imports::tree tree;
    imports::button buttons;
    return ui.bind(hosts, xml, elements, tree, buttons);
}

} // namespace dui::detail
