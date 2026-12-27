#include <dui/click_subscription.h>
#include <dui_imports.h>
#include <exception>

namespace dui {
using namespace DirectUI;

struct click_subscription::listener final : IElementListener, std::enable_shared_from_this<listener> {
    DWORD owner = GetCurrentThreadId();
    Element* source = nullptr;
    UID click;
    decltype(imports::element::RemoveListener) remove = nullptr;
    std::function<void()> callback;

    void OnListenerAttach(Element* element) override { source = element; }
    void OnListenerDetach(Element*) override { source = nullptr; }
    bool OnListenedPropertyChanging(Element*, const PropertyInfo*, int, Value*, Value*) override {
        return true;
    }
    void OnListenedPropertyChanged(Element*, const PropertyInfo*, int, Value*, Value*) override {}
    void OnListenedInput(Element*, InputEvent*) override {}
    void OnListenedEvent(Element* sender, Event* event) noexcept override {
        if (!source || sender != source || event->target != source || event->type.value != click.value)
            return;
        // The handler may drop the last external reference, including its own captures.
        auto keep_alive = shared_from_this();
        callback();
    }
};

HRESULT click_subscription::attach(const session& ui, Element* target, std::function<void()> callback) {
    if (!target) return E_POINTER;
    if (!callback) return E_INVALIDARG;
    if (state_ && state_->owner != GetCurrentThreadId()) return RPC_E_WRONG_THREAD;
    if (connected()) return HRESULT_FROM_WIN32(ERROR_ALREADY_INITIALIZED);
    imports::element elements;
    imports::button buttons;
    if (HRESULT hr = ui.bind(elements, buttons); FAILED(hr)) return hr;
    if (HRESULT hr = buttons.CheckTarget(target); FAILED(hr)) return hr;

    auto next = std::make_shared<listener>();
    next->click = buttons.Click();
    next->remove = elements.RemoveListener;
    next->callback = std::move(callback);
    HRESULT hr = elements.AddListener(target, next.get());
    if (FAILED(hr) || next->source != target) {
        if (next->source) next->remove(next->source, next.get());
        return FAILED(hr) ? hr : E_UNEXPECTED;
    }
    state_ = std::move(next);
    return S_OK;
}

bool click_subscription::connected() const noexcept {
    return state_ && state_->source;
}

void click_subscription::disconnect() noexcept {
    auto old = std::move(state_);
    if (!old) return;
    if (old->owner != GetCurrentThreadId()) std::terminate();
    if (old->source) old->remove(old->source, old.get());
}

click_subscription::~click_subscription() noexcept {
    disconnect();
}

} // namespace dui
