#pragma once

#include <windows.h>

namespace dui {

// One owning UI thread. Destroy all DirectUI objects before leaving this scope.
class session final {
public:
    session() noexcept = default;
    ~session() noexcept;
    session(const session&) = delete;
    session& operator=(const session&) = delete;

    // Opens the system runtime and enters an STA. Failure leaves no new ownership.
    [[nodiscard]] HRESULT open() noexcept;

    // Borrowed until destruction. Only the startup ABI is checked by open().
    [[nodiscard]] HMODULE module() const noexcept { return module_; }

private:
    HMODULE module_ = nullptr;
    DWORD owner_ = 0;
    HRESULT (WINAPI *uninit_process_)(HMODULE) = nullptr;
    HRESULT (WINAPI *uninit_thread_)() = nullptr;

    void release() noexcept;
};

} // namespace dui
