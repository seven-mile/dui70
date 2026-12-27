#include <windows.h>
#include <cstdio>
#include <cstring>
#include <DirectUI.h>

using namespace DirectUI;

struct Listener final : IElementListener {
    int clicks = 0;
    bool attached = false;

    void OnListenerAttach(Element*) override { attached = true; }
    void OnListenerDetach(Element*) override { attached = false; }
    bool OnListenedPropertyChanging(Element*, const PropertyInfo*, int, Value*, Value*) override {
        return true;
    }
    void OnListenedPropertyChanged(Element*, const PropertyInfo*, int, Value*, Value*) override {}
    void OnListenedInput(Element*, InputEvent*) override {}
    void OnListenedEvent(Element* sender, Event* event) override {
        if (event->target == sender && event->type == Button::Click) {
            ++clicks;
            std::printf("Button::Click %d\n", clicks);
        }
    }
};

static bool check(HRESULT result, const char* step) {
    std::printf("%s 0x%08lX\n", step, result);
    return SUCCEEDED(result);
}

static void pump(HWND hwnd, DWORD milliseconds) {
    DWORD start = GetTickCount();
    while (IsWindow(hwnd) && GetTickCount() - start < milliseconds) {
        MSG msg;
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            if (msg.message == WM_QUIT) return;
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        }
        Sleep(2);
    }
}

static void parseError(UCString message, UCString token, int line, void*) {
    std::printf("XML line %d: %ls (%ls)\n", line, message ? message : L"", token ? token : L"");
}

static bool exercise(NativeHWNDHost* host, DUIXmlParser* parser, Listener& listener, bool automatic) {
    // The Win7 reader switches to stylesheet parsing permanently.
    // SetXML can still report S_FALSE if the element tree was skipped.
    const auto xml = LR"xml(<duixml>
      <Element resid="Main" sheet="state" layout="borderlayout()" background="white">
        <Button id="atom(Test)" layoutpos="absolute" x="20" y="20"
                width="200" height="52" active="mouse" content="Click me" contentalign="middlecenter" />
      </Element>
      <stylesheets><style resid="state">
        <Button background="rgb(192,220,244)" />
        <if mousefocused="true"><Button background="rgb(152,202,242)" /></if>
        <if pressed="true"><Button background="rgb(104,174,226)" /></if>
      </style></stylesheets>
    </duixml>)xml";
    HINSTANCE instance = GetModuleHandleW(nullptr);
    HWND hwnd = host->GetHWND();
    if (!check(parser->SetXML(xml, instance, instance), "SetXML")) return false;
    Element *root = nullptr, *panel = nullptr;
    unsigned long token = 0;
    if (!check(HWNDElement::Create(hwnd, true, 0, nullptr, &token, &root), "HWNDElement")) return false;
    bool created = check(parser->CreateElement(L"Main", root, nullptr, nullptr, &panel), "CreateElement");
    if (created) created = check(panel->SetVisible(true), "SetVisible");
    (created ? panel : root)->EndDefer(token);
    if (!created) return false;
    host->Host(panel);

    auto button = panel->FindDescendent(StrToID(L"Test"));
    if (!button || !check(button->AddListener(&listener), "AddListener")) return false;
    host->ShowWindow(automatic ? SW_SHOWNOACTIVATE : SW_SHOW);
    ShowWindow(hwnd, automatic ? SW_SHOWNOACTIVATE : SW_SHOW);
    pump(hwnd, 150);
    if (automatic && IsWindow(hwnd)) {
        // Exercise the generated virtual slot and let Button raise its own event.
        if (!check(button->DefaultAction(), "DefaultAction")) return false;
    }
    if (!automatic) std::puts("Click the button once within 60 seconds.");
    DWORD start = GetTickCount();
    while (IsWindow(hwnd) && !listener.clicks &&
           GetTickCount() - start < (automatic ? 3000u : 60000u)) {
        pump(hwnd, 20);
    }
    pump(hwnd, 50);
    bool ok = listener.attached && listener.clicks == 1 && IsWindow(hwnd);
    if (listener.attached && IsWindow(hwnd)) button->RemoveListener(&listener);
    std::printf("clicks=%d attached=%d\n", listener.clicks, listener.attached);
    return ok && !listener.attached;
}

int main(int argc, char** argv) {
    setvbuf(stdout, nullptr, _IONBF, 0);
    bool automatic = argc == 2 && !std::strcmp(argv[1], "--auto");
#ifdef DUI_LEGACY
    // Quick rejection for a mismatched runtime. The runner also verifies the file hash.
    auto image = reinterpret_cast<const BYTE*>(GetModuleHandleW(L"dui70.dll"));
    if (!image) return 2;
    auto dos = reinterpret_cast<const IMAGE_DOS_HEADER*>(image);
    auto nt = reinterpret_cast<const IMAGE_NT_HEADERS64*>(image + dos->e_lfanew);
    std::printf("dui70 timestamp=%08lX size=%08lX\n",
                nt->FileHeader.TimeDateStamp, nt->OptionalHeader.SizeOfImage);
    if (nt->FileHeader.TimeDateStamp != 0x4A5BDF25 || nt->OptionalHeader.SizeOfImage != 0xF2000) {
        std::puts("Not the reviewed Win7 x64 image");
        return 2;
    }
#endif
    SetProcessDPIAware();
    if (!check(CoInitializeEx(nullptr, COINIT_APARTMENTTHREADED), "COM")) return 1;
#ifdef DUI_LEGACY
    HRESULT process = InitProcessPriv(8, nullptr, false, true);
#else
    HRESULT process = InitProcessPriv(14, nullptr, false, true, true);
#endif
    bool ok = false;
    if (check(process, "InitProcessPriv")) {
        if (check(InitThread(2), "InitThread")) {
            Listener listener;
            NativeHWNDHost* host = nullptr;
            if (check(RegisterAllControls(), "RegisterAllControls") &&
                check(NativeHWNDHost::Create(L"DirectUI Button", nullptr, nullptr, 100, 100,
                    260, 150, automatic ? WS_EX_NOACTIVATE : 0, WS_CAPTION | WS_SYSMENU,
                    0, &host), "NativeHWNDHost")) {
                HWND hwnd = host->GetHWND();
                DUIXmlParser* parser = nullptr;
                if (check(DUIXmlParser::Create(&parser, nullptr, nullptr, parseError, nullptr), "Parser")) {
                    ok = exercise(host, parser, listener, automatic);
                    parser->Destroy();
                }
                if (IsWindow(hwnd)) ::DestroyWindow(hwnd);
                if (IsWindow(hwnd)) return 2;
                host->Destroy();
                std::puts("HWND closed and host released");
            }
            UnInitThread();
        }
        UnInitProcessPriv(nullptr);
    }
    CoUninitialize();
    std::puts(ok ? "PASS" : "FAIL");
    return ok ? 0 : 1;
}
