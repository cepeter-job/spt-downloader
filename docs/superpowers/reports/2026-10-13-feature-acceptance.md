<a id="penerimaan-otomatis-sepuluh-persyaratan-spt-downloader"></a>
# Automated acceptance of the ten SPT Downloader requirements

**Consolidation note, 13 October 2026:** the 608 figure below is historical evidence for the stated head. A later consolidation review found two resume gaps; three regressions in `df0baaf2b326824b1093fe7f5c02636572d637f3` genuinely failed while the old 608 tests passed on [run 38365660042](https://github.com/cepeter-job/spt-downloader/actions/runs/38365660042). The fix reuses only the same PDF with the latest GET bytes through the locked reader, and re-fetches the Badan checkpoint without attachment evidence on live resume. Different files are still not overwritten; old captures remain exportable offline. The latest consolidation-gate evidence is bound to the head/run in [PR #8](https://github.com/cepeter-job/spt-downloader/pull/8), not to these historical figures.

**Status:** the latest automated evidence was verified after Task 5 was reopened for an href/document-context gap in PDF. The initial closure on documentation commit `584d46902ec21e08a08af65b723c4a634f07f175` did not yet cover that gap and must not be treated as final acceptance. The user then approved the PDF regression/fix in PR #8; the fix is tested on the head below. There is no merge or claim of live portal acceptance. This report update is an evidence correction, not a claim of re-execution for the later documentation commit.

<a id="commit-dan-eksekusi"></a>
## Commits and execution

- Product head tested on PR #8: `89a3830d65bae04660f90d75992f06c78003088f`; the PR is still a draft, open, not merged. The later documentation commit does not change code/tests/CI and must not be called a product re-run without new runner evidence.
- [Run 38360875900](https://github.com/cepeter-job/spt-downloader/actions/runs/38360875900): production CPython 3.14.8/GIL; Windows **608 passed in 140,04 seconds**; portable **367 passed, 241 deselected in 11,31 seconds**. Eight jobs: six success, two skipped; no Windows tests were skipped.
- CI merge: `f3ef618a1c0d41307bc7fda67c48b9f0ac69fb1d`; tree matches the head: `6f4e913372904b9142d40e84bf017df0063c79fa`.
- The [Windows 11795290497](https://github.com/cepeter-job/spt-downloader/actions/runs/38360875900/artifacts/11795290497) and [portable 11794920819](https://github.com/cepeter-job/spt-downloader/actions/runs/38360875900/artifacts/11794920819) inventories were downloaded by ID, ZIP hashes matched to the API, and selected nodes reconciled with the suite logs: 608 total Windows nodes, portable subset 367 nodes, no duplicates.
- [Dependency audit 11795091131](https://github.com/cepeter-job/spt-downloader/actions/runs/38360875900/artifacts/11795091131) read back: 45 dependencies, 0 known vulnerabilities, 0 skipped. This is not a guarantee of the absence of all application vulnerabilities.

<a id="matriks-persyaratan"></a>
## Requirements matrix

The figures show selected nodes in the relevant contract files, not counts of new tests. The groups overlap; do not sum them as a suite total. All 608 Windows nodes passed. The workbook tests actually write and reopen synthetic XLSX on the runner; fixture results are not taxpayer data.

| No. | Requirement | Relevant passing nodes | Contract files |
| --- | --- | ---: | --- |
| 1 | Separate workbooks per Masa and separate type folders | 24 | `test_period_layout.py`, `test_split_output.py` |
| 2 | Badan form sheets and financial/audit PDFs | 92 | `test_period_layout.py`, `test_financial_attachments.py`, `test_financial_capture.py`, `test_financial_export.py`, `test_financial_publication.py` |
| 3 | Clear and unique Normal/Pembetulan names | 24 | `test_period_layout.py`, `test_split_output.py` |
| 4 | Excel easy to process without changing the source | 79 | `test_period_layout.py`, `test_exporter.py`, `test_export_safety.py` |
| 5 | Explicit selection; only selected SPT | 52 | `test_desktop_selection.py`, `test_desktop_selection_gui.py`, `test_desktop_selection_transport.py`, `test_desktop_selected_capture.py`, `test_desktop_consent_lifecycle.py` |
| 6 | Supported login-form recognition | 69 | `test_desktop_auth.py`, `test_desktop_login_binding.py`, `test_desktop_login_check.py`, `test_desktop_login_form_readiness.py`, `test_desktop_login_home.py`, `test_desktop_login_home_browser.py`, `test_desktop_lifecycle_audit.py` |
| 7 | Background text and preference binding | 11 | `test_desktop_requested_text.py` |
| 8 | File/folder replacement confirmation | 77 | `test_desktop_overwrite.py`, `test_desktop_overwrite_safety.py`, `test_financial_publication.py`, `test_output_safety.py`, `test_desktop_output.py`, `test_desktop_consent_lifecycle.py` |
| 9 | Downloads description replaces the old hint | 11 | `test_desktop_requested_text.py` |
| 10 | Real headings and captions as requested | 26 | `test_desktop_requested_text.py`, `test_desktop_build.py` |

The Masa/form contracts are proven through workbook counts, Normal/Pembetulan sheets, complete section paths, tables/filters/freeze panes, relative links, raw text values, duplicates, and analysis figures without precision loss. The selection/replacement contracts check scope, folder/file identity, old bytes, cancellation, and recovery. The PDF contracts reject unsupported origins/redirects/controls, check MIME/size/deadline/signature/footer/hash, and publish only COMPLETE declarations bound to the selected SPT. Hashes preserve byte integrity, not proof of report-content authenticity or server ACLs.

<a id="red--green-tugas-34"></a>
<a id="red-green-tugas-34"></a>
## RED → GREEN Tasks 3–4

Task 3 PDF publication had a test-first regression and the fix was reviewed at `a6d76eb7fca24be80c438efd2b1e456bceacf9b5`; [run 38338852350](https://github.com/cepeter-job/spt-downloader/actions/runs/38338852350) passed 563 Windows tests. The latest 608-test suite ran 36 downloader contracts, 7 capture, 13 metadata/links, and 17 PDF publication.

Initial Task 4: test `7ab3f3ba97a6662f53a6e7732d0e3b2e2f990c0f` at [38342769494](https://github.com/cepeter-job/spt-downloader/actions/runs/38342769494) reproduced seven GUI contracts and two login readiness checks. The compatibility fix `1fae14f469f3cedbeb52bf18c9f6085ea98f1785` passed 596 Windows tests at [38346910960](https://github.com/cepeter-job/spt-downloader/actions/runs/38346910960).

Four additional contracts at `02a0d5e016900010e11efb7bf14d79f4eacba91d` were genuinely RED at [38352112259](https://github.com/cepeter-job/spt-downloader/actions/runs/38352112259): four failed, 596 passed. The real heading was still the old one, the old hierarchy hint still appeared, and header mutation was not rejected by the self-test. Two UI files were fixed after RED and independently reviewed; head `3cc500e49764b4daa4ad11fcfbcdf8891ee62377` became GREEN with 600 tests. OS captions do not replace actual `Title.TLabel` evidence. Labels were checked visible/not clipped at requested geometry 540×390 and 900×700; the window minimum remains derived from content/font needs.

<a id="pembukaan-kembali-tugas-5-href-browser-dan-konteks-sebelum-get"></a>
## Reopening Task 5: browser href and context before GET

Re-reading the PR after documentation publication revealed an old still-valid P2 note: raw hrefs were resolved against `page.url`, not the document base used by the browser. Scope checks only at the start and after reading the PDF also did not prevent every detail switch before GET. This differs from the dot-segment suspicion that was regraded NotBug. Independent investigation `deleg_b93695c6` confirmed both gaps; the initial automated closure was corrected, not ignored.

Eight synthetic cases were designed and reviewed (`deleg_b64c5b09`) before test-only publication `925d29c184e5690e3dc50db940906443ffc9d244`. [RED run 38359524325](https://github.com/cepeter-job/spt-downloader/actions/runs/38359524325) genuinely produced **5 failed, 603 passed in 160,14 seconds**. The five failures were two same-origin bases, a foreign base with a relative href wrongly accepted, and detail navigation after scan and immediately before browser fetch. Valid absolute hrefs under a foreign base and the two raw-href guards still passed.

The one-module fix `coretax_attachments.py` was written after RED and reviewed (`deleg_f9e2a38f`). The scan stores the raw href, the browser-native href, and the document URL at observation; raw/origin validation remains in force. Record scope is checked before GET, and the JS function that starts the fetch checks document location in the same synchronous turn before the request. Post-read scope checks, byte/deadline limits, cancellation, no-redirect, PDF/hash validation, and custody/publication were not relaxed. Head `89a3830d65bae04660f90d75992f06c78003088f` is GREEN with **608 tests**, including all eight new regressions.

<a id="artifact-yang-benar-benar-diverifikasi"></a>
## Actually verified artifacts

[Artifact 11794902211](https://github.com/cepeter-job/spt-downloader/actions/runs/38360875900/artifacts/11794902211) was downloaded again. The ZIP contains exactly `SPTDownloader.exe`, `LICENSE.txt`, `README.txt`, `build-selftest.json`, and `SHA256SUMS.txt`; all four manifest checksums match. Source/frozen self-tests and new-worker preparation/reuse ran on the runner. Frozen reported 17 explicit worker resources, including the fixed PDF module, with no live scrape or credential access.

```text
ZIP SHA-256: 4705bd07b11faf4ae3d21bf43917a077ebacba872004d5cbb177146ddb81dbf5
EXE SHA-256: 4840b6f6c135de03e500c4e3bd3a1a4b296cfe8ef93f7935d10113d679b72fcc
```

The three attested real texts: `Coretax SPT downloader : kalau bisa ribet, kenapa dibikin gampang`, `jalankan proses sedot di background`, and `Hasil Sedot berada di folder Downloads Windows`. The subtitle `Coretax → Excel · for personal use only` and credit `for personal use : punto ap` are preserved.

<a id="batas-penerimaan-dan-tindak-lanjut"></a>
## Acceptance limits and follow-up

No pytest, product import, Tk/browser fixture, build, or EXE was run on the user's PC for this verification. Locally there was only source/AST inspection, artifact metadata/hash, and synthetic-evidence reconciliation. Upstream CI was not rewritten by the agent; six CI/sharding files arrived via external fast-forward. Recovery stash and local investigation are retained.

Real Coretax form recognition and live PDF controls remain unaccepted: synthetic fixtures prove supported-form behavior, not coverage of every portal layout. Unknown challenges/fields/actions remain manual. Initial form readiness was fixed; do not attribute the change to the unchanged post-login loop. No PDF endpoint was guessed and there is no remote document generation. Private JSON captures previously provided by the user were inspected locally read-only, not uploaded or made into fixtures. That is separate from live portal execution, which was not done in this work.

The initial review of the full PR #8 delta covered 12 production modules (`deleg_7174ba8c`), but missed the P2 base/context note that was later reproduced and fixed. The dot-segment suspicion remains NotBug per regrade `deleg_ac415334`; no origin/filesystem bypass was proven and hrefs do not become local paths. The distinct base/context finding was closed via RED/GREEN and the fix review above. No proven Critical/Important finding remains in that fix scope; this is not a guarantee of server ACLs, document-content authenticity, or overall portal security. Documentation does not authorize a merge.

The SPT Badan JSON-first pilot **has not been implemented**. After Task 5 closed, the pilot became an alternative option alongside DOM; observed responses from the View action must be adapted to the existing canonical model. Partial pagination, provenance, checkpoints, cancellation, raw values, and PDF remain required; pilot fixtures must be synthetic.

