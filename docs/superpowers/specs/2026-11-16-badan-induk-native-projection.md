<a id="proyeksi-native-induk-corporate"></a>
# Induk (Corporate) native projection

Status: partial identity projection was implemented through #269; the #268
design and the #267 gate fix were also merged. The failure diagnosis below is
historical evidence, not the current CI status. The operator later gave
specific renewed approval to record the Induk contract in `AGENTS.md`. This
contract update is documentation only: it does not change runtime, gates,
native scope, merge permissions, or worktree cleanup. Induk completeness
remains PARTIAL.

<a id="masalah"></a>
## Problem

#267 rejects Corporate native captures while any section still contains the
generic dump table (`JSON path / JSON type / Source value`). That gate is
correct: the dump table is evidence for unprojected root payloads, not a form
projection, so a capture that still contains it is not equivalent to a DOM
capture.

As a result #267 could not go green: the synthetic fixture bound `Induk` only
through `paths` (without `projection`), so the adapter indeed emitted the dump
table, the gate rejected it, and `detail.source` fell back to `dom`. Four
Windows shards failed (30 failures / 18 unique tests), `Windows package` was
`skipped`.

The production path was also affected. On live run `82eb0628` (build
`6f3f0b2`, `detail.source = json / native_verified`, COMPLETE, 0 warnings),
the Induk sheet contained only **1 cell** for 74 source rows: not a single
form besides L1-D, L3, L7, L11-A, L11-C had a projection.

<a id="bukti-live"></a>
## Live evidence

Measured from `jobs/82eb0628…/run.json` and payload
`json/PPh Badan/0001/6810c29…/response-0001.json` (key names, types, and
presence only — not values):

| Section | Dump tables | `complete` | `unmapped_rows` |
| --- | --- | --- | --- |
| Induk | 1 | false | 74 |
| L2 | 1 | false | 173 |
| L4 | 2 | false | 24 |
| L6 | 1 | false | 10 |
| L9 | 13 | false | 2410 |
| L10-A | 1 | false | 372 |
| L10-B | 1 | false | — |
| L10-C | 1 | false | 3 |
| L10-D | 1 | false | — |
| L11-B | 1 | false | 133 |

10 of 15 sections were still dumps. L1-D, L3, L7, L11-A, L11-C were already
projected.

<a id="slot-induk-yang-terbukti"></a>
### Proven Induk slots

The `coretax_badan_template._induk` template declares 27 slots:
`_INDUK_IDENTITY` (10), `_INDUK_INCOME` (2), `_INDUK_CALCULATIONS` (15). In
the comparison DOM run (`0b224de1`, same record), 25 of 27 slots were filled;
40 other DOM fields were unmapped. Of the 27 declared slots:

- **10 identity slots** have explicit payload keys in `MainFormData` and
  their DOM values are identical to the payload:
  `TaxYear`, `Status`, `AccountingPeriodStart`, `AccountingPeriodEnd`,
  `Tin`, `Name`, `EmailAddress`, `PhoneNumber`, `TinAccountant`,
  `NameAccountant`. These ten were filled in the DOM.
- **1 slot** (`TaxRate`, "11. Tarif Pajak *") has key
  `MainFormData.TaxRate`, but the payload stores a **rate code** (e.g. `W01`)
  while the DOM displays the full rate text. The two are not the same
  representation, so it must not be projected without a new rendering rule.
- **16 slots** are derived captions only (empty `name`): 2 in `_INDUK_INCOME`
  and 14 in `_INDUK_CALCULATIONS`, including "4. Penghasilan Neto Fiskal
  sebelum Fasilitas Pajak", "9. Penghasilan Kena Pajak", "17.a.",
  "Ganti SPT sebelumnya", etc. In the DOM, 14 of them are filled by frontend
  rendering; in the payload there is no identically named key. Proving each
  derivation requires reading the hash-pinned frontend JS.

Consequence: an honest Induk projection can fill only 10 of the 25 slots
proven filled in the DOM (10 of the 27 declared slots).

<a id="rancangan"></a>
## Design

<a id="1-bukti-proyeksi-dari-observer"></a>
### 1. Projection proof from the observer

`coretax_corporate.observe_forms` adds a `projection` to the `Induk`
binding:

