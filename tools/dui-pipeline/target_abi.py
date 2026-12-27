"""Reviewed x64 ABI differences, selected by the image identity in the pin."""

from c_api import C_API_DECLS


WIN7_X64 = "98D21EFFF511E407336A226420701E82554DA01FA05661303836B6860D63749D"
BUTTON_CLASSES = ("DUIXmlParser", "Value", "Element", "Button", "HWNDElement", "NativeHWNDHost")
WIN7_ABSENT = frozenset({
    "AddBehavior", "RemoveBehavior", "GetImmersiveFocusRectOffsets",
    "GetUIAElementProvider", "GetUiaFocusDelegate",
})


def legacy_button(dll):
    if dll["sha256"].upper() == WIN7_X64:
        return True
    if dll.get("file_version", "").startswith("6."):
        raise SystemExit("No reviewed legacy ABI for this image")
    return False


def selected_classes(dll, classes, override):
    requested = [c.strip() for c in override.split(",") if c.strip()] if override else None
    if not legacy_button(dll):
        return requested or classes
    if not set(BUTTON_CLASSES).issubset(classes):
        raise SystemExit("Missing legacy Button class inventory")
    if requested and set(requested) != set(BUTTON_CLASSES):
        raise SystemExit("Only the reviewed Button subset is supported on this image")
    return list(BUTTON_CLASSES)


def declarations(dll):
    if not legacy_button(dll):
        return C_API_DECLS
    # Minimal observed call shapes only. No fifth stack argument on this image.
    return [
        "long WINAPI InitProcessPriv(int duiVersion, HMODULE module, bool registerControls, bool enableUIAutomation);",
        "long WINAPI UnInitProcessPriv(HMODULE module);",
        "long WINAPI InitThread(int flags);",
        "long WINAPI UnInitThread(void);",
        "int WINAPI RegisterAllControls(void);",
        "unsigned short WINAPI StrToID(UCString resId);",
    ]
