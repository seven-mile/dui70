# DirectUI build tools

Start with [the input contract](dui-pipeline/INTERFACE.md), [verification](dui-pipeline/CI.md) or [ABI limits](dui-pipeline/ABI.md). Commands run from the repository root.

| Entry point under `dui-pipeline/` | Responsibility |
|---|---|
| `regen.py` | Run the definition, header and stub emitters with pinned inputs |
| `run.ps1` | Build the import library and the UITest host, then check its window |
| `ci.ps1` | Run regeneration, symbol, syntax, provider and layout checks |
| `repro.ps1` | Recover evidence from the recorded Microsoft binaries in an isolated directory |
| `verify_imports.py` | Check library records and compare symbol classifications with PE sections |

The Python modules beside the entry points implement extraction, modeling, emission and verification. `c_api.py` is the reviewed C declaration list. `pinned.sha256` records every file under `pinned/`. Runtime fixtures and compile-only consumers live under [tests](../tests/README.md).

See [C export recovery experiments](export-analysis/README.md) for the standalone x64 analysis and its limits.

Use [offline ABI contracts](layout-analysis/README.md#offline-abi-contracts) for startup and interface dispatch evidence from a DLL alone.

See [object layout recovery](layout-analysis/README.md) for x64 allocation, field and type evidence from a matching image and symbol model.
