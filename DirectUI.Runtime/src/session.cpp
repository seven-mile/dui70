#include <dui/session.h>
#include <DirectUI.h>
#include <bcrypt.h>
#include "compatibility.h"
#include <exception>
#include <string_view>

#pragma comment(lib, "bcrypt.lib")
#pragma comment(lib, "ole32.lib")

namespace {
LONG active = 0;

enum class startup { legacy, modern };

// Scope these identities to startup. They say nothing about class layouts.
constexpr struct {
    std::string_view sha256;
    startup abi;
} images[] = {
    {"98D21EFFF511E407336A226420701E82554DA01FA05661303836B6860D63749D", startup::legacy},
    {"2080E43F5D997A3BD9827F38D8F3029D88F77A7F301966FBA10EC0ACAD9AA556", startup::modern},
    {"BBC649A131309E29AD6886673DF37824F8C9EBB15903A1A10AE0C833361EB24F", startup::modern},
};

HRESULT sha256(HANDLE file, dui::detail::evidence* sample, char (&hex)[64]) noexcept {
    BCRYPT_ALG_HANDLE alg = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    BYTE buffer[16384], digest[32];
    NTSTATUS status = BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr, 0);
    if (status < 0) return HRESULT_FROM_NT(status);
    status = BCryptCreateHash(alg, &hash, nullptr, 0, nullptr, 0, 0);
    HRESULT hr = S_OK;
    if (sample && status >= 0) status = BCryptHashData(hash, sample->bytes, sample->size, 0);
    while (!sample && status >= 0) {
        DWORD count;
        if (!ReadFile(file, buffer, sizeof(buffer), &count, nullptr)) {
            hr = HRESULT_FROM_WIN32(GetLastError());
            break;
        }
        if (!count) break;
        status = BCryptHashData(hash, buffer, count, 0);
    }
    if (status >= 0 && SUCCEEDED(hr)) status = BCryptFinishHash(hash, digest, sizeof(digest), 0);
    if (hash) BCryptDestroyHash(hash);
    BCryptCloseAlgorithmProvider(alg, 0);
    if (FAILED(hr)) return hr;
    if (status < 0) return HRESULT_FROM_NT(status);

    constexpr char digits[] = "0123456789ABCDEF";
    for (size_t i = 0; i < sizeof(digest); ++i) {
        hex[2*i] = digits[digest[i] >> 4];
        hex[2*i+1] = digits[digest[i] & 15];
    }
    return S_OK;
}

HRESULT identify(HANDLE file, startup& abi) noexcept {
    char hex[64];
    HRESULT hr = sha256(file, nullptr, hex);
    if (FAILED(hr)) return hr;
    for (const auto& image : images) {
        if (image.sha256 == std::string_view(hex, sizeof(hex))) {
            abi = image.abi;
            return S_OK;
        }
    }
    return HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH);
}

HRESULT check_family(const dui::session& ui, WORD build) noexcept {
    using namespace dui::detail;
    HRESULT hr = check_button_imports(ui);
    if (FAILED(hr)) return hr;
    mapped_image image{ui.module()};
    if (!listener_matches(image)) return HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH);
    for (const auto& p : profiles) {
        evidence sample;
        if (build != p.build || !sample.collect(image, p)) continue;
        char hex[64];
        hr = sha256(nullptr, &sample, hex);
        if (FAILED(hr)) return hr;
        if (p.digest == std::string_view(hex, sizeof(hex))) return S_OK;
    }
    return HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH);
}

