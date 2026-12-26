# Thread context probe

Run this opt-in test with x64 Python 3.11 on Windows. It uses the standard library
and the system DUser. The default target is the installed dui70. To select the
pinned copy after running the repository's repro script, use

```powershell
python tests/thread-context/probe.py --dll .local/build/repro/dll-only/dui70.dll
```

Each case runs in a new process with a 15-second timeout. The test checks
thread-local state, nested initialization, a second application thread,
timer delivery, message loop exit and cleanup. A nonzero exit indicates
an unsupported configuration, a timeout or a failed assertion.

The separate `--sharing` option probes explicit DUser context joins on a
worker thread. The lifetime protocol for shared contexts is incomplete.
Treat residual resource counts as diagnostics. Keep these cases isolated
from application processes.

## Supported images

| Module | x64 file version | SHA-256 |
|---|---|---|
| dui70 | 10.0.26100.9278 | [Pinned manifest](../../pinned/manifest.json) |
| dui70 | 10.0.26100.10248 | bbc649a131309e29ad6886673df37824f8c9ebb15903a1a10ae0c833361eb24f |
| DUser | 10.0.26100.9949 | ed0ffc71966566e504733012435935788c236b4ac5e006a29899ae194840d327 |

The probe reads internal data at version-specific offsets. It checks the
file digests and loaded paths. Review the offsets and calling conventions
before adding any new image. Do not replace system DLLs to run this test.
