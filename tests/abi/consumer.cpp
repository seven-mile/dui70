// Compile as an independent consumer. No link step.
#include <DirectUI.h>
#include <type_traits>

static_assert(std::is_same_v<decltype(IsAnimationsEnabled()), bool>);
using GetChildren = DirectUI::DynamicArray<DirectUI::Element*, 0>* (WINAPI*)(
    DirectUI::Element*, DirectUI::Value**);
using LoadResourceFn = long (WINAPI*)(DirectUI::DUIXmlParser*, unsigned int,
                                    HINSTANCE, HINSTANCE);
static_assert(std::is_same_v<decltype(&DUI70_ElementGetChildren), GetChildren>);
static_assert(std::is_same_v<decltype(&DUI70_DUIXmlParserSetXMLFromResource), LoadResourceFn>);

#ifdef TEST_UNKNOWN_EXPORT
auto unavailable = &CreateDUIWrapper;
#endif
