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
| Corporate L1-B | `rshshr-citr-l1b-form` | Data-conditional form with a reviewed inert disabled path-only binding; enabled L1-B unsupported | `coretax_corporate.py:34` |
| Corporate L9 full details | `l9-table-*` | `corporate-l9-details-v1` is implemented and reviewed, awaiting multi-page live acceptance. Recap-only stays incomplete | `docs/contracts/native-corporate.md:11` |
| Corporate L10-B | `L10bFormData` | Intentionally non-display. `corporate-l10b-nondisplay-v1` validates original-data custody, not rendering, and L10-B stays absent from new workbooks | `docs/contracts/native-corporate.md:45` |
| Corporate L10-D | `L10dFormData` | `corporate-l10d-originals-v1` holds original custody only. Native admission stays blocked by `unverified_corporate_l10d_final_selection_custody`, and there is no checkbox or calendar presentation | `coretax_corporate_l10d.py:20` |
| Corporate Induk captions | `corporate-induk-submitted-captions-v10` (#669) | Reviewed portal captions and `AccountingMethod` projected; 53 residual captions named; exact-head live acceptance pending; `derived_complete=False` | `docs/contracts/native-corporate.md` |

## Test outcome

Each gap is closed only by a recorded authorized read-only run: exact head, workflow run, artifact, scope (redacted), mode and outcome. The authenticated capture runs locally and only reviewed content-free receipts are published by the hosted workflow described in [live-capture-runner.md](live-capture-runner.md). Missing or ambiguous evidence stays PARTIAL. Identity, authorization, privacy and source contradictions are fatal, not fallback. An outcome is one of: supported, needs projection, intentionally DOM-only, intentionally non-display, admission blocked, or needs live acceptance.

Receipts live in `docs/evidence/live-capture-receipts/`. They were merged in PR #674 at `4f9a0090`, and the `live-capture.yml` run on that head validated them and uploaded the canonical bytes:

- Workflow run `52879194938`, attempt 1, head `4f9a0090`.
- Artifact `18294806127`, `live-capture-receipts-52879194938-attempt1`.
- Each receipt records the capture commit, mode, outcome, record counts, detail source counts and an integrity digest; it carries no taxpayer values, identifiers or paths.

The receipts cover one authorized taxpayer per tax type and period 2025. Each receipt was produced by the local runner at the stated capture commit. The hosted workflow validated the committed receipts; it did not run the portal capture.

| Gap | Outcome |
| --- | --- |
| PPN Induk primary | Supported, no code change, for this sample only. Authorized local read-only run at `7c10d8e6` (merged as `61227b35`), no GitHub workflow run; scope redacted (one taxpayer, PPN 2025), `--spt-only ppn --detail-source json-first`. Observed models: 12 Normal, 3 Amendment 001 (Jan to Dec 2025, amendment on April, July, December). Result 15/15 COMPLETE; all 15 used JSON via `verified_native_ppn_source`; direct grids 6/6 per return; `C` grid `lc` complete with 0 rows on all 15. Induk comparison against the portal form for Desember 2025 Amendment 001 matched on all five compared fields (III.A, III.B, III.E, III.F, III.G). Hosted receipt `gap-1-ppn.json` at capture commit `5c63f5a2`, mode `ppn`, COMPLETE 15/15, detail used json 15; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. Remaining acceptance stays pending: the `C`-footer row comparison is unreachable with authorized samples. |
| PPN `C` footer | Deferred: no authorized taxpayer has non-empty `C` rows. `C` is Lampiran C, PPN and/or PPnBM collected by Pihak Lain under Pasal 32A UU KUP, described in PER-11/PJ/2025 Article 72. Passive footer binding retained; no acquisition decision. |
| Unifikasi Induk `income-taxes` tree | Supported, no code change, for this sample only. Authorized local read-only run at `799ba0e2`, no GitHub workflow run; scope redacted (one taxpayer, Unifikasi 2025), `--spt-only unifikasi --detail-source json-first`. Observed models: 12 Normal, 2 Amendment 001, 1 Amendment 002 (Jan to Dec 2025). Result 15/15 COMPLETE; all 15 used JSON via `verified_native_unifikasi_source`; Induk `income-taxes` tree complete with 15 rows and a footer total on every return; all 15 rows and the footer matched the portal form for April 2025 Amendment 002. Hosted receipt `gap-3-unifikasi.json` at capture commit `ebaa1b4b`, mode `unifikasi`, COMPLETE 15/15, detail used json 15; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. |
| PPh 21/26 Induk prefill | Supported, no code change, for this sample only. Authorized local read-only run at `799ba0e2`, no GitHub workflow run; scope redacted (one taxpayer, PPh 21/26 2025), `--spt-only pph21 --detail-source json-first`. Observed models: 12 Normal, 1 Amendment 001 (Jan to Dec 2025). Result 13/13 COMPLETE; all 13 used JSON via `verified_native_pph21_source`; passive `prefillreturnsheet/article-2126` observed with status 200 on the inspected return; Induk four tables complete on every return; all seven attachment grids complete; Induk amounts matched the portal form for April 2025 Amendment 001. Hosted receipt `gap-4-pph21.json` at capture commit `ebaa1b4b`, mode `pph21`, COMPLETE 13/13, detail used json 13; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. |
| `Branch ID Summary` | Supported, no code change, for this sample only. Same run at `799ba0e2`: `branchid-summary` grid complete with 1 row on all 13 returns; passive `loadarticle2126/branchid-summary-grid` observed with status 200 on the inspected return; the summary row matched the portal form for April 2025 Amendment 001. Hosted receipt `gap-5-pph21.json` at capture commit `ebaa1b4b`, mode `pph21`, COMPLETE 13/13, detail used json 13; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. |
| Corporate L1-B | Needs projection for returns that carry data. Authorized local read-only run at `799ba0e2`, no GitHub workflow run; scope redacted (one taxpayer, PPh Badan 2025), `--spt-only badan --detail-source json-first`. Observed models: 1 Normal, 1 Amendment 001. Result 2/2 COMPLETE; both used JSON via `native_verified`. On both returns `L1bFormData` is absent or null and the registry carries the reviewed inert disabled path-only binding, which the adapter accepts. An enabled L1-B binding is still unsupported, so a return that carries `L1bFormData` falls back to whole-record DOM. Hosted receipt `gap-6-badan.json` at capture commit `ebaa1b4b`, mode `badan`, COMPLETE 2/2, detail used json 2; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. Remaining acceptance stays pending: a sample with a non-null `L1bFormData`. |
| Corporate L9 full details | Supported, no code change, for this sample only. Authorized local read-only run at `799ba0e2`, no GitHub workflow run; scope redacted (one taxpayer, PPh Badan 2025), `--spt-only badan --detail-source json-first`. Observed models: 1 Normal. Result 1/1 COMPLETE; used JSON via `native_verified` with `corporate-l9-details-v1`; all twelve detail grids complete, projection complete, no unresolved grids. Group 1 carried 183 rows captured over 19 contiguous pages (`First` 0 to 180, all status 200) with the stored footer retained. Portal form for the same return showed 183 entries in the Group 1 table; the first three displayed rows matched, and the recap controls matched within portal display rounding of fractional depreciation values (portal shows the rounded integer, the source keeps the fraction). Hosted receipt `gap-7-badan.json` at capture commit `ebaa1b4b`, mode `badan`, COMPLETE 2/2, detail used json 2; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. Remaining acceptance stays pending: reverse pagination and repeated `First` responses were not exercised in this sample. |
| Corporate L10-B | Intentionally non-display, no code change, for this sample only. Authorized local read-only run at `799ba0e2`, no GitHub workflow run; scope redacted (one taxpayer, PPh Badan 2025), `--spt-only badan --detail-source json-first`. Observed models: 1 Normal, 1 Amendment 001. Result 2/2 COMPLETE; both used JSON via `native_verified`. On the Normal return L10-B is enabled with `corporate-l10b-nondisplay-v1`; the section holds one custody table with the fifteen original boolean controls, no display fields; the workbook sheets exclude L10-B. The Amendment 001 return carries no L10-B data, renders no L10-B section, and stays COMPLETE. Hosted receipt `gap-8-badan.json` at capture commit `ebaa1b4b`, mode `badan`, COMPLETE 2/2, detail used json 2; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. |
| Corporate L10-D | Admission blocked, no code change, for this sample only. Authorized local read-only run at `799ba0e2`, no GitHub workflow run; scope redacted (one taxpayer, PPh Badan 2025), `--spt-only badan --detail-source json-first`. Observed models: 1 Normal. Result 1/1 COMPLETE; used JSON via `native_verified`. The registry marks L10-D enabled with `corporate-l10d-originals-v1`, original custody only; the prefill carries no `L10dFormData`, no L10-D section renders, and the workbook sheets exclude L10-D. The portal L10-D tab renders the document-summary form with radio and date inputs. Native admission stays blocked by `unverified_corporate_l10d_final_selection_custody`. Hosted receipt `gap-9-badan.json` at capture commit `ebaa1b4b`, mode `badan`, COMPLETE 2/2, detail used json 2; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. Remaining acceptance stays pending: no L10-D data sample observed. |
| Corporate Induk captions | Needs PR review and merge after #669 projection. Prior authorized local read-only run at `799ba0e2`, no GitHub workflow run; scope redacted (one taxpayer, PPh Badan 2025), `--spt-only badan --detail-source json-first`. Observed models: 1 Normal, 1 Amendment 001. Result 2/2 COMPLETE; both used JSON via `native_verified`. The Induk section projects 27 reviewed slots from `MainFormData` and keeps the original root custody table; `projection_complete=False` with `unprojected_induk_captions`, and the template mapping stays PARTIAL with `derived_complete=False`. Hosted receipt `gap-10-badan.json` at capture commit `ebaa1b4b`, mode `badan`, COMPLETE 2/2, detail used json 2; published by workflow run `52879194938` attempt 1, head `4f9a0090`, artifact `18294806127`. Issue #669 adds additive `corporate-induk-submitted-captions-v10`: exact portal captions for questions 2, 3, 13, 16, 17.b and 18.a; `Ganti SPT sebelumnya` only on Amendment visible profile and `not_applicable` on Normal; `AccountingMethod` projected via the `BO001`/`BO002`/`BO003` reviewed table; and 53 residual portal captions named dynamically with any missing reviewed caption. Authorized local read-only comparison on PR #699 implementation head `7fe24d84`, no GitHub workflow run; same redacted scope and mode. Result 2/2 COMPLETE; both used JSON via `native_verified` with `corporate-induk-submitted-captions-v10`, 53 residual captions named. Live portal Induk labels matched all projected captions with no extra portal labels: Amendment 001 had 80 unique portal labels and Normal had 79 unique labels. The later docs-only commit `69eaef97` recorded this comparison; hosted checks passed on both `7fe24d84` and `69eaef97`. Review fixes keep the same caption projection while adding dual validated KKP Badan layouts, computed dropdown visibility, and Audit bound/blank/not-applicable wording; exact-head evidence for those fixes is recorded in the PR/issue thread. Remaining acceptance stays pending: PR review and merge. |
