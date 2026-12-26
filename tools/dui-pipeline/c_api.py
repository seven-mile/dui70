"""Reviewed declarations for the pinned x64 target.

Plain C names carry no parameter or return type information. Keep unreviewed
entries in the import library only. An exercised call shape is weaker evidence
than a decorated symbol, particularly for ignored return values and nulls.
"""

C_API_DECLS = [
    # Same-RVA decorated evidence checked by ci_checks.py. The resource ID
    # is an unsigned int (I); truncation to LOWORD occurs inside the DLL.
    "long WINAPI CreateDUIWrapperTouchEx(DirectUI::Element* element, DirectUI::IXProviderCP* provider, IUnknown** out);",
    "long WINAPI DUI70_DUIXmlParserSetXMLFromResource(DirectUI::DUIXmlParser* parser, unsigned int resId, HINSTANCE mod1, HINSTANCE mod2);",
    "long WINAPI DUI70_RichTextCreate(DirectUI::Element* parent, unsigned long* flags, DirectUI::RichText** out);",
    "long WINAPI DuiCreateObject(struct _GUID const& clsid, struct _GUID const& riid, void** out);",
    # RVA 0x9B360 forwards both registers to Element::GetChildren at 0x238C0.
    "DirectUI::DynamicArray<DirectUI::Element*, 0>* WINAPI DUI70_ElementGetChildren(DirectUI::Element* element, DirectUI::Value** borrow);",
    # Startup, registration and UI calls exercised by the sample host.
    # Only the documented sample arguments have been exercised.
    "long WINAPI InitProcessPriv(int duiVersion, unsigned short* reserved, char flags, bool enableUIAutomation);",
    "long WINAPI UnInitProcessPriv(unsigned short* reserved);",
    "long WINAPI InitThread(int flags);",
    "int WINAPI RegisterAllControls(void);",
    "unsigned short WINAPI StrToID(UCString resId);",
    "int WINAPI StartMessagePump(void);",
    # Only AL is written by SETE at RVA 0x474EF.
    "bool WINAPI IsAnimationsEnabled(void);",
    # Used by the transition host. The observed failure path returns HRESULT.
    "long WINAPI RegisterPVLBehaviorFactory(void);",
]
