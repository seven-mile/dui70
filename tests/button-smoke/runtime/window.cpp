#include "window.h"
#include <windows.h>
#include <bcrypt.h>
#include <cstdio>
#include <cstring>
#include <Interfaces.h>

namespace DirectUI {
class NativeHWNDHost;
class Button;
}

using namespace DirectUI;

namespace {
static_assert(sizeof(void*) == 8 && sizeof(UID) == 8);
static_assert(offsetof(Event, target) == 0 && offsetof(Event, type) == 8);

struct Profile {
    const char* version;
    BYTE sha256[32];
    unsigned slot;
    HRESULT (*init)(HMODULE);
};

template<class T> bool resolve(HMODULE dll, const char* name, T& dest) {
    dest = reinterpret_cast<T>(GetProcAddress(dll, name));
    if (!dest) std::printf("Missing export %s\n", name);
    return dest != nullptr;
}

#include "calls.inc"

// Use APIs available on the legacy host. Keep the file open without write or
// delete sharing through LoadLibrary and check which module actually loaded.
bool hashFile(HANDLE file, BYTE (&digest)[32]) {
    BCRYPT_ALG_HANDLE alg = nullptr;
    BCRYPT_HASH_HANDLE hash = nullptr;
    bool ok = BCryptOpenAlgorithmProvider(&alg, BCRYPT_SHA256_ALGORITHM, nullptr, 0) >= 0 &&
              BCryptCreateHash(alg, &hash, nullptr, 0, nullptr, 0, 0) >= 0;
    BYTE buffer[16384];
    while (ok) {
        DWORD count = 0;
        ok = ReadFile(file, buffer, sizeof(buffer), &count, nullptr) != FALSE;
        if (!count || !ok) break;
        ok = BCryptHashData(hash, buffer, count, 0) >= 0;
    }
    if (ok) ok = BCryptFinishHash(hash, digest, sizeof(digest), 0) >= 0;
    if (hash) BCryptDestroyHash(hash);
    if (alg) BCryptCloseAlgorithmProvider(alg, 0);
    return ok;
}

const Profile* loadSystemImage(HMODULE& dll) {
    wchar_t path[MAX_PATH];
    UINT n = GetSystemDirectoryW(path, MAX_PATH);
    if (!n || n >= MAX_PATH || wcscat_s(path, L"\\dui70.dll")) return nullptr;
    HANDLE file = CreateFileW(path, GENERIC_READ, FILE_SHARE_READ, nullptr,
                              OPEN_EXISTING, FILE_ATTRIBUTE_NORMAL, nullptr);
    if (file == INVALID_HANDLE_VALUE) return nullptr;
    const Profile* selected = nullptr;
    BYTE digest[32];
    if (hashFile(file, digest)) {
        std::printf("dui70 ");
        for (BYTE b : digest) std::printf("%02X", b);
        std::puts("");
        for (const auto& profile : profiles)
            if (!std::memcmp(profile.sha256, digest, sizeof(digest))) selected = &profile;
    }
    if (selected) dll = LoadLibraryW(path);
    CloseHandle(file);
    wchar_t actual[MAX_PATH];
    DWORD size = dll ? GetModuleFileNameW(dll, actual, MAX_PATH) : 0;
    if (!size || size >= MAX_PATH || _wcsicmp(path, actual)) return nullptr;
    return selected;
}

bool check(HRESULT hr, const char* step) {
    if (FAILED(hr)) std::printf("%s failed 0x%08lX\n", step, hr);
    return SUCCEEDED(hr);
}

void parseError(UCString message, UCString token, int line, void*) {
    std::printf("XML line %d: %ls (%ls)\n", line, message ? message : L"", token ? token : L"");
}
} // namespace

struct ButtonWindow::State final : IElementListener {
    Calls api;
    HMODULE dll = nullptr;
    const Profile* profile = nullptr;
    NativeHWNDHost* host = nullptr;
    HWND hwnd = nullptr;
    DUIXmlParser* parser = nullptr;
    Element* button = nullptr;
    void (*clicked)() = nullptr;
    UID clickId;
    bool com = false, process = false, thread = false, attached = false;

    void OnListenerAttach(Element*) override { attached = true; }
    void OnListenerDetach(Element*) override { attached = false; }
    bool OnListenedPropertyChanging(Element*, const PropertyInfo*, int, Value*, Value*) override {
        return true;
    }
    void OnListenedPropertyChanged(Element*, const PropertyInfo*, int, Value*, Value*) override {}
    void OnListenedInput(Element*, InputEvent*) override {}
    void OnListenedEvent(Element* sender, Event* event) override {
        if (sender == button && event->target == button && event->type.value == clickId.value)
            clicked();
    }

