<a id="bukti-ui-b--phase-2-dialog-pemilihan-dan-penggantian"></a>
<a id="bukti-ui-b-phase-2-dialog-pemilihan-dan-penggantian"></a>
# UI B evidence — Phase 2 selection and overwrite dialogs

Date: **20 October 2026 (UTC)**. Plan **B-TK-P2-P1** was run inline after the owner instruction `Run B-TK-P2-P1 inline`; the additional evidence path was run after `Approve diagnostic PR`. The [approved spec](../specs/2026-10-20-magicpath-b-phase2-dialogs-design.md) and [plan](../plans/2026-10-20-magicpath-b-phase2-dialogs.md) remain approval snapshots, not documents rewritten to match results.

<a id="1-hasil-dan-batas-penerimaan"></a>
## 1. Results and acceptance limits

The dialog implementation and native-finding fixes were verified on the final candidate. The matrix records **17 PASS and 1 PARTIAL**: P2-14 does not yet cover full normal size and full compact height at 200% on a sufficiently large screen. Windows 200% scaling itself was successfully changed and verified, with dialogs correctly clamped to the work area; that does not replace the full-normal-size evidence cell. Human visual acceptance remains open.

Verified product candidate: **`6440e03df821db2882446d729c62257666286d0a`**, [PR #53][product-pr]. Comparison baseline: **`977b06846554ca1f2e5af512a69fb201f2cbe8d1`**. All pytest, product imports, native/Tk/browser fixtures, source/frozen self-tests, builds and EXE execution happened only on GitHub runners. vm148/container was used for source/AST, review, Git, and artifact hash/metadata/image checks; no portal or real-account access.

**Performance measurement evidence and achieving the 100 ms target are two different things.** P2-16 PASS is for baseline/candidate measurement and the follow-up decision. The opening ≤100 ms target is **NOT YET ACHIEVED**: all four candidate opening groups exceeded 100 ms in 10/10 samples. This figure is an evaluation target on a shared runner, not a hard CI assertion; there is no claim of being optimal.

The product PR still awaits human acceptance. This report does not authorize merge, deployment, Settings changes, batching, multijob, or the next UI phase. The harness is only on [diagnostic PR #54][diagnostic-pr], with two isolated files and is not carried into the product/EXE.

<a id="2-revisi-dan-bukti-runner"></a>
## 2. Revisions and runner evidence

| Role | Head / checkout | Run and result |
| --- | --- | --- |
| Product baseline | `977b06846554ca1f2e5af512a69fb201f2cbe8d1` | Separate baseline checkout on the same measurement job as the candidate |
| T1 GREEN | `ef08bc969f61d0ead48d27e5a450fb1ec1af9b5f`; merge `776199c384b16d34049b4d1d4c902b827500dc51` | [39416690008](https://github.com/cepeter-job/spt-downloader/actions/runs/39416690008): 3.249 Windows tests passed |
| T2 GREEN before native findings | `d8dc09babe0ba96d6288862a57cf9095cd8857d7`; merge `ece2a265752b728773b915967f9747072667a8d6` | [39424910414](https://github.com/cepeter-job/spt-downloader/actions/runs/39424910414): 3.290 Windows tests passed; not evidence for later product changes |
| Initial keyboard RED regression | Test-only product `a37111b05060f10eb9af694dcd1fd1692f538b84`; harness `677870a9d7c47a44e9ccc055cce36650d6fc225a` | [39435192273](https://github.com/cepeter-job/spt-downloader/actions/runs/39435192273): 4 expected assertion failures, 6,22 seconds |
| Complete keyboard RED regression | Test-only product `7475d89c85db4730270fefcd41f18291b9ba75b9`; harness `d22563d3595349173d24efd2c7fa070b9d8abb53` | [39435990788][keyboard-red]: 5 expected assertion failures, 6,83 seconds; no collection/setup errors |
| Final candidate | Head `6440e03df821db2882446d729c62257666286d0a`; merge `94f7870a8db469e3aa10bb61669e7dd0845b9afa` | [39436714539][product-ci], attempt 1: success; 3.295/3.295 Windows tests passed in 1.085,13 seconds; 456/456 portable; source/frozen and exact-ID readback runner passed |
| Final diagnostic | Head `67396564dd12b8a3d9eb8cd08920316cf83ae2d3`; checkout `8dab408f53ef3fe91c0a228ce87ff119bda66400`; candidate pinned separately | [39436831760][native-ci], attempt 1: success; 5/5 keyboard regressions passed in 8,80 seconds, 90 physical screenshots and paired measurements stored |

Earlier T1 RED: `a7d9989` / run [39411414833](https://github.com/cepeter-job/spt-downloader/actions/runs/39411414833). T2 RED: `eb8675a541dabf70efd84b488619abd502043f89` / run [39419860130](https://github.com/cepeter-job/spt-downloader/actions/runs/39419860130), 40 failed and 3.250 passed before the overwrite implementation. Those results were recorded before the solution. The full run canceled after being replaced by a new head is not considered GREEN or product-failure evidence; the keyboard RED comes from a focused diagnostic job with the same interpreter and lock. The final full Windows GREEN remains required.

The documentation commit publishing this report came after the above candidate. Product tree equality is checked separately; do not attach the documentation SHA/head to a different candidate EXE or runtime result.

<a id="3-temuan-review-dan-perbaikan"></a>
## 3. Review findings and fixes

Review of the full product range with fresh context at `d8dc09b` found two keyboard issues. The initial native run reproduced both: Tab into the selection table then Down did not fill the focus item, and horizontal buttons on the overwrite table did not move the viewport. Additional checks found the overwrite list also needs an initial focus item so native Down can reach the next file. Regressions were written and their failure observed on Windows before the fix.

Fix `ab75c76` adds 34 App lines: an explicit first Down starts selection on the first visible row; existing Ctrl-navigation stays native; the overwrite table uses focus item `file-0` without selecting a file or moving keyboard focus from **Jangan ganti**; Ctrl+Left/Right/Home/End scroll the path viewport. Bindings use the modal-owned registry and the same current-interaction guard. There are no new timers, threads, traces, reply formats, or approval paths.

Initial screenshots also showed the **Normal / pembetulan** heading clipped at small sizes and the overwrite heading centered outside the wide path-column viewport. `6440e03` sets the selection heading minimum width from the actual `SPTLabel` font size and left-aligns the overwrite heading. Fonts, copy, and data values are unchanged. This is a small presentation fix based on before/after images, not a reason to add tests that copy the implementation.

Independent source review of the final T3 delta found no blocker: selection stays empty before explicit Down, the overwrite focus item differs from keyboard focus, all new bindings use the current guard/cleanup, and headings changed only presentationally. Remaining open evidence limits: full normal size and full compact height at 200% require another sufficiently large display; end-to-end opening has not met the 100 ms target; human acceptance has not been done. This is not disguised as full PASS or used to change the approval snapshot. There are no batching or next-feature changes.

<a id="4-matriks-penerimaan-p2-01p2-18"></a>
## 4. P2-01–P2-18 acceptance matrix

Test names below are in `tests/test_desktop_dialog_layout.py` unless stated otherwise. PASS refers to final-candidate evidence, not merely the existence of a test function. The [full Windows inventory and results][product-ci] are the source of node selection/results.

| ID | Result | Final-candidate evidence and limits |
| --- | --- | --- |
| P2-01 | PASS | `test_selection_context_uses_matching_job_snapshot`, `test_selection_missing_snapshot_is_not_guessed_from_form`: raw NPWP/year from the snapshot match, not the changed form. |
| P2-02 | PASS | `test_selection_empty_and_no_match_keep_exact_counts`; `test_selection_starts_empty_and_search_sends_only_the_clicked_return` (`test_desktop_selection_gui.py`); initial/no-match PNG at three scales. |
| P2-03 | PASS | `test_filter_reset_survives_empty_tree_events`; `test_chronology_survives_filter_clear_without_restoring_consent` (`test_desktop_selection_sorting.py`); fresh keyboard after filter and six body-bottom reset/no-match per scale. |
| P2-04 | PASS | `test_alt_j_and_header_preserve_filtered_selection_and_reply_order`; `test_chronology_preserves_filtered_selection_focus_and_inventory_order_reply` (`test_desktop_selection_sorting.py`); `test_default_display_does_not_reorder_confirmed_inventory_ids` (`test_desktop_selection_default.py`). |
| P2-05 | PASS | `test_focused_id_tracks_navigation_without_selecting`; `test_selection_uses_local_row_ids_and_preserves_the_observed_identifier` (`test_desktop_selection_gui.py`); long/Unicode raw IDs and readonly suffix in PNG. |
| P2-06 | PASS | `test_only_focused_submit_activation_sends_selection_once`; two new cases `test_fresh_selection_keyboard_navigation_can_authorize_only_at_button`; search/tree send no reply. |
| P2-07 | PASS | `test_blank_or_nonstring_folder_never_opens_confirmation`, `test_missing_folder_is_not_defaulted`, `test_stale_malformed_folder_cannot_stop_new_job`. |
| P2-08 | PASS | `test_long_readonly_values_remain_literal_and_reachable`; `test_overwrite_displays_the_exact_prior_export_folder` (`test_desktop_selection_gui.py`); `test_overwrite_count_template_is_strict` (`test_desktop_ui_copy.py`); physical folder/path suffix reachable. |
| P2-09 | PASS | `test_overwrite_keyboard_decisions_preserve_protocol`; `test_closing_selection_cancels_without_implicitly_selecting_every_record` (`test_desktop_selection_gui.py`); native X/Alt+S/terminal have correct reply/Stop and safe focus. |
| P2-10 | PASS | `test_overwrite_response_false_and_exception_do_not_fabricate_results`; `test_rejected_consent_dismisses_without_cancelling_terminal_cleanup` and `test_terminal_destroys_pending_consent_before_another_job_can_start` (`test_desktop_selection_gui.py`). |
| P2-11 | PASS | `test_dialog_callback_cannot_authorize_a_different_job`, `test_duplicate_selection_requests_keep_one_dialog_and_cannot_reopen_after_reply`, `test_foreign_request_does_not_replace_the_pending_dialog` (`test_desktop_selection_gui.py`); deadline test in `test_desktop_selection.py`. |
| P2-12 | PASS | `test_selection_reflow_preserves_data_and_owned_resources`, `test_dialog_close_cancels_only_owned_callbacks`; 25 root cycles/sentinels and 18 close probes with genuinely pending timer tokens. |
| P2-13 | PASS | `test_selection_layout_keeps_actions_visible_and_body_reachable`, `test_overwrite_layout_keeps_actions_visible_and_paths_reachable`; `test_dialog_sizes_leave_parent_unchanged` and `test_dialog_small_work_area_does_not_force_an_unreachable_minimum` (`test_desktop_ui_theme.py`); normal/compact/minimum sizes achieved on a sufficient screen at 100%/150%, and small-screen clamping at 200%. |
| P2-14 | **PARTIAL** | Actual Windows scaling 100/150/200%, hash/bounds of 90 physical PNG and minimum/clamping passed. **Full normal size and full compact height at 200% on a sufficiently large display NOT VERIFIED**: runner limit 1600×1200. DIP/theme units are not used to replace OS evidence. |
| P2-15 | PASS | Five new keyboard cases RED→GREEN; `test_old_reflow_cannot_steal_terminal_focus`; fresh navigation, Ctrl+Home/End, last file, and 18 focus checks after the settle timer. |
| P2-16 | PASS measurement | Ten samples after one warm-up, baseline/candidate on the same job with matching payload SHA, 1/100/1.000 records and 101 files. The 100 ms opening target is **not yet achieved**; the performance delta is proposed separately. |
| P2-17 | PASS | 3.295/3.295 full Windows and 456/456 portable; source/frozen job succeeded; six pipeline ZIP digests, five-file allowlist and four SHA256SUMS match. `test_decline_overwrite_preserves_all_old_bytes` and existing output/consent safety passed on the full inventory. |
| P2-18 | PASS | Literal oracle `test_locked_owner_copy_is_literal`/`test_catalog_matches_approved_copy` (ui_copy), existing footer/bugreport; JSON preferences `test_new_missing_or_invalid_desktop_preference_defaults_to_json_hybrid`, `test_saved_mode_survives_load_save_and_reload`, `test_library_worker_and_checkpoint_implicit_dom_contracts_remain_compatible`; origin `test_default_preferences_choose_satu_without_user_origin_choice`; grouping `test_grouping_never_combines_normal_or_distinct_amendment_numbers` and `test_literal_amendment_text_and_leading_zeroes_are_not_coalesced`. The CLI default DOM is verified from unchanged source, not inferred from worker tests. |

Retained product-boundary regressions include `test_decline_overwrite_preserves_all_old_bytes`, `test_ready_reply_arriving_after_the_deadline_cannot_authorize_overwrite`, `test_workbook_changed_while_consent_is_open_is_not_replaced`, and `test_captured_consent_never_switches_to_a_newer_export_folder`. Five owner texts, bugreport and 54 catalog IDs are contracted by literal oracle. Desktop JSON-hybrid preferences, saved DOM, CLI DOM default, Satu origin, and per-Masa/model workbook separation remain checked through existing suites and scope diff.

<a id="5-screenshot-windows-ukuran-dan-scaling-aktual"></a>
## 5. Windows screenshots, actual sizes and scaling

The final run produced **90 physical PNGs**, 30 each at **100%, 150%, and 200% Windows scaling**. All three scales are proven by `GetScaleFactorForMonitor`, `HRESULT=0`, and product/capture-helper metadata. All PNG hashes match the manifest; all dialogs are foreground and fully within the monitor and work area. Native checks and image review cover initial/multi-select, search reset/no-match, body bottom, ID/path suffix, safe focus, normal/compact/minimum.

The display received by the runner is **1600×1200 physical pixels**, 32 bpp, 64 Hz. Modes 2560×1440 and 1920×1200 were rejected by `CDS_TEST=-2`; mode 1600×1200 was enumerated, passed test, apply and readback. At 200%, the physical 1600×1120 work area yields an 800×560 logical area. Therefore normal selection 920×600 and overwrite 800×520 cannot be fully tested: product defaults adjust them to sizes below. **P2-14 remains PARTIAL / full 200% normal/compact size NOT VERIFIED**. This result proves clamping and reachability on a small screen, not screen sufficiency for all requested sizes.

The following sizes are **actual logical client**, not PNG dimensions. One-pixel differences come from native metric conversion; each PNG remains 1600×1200 physical pixels.

| Windows scale | Selection normal (request 920×600) | Overwrite normal (request 800×520) | Compact, both dialogs (640×560) | Minimum, both dialogs (540×390) |
| --- | --- | --- | --- | --- |
| 100% | 921×600 | 801×520 | 641×560 | 540×390 |
| 150% | 921×601 | 801×521 | 641×561 | 541×390 |
| 200% | 784×521, clamped | 784×519, clamped | 639×521, clamped | 539×389 |

Each frame stores state, requested DIP, actual client, work area, native DPI, awareness, Tk scaling, effective scale, PNG name and SHA-256. Final screenshots use a separate-process helper that verifies per-monitor awareness then captures physical desktop pixels via BitBlt. The App process keeps existing awareness; the helper does not import Tk/product. **Images are not enlarged after capture and product scaling values are not monkeypatched.**

A DPI-unaware App still reports `GetDpiForWindow=96` per the [Microsoft API contract](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-getdpiforwindow); Tk effective scale around 1 in the tested process does not cancel the monitor scale change. Scaling claims are also bound to [native monitor scale and HRESULT](https://learn.microsoft.com/en-us/windows/win32/api/shellscalingapi/nf-shellscalingapi-getscalefactorformonitor), awareness, physical mode, and physical window/work-area bounds. [EnumDisplaySettingsW](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-enumdisplaysettingsw) reports physical resolution without DPI virtualization. A clamped requested client is written as the actual size; it is not claimed as full 920×600 if the screen area is insufficient.

Display preflight accepts a mode only after `CDS_TEST`, apply and readback; source DPI is re-read after the resolution change. The source-DPI DisplayConfig package used is an **undocumented** interface for temporary diagnostics, not a product dependency. Out-of-range requests are not forced or clamped to another scale. Restoring the original resolution and source DPI in `finally` both return code 0. No display changes are carried into the product.

The first run [39433410876](https://github.com/cepeter-job/spt-downloader/actions/runs/39433410876) contains 24 frames at 100%. The second run [39434208365](https://github.com/cepeter-job/spt-downloader/actions/runs/39434208365) proved 100%/150% monitors, but its PrintWindow PNGs are virtualized rendering and some geometry was forced beyond the work area. Both are retained as a diagnostic trail, **not final evidence of physical visibility at high DPI**. The final screenshots replace them for native conclusions.

<a id="6-keyboard-penjelasan-di-bawah-viewport-dan-teardown"></a>
## 6. Keyboard, below-viewport explanations and teardown

At all three scales, fresh selection starts with search focus and empty choice; Tab to the table then Down fills `record-0`, shows the matching raw ID and sends no reply. The regression also tests navigation after filter clears choice and consent only through explicit buttons. Overwrite keeps safe keyboard focus on **Jangan ganti**; the initial focus item `file-0` lets Down reach `file-1` and repeated Down reach `file-100`. Ctrl+End reaches the viewport end (final `xview` 1,0), Ctrl+Home returns to 0; there is no implicit selection or consent.

**18/18 close probes with genuinely pending timers** passed: two dialog types × X/Alt+S/terminal × three scales. Timer age before close measured at most about 7,85–12,54 ms, still before the 75 ms reflow deadline. Timer tokens are gone, modal/grab released, reply/Stop per contract, and focus identity stays the same after 200 ms. X/Alt+S return to root; terminal returns to the existing enabled shell button (`.!mainview.!frame4.!button`) without modal callbacks taking it again. Only selection X/Alt+S and overwrite Alt+S call Stop; overwrite X declines (`False`), terminal sends no new reply/Stop.

Reset/no-match explanations are after the table and ID field in the approved body order. Initial images showed some text below the fold; mere presence of a string in the widget is not considered readability evidence. `*-body-bottom` captures specifically show summary/notice after the body is scrolled and record bounds against the viewport. The action bar stays separate from body scroll.

The initial close probe had `pending_timer_before=false`, so it did not prove cancellation of a genuinely pending reflow. The final probe processes Configure without executing the timer, observes token `layout_after`, closes the modal, checks the token is gone, then waits 200 ms and compares focus identity. The 25-cycle test and root sentinel give additional lifetime evidence; there is no long-term RAM benchmark claim.

<a id="7-pengukuran-berpasangan-dan-keputusan-performa"></a>
## 7. Paired measurements and performance decision

Baseline and candidate are on the same Windows job, with separate checkouts and Tk processes and identical synthetic payloads. One warm-up is excluded; there are 10 samples for each action/inventory combination. End-to-end time uses `perf_counter_ns` from the handler until related layout work settles, not including screenshots or fixture fixed sleeps. Handler duration is stored separately. A separate cancellation experiment schedules Stop at 1 ms so as not to cut normal layout samples.

| Dialog / inventory | Action | Baseline median / p95 | Candidate median / p95 | Candidate max cancel |
| --- | --- | --- | --- | --- |
| selection / 1 | open | 68.75 / 71.36 | 130.64 / 137.59 | 31.70 |
| selection / 1 | filter | 2.04 / 3.60 | 78.28 / 78.62 | 12.35 |
| selection / 1 | sort | 1.80 / 1.94 | 2.44 / 3.62 | 14.10 |
| selection / 100 | open | 73.33 / 82.00 | 140.60 / 144.08 | 58.31 |
| selection / 100 | filter | 5.99 / 8.61 | 78.75 / 79.12 | 14.44 |
| selection / 100 | sort | 4.40 / 8.43 | 4.31 / 5.96 | 16.19 |
| selection / 1000 | open | 83.26 / 97.33 | 154.19 / 158.34 | 53.01 |
| selection / 1000 | filter | 16.66 / 26.95 | 83.01 / 84.56 | 18.16 |
| selection / 1000 | sort | 11.94 / 23.88 | 9.56 / 10.72 | 19.39 |
| overwrite / 101 | open | 75.97 / 77.53 | 158.40 / 179.71 | 63.65 |

Table units are milliseconds. With 10 samples, nearest-rank p95 equals the maximum; all raw samples, median/p95/max, handler samples, cancellation-service samples, payload bytes/SHA-256, Python/Tcl/Tk versions and size/scale are stored in `evidence.json`. All paired timings were done at actual monitor scaling 100%, display 1600×1200, CPython 3.14.8 and Tcl/Tk 9.0.4. The App stays awareness 0, native DPI 96 and effective scale around 1,000788. Each dialog/size/operation pair has an identical payload SHA-256. The benchmark uses each revision's default sizes: baseline selection 739×429 and overwrite 599×402, candidate 921×600 and 801×520 logical client. This is a comparison of default product experience, not an experiment isolating one algorithm variable.

Selection opening median increased from baseline 68,75/73,33/83,26 ms to 130,64/140,60/154,19 ms for 1/100/1.000 records; overwrite 101 files became 158,40 ms from 75,97 ms. End-to-end includes the 75 ms deferred reflow actually completing, unlike the handler median around 26,49–46,23 ms. Candidate filter is around 78,28–83,01 ms and sort 2,44–9,56 ms; all samples of both operations are below 100 ms. All cancellation-service samples are also below 100 ms, overall maximum 63,65 ms. These samples do not prove performance on the user's whole machine or the real portal.

**Decision:** propose a separate performance delta: profile initial layout and deferred reflow, then compare options to reduce layout work or row batching with the same payload and timing method. Re-measure opening, filter/sort and Stop response before choosing a solution. Batching is not yet implemented, and this data alone does not prove batching will remove the wait. Such changes await separate approval/scope.

<a id="8-pipeline-dan-exact-artifact-readback"></a>
## 8. Pipeline and exact artifact readback

The final candidate run succeeded. Windows job `118676117996` reports **3.295 passed, 0 failed, 0 errors, 0 skips**; stdout 1.085,13 seconds (internal pytest measurement 1.084,9918683 seconds). Portable reports **456 passed, 0 failed/errors/skips** in 16,42890287 seconds. Both collectors load 3.295 identical nodes, all selected on Windows; the five new keyboard regression cases are in the final inventory. Run/attempt, merge SHA and CPython 3.14.8 in inventory and measurements match the artifacts.

Routing/actionlint, lock freshness, dependency audit with no reported vulnerabilities, fresh managed worker setup/reuse, source GUI self-test, frozen build/self-test, payload validation and exact-ID readback runner all succeeded. Package job `118685868201` and aggregate gates also succeeded; release-provenance and branch-cleanup are deliberately skipped on this PR, not ignored failed tests. All six pipeline ZIPs were downloaded again and transport digests compared with the GitHub API; byte-read results are stored in the archive.

| Evidence | Artifact ID | ZIP bytes | SHA-256 ZIP |
| --- | --- | ---: | --- |
| dependency-audit | [12273345813](https://github.com/cepeter-job/spt-downloader/actions/runs/39436714539/artifacts/12273345813) | 762 | `870122a8bc9f9ee5a3d8bf3ff4adb755615d1150a19697831efea53b5d026804` |
| test-inventory-windows-python3.14.8 | [12273039095](https://github.com/cepeter-job/spt-downloader/actions/runs/39436714539/artifacts/12273039095) | 102866 | `f34c904d1c68f296d5088df9ed0edbaba1fe55cf90a749cb6a531dbb1fc354e1` |
| Windows x64 package | [12273034336](https://github.com/cepeter-job/spt-downloader/actions/runs/39436714539/artifacts/12273034336) | 28518329 | `42c227d596ba5b7bce76f5683fd650ac4d8727af7efdfb4b32152ef4eae6ac02` |
| test-inventory-portable-python3.14.8 | [12272916293](https://github.com/cepeter-job/spt-downloader/actions/runs/39436714539/artifacts/12272916293) | 59023 | `50836f5ba35bf22b70423823bfc751c3db795516bdf5b1ebc83a9c0c50be85bd` |
| test-results-windows-python3.14.8 | [12272584370](https://github.com/cepeter-job/spt-downloader/actions/runs/39436714539/artifacts/12272584370) | 59031 | `93ddf9f59ffacb3759ed97fb9f992fffc6fd2b586eeb6ea0bad173dcef180dd0` |
| test-results-portable-python3.14.8 | [12272226533](https://github.com/cepeter-job/spt-downloader/actions/runs/39436714539/artifacts/12272226533) | 9380 | `61024b44d877fa900b1fed94e365e5dede676a95d21a17af2061e33eb53212e5` |
| SPT_Phase2_Diagnostic_Run1.zip (historical) | [12268244580](https://github.com/cepeter-job/spt-downloader/actions/runs/39433410876/artifacts/12268244580) | 404087 | `bb56f7ae81ce0b4101946b9350759755b62443e020af823928842708d647db6d` |
| SPT_Phase2_Diagnostic_Run2.zip (historical) | [12270105396](https://github.com/cepeter-job/spt-downloader/actions/runs/39434208365/artifacts/12270105396) | 1137466 | `b81b1ca55c3b54e3fdda280185f226dccd54700fad7554effd13d9cd7fec224d` |
| SPT_Phase2_Keyboard_Red.zip (historical) | [12269542922](https://github.com/cepeter-job/spt-downloader/actions/runs/39435192273/artifacts/12269542922) | 1438 | `f5e7a314bccad34f9c7dda03f1907efc46ce3da372dc9ee97a031a79a3ac7fc8` |
| SPT_Phase2_Keyboard_Red_Complete.zip (historical) | [12272830296](https://github.com/cepeter-job/spt-downloader/actions/runs/39435990788/artifacts/12272830296) | 1810 | `f7c63ae97965f3ea46577b34d6ef6146a70e91a1211e781b63ad93661c8d0b9b` |
| Native final, 90 PNG | [12273111778](https://github.com/cepeter-job/spt-downloader/actions/runs/39436831760/artifacts/12273111778) | 36363680 | `d0e53c36cefade824aa742f86654228f7c1c39a8cdd0b2f0e9e82ba02c192aea` |

The final package contains exactly five files with no duplication; the four entries in `SHA256SUMS.txt` match recomputed hashes.

| File | Bytes | SHA-256 |
| --- | ---: | --- |
| `LICENSE.txt` | 35823 | `230184f60bae2feaf244f10a8bac053c8ff33a183bcc365b4d8b876d2b7f4809` |
| `SPTDownloader.exe` | 28475483 | `0f09e1537a68fca921ea2b87da6edcff7264ad2cecc038ba5c7e37a5c67b48af` |
| `README.txt` | 2060 | `0fc3c646d1f2bee56924912fe8527921af71afb4dc01808cc4216558b6ea5459` |
| `build-selftest.json` | 4010 | `50b263e9bbfa960f74bd79a2c4f3ff73b18a7bc86de9d66fc4ce7f5884469d7a` |
| `SHA256SUMS.txt` | 329 | `dc685b5be25b055729a922497fae7dde3e69e5b6aa0edd89eb2529a0f88339b8` |

The frozen report records `ok=true`, `frozen=true`, `uv_bundled=true`, CPython 3.14.8/x64/GIL, Tcl/Tk 9.0.4 and production build profile. The 37 worker resources list exactly matches the candidate source allowlist. Owner/bugreport captions, credential-check/automatic-login contracts, synthetic sorting and the desktop `json-first` default match; `credentials_accessed=false` and `live_scrape=false`.

The frozen report has no explicit `synthetic=true` field or commit/run identity inside the JSON. Provenance is bound through artifact/run/head metadata, merge SHA in the artifact name and verified ZIP digests; do not fabricate fields that are not exported. All 32 package readback checks passed.

The source GUI report is not exported as a separate artifact by the existing pipeline; its evidence comes from the source self-test step on the runner and suite assertions/inventory. Do not claim a downloaded source-report file when only the frozen report is exported. Local verification only reads ZIP/JSON/hash bytes; the EXE is not run in vm148/container.

<a id="9-scope-arsip-dan-tindak-lanjut"></a>
## 9. Scope, archive and follow-up

Baseline diff `977b068` → candidate `6440e03` contains 11 paths: two spec/plan snapshots, three App/copy/theme modules and six test/support files. The T3 delta from `d8dc09b` is only `spt_desktop/app.py` (37 additions, 2 deletions) and `tests/test_desktop_dialog_layout.py` (100 additions). This evidence document and README links were published after these runtime results; the tested product tree remains candidate `6440e03`.

The archive includes five diagnostic ZIPs (two early investigations, two keyboard RED, one final), six candidate pipeline artifacts, this report, provenance/hash manifests, exact-readback summary, unchanged spec/plan snapshots, and source/frozen runner logs. Old artifacts are retained as history, not used to replace final-candidate results. The final ZIP SHA-256 and size are recorded in an external manifest handed over with the archive; the internal manifest records each member's hash without creating a circular self-hash.

The harness contains only `.github/workflows/p2-dialog-evidence.yml` and `scripts/_p2_dialog_evidence.py` on the diagnostic branch. The workflow uses exact checkouts, pinned action SHAs, CPython 3.14.8/GIL, hash-locked dependencies, `contents: read` permissions, no secrets/portal, and synthetic JSON/PNG artifacts. Production workflows, runtime allowlist, dependencies, LICENSE, controller/worker/private IPC, capture and business output are unchanged.

The evidence package to hand over is named `SPT_Phase2_Verification_2026-10-20.zip`, with a hash manifest and copies of evidence needed before diagnostic artifact retention expires. The closure condition is to close PR #54 without merge after the archive is stored; actual closure status is available on the [diagnostic PR page][diagnostic-pr]. Recovery branches are not deleted. The approved spec, plan and Phase 1 archive are retained.

**Next owner action, less than 2 minutes:** open [PR #53][product-pr] and the two minimum 200% screenshots in the archive, then give a visual decision on labels/actions and the reset/long-path notes. That visual decision does not close the P2-14 display gap or the 100 ms opening target; both remain on record. There is no automatic merge/deployment.

[product-pr]: https://github.com/cepeter-job/spt-downloader/pull/53
[diagnostic-pr]: https://github.com/cepeter-job/spt-downloader/pull/54
[product-ci]: https://github.com/cepeter-job/spt-downloader/actions/runs/39436714539
[native-ci]: https://github.com/cepeter-job/spt-downloader/actions/runs/39436831760
[keyboard-red]: https://github.com/cepeter-job/spt-downloader/actions/runs/39435990788

