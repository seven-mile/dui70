#include <dui/session.h>
#include <dui/click_subscription.h>
#include <type_traits>

static_assert(!std::is_copy_constructible_v<dui::session>);
static_assert(!std::is_move_constructible_v<dui::session>);

static_assert(!std::is_copy_constructible_v<dui::click_subscription>);

int check_session() {
    dui::session ui;
    if (ui.open(static_cast<dui::compatibility>(-1)) != E_INVALIDARG || ui.module()) return 10;
    dui::click_subscription click;
    int count = 0;
    if (click.connect(ui, nullptr, [&]() noexcept { ++count; }) != E_POINTER) return 8;
    click.disconnect();
    if (click.connected() || count) return 9;
    if (CoInitializeEx(nullptr, COINIT_MULTITHREADED) != S_OK) return 1;
    HRESULT hr = ui.open();
    CoUninitialize();
    if (hr != RPC_E_CHANGED_MODE || ui.module()) return 2;

    // Retry on the same object. CI can have a newer, unreviewed system DLL.
    hr = ui.open();
    if (hr == HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH)) {
        if (ui.module() || ui.open() != hr) return 3;
        return 0;
    }
    if (FAILED(hr) || !ui.module()) return 4;
    dui::session other;
    if (other.open() != HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED)) return 5;
    return other.module() || !ui.module() ? 6 : 0;
}

int main() {
    if (int result = check_session()) return result;
    // An STA reference leaked on either path would prevent entering an MTA.
    if (CoInitializeEx(nullptr, COINIT_MULTITHREADED) != S_OK) return 7;
    CoUninitialize();
    return 0;
}
