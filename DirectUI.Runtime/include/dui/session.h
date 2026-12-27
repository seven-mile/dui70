#pragma once

#include <windows.h>

namespace dui {

enum class compatibility { exact, compatible };

// One owning UI thread. Destroy all DirectUI objects before leaving this scope.
class session final {
public:
    session() noexcept = default;
    ~session() noexcept;
    session(const session&) = delete;
    session& operator=(const session&) = delete;

    // Opens the system runtime and enters an STA. Failure leaves no new ownership.
    [[nodiscard]] HRESULT open() noexcept;
    [[nodiscard]] HRESULT open(compatibility policy) noexcept;

    // Bind only the requested groups. All results borrow this session.
    // A failed request clears every output, including any previous binding.
    template<class... Groups>
    [[nodiscard]] HRESULT bind(Groups&... groups) const noexcept {
        static_assert(sizeof...(Groups) > 0);
        auto lookup = [this]<class T>(T& slot, const char* name) noexcept {
            slot = reinterpret_cast<T>(GetProcAddress(module_, name));
            return slot != nullptr;
        };
        HRESULT hr = E_UNEXPECTED;
        if (module_) {
            if (owner_ != GetCurrentThreadId()) hr = RPC_E_WRONG_THREAD;
            else if ((groups.resolve(lookup) && ...)) return S_OK;
            else hr = HRESULT_FROM_WIN32(ERROR_PROC_NOT_FOUND);
        }
        ((groups = Groups{}), ...);
        return hr;
    }

    // Borrowed until destruction. No general class-layout guarantee.
    [[nodiscard]] HMODULE module() const noexcept { return module_; }

private:
    HMODULE module_ = nullptr;
    DWORD owner_ = 0;
    HRESULT (WINAPI *uninit_process_)(HMODULE) = nullptr;
    HRESULT (WINAPI *uninit_thread_)() = nullptr;

    void release() noexcept;
};

} // namespace dui
