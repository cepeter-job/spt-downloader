# API-first capture gaps

Inventory for issue [#662](https://github.com/cepeter-job/spt-downloader/issues/662). Scanned on 30 December 2026 against main `14fb9266565faf916657187864d11b47668beea7`.

This list records what still has no reviewed direct API acquisition or native projection, what is implemented but awaits live proof, and what is intentionally not displayed. It grants no new route, projection, default change or live acceptance. Capture contracts remain in [native-masa.md](contracts/native-masa.md) and [native-corporate.md](contracts/native-corporate.md).

## Masa and PPh 21/26

Direct acquisition covers eighteen paginated grids: six PPN `loadndvat` grids (`la1`, `la2`, `lb1`, `lb2`, `lb3`, `lc`), five Unifikasi `loadwtr` grids (`list-i-bpu`, `list-i-bpnr`, `list-ii-sp`, `list-ii-cy`, `attachment-i`), and seven PPh 21/26 `loadarticle2126` attachment grids. The owners are listed in `coretax_json_capture._masa_grid_roles()`.

| Gap | Endpoint | Current state | Source |
| --- | --- | --- | --- |
| PPN Induk primary | `/returnsheet/api/prefillreturnsheet/nvat` | Passive only | `coretax_masa_observer.py:493` |
| PPN `C` footer | `/returnsheet/api/loadndvat/lc-grid/footer` | Passive only | `coretax_json_capture.py:2078` |
| Unifikasi Induk `income-taxes` tree | `loadwtr` tree | Passive only | `docs/contracts/native-masa.md:43` |
| PPh 21/26 Induk prefill (`onManualClick=false`) | `/returnsheet/api/prefillreturnsheet/article-2126` | Passive only | `coretax_pph21_observer.py:380` |
| `Branch ID Summary` | Unpaginated grid | Passive only | `docs/contracts/native-masa.md:43` |

Passive capture still projects these forms when the portal issues the request during the owned traversal. The gap is acquisition, not projection: when the request is not observed, an ordinary native refusal falls back to whole-record DOM and may still yield a COMPLETE return. Missing or ambiguous final evidence stays PARTIAL. Identity, authorization, privacy and source contradictions are fatal.

| Endpoint | Passive binding | Fails as |
| --- | --- | --- |
| `/returnsheet/api/prefillreturnsheet/nvat` | `observe_masa_forms`, Induk primary | `ppn_primary` |
| `/returnsheet/api/prefillreturnsheet/withholding-tax` | `observe_masa_forms`, Induk primary | `unifikasi_primary` |
| `/returnsheet/api/loadndvat/lc-grid/footer` | `observe_masa_forms`, `C` `footer_source` | `ppn_lc_footer` |
| `/returnsheet/api/prefillreturnsheet/article-2126` | `observe_pph21_forms`, Induk primary | `other` |
| `/returnsheet/api/loadarticle2126/branchid-summary-grid` | `observe_pph21_forms`, optional sixth tab | `other` |

The `other` failure role for the two PPh 21/26 endpoints is a diagnostics gap, not an acquisition gap. `_failed_endpoint_role` in `coretax_json_capture.py` maps only the PPN and Unifikasi endpoints. Fixing it changes diagnostics labels only.

## Gap 1: PPN Induk primary

The PPN Induk has no source grid. Its values come from the passively observed `prefillreturnsheet/nvat` primary, and the `C` footer supersedes the Induk and `C` totals. The one-row Bootstrap label tables in the panel are layout only: they carry no values and are excluded from the table count in `observe_masa_forms`. The gap is direct acquisition of the primary.

Test steps for an authorized operator:

1. Run one owned read-only PPN capture at the exact head under test:

   ```
   python coretax.py --npwp <16 digits> --year <yyyy> --spt-only ppn --detail-source json-first --output <folder>
   ```

2. In `run.json`, confirm the return used JSON, the Induk section is present, and `masa_direct` reports at most six `loadndvat` grid endpoints with no `attempted_endpoints` above six.
3. Confirm the Induk amounts match the portal form, including the totals that the `C` footer overrides.
4. Repeat with a Normal and an amendment return, and with a return that has no `C` grid rows.
5. Record the outcome in the table below. An ordinary native refusal falls back to whole-record DOM and may still yield a COMPLETE return. Missing or ambiguous final evidence stays PARTIAL. Identity, authorization, privacy and source contradictions are fatal.

Passing this test shows the passive primary is sufficient for a complete Induk. Direct acquisition of the primary becomes a separate decision.

## Corporate

| Gap | Form | Current state | Source |
| --- | --- | --- | --- |
| Corporate L1-B | `rshshr-citr-l1b-form` | DOM fallback only, no native capability | `coretax_corporate.py:32` |
| Corporate L9 full details | `l9-table-*` | `corporate-l9-details-v1` is implemented and reviewed, awaiting multi-page live acceptance. Recap-only stays incomplete | `docs/contracts/native-corporate.md:11` |
| Corporate L10-B | `L10bFormData` | Intentionally non-display. `corporate-l10b-nondisplay-v1` validates original-data custody, not rendering, and L10-B stays absent from new workbooks | `docs/contracts/native-corporate.md:45` |
| Corporate L10-D | `L10dFormData` | `corporate-l10d-originals-v1` holds original custody only. Native admission stays blocked by `unverified_corporate_l10d_final_selection_custody`, and there is no checkbox or calendar presentation | `coretax_corporate_l10d.py:20` |
| Corporate Induk captions | Frontend-derived captions | Unprojected, `derived_complete=False` | `docs/contracts/native-corporate.md` |

## Test outcome

Each gap is closed only by a recorded authorized read-only run: exact head, workflow run, artifact, scope (redacted), mode and outcome. Missing or ambiguous evidence stays PARTIAL. Identity, authorization, privacy and source contradictions are fatal, not fallback. An outcome is one of: supported, needs projection, intentionally DOM-only, intentionally non-display, admission blocked, or needs live acceptance.

| Gap | Outcome |
| --- | --- |
| PPN Induk primary | Supported, no code change, for this sample only. Authorized local read-only run at `7c10d8e6` (merged as `61227b35`), no GitHub workflow run; scope redacted (one taxpayer, PPN 2025), `--spt-only ppn --detail-source json-first`. Observed models: 12 Normal, 3 Amendment 001 (Jan to Dec 2025, amendment on April, July, December). Result 15/15 COMPLETE; all 15 used JSON via `verified_native_ppn_source`; direct grids 6/6 per return; `C` grid `lc` complete with 0 rows on all 15. Induk comparison against the portal form for Desember 2025 Amendment 001 matched on all five compared fields (III.A, III.B, III.E, III.F, III.G). Remaining acceptance stays pending: workflow run/artifact identifier (local run only); the `C`-footer row comparison is unreachable with authorized samples. |
| PPN `C` footer | Dropped from test scope: no authorized taxpayer has non-empty `C` rows. `C` is Lampiran C, PPN and/or PPnBM collected by another PKP under Pasal 32A UU KUP, PER-11/PJ/2025, replacing Formulir 1111 AB. Passive footer binding retained; no acquisition decision. |
| Unifikasi Induk `income-taxes` tree | Pending |
| PPh 21/26 Induk prefill | Pending |
| `Branch ID Summary` | Pending |
| Corporate L1-B | Pending |
| Corporate L9 full details | Pending |
| Corporate L10-B | Pending |
| Corporate L10-D | Pending |
| Corporate Induk captions | Pending |
