// Run in a separate process against the verified x64 pin. Never call into it.
#include "../../DirectUI.Runtime/src/compatibility.h"
#include <bcrypt.h>
#include <cassert>

using namespace dui::detail;

// Change only copies returned to the reader, never the mapped image.
struct control : mapped_image {
    const char* missing = "";
    bool swap_properties = false;
    uintptr_t change = 0, second = 0;

    uintptr_t lookup(const char* name) const noexcept {
        return std::strcmp(name, missing) == 0 ? 0 : mapped_image::lookup(name);
    }

    bool read(uintptr_t address, void* dest, size_t length, bool code = true) const noexcept {
        if (!mapped_image::read(address, dest, length, code)) return false;
        if (!code && swap_properties) {
            auto slots = static_cast<uintptr_t*>(dest);
            std::swap(slots[2], slots[3]);
        }
        if (change >= address && change - address < length)
            static_cast<BYTE*>(dest)[change - address] ^= 8;
        if (second >= address && second - address < length)
            static_cast<BYTE*>(dest)[second - address] ^= 8;
        return true;
    }
};

bool matches(const control& image, const profile& p) {
    evidence sample;
    if (!sample.collect(image, p)) return false;
    BYTE digest[32];
    assert(BCryptHash(BCRYPT_SHA256_ALG_HANDLE, nullptr, 0, sample.bytes, sample.size,
                      digest, sizeof(digest)) == 0);
    constexpr char digits[] = "0123456789ABCDEF";
    size_t i = 0;
    for (BYTE byte : digest)
        if (p.digest[i++] != digits[byte >> 4] || p.digest[i++] != digits[byte & 15]) return false;
    return true;
}

int wmain(int argc, wchar_t** argv) {
    assert(argc == 2 && family(argv[1]) == 26100 && !reviewed(22621));
    control image{LoadLibraryExW(argv[1], nullptr, DONT_RESOLVE_DLL_REFERENCES)};
    assert(image.module && listener_matches(image));
    image.swap_properties = true;
    assert(!listener_matches(image));
    image.swap_properties = false;
    image.missing = witnesses[0].methods[4];
    assert(!listener_matches(image));
    image.missing = "";

    const profile* pin = nullptr;
    for (const auto& p : profiles)
        if (p.build == 26100 && matches(image, p)) pin = &p;
    assert(pin);
    const auto init = follow(image, image.lookup("InitProcessPriv"), false);
    image.change = image.lookup("InitProcessPriv");
    assert(!matches(image, *pin));
    image.change = init + 35; // cmp ecx, 14
    assert(!matches(image, *pin));
    image.change = init + 117; // [rsp+70h]
    assert(!matches(image, *pin));
    image.change = init + 38; // rel32 only
    assert(matches(image, *pin));
    const auto& event = pin->calls[3];
    image.change = image.lookup(event.name) + event.distance - 1; // slot 5 -> 4
    const auto& input = pin->calls[2];
    image.second = follow(image, image.lookup(input.name) + input.jne, true)
                 + input.distance - 1; // slot 4 -> 5
    assert(listener_matches(image));
    for (const auto& p : profiles)
        if (p.build == 26100) assert(!matches(image, p));
    image.change = image.second = 0;
    image.missing = event.name;
    assert(!matches(image, *pin));
    FreeLibrary(image.module);
}
