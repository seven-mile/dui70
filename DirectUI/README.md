# DirectUI — generated bindings for the system dui70.dll

**This directory is generated**, with two registered header exceptions (see below). It is
produced by [tools/dui-pipeline](../tools/dui-pipeline/) from the pinned symbol data
in [pinned/](../pinned/). Never edit the generated files by hand — run the generator
instead:

```
python tools/dui-pipeline/regen.py
git diff DirectUI/     # review what the generator change did
```

## What's here

| Path | Contents |
|---|---|
| `include/` | C++ headers: aggregate `DirectUI.h`, per-class headers, `Interfaces.h` (consumer-side abstract interfaces), `dui_abi_types.h` (ABI scaffolding) |
| `src/` | stub translation units — the ABI golden list (see *Verifying* below) |
| `dui70.def` | every export of the pinned dui70.dll (4321 entries) |
| `include/DuiEnums.h` | **hand-written**, not generated: the enums dui70 reports through runtime reflection (see below) |

## Hand-written headers

`DuiEnums.h` captures runtime reflection. `ChildrenView.h` wraps a version-specific
array layout checked against [the derived contract](../pinned/dynarray-contracts.json).
Both names are registered in [ci_checks.py](../tools/dui-pipeline/ci_checks.py).
Run the [fixture](../tests/childrenview/README.md) after changing the view.

## Using the library

```cpp
#include <DirectUI.h>        // compile with /I DirectUI\include
```

Build the import library (no prebuilt binary is shipped):

```
lib.exe /def:DirectUI\dui70.def /machine:x64 /out:dui70.lib
```

Link `dui70.lib`; at runtime your process loads the **real system
`dui70.dll`** — require Windows 11 26100+ (or a build whose dui70.dll matches
the pinned ABI; see `pinned/manifest.json`).

Compile with `/Zc:wchar_t-` for ABI parity with the original headers
(`wchar_t` is a 16-bit unsigned, not a builtin, in the DirectUI ABI).

## Verifying coverage

Run `pwsh -File tools/dui-pipeline/ci.ps1` from the repository root. Structure compares
the class inventory with [classes.json](../pinned/classes.json). Symbols checks the
compiled stub symbols against the expected exports. Stub bodies exist for that
comparison only. Never link them into an application.

A matching symbol does not establish the calling contract of a private method.
Review the SlotIdentity and VTableLayout reports for unresolved slots and partial coverage before
using a virtual interface. See [CI.md](../tools/dui-pipeline/CI.md).
