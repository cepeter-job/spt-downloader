<a id="b-tk-p1--bukti-implementasi-tahap-1"></a>
<a id="b-tk-p1-bukti-implementasi-tahap-1"></a>
# B-TK-P1 — Phase 1 implementation evidence

**Date:** 13 October 2026. **PR:** [#12](https://github.com/cepeter-job/spt-downloader/pull/12), branch `feat/ui-b-phase1`.

**Status (13 October 2026):** T1–T5 for the first slice were verified, including synthetic native Windows screenshots, keyboard focus tests, and artifact readback for product commit `7aa2f095`. The PR remains a draft, not merged or deployed. This is neither manual Coretax acceptance nor a claim that the entire B/AC01–AC28 redesign is complete.

[Approved plan](../plans/2026-10-13-magicpath-b-tkinter-phase1.md) · [B-TK-1 spec](../specs/2026-10-13-magicpath-b-tkinter-design.md) · [UI/UX guide](../../ui-ux/README.md).

<a id="1-perubahan-yang-sudah-berjalan-pada-runner"></a>
## 1. Changes already run on the runner

| Task | Implementation | Evidence |
| --- | --- | --- |
| T1 | `ui_copy.py`: catalog of 44 IDs, six literal owner texts, named count placeholders with strict validation. | 16 new test cases; actual text is also read from widgets in the self-test. |
| T2 | `ui_state.py`: pure job-bound state, separate inventory/detail counters, percentage is not certification, consent responses recorded only after accepted by the controller. | 48 new test cases. |
| T3 | `ui_theme.py` and `ui_views.py`: real ttk, named fonts, work-area measurement, summary on top in compact, scrolling, bounded reflow, view-owned timers cleaned up. | 14 new test cases; four window sizes tested. Not screenshot evidence or a full DPI matrix. |
| T4 | `App` uses the new shell; inline validation; click/Enter/Alt+M share one guard; idempotent Stop; foreign events rejected; self-test uses an injected synthetic controller. | 20 new integration cases and existing-fixture migration; the full Windows suite passed. |
| T5 | Full Windows/portable, source/frozen, artifact, source review, eight synthetic native regular/compact/minimum screenshots, and keyboard focus regressions. | Complete for the phase 1 visual scope. Additional evidence and its limits are in section 8. |

Product baseline `be67f5153a07ce100048d67191a02ca1d0fca1db`; documentation parent `00da93ce90bcf42221f824df849cfda9c979f6c7`. The product head tested and reviewed is **`e25f8bd163b1c9c3c84f4aee136698644e410192`**. This report's commit came after that head and only touches documentation; the runtime results below are not labeled as an execution of the report commit.

The controller, private interaction channel, worker, capture, Excel/PDF, Credential Manager, resource allowlist, Python pin, dependencies, build validator, LICENSE, and workflows are unchanged. This PR carries two documentation commits from PR #11 that were not yet merged.

<a id="2-regresi-yang-ditutup-saat-resume"></a>
## 2. Regression closed during resume

After an export-monitoring failure, `_poll_failed` was still True when the user started a new login check. The failure on the second job then no longer requested cleanup.

The regression `test_new_login_check_gets_its_own_poll_failure_cleanup` was published first at `c4aac4257db0264444d371180166fa3bc1986d22`. [RED run 38383189959](https://github.com/cepeter-job/spt-downloader/actions/runs/38383189959) shows **1 failed, 712 passed**: two jobs required two cleanup requests, but only one was recorded. Fix `e25f8bd` resets the guard after `start_login_check` succeeds, like the export-start path. It does not change the controller, consent, or remove assertions.

Full suite after the fix: **713 passed**. Cleanup is not claimed complete merely because of a monitoring error; the UI still waits for controller authority.

<a id="3-jejak-red--green"></a>
<a id="3-jejak-red-green"></a>
## 3. RED → GREEN trail

| Task | Observed RED | Observed GREEN |
| --- | --- | --- |
| T1 | `b3570fc`, [38376180100](https://github.com/cepeter-job/spt-downloader/actions/runs/38376180100): 16 failed, 611 passed. | `a1b3852`, [38376704144](https://github.com/cepeter-job/spt-downloader/actions/runs/38376704144): 627 passed. |
| T2 | `e86485f`, [38377473576](https://github.com/cepeter-job/spt-downloader/actions/runs/38377473576): 48 failed, 627 passed. | `ad188a7`, [38378361277](https://github.com/cepeter-job/spt-downloader/actions/runs/38378361277): 675 passed. |
| T3 | `20fb36f`, [38379018801](https://github.com/cepeter-job/spt-downloader/actions/runs/38379018801): theme/view modules did not exist yet. The first candidate also exposed empty ttk wraplength values. | `c1be368`, [38380628556](https://github.com/cepeter-job/spt-downloader/actions/runs/38380628556): 689 passed after wraplength default values were handled. |
| T4 | `30bdba2`, [38381866708](https://github.com/cepeter-job/spt-downloader/actions/runs/38381866708): 25 failed, 683 passed. The next candidate exposed old fixture teardown; the two-job cleanup regression was later proven separately. | `e25f8bd`, [38385813293](https://github.com/cepeter-job/spt-downloader/actions/runs/38385813293): 713 passed. |

The fixture teardown fix disposes view-owned timers via `app._dispose()` before the test-root timers; it does not remove error-callback checks or reduce lifecycle contracts. All pytest, Tk/browser fixtures, source/frozen self-tests, and builds run on GitHub runners, not vm148 or the ChatGPT container.

<a id="4-bukti-runner-pertama-arsip-historis"></a>
## 4. First runner evidence (historical archive)

> Sections 4–5 retain evidence for product head `e25f8bd` from before the T5 visual fix. **The latest runner and artifact evidence is in section 8.** Do not use the 713 figure as the final result.

| Check | Read result |
| --- | --- |
| Run/attempt/head | [38385813293](https://github.com/cepeter-job/spt-downloader/actions/runs/38385813293), attempt 1, `e25f8bd163b1c9c3c84f4aee136698644e410192`, conclusion `success`. |
| PR merge checkout | `a98c9070316c0b1011170c9e35a3a62515484008`. This differs from the branch head; the manifest binds this checkout. |
| Windows, job `115257267061` | **713 passed in 161.43s**. No Windows tests were cut to a subset. |
| Portable, job `115257267097` | **367 passed, 346 deselected in 8.03s**. The 346 are only excluded from the additional Linux path; they remain in full Windows. |
| Package, job `115258481246` | Source GUI self-test, frozen build/self-test, inventory verification, upload, exact-ID readback, and checksum gate passed. |

The Windows and portable manifests were downloaded as exact-ID artifacts `11805272890` and `11806246005`. Both collectors produced the same 713 nodes; Windows selected all 713. The portable subset exactly follows the allowlist and baseline exclusions. There are **98 cases in five new UI test modules**, plus **four new geometry cases in existing modules**: the suite increase from 611 to 713 is not 102 cases in new modules alone.

Dependency and routing audits passed. The attestation and branch-cleanup jobs did not run on this PR event; there is no new attestation claim from this run. There are no workflow changes to bypass checks.

<a id="5-artifact-dan-pemeriksaan-byte"></a>
## 5. Artifacts and byte checks

The [Windows `11806441407`](https://github.com/cepeter-job/spt-downloader/actions/runs/38385813293/artifacts/11806441407) artifact is **30.970.801 bytes** and is named `SPTDownloader-Windows-x64-a98c9070316c0b1011170c9e35a3a62515484008-python3.14.8`. The run/head coordinates in the API match. The archive SHA-256 equals the API digest:

```text
b7427f15837555260a93388057c7868d78c670ca8deae14a7730851181117af7
```

The archive was actually downloaded again. It contains exactly five files: `SPTDownloader.exe`, `LICENSE.txt`, `README.txt`, `build-selftest.json`, and `SHA256SUMS.txt`. All four manifest entries match the payload bytes; there are no extra files or duplicate names. The transport digests of the four run artifacts also match.

| Payload | SHA-256 |
| --- | --- |
| SPTDownloader.exe | `37b6565407f619873eaebbea7eaa06f05a2ed9a0bfbad1b4aa3c7e809ca7bca1` |
| LICENSE.txt | `230184f60bae2feaf244f10a8bac053c8ff33a183bcc365b4d8b876d2b7f4809` |
| README.txt | `e4dff164ae669eea8f52ae57f4b09d74235b4b2f998657ff1f4f19d50bf3dc92` |
| build-selftest.json | `dd44227464a8bcbc8fc8c4a0aceab19157e19b067069f58b870a3c96f6ec6bfb` |

The read frozen report shows CPython **3.14.8**, 64-bit, GIL enabled, production profile, Tcl/Tk **9.0.4**, Python 3.14.8 worker, and a worker resource list identical to source. `ok`, `frozen`, `uv_bundled` are True; `credentials_accessed` and `live_scrape` are False. The humorous title, background checkbox, Downloads hint, both personal-use labels, and the `Mulai unduh`/`Hentikan unduhan`/`Buka folder hasil` buttons match.

Source evidence is the passing source self-test step on the runner and the source-report assertions in the full suite. **No separate source report is exported by the workflow**, so none is claimed downloaded. The report read back from the ZIP is the frozen report. The downloaded EXE was not run outside the runner. Local inspection only reads metadata/hash and source AST, without product imports.

<a id="6-pemetaan-penerimaan-irisan-1"></a>
## 6. Acceptance mapping for slice 1

| Criterion | Automated evidence on the final run | Evidence limit |
| --- | --- | --- |
| AC01 — shell/special text | `test_shell_has_one_real_heading_and_downloads_hint`, `test_self_test_uses_job_bound_progress_and_real_captions`, branding/requested-text tests, frozen report. | Not visual inspection of native screenshots or a screen reader. |
| AC02 — literal NPWP/year | `test_invalid_fields_do_not_start_and_focus_first_error`, equivalence validator in state tests, field/geometry errors. | Synthetic data; no taxpayer access. |
| AC03 — start guard | `test_click_enter_and_alt_m_share_one_start_guard`, disabled fields, job snapshot unchanged by later StringVar. | Does not change controller authority. |
| AC04 — setup/login | `test_setup_login_required_and_counts_use_correct_presentation`, indeterminate timer not duplicated, browser login not authorized through a GUI button. | Does not test the actual portal or the entire Settings redesign. |
| AC05 — counter/99% | `test_99_percent_cannot_open_a_result`, separate inventory/detail counters, missing/bool/negative/inconsistent values do not become definite numbers. | Does not add PDF progress for which no event is provided. |

Sizes 540×390, 640×560, 900×700, and 1120×800 were tested as geometry on the runner. Those four sizes are **not** four DPIs or proof of identical display on all monitors. The 100-render test checks widget reuse/focus, not a 100-job benchmark or a RAM-limit claim.

<a id="7-review-bagian-terbuka-dan-serah-terima"></a>
## 7. Review, open items, and handoff

The independent source review was done by a Codex agent with fresh context, read-only, for range `00da93ce..e25f8bd`. Its result found no Critical/Important/Minor code issues; job identity, counters, stale Stop/consent, fixtures, text, timers, and backend separation were checked. This is **not a human review** or runtime evidence; runner/artifact results were verified separately by the executor after the review.

| Area | Status |
| --- | --- |
| T1–T4 and T5 automated gates | Complete on the pinned product head above. |
| Regular/compact Windows shell screenshot inspection | **Complete for 8 synthetic states**, client sizes 1120×800, 640×560, and 540×390 (see section 8). |
| High Contrast, Narrator/NVDA, cross-monitor DPI, application benchmark | Not done; remains a next-phase need, not inferred from geometry tests. |
| Selection/overwrite dialog redesign, dirty settings, all results/login; manual Coretax/Excel acceptance | Outside the first slice or awaiting separate acceptance; baseline functions and their regressions are retained. |
| Merge, release, deployment, and phase 2 | Not executed or automatically approved by this work. |

The PR remains a draft because merge/deployment decisions and manual acceptance are still separate. Synthetic T5 visual evidence has been obtained; old baseline notes and proposals are not treated as current product status.

<a id="8-penutupan-t5-review-visual-native-dan-regresi-fokus-13-oktober-2026"></a>
## 8. T5 closure: native visual review and focus regressions (13 October 2026)

**Product declared to pass T5 testing:** `7aa2f0958aa113f4bae9afea75e8da8382dc9a53` at [GitHub Actions run 38402368800](https://github.com/cepeter-job/spt-downloader/actions/runs/38402368800), PR merge checkout `52a4ac7f0a7f02a4ba7e7209004de28b0699b0a6`. That run finished **success**: **719/719 Windows tests passed** (168,64 seconds), 367 portable tests passed (352 not selected on the additional Linux path, but covered on Windows), dependency audit and packaging passed. Both artifact inventories read with the same 719 nodes, all 719 selected on Windows, and the two compact focus regressions are included.

**Latest product artifact:** [11815323374](https://github.com/cepeter-job/spt-downloader/actions/runs/38402368800/artifacts/11815323374), ZIP SHA-256 `efb09ca02652b5fdc20702c2761a393f7eed89a6b45e119af9a6eead71944ee7`. The artifact was actually downloaded, contains exactly `SPTDownloader.exe`, `LICENSE.txt`, `README.txt`, `build-selftest.json`, `SHA256SUMS.txt`; four payload checksums match. The frozen report contains CPython 3.14.8 (GIL), Tcl/Tk 9.0.4, `credentials_accessed=false`, `live_scrape=false`, and the three exact owner-specific texts. Screenshots are not part of the executable and are not included in the distribution payload.

<a id="sumber-dan-keadaan-visual"></a>
### Visual source and states

The review used **eight screenshots from real Windows 2022**, not mockup images, with CPython 3.14.8 and a synthetic controller, without browser, login, real tax, or Excel/PDF. Windows capture used `PrintWindow`, virtual display 1440×900. Client window 1120×800 (regular), 640×560 (compact), 540×390 (minimum), including the native titlebar. Source: [separate diagnostic PR #15](https://github.com/cepeter-job/spt-downloader/pull/15), [run 38397827128](https://github.com/cepeter-job/spt-downloader/actions/runs/38397827128), [artifact 11812836577](https://github.com/cepeter-job/spt-downloader/actions/runs/38397827128/artifacts/11812836577), ZIP SHA-256 `a07b796ea198562958221702a3689245246184a040b11a2ffd4e38d4ef1a347c`. The capture uses UI tree `b9fddc0`; later commit `7aa2f095` only fixes focus movement after terminal without changing image structure/layout. The eight files contain `regular-idle`, `regular-details`, `regular-complete`, `compact-idle`, `compact-invalid`, `compact-details`, `compact-partial`, `tiny-idle`. Each PNG SHA and screen size was matched to the manifest. The ZIP archive and contact sheet are also stored in the user's Library to avoid relying only on Actions artifact retention.

Inspection result: title, four stages, form/inputs, status, buttons, and Downloads hint are visible on the relevant screens. The regular summary stays on the right; in compact it becomes three columns above the tasks. 66% progress and the PARTIAL action appear without manual scrolling. At 540×390 there is not enough room for the whole form, but the NPWP and Entry labels are immediately visible, while other content is available via scrolling. The progress bar color follows the Windows theme (green on the runner), not forced blue like the MagicPath CSS.

### Defect → RED → GREEN

| Defect caught by T5 | RED evidence before fix | Final evidence |
| --- | --- | --- |
| Compact summary too tall, inputs/progress outside viewport | [Run 38394513552](https://github.com/cepeter-job/spt-downloader/actions/runs/38394513552): four new compact tests failed, 713 existing passed. | Three-column summary and action reveal; screenshots show form/progress. |
| Summary heading clipped; NPWP label clipped in minimum window | [Run 38396755580](https://github.com/cepeter-job/spt-downloader/actions/runs/38396755580): two tests failed, 715 passed. | Padding and scroll adjusted; screenshots after `b9fddc0` prove readability. |
| Keyboard focus stayed on the hidden NPWP after terminal | [Run 38399422347](https://github.com/cepeter-job/spt-downloader/actions/runs/38399422347): two tests failed, 717 passed. | `App.on_event` focuses the open-result action when available or Mulai unduh if not; run 38402368800 shows 719 passed. |

**T5 status:** synthetic/native visual review, found keyboard regressions, full suite, source/frozen, and artifact hashes are **complete for the slice 1 scope**. This is not interpreted as owner approval of the final UI, High Contrast testing, Narrator/NVDA, 200% text scaling, multi-monitor DPI, RAM/performance benchmarks, or manual Coretax/Excel acceptance. PR #12 remains unmerged; merge, deployment, and phase 2 decisions await separate instruction. PR #15 diagnostic screenshots do not go to the product branch; there are no user-owned CI changes to make tests pass.

