# Binding tests

| Test | Entry point | What it exercises |
|---|---|---|
| [Window lifetime](abi/authoring.cpp) | Windows pipeline, reviewed images | Checks nested message dispatch during the requesting and following handlers, and reference invalidation after close |
| [Typed imports](abi/imports.cpp) | Windows pipeline, after the session check | Checks receiver types, empty session, group selection and event ID on reviewed images |
| [Runtime session](abi/session.cpp) | [Build with MSVC](../README.md#运行时会话) | Checks retry after a COM conflict, exclusive ownership on known images, rejection on unknown images and STA cleanup |
| [Windows 7 Button](button-smoke/README.md) | `python tests/button-smoke/test_contracts.py` | Legacy x64 slot and array controls, with a separate offline build and VM probe |
| [PDB reader](abi/test_pdb_publics.py) | `python tests/abi/test_pdb_publics.py` | Checks MSF 7, RSDS identity, OMAP ranges and malformed records using synthetic inputs |
| [Consumer](abi/consumer.cpp) | `pwsh -File tools/dui-pipeline/ci.ps1` | Compiles a consumer, checks selected C signatures and requires incorrect compiler settings and an unavailable call to fail |
| [ChildrenView](childrenview/README.md) | After repro, `pwsh -File tests/childrenview/run.ps1 -RunNegative` | Checks the loaded image, a static data import and actual children on the pinned DLL |
| [Provider controls](abi/provider_controls.py) | Optional, from an x64 developer prompt after the main audit | Mutates provider declarations in a temporary directory to check detection of slot mismatches |

Run commands from the repository root. The [system smoke test](../UITest/UITest.cpp) uses the installed DLL. See [verification details](../tools/dui-pipeline/CI.md) for build tools and expected failures.
