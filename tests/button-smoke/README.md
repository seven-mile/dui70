# Button lifecycle on the Windows 7 x64 image

For the single executable experiment, see [the runtime adapter](runtime/README.md).

This is an offline binding build and an interactive VM probe. Both the default
action and guest mouse input passed on Windows 7 Ultimate SP1 x64 (zh-CN).
The build accepts only the reviewed 6.1.7600.16385
dui70.dll and its matching PDB. A directory or OS service pack label is not
an image identity. Do not deploy the DLL or the PDB.

## Build on the development machine

Use a recent x64 MSVC developer prompt with Python 3.11 and llvm-undname on PATH.
From the repository root run

    python -m pip install -r tests/button-smoke/requirements.txt
    python tests/button-smoke/test_contracts.py
    python tests/button-smoke/build.py path/to/dui70.dll path/to/DUI70.pdb

The builder uses a temporary pin and the normal extract, model, table, array
and regeneration stages. It compiles the generated stubs as a check and links
the application against a fresh import library made from the DEF. It also
compares the compiler's 42 Button virtual names to the PE candidates, checks
the app's named imports against the input PE and looks for a call through
slot 34. The compiler report uses the MSVC diagnostic /d1reportSingleClassLayout.
Only the application and launcher are needed in the VM.

## Run on Windows 7 x64

Copy ButtonWin7.exe and run.ps1 from .local/button-win7 into an empty folder
in the VM. Use a 64-bit Windows PowerShell console on an interactive desktop.

    .\run.ps1
    .\run.ps1 -Manual

The launcher prints the local system DLL version and SHA-256 before running.
If it rejects a different image, keep that output and obtain the matching
DLL/PDB pair for offline review. Never replace the VM's system DLL.
The executable itself also checks PE timestamp and image size.

The first run calls DefaultAction through Element*. The second waits up to
60 seconds for one physical click. Both require a Button::Click event with
the expected target, listener detachment, a closed HWND and a return through
host and thread cleanup. Expect PASS and exit code zero. Closing the window
without clicking is a negative control. The same source can be built against
the normal modern headers and import library without DUI_LEGACY. Never run
one version's binding against the other.

## Runtime observations

With the element tree before the stylesheet block, SetXML returned S_FALSE,
CreateElement returned S_OK and each route produced exactly one Button::Click,
a listener detach, a closed window and exit code 0. The mouse test ran the
interactive executable with a separate helper using SendInput inside the guest
after checking the target window. An unattended timeout without a button
click returned FAIL. The executable itself contains no input injection.

Ordering matters on this reader. Putting the same stylesheet first still
returned S_FALSE from SetXML, but the error callback reported a non-stylesheet
Element in parse state 9. CreateElement then failed with 0x800403EF when the
tree lookup missed. Removing the stylesheet or moving it after the tree worked.
The tree-first form also passed the modern x64 default-action test.

## Evidence and limits

- The legacy Create bodies pass allocation size in R8D to HeapAlloc. Five
  immediately use a fixed growth request. In Add, AddPtr or Insert the
  non-heap branch tests the masked count for equality before SwitchToHeap.
  Follow both branch polarities, verify the target against the typed symbols
  and the Create call, then read the scaling in that same growth routine.
  Folded symbols at one RVA can have different names.
- Element pointer arrays independently compare against two in Create and
  Insert. The six recovered (allocation, stride, capacity) tuples are
  int (24,4,4), unsigned short pointer and Element pointer (24,8,2),
  Decl (24,16,1), Cond and XMLParserCond (32,24,1). See dynarray-contracts.json
  for comparison and growth RVAs. The normal minimum of five still applies.
  This probe requires all six. It does not expose array internals to the app.
- The 40-slot Element table is consistent with the modern audit minus the
  five virtuals named in target_abi.py. Button supplies an unambiguous
  DefaultAction at slot 34 and adds two dialog focus methods. At RVA 0x61A85
  the action loads the same UID as Button::Click and calls FireEvent at
  0x61AA8. Event dispatch reads the UID at +8 and calls listener slot 5.
  The listener attach and detach calls use slots 0 and 1.
- InitProcessPriv at 0x18000 checks version 8 and consumes four register
  arguments. The declarations are observed call shapes. C names do not
  encode types. Only the six-class generation subset and this use case are
  in scope. The probe uses factory-owned instances, no custom derived
  controls or MI providers. Matching candidate names alone cannot settle
  ICF ambiguities, overload ABI or the lifetime of every private object.
