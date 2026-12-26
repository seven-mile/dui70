# C export observations

Each row is a Windows x64 export. Numbers are argument positions, including the receiver for member targets. Zero means no input observed. A dash means no matching declaration or no usable symbol. Return shows the last register write agreed on by the explored exits, in bits for general-purpose registers. See [method and limits](README.md).

| Ordinal | Export | RVA | Local | Calls | Symbol | Reviewed | Original | Draft | Return |
|---:|---|---|---:|---:|---:|---:|---:|---:|---|
| 1274 | CreateDUIWrapperTouchEx | 0xd8e10 | 3 | 3 | 3 | 3 | – | 3 | gp32 |
| 1442 | DuiCreateObject | 0x8b00 | 3 | 3 | 3 | 3 | – | 3 | unknown |
| 4238 | ARGBColorFromEnumI | 0xeb90 | 1 | 1 | – | – | – | 1 | unknown |
| 4239 | AllowAllScalingPlateaus | 0x9fb30 | 0 | 0 | – | – | – | 0 | unknown |
| 4240 | BlurBitmap | 0xb0580 | 5 | 5 | – | – | 5 | 9 | unknown |
| 4241 | BrushFromEnumI | 0xea10 | 1 | 1 | – | – | 1 | 1 | unknown |
| 4242 | ColorFromEnumI | 0x8f5b0 | 0 | 1 | – | – | 1 | 1 | gp32 |
| 4243 | CreateDUIWrapper | 0x961e0 | 2 | 2 | – | – | 2 | 0 | gp32 |
| 4244 | CreateDUIWrapperEx | 0x8c5a0 | 3 | 3 | – | – | 3 | 2 | gp32 |
| 4245 | CreateDUIWrapperFromResource | 0xdaa10 | 5 | 5 | – | – | 5 | 3 | gp32 |
| 4246 | CreateTouchTooltip | 0x421f0 | 4 | 4 | – | – | – | 3 | gp32 |
| 4247 | DUI70_DUIXmlParserCreate | 0x9b300 | 5 | 5 | – | – | – | 0 | gp32 |
| 4248 | DUI70_DUIXmlParserCreateElement | 0x9b310 | 6 | 6 | 6 | – | – | 3 | gp32 |
| 4249 | DUI70_DUIXmlParserDestroy | 0x5ff20 | 1 | 1 | – | – | – | 1 | unknown |
| 4250 | DUI70_DUIXmlParserSetXMLFromResource | 0x88fd0 | 3 | 4 | 4 | 4 | – | 4 | gp32 |
| 4251 | DUI70_ElementAddListener | 0x9b320 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4252 | DUI70_ElementDestroy | 0x9b330 | 2 | 2 | 2 | – | – | 1 | unknown |
| 4253 | DUI70_ElementEndDefer | 0x9b340 | 2 | 2 | 2 | – | – | 1 | unknown |
| 4254 | DUI70_ElementFindDescendent | 0x9b350 | 2 | 2 | 2 | – | – | 2 | gp64 |
| 4255 | DUI70_ElementGetChildren | 0x9b360 | 2 | 2 | 2 | 2 | – | 1 | gp64 |
| 4256 | DUI70_ElementGetRoot | 0x9b370 | 1 | 1 | 1 | – | – | 1 | unknown |
| 4257 | DUI70_ElementRemoveListener | 0x9b380 | 2 | 2 | 2 | – | – | 2 | unknown |
| 4258 | DUI70_ElementSetAccRole | 0x9b390 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4259 | DUI70_ElementSetAccessible | 0x9b3a0 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4260 | DUI70_ElementSetContentAlign | 0x9b3b0 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4261 | DUI70_ElementSetContentString | 0x9b3c0 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4262 | DUI70_ElementSetFont | 0x9b3d0 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4263 | DUI70_ElementSetID | 0x9b3e0 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4264 | DUI70_ElementSetLayoutPos | 0x9b3f0 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4265 | DUI70_ElementSetVisible | 0x9b400 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4266 | DUI70_ElementStartDefer | 0x9b410 | 2 | 2 | 2 | – | – | 1 | gp64 |
| 4267 | DUI70_IsTouchButtonClickEqual | 0x9b420 | 1 | 1 | – | – | – | 2 | gp32 |
| 4268 | DUI70_RichTextCreate | 0x600a0 | 3 | 3 | – | 3 | – | 3 | gp32 |
| 4269 | DUI70_RichTextSetConstrainLayout | 0x9b450 | 2 | 2 | 2 | – | – | 2 | gp32 |
| 4270 | DUI70_ValueRelease | 0x9b460 | 1 | 1 | 1 | – | – | 1 | unknown |
| 4271 | DUIDrawShadowText | 0xb0590 | 6 | 6 | – | – | 6 | 10 | unknown |
| 4272 | DUIStopPVLAnimation | 0x98680 | 3 | 3 | – | – | – | 1 | unknown |
| 4273 | DisableAnimations | 0x5f830 | 0 | 0 | – | – | 0 | 0 | unknown |
| 4274 | DisableInitCallstackTracking | 0x7c980 | 0 | 0 | – | – | – | 0 | unknown |
| 4275 | DrawShadowTextEx | 0xb05e0 | 10 | 10 | – | – | 11 | 11 | unknown |
| 4276 | ElementFromGadget | 0x4a850 | 0 | 0 | – | – | 1 | 2 | unknown |
| 4277 | EnableAnimations | 0x5f800 | 0 | 0 | – | – | 0 | 0 | unknown |
| 4278 | FlushThemeHandles | 0x82ba0 | 1 | 1 | – | – | 1 | 0 | unknown |
| 4279 | ForceDebugBreak | 0x7c980 | 0 | 0 | – | – | 0 | 0 | unknown |
| 4280 | GetDesktopDPI | 0x29700 | 0 | 0 | – | – | – | 2 | unknown |
| 4281 | GetElementDataEntry | 0xdb020 | 0 | 1 | – | – | 1 | 2 | unknown |
| 4282 | GetElementMacro | 0xdb050 | 1 | 1 | – | – | 1 | 2 | unknown |
| 4283 | GetFontCache | 0x6a520 | 0 | 0 | – | – | 0 | 0 | unknown |
| 4284 | GetScaleFactor | 0x29640 | 0 | 0 | – | – | – | 0 | vector |
| 4285 | GetThemeHandle | 0x886d0 | 2 | 2 | – | – | 2 | 1 | gp32 |
| 4286 | HStrDup | 0x374a0 | 2 | 2 | – | – | 2 | 2 | gp32 |
| 4287 | HrSysAllocString | 0x1be00 | 2 | 2 | – | – | 2 | 2 | gp32 |
| 4288 | InitPreprocessor | 0x7c980 | 0 | 0 | – | – | 0 | 0 | unknown |
| 4289 | InitProcessPriv | 0x81ff0 | 4 | 4 | – | 4 | 4 | 4 | gp32 |
| 4290 | InitThread | 0x43040 | 1 | 1 | – | 1 | 1 | 1 | gp32 |
| 4291 | IsAnimationsEnabled | 0x474d0 | 0 | 0 | – | 0 | 0 | 0 | unknown |
| 4292 | IsPalette | 0x7c810 | 1 | 1 | – | – | 1 | 0 | gp8 |
| 4293 | IsUIAutomationProviderEnabled | 0x870b0 | 0 | 0 | – | – | 0 | 0 | gp32 |
| 4294 | MultiByteToUnicode | 0x9fb40 | 3 | 3 | – | – | 3 | 1 | gp64 |
| 4295 | NotifyAccessibilityEvent | 0x3dbe0 | 2 | 2 | – | – | 2 | 2 | unknown |
| 4296 | PreprocessBuffer | 0x32240 | 3 | 3 | – | – | – | 0 | gp64 |
| 4297 | ProcessAlphaBitmapI | 0x69870 | 1 | 1 | – | – | 1 | 11 | unknown |
| 4298 | PurgeThemeHandles | 0x8a370 | 0 | 0 | – | – | 0 | 0 | unknown |
| 4299 | RegisterAllControls | 0x8c60 | 0 | 0 | – | 0 | 0 | 0 | unknown |
| 4300 | RegisterBaseControls | 0x8c00 | 0 | 0 | – | – | 0 | 0 | gp32 |
| 4301 | RegisterBrowserControls | 0x8840 | 0 | 3 | – | – | 0 | 0 | gp32 |
| 4302 | RegisterCommonControls | 0x4fa0 | 0 | 3 | – | – | 0 | 0 | gp32 |
| 4303 | RegisterExtendedControls | 0x47c0 | 0 | 3 | – | – | 0 | 0 | gp32 |
| 4304 | RegisterMacroControls | 0x87e0 | 0 | 3 | – | – | 0 | 0 | gp32 |
| 4305 | RegisterMiscControls | 0x8810 | 0 | 3 | – | – | 0 | 0 | gp32 |
| 4306 | RegisterPVLBehaviorFactory | 0x8a50 | 0 | 0 | – | 0 | – | 0 | gp32 |
| 4307 | RegisterStandardControls | 0x5890 | 0 | 3 | – | – | 0 | 0 | gp32 |
| 4308 | RegisterXControls | 0x8880 | 0 | 3 | – | – | 0 | 0 | gp32 |
| 4309 | SetDefAction | 0x6ec50 | 2 | 2 | – | – | 2 | 2 | unknown |
| 4310 | SetDesktopDPIOverride | 0x92970 | 1 | 1 | – | – | – | 2 | unknown |
| 4311 | SkipDLLUnloadInitChecks | 0x7c980 | 0 | 0 | – | – | – | 0 | unknown |
| 4312 | StartMessagePump | 0x72950 | 0 | 0 | – | 0 | 0 | 0 | unknown |
| 4313 | StopMessagePump | 0xb0ef0 | 0 | 0 | – | – | 0 | 0 | unknown |
| 4314 | StrToID | 0x6fba0 | 0 | 0 | – | 1 | 1 | 1 | unknown |
| 4315 | UiaHideOnGetObject | 0x4b630 | 3 | 3 | – | – | 3 | 1 | gp64 |
| 4316 | UiaOnDestroySink | 0x4b700 | 0 | 0 | – | – | 1 | 1 | unknown |
| 4317 | UiaOnGetObject | 0x4b240 | 5 | 5 | – | – | 5 | 3 | gp32 |
| 4318 | UiaOnToolTip | 0x94ec0 | 2 | 2 | 2 | – | 2 | 2 | gp32 |
| 4319 | UnInitProcessPriv | 0x862a0 | 1 | 1 | – | 1 | 1 | 1 | gp32 |
| 4320 | UnInitThread | 0x439a0 | 0 | 0 | – | – | 0 | 0 | gp32 |
| 4321 | UnicodeToMultiByte | 0x93110 | 3 | 3 | – | – | 3 | 1 | gp64 |