HRESULT load_system_image(HMODULE& module, startup& abi, dui::compatibility policy,
                          WORD& build) noexcept {
    wchar_t path[MAX_PATH];
    UINT n = GetSystemDirectoryW(path, MAX_PATH);
    if (!n) return HRESULT_FROM_WIN32(GetLastError());
    if (n >= MAX_PATH || wcscat_s(path, L"\\dui70.dll"))
        return HRESULT_FROM_WIN32(ERROR_INSUFFICIENT_BUFFER);

    // A pre-existing mapping can outlive a servicing update to the file.
    if (GetModuleHandleW(path)) return HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED);
    HANDLE file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, nullptr,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return HRESULT_FROM_WIN32(GetLastError());
    HRESULT hr = identify(file, abi);
    if (policy == dui::compatibility::compatible && hr == HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH)) {
        build = dui::detail::family(path);
        if (dui::detail::reviewed(build)) {
            abi = startup::modern;
            hr = S_OK;
        }
    }
    if (SUCCEEDED(hr)) {
        module = LoadLibraryW(path);
        if (!module) hr = HRESULT_FROM_WIN32(GetLastError());
    }
    CloseHandle(file);
    if (FAILED(hr)) return hr;
    wchar_t actual[MAX_PATH];
    DWORD size = GetModuleFileNameW(module, actual, MAX_PATH);
    if (!size || size >= MAX_PATH || _wcsicmp(path, actual))
        return HRESULT_FROM_WIN32(ERROR_BAD_PATHNAME);
    return S_OK;
}
} // namespace

namespace dui {

HRESULT session::open() noexcept {
    return open(compatibility::exact);
}

HRESULT session::open(compatibility policy) noexcept {
    if (policy != compatibility::exact && policy != compatibility::compatible) return E_INVALIDARG;
    if (InterlockedCompareExchange(&active, 1, 0))
        return HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED);

    HRESULT hr = CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED);
    if (FAILED(hr)) {
        InterlockedExchange(&active, 0);
        return hr;
    }
    owner_ = GetCurrentThreadId();
    startup abi{};
    WORD build = 0;
    hr = load_system_image(module_, abi, policy, build);
    if (SUCCEEDED(hr) && build) hr = check_family(*this, build);
    if (FAILED(hr)) {
        release();
        return hr;
    }

    // Resolve every inverse before entering the corresponding scope.
    auto init = GetProcAddress(module_, "InitProcessPriv");
    auto end = reinterpret_cast<decltype(&UnInitProcessPriv)>(GetProcAddress(module_, "UnInitProcessPriv"));
    auto enter = reinterpret_cast<decltype(&InitThread)>(GetProcAddress(module_, "InitThread"));
    auto leave = reinterpret_cast<decltype(&UnInitThread)>(GetProcAddress(module_, "UnInitThread"));
    auto controls = reinterpret_cast<decltype(&RegisterAllControls)>(GetProcAddress(module_, "RegisterAllControls"));
    if (!init || !end || !enter || !leave || !controls) {
        release();
        return HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND);
    }

    using legacy_init = HRESULT (WINAPI *)(int, HMODULE, bool, bool);
    hr = abi == startup::legacy
        ? reinterpret_cast<legacy_init>(init)(8, nullptr, false, true)
        : reinterpret_cast<decltype(&InitProcessPriv)>(init)(14, nullptr, false, true, true);
    if (SUCCEEDED(hr)) {
        uninit_process_ = end;
        hr = enter(2);
    }
    if (SUCCEEDED(hr)) {
        uninit_thread_ = leave;
        NTSTATUS status = controls();
        hr = status < 0 ? HRESULT_FROM_NT(status) : S_OK;
    }
    if (FAILED(hr)) release();
    return hr;
}

void session::release() noexcept {
    if (uninit_thread_) uninit_thread_();
    if (uninit_process_) uninit_process_(nullptr);
    if (module_) FreeLibrary(module_);
    CoUninitialize();
    uninit_thread_ = nullptr;
    uninit_process_ = nullptr;
    module_ = nullptr;
    owner_ = 0;
    InterlockedExchange(&active, 0);
}

session::~session() noexcept {
    if (!owner_) return;
    if (owner_ != GetCurrentThreadId()) std::terminate();
    release();
}

} // namespace dui
