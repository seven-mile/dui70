"""Shared compiler selection for the compiled vtable probes."""
import os
from pathlib import Path
import shutil


def probe_tools():
    root = os.environ.get("DUI_PIPELINE_VCROOT")
    if root:
        compiler = Path(root) / "bin/Hostx64/x64/cl.exe"
    else:
        found = shutil.which("cl.exe")
        if not found:
            raise SystemExit("Use an x64 developer prompt or set DUI_PIPELINE_VCROOT")
        compiler = Path(found)
    dumpbin = compiler.with_name("dumpbin.exe")
    vc = compiler.parents[3] / "include"
    if not all(p.is_file() for p in (compiler, dumpbin, vc / "vcruntime.h")):
        raise SystemExit(f"Incomplete MSVC installation at {compiler}")
    sdk = os.environ.get("DUI_PIPELINE_SDKROOT")
    if sdk:
        includes = [Path(sdk) / d for d in ("ucrt", "um", "shared", "winrt")]
    else:
        includes = [Path(d) for d in os.environ.get("INCLUDE", "").split(";") if d]
    return str(compiler), str(dumpbin), [str(vc), *map(str, includes)]
