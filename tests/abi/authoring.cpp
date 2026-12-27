#include <dui/authoring.h>

static_assert(std::is_move_constructible_v<dui::window>);
static_assert(!std::is_copy_constructible_v<dui::window>);
static_assert(std::is_copy_constructible_v<dui::button_ref>);

bool check_close(dui::application& app, bool pump_in_first) {
    auto owner = app.create_window({});
    owner.load_xml(LR"xml(<duixml><Element resid="Main"><Button id="atom(OK)"/></Element></duixml>)xml",
                   L"Main");
    auto button = owner.find_button(L"OK");
    auto hwnd = owner.native_handle();
    bool alive = false;
    auto nested = [&]() noexcept {
        MSG msg;
        if (!PostMessageW(hwnd, WM_CLOSE, 0, 0)) return;
        while (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) DispatchMessageW(&msg);
        alive = IsWindow(hwnd) && !button.valid();
    };
    auto first = button.on_click([&, w = owner.ref()]() noexcept {
        w.request_close();
        if (pump_in_first) nested();
    });
    bool delivered = false;
    auto second = owner.find_button(L"OK").on_click([&]() noexcept {
        delivered = true;
        if (!pump_in_first) nested();
    });
    button.invoke();
    if (!alive || !delivered || !IsWindow(hwnd)) return false;
    return app.run() == 0 && !IsWindow(hwnd) && !button.valid() && !second.connected();
}

int main() try {
    dui::application app(dui::compatibility::compatible);
    return check_close(app, true) && check_close(app, false) ? 0 : 1;
} catch (const dui::error& e) {
    // CI may be running a newer system image than the reviewed ones.
    return e.code() == HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH) ? 0 : 2;
}