## Candidate C++ targets

These are decorated targets or same-address aliases, not C prototypes.

- CreateDUIWrapperTouchEx → 0xd8e10 · `long __cdecl DirectUI::CreateDUIWrapperTouchEx(class DirectUI::Element *, class DirectUI::IXProviderCP *, struct IUnknown **)`
- DuiCreateObject → 0x8b00 · `long __cdecl DuiCreateObject(struct _GUID const &, struct _GUID const &, void **)`
- DUI70_DUIXmlParserCreateElement → 0x32c80 · `public: long __cdecl DirectUI::DUIXmlParser::CreateElement(unsigned short const *, class DirectUI::Element *, class DirectUI::Element *, unsigned long *, class DirectUI::Element **)`
- DUI70_DUIXmlParserSetXMLFromResource → 0x88fd0 · `public: long __cdecl DirectUI::DUIXmlParser::SetXMLFromResource(unsigned int, struct HINSTANCE__*, struct HINSTANCE__*)`
- DUI70_ElementAddListener → 0x1e8e0 · `public: long __cdecl DirectUI::Element::AddListener(struct DirectUI::IElementListener *)`
- DUI70_ElementDestroy → 0x5fe20 · `public: long __cdecl DirectUI::Element::Destroy(bool)`
- DUI70_ElementEndDefer → 0x263d0 · `public: void __cdecl DirectUI::Element::EndDefer(unsigned long)`
- DUI70_ElementFindDescendent → 0x23420 · `public: class DirectUI::Element * __cdecl DirectUI::Element::FindDescendent(unsigned short)`
- DUI70_ElementGetChildren → 0x238c0 · `public: class DirectUI::DynamicArray<class DirectUI::Element *, 0> * __cdecl DirectUI::Element::GetChildren(class DirectUI::Value **)`
- DUI70_ElementGetRoot → 0xb540 · `public: class DirectUI::Element * __cdecl DirectUI::Element::GetRoot(void)`
- DUI70_ElementRemoveListener → 0x1e1c0 · `public: void __cdecl DirectUI::Element::RemoveListener(struct DirectUI::IElementListener *)`
- DUI70_ElementSetAccRole → 0x16180 · `public: long __cdecl DirectUI::Element::SetAccRole(int)`
- DUI70_ElementSetAccessible → 0x5e9c0 · `public: long __cdecl DirectUI::Element::SetAccessible(bool)`
- DUI70_ElementSetContentAlign → 0x16340 · `public: long __cdecl DirectUI::Element::SetContentAlign(int)`
- DUI70_ElementSetContentString → 0x32600 · `public: long __cdecl DirectUI::Element::SetContentString(unsigned short const *)`
- DUI70_ElementSetFont → 0x925b0 · `public: long __cdecl DirectUI::Element::SetFont(unsigned short const *)`
- DUI70_ElementSetID → 0x14160 · `public: long __cdecl DirectUI::Element::SetID(unsigned short const *)`
- DUI70_ElementSetLayoutPos → 0x11190 · `public: long __cdecl DirectUI::Element::SetLayoutPos(int)`
- DUI70_ElementSetVisible → 0x11430 · `public: long __cdecl DirectUI::Element::SetVisible(bool)`
- DUI70_ElementStartDefer → 0x30ff0 · `public: void __cdecl DirectUI::Element::StartDefer(unsigned long *)`
- DUI70_RichTextSetConstrainLayout → 0x9b290 · `public: long __cdecl DirectUI::RichText::SetConstrainLayout(int)`
- DUI70_ValueRelease → 0x24600 · `public: void __cdecl DirectUI::Value::Release(void)`
- UiaOnToolTip → 0x5ecd0 · `public: static long __cdecl DirectUI::EventManager::OnToolTip(class DirectUI::Element *, unsigned long)`
