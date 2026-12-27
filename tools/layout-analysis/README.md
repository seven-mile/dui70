# Object layout evidence on Windows x64

Run from the repository root with Python 3.11. The image and the symbol model
must come from the same extraction. The command checks the DLL digest against
the manifest and records the digest of the supplied symbols. It does not
authenticate a locally modified model.

```powershell
python -m pip install -r tools/layout-analysis/requirements.txt
$dll = '.local/build/repro/dll-only/dui70.dll'
python tools/layout-analysis/test_layout.py $dll
python tools/layout-analysis/recover.py --dll $dll --out .local/layout.json
```

The default classes are Element, Button and TouchButton. Use `--classes`
to select other simple DirectUI class names. For an independent second build,
pass its own `--dll` and `--pinned` directory and a fresh `--out` path. Add
`--compare .local/layout.json` to compare only after extraction. The baseline
never supplies an offset, class relationship or signature to the analysis.

The report is written before the command returns a nonzero status for a
missing allocation or primary vptr, incompatible scalar observations, an
out-of-range access or a comparison difference. The comparison covers request
sizes, offsets, observed widths, type candidates, hints, constant initializers,
roles and agreement. It deliberately ignores code placement and instruction
selection. A lost observation deserves review even when the ABI is unchanged.

## Reading a report

All offsets and widths are bytes. Instruction sites and table addresses are
image-relative. Inspect the full decorated symbol and alias count before
assigning meaning to a folded function.

- **Allocation** follows an immediate request to AccHAllocAndZero and requires
  the result to reach the matching constructor or a primary vptr store.
  A request can include padding or extra storage.
- **Copy and construction** record same-offset loads and stores in a copy
  constructor and writes in a default constructor. A bulk store can cover
  multiple fields. It contributes to agreement only at equal width.
- **Scalar accesses** include simple getters and direct stores from the first
  explicit integer or pointer argument. An address getter supplies a name
  hint without asserting the size of its referent.
- **Reference arguments** follow a this-relative address into a uniquely named
  free function, match the x64 argument register to its modeled parameter,
  and require a dereference. One further direct forwarding call is supported.
  Read and write evidence is reported separately from the type candidate.

The analysis reads reachable instructions in the first 4096 bytes, bounded by
the next symbol and available runtime function range. It drops disagreement
at control-flow joins and invalidates volatile registers on calls. It does
not solve branch predicates, stack spills, indirect calls, hidden arguments,
complex aggregates or arbitrary inheritance. A missing observation is not
evidence of absence. Separate accesses can share storage. No inferred
declaration is emitted into public headers.

## Examples of evidence strength

| Observation | Interpretation |
|---|---|
| Element +0x8C | GetPVLAnimationState, SetPVLAnimationState and a 4-byte copy agree on an int candidate. |
| Button +0xC8 | The default constructor writes zero and the copy constructor copies 4 bytes. OnInput passes the address to CheckContext as its third argument, typed int pointer. The callee accesses 4 bytes in both directions. |
| TouchButton +0x148 | GetClickDevice and the input to _StartClick agree on the 4-byte ClickDevice enum. The 8-byte zero store at this offset does not establish an 8-byte enum. |

For Button, the semantic hint is **pending context input**. The menu key
path sets the state on press, tests and clears it on release, and can cancel
it on Escape. Mouse handling also writes the state. The release path uses
event data when deciding whether to fire Button::Context. The field alone
does not predict the event. This interpretation needs control-flow review.
The tool reports CheckContext as a hint and does not claim an original member
name, a boolean, or an exhaustive domain of legal values.

## Property descriptors and specified-value caches

```powershell
python tools/layout-analysis/properties.py --dll $dll --out .local/properties.json
```

Use `--pinned` to select the same model as the image. This scan reads the
six-word x64 PropertyInfo record returned by each recognized static property
accessor. The low six bits of the first capability word give the ValueType.
The extension pointer at +0x28 leads to the dispatch selector at +0x0C.
The report preserves the selector **as stored in the image**. Registration
can initialize zero entries at runtime.

