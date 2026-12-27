"""Reviewed groups of x64 direct calls. Never synthesize virtual dispatch."""

from target_abi import declarations


# Policy chooses operations and overloads. Types and export names come from
# the target model. A new overload of equal arity requires explicit review.
GROUPS = {
    "host": [
        ("NativeHWNDHost", "Create", 11), ("NativeHWNDHost", "Host", 1),
        ("NativeHWNDHost", "Destroy", 0), ("NativeHWNDHost", "GetHWND", 0),
        ("NativeHWNDHost", "ShowWindow", 1), ("HWNDElement", "Create", 6),
    ],
    "xml": [
        ("DUIXmlParser", "Create", 5), ("DUIXmlParser", "SetXML", 3),
        ("DUIXmlParser", "CreateElement", 5), ("DUIXmlParser", "Destroy", 0),
    ],
    "element": [
        ("Element", "FindDescendent", 1), ("Element", "SetVisible", 1),
        ("Element", "EndDefer", 1), ("Element", "AddListener", 1),
        ("Element", "RemoveListener", 1),
    ],
    "tree": [("Element", "IsDescendent", 1)],
    "button": [("Button", "Click", 0), ("Button", "DefaultAction", 0), ("Element", "SetKeyFocus", 0)],
}


def select(symbols, owner, member, arity):
    matches = [s for s in symbols if s["class"] == owner and s["member"] == member
               and s["is_exported"] and len(s["params"] or []) == arity]
    if len(matches) != 1:
        raise ValueError(f"Expected one exported {owner}::{member}/{arity}, got {len(matches)}")
    s = matches[0]
    static = member in ("Create", "Click")
    # A free-function pointer with an explicit receiver cannot generally
    # model the hidden return buffer of an aggregate-returning method.
    result = s["return_type"]
    if (s["kind"] != ("static_method" if static else "method") or s["is_static"] != static
            or s["is_const"] or s["is_virtual"] != (member in ("DefaultAction", "SetKeyFocus"))
            or not result or not (result in ("void", "long", "bool") or result.endswith("*")
                                  or (static and result == "class UID"))):
        raise ValueError(f"Unsupported direct call: {s['mangled']}")
    params = list(s["params"] or [])
    if not s["is_static"]:
        params.insert(0, f"DirectUI::{owner}*")
    return s["return_type"], ", ".join(params), s["mangled"]


# Calling an exported virtual implementation bypasses overrides. Check exact
# type identity before the call, without embedding a target-specific slot.
ACTION = """
    [[nodiscard]] HRESULT CheckTarget(DirectUI::Element* element) const noexcept {
        if (!element) return E_POINTER;
        if (!action_ || !table_) return E_UNEXPECTED;
        const void* table;
        std::memcpy(&table, element, sizeof(table));
        return table == table_ ? S_OK : E_NOINTERFACE;
    }

    [[nodiscard]] HRESULT DefaultAction(DirectUI::Element* element) const noexcept {
        if (HRESULT hr = CheckTarget(element); FAILED(hr)) return hr;
        return action_(reinterpret_cast<DirectUI::Button*>(element));
    }

    [[nodiscard]] HRESULT SetKeyFocus(DirectUI::Element* element) const noexcept {
        if (HRESULT hr = CheckTarget(element); FAILED(hr)) return hr;
        focus_(element);
        return S_OK;
    }

private:
    const void* table_ = nullptr;"""


def render_imports(banner, dll, symbols, exports):
    lines = [banner, '#pragma once', '#include "Interfaces.h"', '#include <cstring>', '',
             'namespace DirectUI { class NativeHWNDHost; class Button; }',
             'namespace dui { class session; }', '', 'namespace dui::imports {']
    for group, methods in GROUPS.items():
        lines += ["", f"struct {group} final {{"]
        fields = {}
        if group == "element":
            if "unsigned short WINAPI StrToID(UCString resId);" not in declarations(dll):
                raise ValueError("Unreviewed StrToID declaration")
            lines.append("    unsigned short (WINAPI *StrToID)(UCString) = nullptr;")
            fields["StrToID"] = "StrToID"
        for owner, member, arity in methods:
            result, params, name = select(symbols, owner, member, arity)
            field = "CreateRoot" if owner == "HWNDElement" else member
            if member == "DefaultAction":
                lines.append(ACTION)
                fields["table_"] = "??_7Button@DirectUI@@6B@"
                field = "action_"
            elif member == "SetKeyFocus":
                field = "focus_"
            fields[field] = name
            lines.append(f"    {result} (*{field})({params}) = nullptr;")
        if group != "button":
            lines += ["", "private:"]
        lines += ["    friend class dui::session;",
                  "    template<class Lookup> bool resolve(Lookup lookup) noexcept {"]
        for field, name in fields.items():
            if name not in exports:
                raise ValueError(f"Missing export {name}")
            lines.append(f'        if (!lookup({field}, "{name}")) return false;')
        lines += ["        return true;", "    }", "};"]
    return "\n".join(lines + ["", "} // namespace dui::imports", ""])