    // Only an exact built-in Button is covered. Never use an Element slot
    // against a subclass or guess which of several folded targets is live.
    auto action() const -> decltype(api.Button_DefaultAction) {
        FARPROC* table = nullptr;
        std::memcpy(&table, button, sizeof(table));
        if (table != api.table) return nullptr;
        auto fn = reinterpret_cast<decltype(api.Button_DefaultAction)>(table[profile->slot]);
        return fn == api.Button_DefaultAction ? fn : nullptr;
    }

    bool initialize(const char16_t* xml, const char16_t* rootId, const char16_t* buttonId, bool activate) {
        profile = loadSystemImage(dll);
        if (!profile) {
            std::puts("No reviewed system image");
            return false;
        }
        std::printf("profile %s DefaultAction slot %u\n", profile->version, profile->slot);
        if (!api.bind(dll)) return false;
        SetProcessDPIAware();
        com = check(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED), "COM");
        if (!com) return false;
        process = check(profile->init(dll), "InitProcessPriv");
        if (!process) return false;
        thread = check(api.InitThread(2), "InitThread");
        if (!thread || !check(api.RegisterAllControls(), "RegisterAllControls")) return false;
        if (!check(api.NativeHWNDHost_Create(L"DirectUI Button", nullptr, nullptr, 100, 100,
                     260, 150, activate ? 0 : WS_EX_NOACTIVATE, WS_CAPTION | WS_SYSMENU, 0, &host),
                   "NativeHWNDHost")) return false;
        hwnd = api.NativeHWNDHost_GetHWND(host);
        HINSTANCE instance = GetModuleHandleW(nullptr);
        if (!check(api.DUIXmlParser_Create(&parser, nullptr, nullptr, parseError, nullptr), "Parser") ||
            !check(api.DUIXmlParser_SetXML(parser, reinterpret_cast<UCString>(xml), instance, instance), "SetXML")) return false;
        Element *root = nullptr, *panel = nullptr;
        unsigned long token = 0;
        if (!check(api.HWNDElement_Create(hwnd, true, 0, nullptr, &token, &root), "HWNDElement")) return false;
        bool ok = check(api.DUIXmlParser_CreateElement(parser, reinterpret_cast<UCString>(rootId), root, nullptr, nullptr, &panel),
                        "CreateElement") && check(api.Element_SetVisible(panel, true), "SetVisible");
        api.Element_EndDefer(panel ? panel : root, token);
        if (!ok) return false;
        api.NativeHWNDHost_Host(host, panel);
        button = api.Element_FindDescendent(panel, api.StrToID(reinterpret_cast<UCString>(buttonId)));
        if (!button || !action()) {
            std::puts("Button identity or slot mismatch");
            return false;
        }
        clickId = api.Button_Click();
        if (!check(api.Element_AddListener(button, this), "AddListener") || !attached) return false;
        int show = activate ? SW_SHOW : SW_SHOWNOACTIVATE;
        api.NativeHWNDHost_ShowWindow(host, show);
        ShowWindow(hwnd, show);
        return true;
    }
};

ButtonWindow::ButtonWindow() : state(nullptr) {}
ButtonWindow::~ButtonWindow() { close(); }

bool ButtonWindow::open(const char16_t* xml, const char16_t* root, const char16_t* button,
                        void (*clicked)(), bool activate) {
    if (state || !clicked) return false;
    state = new State;
    state->clicked = clicked;
    if (state->initialize(xml, root, button, activate)) return true;
    close();
    return false;
}

bool ButtonWindow::invoke() {
    if (!state || !state->attached || !IsWindow(state->hwnd)) return false;
    auto fn = state->action();
    return fn && check(fn(reinterpret_cast<Button*>(state->button)), "DefaultAction");
}

bool ButtonWindow::pump(unsigned milliseconds) {
    if (!state) return false;
    DWORD start = GetTickCount();
    while (IsWindow(state->hwnd) && GetTickCount() - start < milliseconds) {
        MSG msg;
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            if (msg.message == WM_QUIT) return false;
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        Sleep(2);
    }
    return IsWindow(state->hwnd) != FALSE;
}

bool ButtonWindow::close() {
    if (!state) return true;
    State& s = *state;
    if (s.attached && IsWindow(s.hwnd)) s.api.Element_RemoveListener(s.button, state);
    if (s.parser) s.api.DUIXmlParser_Destroy(s.parser);
    s.parser = nullptr;
    if (IsWindow(s.hwnd) && !DestroyWindow(s.hwnd)) return false;
    if (s.host) s.api.NativeHWNDHost_Destroy(s.host);
    if (s.thread) s.api.UnInitThread();
    if (s.process) s.api.UnInitProcessPriv(nullptr);
    if (s.com) CoUninitialize();
    if (s.dll) FreeLibrary(s.dll);
    bool ok = !s.attached && !IsWindow(s.hwnd);
    std::printf("attached=%d window=%d\n", s.attached, IsWindow(s.hwnd));
    delete state;
    state = nullptr;
    return ok;
}
