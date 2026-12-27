#pragma once

#include <dui/session.h>
#include <functional>
#include <memory>
#include <stdexcept>
#include <type_traits>
#include <utility>

namespace dui {
namespace detail {
struct application_state;
struct window_state;
struct element_state;
struct handler;
}

class error final : public std::runtime_error {
public:
    error(HRESULT hr, const char* operation) : std::runtime_error(operation), code_(hr) {}
    [[nodiscard]] HRESULT code() const noexcept { return code_; }
private:
    HRESULT code_;
};

class connection final {
public:
    connection(connection&&) noexcept = default;
    connection& operator=(connection&&) noexcept;
    ~connection() noexcept;
    void disconnect() noexcept;
    [[nodiscard]] bool connected() const noexcept;
private:
    friend class button_ref;
    explicit connection(std::shared_ptr<detail::handler> h) : handler_(std::move(h)) {}
    std::shared_ptr<detail::handler> handler_;
};

class element_ref {
public:
    [[nodiscard]] bool valid() const noexcept;
protected:
    explicit element_ref(std::weak_ptr<detail::element_state> state) : state_(state) {}
    std::weak_ptr<detail::element_state> state_;
};

class button_ref final : public element_ref {
public:
    template<class F>
        requires (std::is_copy_constructible_v<std::decay_t<F>> &&
                  std::is_nothrow_invocable_v<std::decay_t<F>&>)
    [[nodiscard]] connection on_click(F&& callback) const {
        return subscribe(std::forward<F>(callback));
    }

    void focus() const;
    void invoke() const;

private:
    friend class window;
    using element_ref::element_ref;
    connection subscribe(std::function<void()>) const;
};

class window_ref final {
public:
    void request_close() const noexcept;
    [[nodiscard]] bool is_open() const noexcept;
private:
    friend class window;
    explicit window_ref(std::weak_ptr<detail::window_state> state) : state_(state) {}
    std::weak_ptr<detail::window_state> state_;
};

class window final {
public:
    window(window&&) noexcept = default;
    window& operator=(window&&) noexcept;
    ~window() noexcept;

    [[nodiscard]] window_ref ref() const noexcept { return window_ref(state_); }
    void request_close() const noexcept { ref().request_close(); }
    [[nodiscard]] HWND native_handle() const noexcept;

    void load_xml(const wchar_t* xml, const wchar_t* root) {
        load(reinterpret_cast<const unsigned short*>(xml), reinterpret_cast<const unsigned short*>(root));
    }
    [[nodiscard]] button_ref find_button(const wchar_t* id) const {
        return find(reinterpret_cast<const unsigned short*>(id));
    }
    void show();

private:
    friend class application;
    explicit window(std::weak_ptr<detail::window_state> state) : state_(state) {}
    std::weak_ptr<detail::window_state> state_;
    void load(const unsigned short*, const unsigned short*);
    button_ref find(const unsigned short*) const;
};

struct window_options {
    const wchar_t* title = L"";
    int width = 640;
    int height = 480;
};

class application final {
public:
    application();
    explicit application(compatibility policy);
    ~application();
    application(const application&) = delete;
    application& operator=(const application&) = delete;

    [[nodiscard]] window create_window(window_options options) {
        return create(reinterpret_cast<const unsigned short*>(options.title),
                      options.width, options.height);
    }
    int run();

private:
    window create(const unsigned short*, int, int);
    std::unique_ptr<detail::application_state> state_;
};

} // namespace dui
