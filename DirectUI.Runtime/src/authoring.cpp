#include <dui/authoring.h>
#include <dui/click_subscription.h>
#include <dui_imports.h>
#include <algorithm>
#include <list>
#include <vector>

#pragma comment(lib, "comctl32.lib")
#pragma comment(lib, "user32.lib")

namespace dui {
namespace detail {

void check(HRESULT hr, const char* operation) {
    if (FAILED(hr)) throw error(hr, operation);
}

struct application_state {
    DWORD thread = GetCurrentThreadId();
    session ui;
    imports::host hosts;
    imports::xml xml;
    imports::element elements;
    imports::tree tree;
    imports::button buttons;
    std::list<std::shared_ptr<window_state>> windows;
    bool running = false;
    unsigned callbacks = 0;

    void require_thread() const noexcept {
        if (thread != GetCurrentThreadId()) std::terminate();
    }
};

enum class phase { open, requested, destroying, closed };

struct window_state {
    application_state& app;
    phase status = phase::open;
    DirectUI::NativeHWNDHost* host = nullptr;
    HWND hwnd = nullptr;
    DirectUI::DUIXmlParser* parser = nullptr;
    DirectUI::Element* panel = nullptr;
    std::wstring document;
    std::vector<std::shared_ptr<element_state>> observed;

    explicit window_state(application_state& app) : app(app) {}

    void request() noexcept {
        app.require_thread();
        if (status == phase::open) status = phase::requested;
    }

    static LRESULT CALLBACK proc(HWND hwnd, UINT msg, WPARAM wp, LPARAM lp,
                                 UINT_PTR id, DWORD_PTR context) noexcept {
        auto& self = *reinterpret_cast<window_state*>(context);
        if (msg == WM_CLOSE) {
            self.request();
            return 0;
        }
        if (msg == WM_DESTROY) self.status = phase::destroying;
        if (msg == WM_NCDESTROY) {
            RemoveWindowSubclass(hwnd, proc, id);
            self.status = phase::closed;
            self.hwnd = nullptr;
        }
        return DefSubclassProc(hwnd, msg, wp, lp);
    }

    ~window_state() {
        app.require_thread();
        status = phase::destroying;
        observed.clear();
        if (parser) app.xml.Destroy(parser);
        if (hwnd && !DestroyWindow(hwnd)) std::terminate();
        if (host) app.hosts.Destroy(host);
    }
};

struct handler {
    std::weak_ptr<element_state> element;
    std::function<void()> callback;
    bool active = true;
};

struct element_state {
    window_state& window;
    DirectUI::Element* source;
    click_subscription listener;
    std::vector<std::weak_ptr<handler>> handlers;
    unsigned depth = 0;

    element_state(window_state& owner, DirectUI::Element* target) : window(owner), source(target) {}

    bool valid() const noexcept {
        window.app.require_thread();
        return window.status == phase::open && listener.connected()
            && window.app.tree.IsDescendent(window.panel, source);
    }

    void dispatch() noexcept {
        if (!valid()) return;
        ++window.app.callbacks;
        ++depth;
        // Each nested delivery sees its own upper bound. The backing vector
        // may reallocate during a handler, so retain no iterators across it.
        const auto count = handlers.size();
        for (size_t i = 0; i < count; ++i) {
            if (!listener.connected() || window.status >= phase::destroying) break;
            if (auto h = handlers[i].lock(); h && h->active) h->callback();
        }
        --depth;
        --window.app.callbacks;
    }

