<a id="pemeriksaan-kontrak-sumber-secara-offline-409-436"></a>
# Offline source contract checks (#409, #436)

Check baseline: main d653440 (10 December 2026), including #432,
#433, #439 and #440. This is a development tool, not an EXE feature,
not a live Coretax check, and not a new source, projection or publication
acceptance path.

<a id="menjalankan-laporan"></a>
## Running the report

On a clean repository checkout with a test environment prepared according
to the [development guide](pengembangan.md), run from the repository directory:

```powershell
.\.venv\Scripts\python.exe -m scripts.offline_source_contracts
```

Use the prepared Windows runner for isolated Edge tests. The selected
browser tests use synthetic fixtures and reviewed routing, not real Coretax
sessions. There is no login, credentials, taxpayer data, private captures,
additional portal requests, or live replay. Do not replace fixtures with
private capture results. The command accepts no filenames, source parameters
or test selectors from the user.

The version 1 JSON report contains check codes, tax family, mode, category,
contract build role, minimum cases, selected/verified case counts, and fixed
statuses. A case is verified only if setup, call and teardown each pass
exactly once. Skip, xfail, xpass, cases below the minimum, missing phases,
duplicate reports and ambiguous collection are not verified. Assertion
failures are reported as failed; collection/interruption failures must not
produce exit 0. Exit 0 means all **selected synthetic** checks passed, not a
COMPLETE status for the SPT. Exit 1 means not verified; unsupported
arguments produce exit 2.

The SHA-256 fingerprint is computed from the explicitly named fixture/test
source files and the reviewed build-pin resources; checkout line endings are
normalized. This is the report's input identity, not a digest of assets
loaded by the browser or proof that a live build is valid. Transitive
supporting fixtures, runtime and dependencies are not declared covered by
the fingerprint; use the exact same commit SHA and locks for reproduction.
The report does not copy URLs, payloads, parametric node IDs, values,
tracebacks, times or local paths. It does not read user overlay pins. The
existing pytest harness still isolates build-pin profiles. No report file is
written automatically.

<a id="inventaris-kontrak-dan-pemilik"></a>
## Contract inventory and owners

The selector list remains in
[scripts/offline_source_contracts.py](../scripts/offline_source_contracts.py).
It aggregates existing validators and regressions rather than duplicating
production rules. List changes need review; keep the full tests that do not
enter the summary report.

| Family/form | Original contract and separate evidence |
| --- | --- |
| Badan Induk | main/cit/vendor roles; request-bound identity, lifecycle and primary. Projection and template declarations stay independent; #409 adds the order invariant for 10 owner/control/caption triples. |
| Badan L1-D, L2, L3, L4, L6, L7, L8, L9, L10-A, L10-B, L10-C, L11-A, L11-B, L11-C | Per-form contracts are in coretax_corporate_projection.py (compatibility re-export and shared base), its coretax_corporate_projection_* form slices, and coretax_json.py; the coretax_corporate.py observer has its own structural evidence. Per-form tests, source ledger, catalogue, counts, optional/absent/null, DTO and workbook remain mandatory in full CI. L10-B is a non-display contract; it must not be treated as a successful empty worksheet. L10-C/L11-B and Induk are selected examples; the report list is not certification of every field. |
| Badan DOM | L2/L3/L4/L6/L7/L9/L10-A/L10-C/L11-A/L11-B/L11-C header tests and control rejections check the original bindings, layout and separate mapping. This is not a replacement for live DOM-only #406. |
| PPh 21/26 | main/l1 roles (reviewed aliases 803 and 353); coretax_pph21_observer.py, coretax_pph21_projection.py, coretax_pph21_json_bindings.py. Induk, L-IA, L-IB, L-II, L-III and Branch ID Summary are optional. Endpoints, row counts, fields/controls, footers and workbooks are tested with synthetic sources; the legacy five tabs remain valid. |
| PPN | main/l2 roles; coretax_masa_observer.py, coretax_masa_bindings.py, coretax_masa_projection.py. INDUK, A-1, A-2, B-1, B-2, B-3, C; tab/grid/primary/callback footer and calendar lifecycle/enum. Build readiness is not admission. |
| Unifikasi | main/l3 roles; the same Masa modules, INDUK, DAFTAR-I, DAFTAR-II, LAMPIRAN-I; five grids, declaration selection, reference custody and request binding. |
| Shared | coretax_json_capture.py, coretax_browser.py, coretax_exporter.py and spt_desktop/output.py have ownership, Stop, checkpoint and publication. Existing status and custody tests preserve COMPLETE/PARTIAL; there is no new private output. |

The categories required-field, type, enum, ownership, build, catalog,
required-grid, count, control, mapping and incomplete indicate tested
contracts, not a claim that a particular category change occurred in the
portal. Optional-null is not the same as valid-empty; reviewed-omission is
not the same as complete mapping; unknown/unsupported are still rejected by
the original validators. The new Branch ID Summary cases prove that missing
keys and invalid string/null/boolean types cannot grant native eligibility,
without changing source data. All native and DOM proofs are given separate
modes; the results of the two do not replace each other.

<a id="ci-dan-pemeliharaan"></a>
## CI and maintenance

The new tests test_induk_identity_parity, test_offline_source_contracts and
test_offline_source_drift_fixtures are in the normal pytest collection, not
an alternative path. The non-docs CI route stays full, all Windows shards
run the existing collection partition, and aggregate and coverage checks
remain in effect. Report tests check selectors, fingerprints, determinism,
privacy and incomplete-evidence rejection. The summary report runs
separately when needed so it does not duplicate browser execution in every
shard. There are no changes to routing, coverage thresholds, worker
allowlist, resources, build, scraper, templates, output or release.

If Coretax actually changes, the operator must first obtain new original
source evidence through a separate, authorized read-only action. Identify
the changed form/role/endpoint, owner, type/enum, control,
required/optional, catalogue, totals and mapping. Do not copy private data
into the repository; create a minimal synthetic reproduction based on the
reviewed evidence. Review the changed contract, add positive and negative
tests, preserve refusals and independent DOM/native acceptance, then run the
report and full CI on the same commit. There is no automatic acceptance of
hashes, endpoints, schemas or mappings from the report; an offline report
cannot detect an unobserved upstream deployment. #381, #384, #406, #156 and
#434 still have independent acceptance.

