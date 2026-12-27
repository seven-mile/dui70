#pragma once

#include <dui/session.h>
#include <functional>
#include <memory>
#include <type_traits>
#include <utility>

namespace DirectUI { class Element; }

namespace dui {

// One exact built-in Button. Use and destroy on the session's UI thread.
class click_subscription final {
public:
    click_subscription() noexcept = default;
    ~click_subscription() noexcept;
    click_subscription(const click_subscription&) = delete;
    click_subscription& operator=(const click_subscription&) = delete;

    // Callbacks run synchronously inside DirectUI and may disconnect themselves.
    template<class F>
        requires (std::is_copy_constructible_v<std::decay_t<F>> &&
                  std::is_nothrow_invocable_v<std::decay_t<F>&>)
    [[nodiscard]] HRESULT connect(const session& ui, DirectUI::Element* button, F&& callback) {
        return attach(ui, button, std::forward<F>(callback));
    }

    [[nodiscard]] bool connected() const noexcept;
    void disconnect() noexcept;

private:
    struct listener;
    std::shared_ptr<listener> state_;
    HRESULT attach(const session&, DirectUI::Element*, std::function<void()>);
};

} // namespace dui
