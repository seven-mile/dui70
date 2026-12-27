# One Button executable on two x64 systems

This is a bounded runtime experiment. The public surface in window.h owns
one window, one built-in Button and a synchronous click callback on one UI
thread. app.cpp owns the XML, action and acceptance checks. It compiles with
normal wchar_t and no DirectUI includes. Only window.cpp uses /Zc:wchar_t-
and the shared UID, Event and IElementListener declarations in Interfaces.h
and its ABI prelude. No generated Element or Button class is instantiated.

## Reproduce

Use the [same build prerequisites](../README.md) as the single-image test.
Supply the exact images below and matching public PDBs from a local corpus.
From an x64 developer prompt at the repository root run

    python tests/button-smoke/test_runtime.py
    python tests/button-smoke/build_runtime.py win7/dui70.dll win7/DUI70.pdb win11/dui70.dll win11/DUI70.pdb

Copy only .local/button-runtime/Button.exe to each machine. Compare SHA-256
on both hosts (certutil -hashfile Button.exe SHA256), then run Button.exe --auto
and Button.exe without arguments. Click once within 60 seconds for the second
run. Each run should report the selected profile, one click, attached=0,
window=0 and PASS with exit code zero. The mouse helper used during testing
is external to the application.

| System | DLL FixedFileInfo version | InitProcessPriv version / arguments | DefaultAction slot |
| --- | --- | --- | --- |
| Windows 7 Ultimate SP1 x64 | 6.1.7600.16385 | 8 / 4 | 34 |
| Windows 11 x64 | 10.0.26100.10248 | 14 / 5 | 37 |

Image identity uses SHA-256. The Win11 file version string on the test host
says 10.0.26100.9949. Its fixed numeric version above is the one used in
the report. This image differs from the repository's golden pin.

## What changes between targets

1. The build reuses extract, model and primary slot extraction in independent
   temporary directories. The sample chooses method names and arities. It
   requires unique matches and identical decorated names and callable shapes
   for 17 C++ methods. Five shared C prototypes and the two InitProcessPriv
   declarations come from reviewed inputs. The generator emits calls.inc
   and profiles.json. Calling non-static methods via an explicit receiver is
   specific to these reviewed MSVC x64 signatures.
2. The Button table must match the exported data symbol. Exactly one pointer
   in it must match the named Button::DefaultAction implementation, with a
   singleton slot name. On the Win11 image, slot 44 also mentions DefaultAction
   in its folded candidate list but points elsewhere. The checked slot is 37.
3. The loader selects the system DLL by full path and hash before initialization.
   It resolves symbols by name. Binding fails on an unknown image, missing
   symbol, unexpected primary table or mismatched action address. The actual
   action goes through the live slot. The executable has no direct or delay
   import of dui70, no sidecar ABI data and no proxy DLL.
4. The versions and argument values for initialization, listener semantics,
   UID return convention, ownership, deferred creation, teardown and portable
   XML ordering still require review. The runtime does not infer them from
   symbol names. This probe excludes subclasses, MI adjustments, arbitrary
   return-by-value types, multiple windows, live upgrades and Win10.

## Observations

The same binary passed the default action and mouse routes on both hosts.
Windows 7 used a separate SendInput helper inside the guest. Windows 11 used
a host mouse event after checking the target window. Both routes reached
the listener once and closed cleanly. These checks cover the observed window
and listener lifecycle, not process-wide leak detection. The offline controls
exercise overload collisions, ambiguous slots, mismatched implementation
pointers and signature drift. They do not require the guest images.