The analyzer recognizes the observed MSVC compressed switches in
`Element::_GetSpecifiedValue`. It derives the selector range, index array,
jump table and bypasses from the instructions. The first switch handles
fast reads. The second handles writes when the caller supplies UpdateCache.
A cache link requires a matching receiver displacement and width on both
sides. Supported patterns include Int and Atom payloads and single-bit Bool
accesses with a matching write mask. A direct getter supplies a separate
cross-check. Class names and getter offsets do not select the switch arms.

For example, `Element::Alpha` has selector 38. The reader boxes a 32-bit
value at +0x88. The writer copies the Value payload at +8 back to +0x88.
SetAlpha goes through the local property setter. The cached specified value
cannot tell an unset local property from an explicit value equal to the
default. Local, specified and computed correspond to levels 1, 2 and 3
in GetRawValue.

Button::Pressed and Button::Captured use generic level-1 writes and level-2
reads. Neither has a recoverable specified-cache link in the image.
A null link leaves the storage question open. Alternate switch encodings,
special-case paths, reference-counted pointers and packed fields can all
require other analyses. A flag involved in computing a property can be
different from the value itself. The tool does not load the DLL or infer
runtime selector assignments.

## Offline ABI contracts

Run `python tools/layout-analysis/contracts.py path/to/dui70.dll` to print
JSON. This mode uses the same Python dependencies, reads only the x64 PE
and never loads the DLL. The digest identifies the input. Addresses are RVAs.

- `InitProcessPriv` follows direct jumps into a bounded unwind entry and records
  comparisons of incoming ECX and reads at entry RSP + 0x28. Stack deltas must
  agree at control-flow joins. No read means unknown, including when the read
  could be in an outlined block. A comparison alone does not prove that a
  version is accepted. A byte read establishes neither a bool nor its meaning.
- `IElementListener` assumes a reviewed six-method inventory. Its order is
  inferred independently of the generated header. For each exported secondary
  table, compare its first six targets against unique named implementations
  in that class. Keep every equal-address slot, including identical code
  folding (ICF). Table extent, signatures and payload layout are separate
  questions.
- `tables_only` and `combined` expose local candidate sets and a global
  matching result. Only `unique` has an order. `ambiguous` gives two example
  assignments, while `conflict` means no one-to-one assignment exists.
  The solver in `slots.py` accepts any fixed method inventory, per-table
  implementation addresses and independent method/slot observations.
- The caller-to-callback mapping is reviewed. The analyzer tracks receiver,
  sender and forwarded event arguments through register copies, indexed
  collection loads and virtual dispatch. It recognizes memory and register
  calls and calls via the CFG and XFG dispatch pointers declared in the PE
  load configuration. It still requires a slot-derived target and matching
  arguments. It does not verify XFG type identifiers. Unsupported instruction
  shapes, spills and paths outside the walk bounds may yield no observations.
  Inspect `calls` for coverage. A unique matching is conditional on these
  observations, never a runtime compatibility decision.

The existing `test_layout.py` image test compares the combined order with
the generated consumer interface. Synthetic controls also run without a DLL.

## Runtime profiles

Use Python 3.11+ and the dependencies in requirements.txt. Supply independently
verified x64 images named by their numeric DLL build and revision. The following
development set reproduces the checked-in profiles from the repository root.

```powershell
$revisions = '19041.1','19041.3570','19041.6456','26100.1','26100.3912','26100.7705','26100.9278','26100.10248'
$files = $revisions | ForEach-Object { ".local/family/$_.dll" }
python tools/layout-analysis/profiles.py -o DirectUI.Runtime/src/profiles.inc $files
```

Each row requires the reviewed listener order and four dispatch observations.
The startup prefix ends after the first and only observed byte read of argument
five. The generator clears RIP-relative and near branch displacements there.
Each dispatch contributes the 13 bytes immediately preceding the call plus its
opcode, preserving the slot selection. A split OnInput block uses a near JNE
anchor. SHA-256 covers the concatenation in generated order. No absolute RVA,
runtime decoder or symbol files are needed.

Review all new rows against disassembly, including address masks and the
connection between the dispatch load and call. Never promote a mismatch
solely because the image loaded. Keep other updates out of generation until
Button behavior and rejection controls have been evaluated. CI regenerates the
pinned row and tests the runtime reader on the same verified image.