    void compact() {
        if (!depth) std::erase_if(handlers, [](auto& weak) { return weak.expired(); });
    }
};

std::shared_ptr<window_state> require_open(const std::weak_ptr<window_state>& ref) {
    auto w = ref.lock();
    if (!w || w->status != phase::open) throw error(RO_E_CLOSED, "window closed");
    w->app.require_thread();
    return w;
}

} // namespace detail

application::application() : application(compatibility::exact) {}

application::application(compatibility policy) : state_(std::make_unique<detail::application_state>()) {
    auto& app = *state_;
    detail::check(app.ui.open(policy), "DirectUI session");
    detail::check(app.ui.bind(app.hosts, app.xml, app.elements, app.tree, app.buttons),
                  "bind authoring imports");
}

application::~application() {
    auto& app = *state_;
    app.require_thread();
    if (app.running || app.callbacks) std::terminate();
    app.windows.clear();
}

window application::create(UCString title, int width, int height) {
    auto& app = *state_;
    app.require_thread();
    if (!title || width <= 0 || height <= 0) throw error(E_INVALIDARG, "window options");
    auto w = std::make_shared<detail::window_state>(app);
    // Do not let an individual host post WM_QUIT for the entire UI thread.
    constexpr unsigned no_quit = 2;
    detail::check(app.hosts.Create(title, nullptr, nullptr, CW_USEDEFAULT, CW_USEDEFAULT,
                                  width, height, 0, WS_OVERLAPPEDWINDOW, no_quit, &w->host),
                  "NativeHWNDHost::Create");
    w->hwnd = app.hosts.GetHWND(w->host);
    if (!w->hwnd || !SetWindowSubclass(w->hwnd, w->proc, 1, reinterpret_cast<DWORD_PTR>(w.get())))
        throw error(E_FAIL, "install window subclass");
    app.windows.push_back(w);
    return window(w);
}

int application::run() {
    auto& app = *state_;
    app.require_thread();
    if (app.running || app.callbacks) throw error(E_UNEXPECTED, "nested application::run");
    app.running = true;
    struct reset { bool& flag; ~reset() { flag = false; } } reset_running{app.running};

    for (;;) {
        // Only this outer loop owns teardown. A nested message pump can
        // request closure but cannot consume a message that commits it.
        auto it = std::find_if(app.windows.begin(), app.windows.end(), [](const auto& w) {
            return w->status != detail::phase::open;
        });
        if (it != app.windows.end()) {
            auto closing = std::move(*it);
            app.windows.erase(it);
            continue;
        }
        if (app.windows.empty()) return 0;

        MSG msg;
        if (PeekMessageW(&msg, nullptr, 0, 0, PM_REMOVE)) {
            if (msg.message == WM_QUIT) return static_cast<int>(msg.wParam);
            TranslateMessage(&msg);
            DispatchMessageW(&msg);
        } else {
            // PeekMessage may have dispatched a sent WM_CLOSE synchronously.
            if (std::any_of(app.windows.begin(), app.windows.end(), [](const auto& w) {
                    return w->status != detail::phase::open;
                })) continue;
            if (!WaitMessage()) throw error(HRESULT_FROM_WIN32(GetLastError()), "WaitMessage");
        }
    }
}

window::~window() noexcept { request_close(); }

window& window::operator=(window&& other) noexcept {
    if (this != &other) {
        request_close();
        state_ = std::move(other.state_);
    }
    return *this;
}

void window_ref::request_close() const noexcept {
    if (auto w = state_.lock()) w->request();
}

bool window_ref::is_open() const noexcept {
    auto w = state_.lock();
    return w && w->status == detail::phase::open;
}

HWND window::native_handle() const noexcept {
    auto w = state_.lock();
    return w ? w->hwnd : nullptr;
}

void window::load(UCString xml, UCString root_id) {
    auto w = detail::require_open(state_);
    if (!xml || !root_id || !*root_id) throw error(E_INVALIDARG, "XML or root");
    if (w->parser) throw error(E_UNEXPECTED, "XML already loaded");
    auto& app = w->app;
    w->document = xml;
    auto instance = GetModuleHandleW(nullptr);
    try {
        detail::check(app.xml.Create(&w->parser, nullptr, nullptr, nullptr, nullptr), "parser");
        detail::check(app.xml.SetXML(w->parser, w->document.c_str(), instance, instance), "SetXML");
        DirectUI::Element* root = nullptr;
        unsigned long token = 0;
        detail::check(app.hosts.CreateRoot(w->hwnd, true, 0, nullptr, &token, &root), "HWNDElement");
        HRESULT hr = app.xml.CreateElement(w->parser, root_id, root, nullptr, nullptr, &w->panel);
        if (SUCCEEDED(hr)) hr = w->panel ? app.elements.SetVisible(w->panel, true) : E_FAIL;
        app.elements.EndDefer(w->panel ? w->panel : root, token);
        detail::check(hr, "create XML root");
        app.hosts.Host(w->host, w->panel);
    } catch (...) {
        w->request();
        throw;
    }
}

void window::show() {
    auto w = detail::require_open(state_);
    if (!w->panel) throw error(E_UNEXPECTED, "load XML before show");
    w->app.hosts.ShowWindow(w->host, SW_SHOW);
    ShowWindow(w->hwnd, SW_SHOW);
}

button_ref window::find(UCString id) const {
    auto w = detail::require_open(state_);
    if (!w->panel) throw error(E_UNEXPECTED, "load XML before lookup");
    if (!id || !*id) throw error(E_INVALIDARG, "button id");
    auto& app = w->app;
    auto atom = app.elements.StrToID(id);
    auto target = atom ? app.elements.FindDescendent(w->panel, atom) : nullptr;
    if (!target) throw error(HRESULT_FROM_WIN32(ERROR_NOT_FOUND), "button id");
    detail::check(app.buttons.CheckTarget(target), "expected built-in Button");

    for (const auto& e : w->observed)
        if (e->source == target && e->listener.connected()) return button_ref(e);

    auto e = std::make_shared<detail::element_state>(*w, target);
    detail::check(e->listener.connect(app.ui, target, [ptr = e.get()]() noexcept {
        ptr->dispatch();
    }), "observe Button");
    w->observed.push_back(e);
    return button_ref(e);
}

bool element_ref::valid() const noexcept {
    auto e = state_.lock();
    return e && e->valid();
}

void button_ref::focus() const {
    auto e = state_.lock();
    if (!e || !e->valid()) throw error(RO_E_CLOSED, "button unavailable");
    detail::check(e->window.app.buttons.SetKeyFocus(e->source), "Element::SetKeyFocus");
}

void button_ref::invoke() const {
    auto e = state_.lock();
    if (!e || !e->valid()) throw error(RO_E_CLOSED, "button unavailable");
    detail::check(e->window.app.buttons.DefaultAction(e->source), "Button::DefaultAction");
}

connection button_ref::subscribe(std::function<void()> callback) const {
    auto e = state_.lock();
    if (!e || !e->valid()) throw error(RO_E_CLOSED, "button unavailable");
    if (!callback) throw error(E_INVALIDARG, "empty click handler");
    auto h = std::make_shared<detail::handler>();
    h->callback = std::move(callback);
    h->element = e;
    e->compact();
    e->handlers.emplace_back(h);
    return connection(std::move(h));
}

connection& connection::operator=(connection&& other) noexcept {
    if (this != &other) {
        disconnect();
        handler_ = std::move(other.handler_);
    }
    return *this;
}

connection::~connection() noexcept { disconnect(); }

void connection::disconnect() noexcept {
    if (auto h = std::move(handler_)) {
        h->active = false;
        if (auto e = h->element.lock()) e->compact();
    }
}

bool connection::connected() const noexcept {
    auto e = handler_ ? handler_->element.lock() : nullptr;
    return e && e->valid();
}

} // namespace dui
