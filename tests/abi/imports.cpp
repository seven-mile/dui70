#include <dui/session.h>
#include <dui_imports.h>

using namespace dui::imports;

static_assert(std::is_same_v<decltype(button::Click), UID (*)()>);
static_assert(std::is_same_v<decltype(element::SetVisible), HRESULT (*)(DirectUI::Element*, bool)>);
static_assert(!std::is_invocable_v<decltype(element::SetVisible), DirectUI::DUIXmlParser*, bool>);

int main() {
    dui::session ui;
    host windows;
    xml parser;
    element elements;
    button buttons;

    elements.SetVisible = [](DirectUI::Element*, bool) { return S_OK; };
    if (ui.bind(elements, buttons) != E_UNEXPECTED || elements.SetVisible) return 1;
    HRESULT hr = ui.open();
    if (hr == HRESULT_FROM_WIN32(ERROR_REVISION_MISMATCH)) return 0;
    if (FAILED(hr) || FAILED(ui.bind(elements))) return 2;
    if (!elements.StrToID) return 3;
    if (FAILED(ui.bind(windows, parser, elements, buttons))) return 4;
    if (!windows.CreateRoot || !parser.SetXML || !elements.AddListener || !buttons.Click) return 5;
    if (buttons.Click().value != buttons.Click().value) return 6;
    return buttons.DefaultAction(nullptr) == E_POINTER ? 0 : 7;
}