```
{'kind': 'corporate-induk-v1',
 'builds': {CIT_SOURCE_URL: digest},
 'route': page.url}
```

The CIT `digest` is already computed and verified as a 64-hex pin at the
start of the function, so the proof carries exactly the admitted digest.
There are no new RPCs, endpoints, pins, preloads, timers, or page properties.

<a id="2-proyeksi"></a>
### 2. Projection

`coretax_corporate_projection.project_induk(main, *, tax_type)` emits only
slots whose keys exist in `MainFormData` **and** pass type checks (string or
number tokens; bool/list/dict/null are never coerced into identity values).
Captions without payload keys are never guessed. `_apply_induk` validates the
proof (kind, one 64-hex CIT digest, `route` vs `event['frame_url']`),
`paths == [['MainFormData']]`, the presence of `primary`, and the same
lifecycle as other branches (`ReturnSheetStatusCode == 'SUBMITTED'`,
`ReturnSheetModel` matches `Model SPT`,
`source_status == 'SPT Dilaporkan'`).

**The dump table is retained** on projected sections. It is raw custody
evidence (`JSON path / JSON type / Source value`) tested by other contracts,
not a worksheet; the Induk sheet still renders only `fields`. Gate #267
therefore passes sections that already have `fields`: what it rejects is
sections that are **not yet** projected.

<a id="3-kejujuran-kelengkapan"></a>
### 3. Completeness honesty

The Induk sheet will contain 10 rows, not 25 like the DOM. So that audits do
not claim false completeness, the projection marks the section as incomplete
and `_induk` forwards that signal to `_clean_report` through the existing
`derived_complete`/`derived_reason` mechanism (used by L11-B DER):

- `section['projection_complete'] = False`
- `section['projection_reason'] = 'unprojected_induk_captions'`
- Induk `template_mapping` remains `complete=False`
- `coretax_exporter` adds an explanatory sentence for that new reason in the
  audit Notes column

<a id="4-yang-tidak-berubah"></a>
### 4. What does NOT change

- The merged gate #267 passes sections with reviewed `fields`, because the
  dump on those sections is deliberately retained custody. Dumps on other,
  unprojected sections still reject the capture; the Induk projection grants
  no permission for other unproven forms.
- `detail.source`, `coverage`, `provenance`, custody, and record identity are
  unchanged.
- All other sections (L2, L4, L6, L9, L10-*, L11-B) remain dumps until their
  own projections are done; each in its own PR.
- No tax values in diagnostics.

<a id="rencana-uji"></a>
## Test plan

1. RED: `tests/test_corporate_induk_projection.py` — wrong/`None` proof →
   `unverified_corporate_induk_binding`; unsubmitted lifecycle → refusal; 10
   fields present with the same order and labels as the template declaration;
   slots without payload keys are not guessed; the custody dump table
   remains.
2. RED: observer test — the `Induk` binding carries `corporate-induk-v1` with
   exactly the `kind`/`builds`/`route` proof and one CIT digest already
   admitted by the observer. Literal identity requires no locale/timezone RPC.
3. Ripple update: 18 `/MainFormData/…` assertions in
   `tests/test_json_adapter.py`, `test_json_hybrid.py`,
   `test_json_hybrid_native.py`, `test_issue187_real_dom_parity.py` check the
   `section['fields']` projection without deleting the original dump
   evidence; fixture bindings must carry a genuinely reviewed projection
   proof.
4. `tests/test_corporate_native_dump_gate.py` stays: dump → reject, projected
   section → pass.
5. Induk `template_mapping` is `complete=False` with
   `derived_reason='unprojected_induk_captions'`, and the exporter writes
   that explanation.
6. GUI self-test/reply inventory untouched (no new controls).

<a id="risiko-yang-diketahui"></a>
## Known risks

- The Induk sheet drops from 25 rows (DOM) to 10 rows (native). This is a
  conscious trade-off: #267 plus this projection gives the correct
  `used=json`, while the 15 Induk rows derived by the frontend return only
  after their derivations are proven via hash-pinned CDP probes (separate
  PR).
- Until the derivations are proven, the Induk `template_mapping` remains
  PARTIAL, so audits never blindly declare the corporate return complete.