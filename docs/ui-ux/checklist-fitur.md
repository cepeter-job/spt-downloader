<a id="checklist-perubahan-dan-template-fitur-baru"></a>
# Change checklist and new-feature template

[Back to the guide](README.md)

<a id="periksa-baseline-sebelum-membuka-pekerjaan"></a>
## Check the baseline before starting work

Start from the [active 21 October 2026 baseline](baseline-2026-10-21.md), then re-check `main` and merged PRs. Record the source commit and applicable evidence; a design file's date is not proof that the feature is unbuilt. Separate **existing**, **proposed**, **implemented**, and **verified for a specific commit**. PR #53 and #58 are merged: do not re-plan the dialog, required folder context, Alt+J, or filter fixes as missing features. Settings dirty state, the 100 ms opening target, and full-size 200% remain separate from completed work.

<a id="alur-kerja"></a>
## Workflow

Start from the user problem, not from a component you want to add. Read the affected code and state. Language-only changes are handled as copy revisions if they do not change actions or conditions. Screen changes must show the complete flow including failure and cancellation. Changes to status, storage, or access are behavior changes and must have a plan and contract tests.

Before implementation, request a written design review. After approval, make small PRs only for the delta not yet done on the baseline: for example selection/replacement dialog fixes, Settings, or Windows polish. The phase-1 presentation foundation is not rebuilt. Do not combine toolkit migration, runtime, tax features, and redesign in one PR. No need to add visual dependencies if ttk already suffices.

<a id="template-usulan-fitur"></a>
## Feature proposal template

Copy this section into an issue or design document. Irrelevant sections must be marked **Not applicable** with a reason, not left empty during review.

<a id="kebutuhan"></a>
### Needs

Problem experienced by the user: [describe one problem].

Users and usage situation: [who is authorized, when the task is done].

Desired outcome: [testable action or understanding].

Evidence of need: [user report or observation; distinguish assumptions].

Baseline: [SHA of `main` read, related merged PRs, source/tests proving the behavior].

Delta: [existing behavior → proposal; do not mix design targets with implementation status].

<a id="batas-perubahan"></a>
### Change boundaries

Included: [required changes].

Not included: [changes deliberately deferred].

Unchanged contracts: [NPWP/year, read access, output, login, Stop, and other relevant ones].

Why the existing pattern B is insufficient: [fill in before adding a new page/panel].

<a id="layar-dan-keadaan"></a>
### Screens and states

Entry and return location: [trigger and return destination].

States: [initial, working, action needed, empty, partial success, complete, failed, stopping, cancelled].

For each state write: trigger, evidence source, title, content, buttons and their consequences, focus, and whether output can be opened. Mark states that do not apply.

<a id="bahasa"></a>
### Language

Copy IDs added/changed: [stable IDs].

Main text: [title, message, buttons].

Terms needing explanation: [explanation in the user's language].

Conditions that must not be inferred: [for example timeout is not a wrong password].

<a id="teknis-dan-privasi"></a>
### Technical and privacy

Affected modules: [paths already read; new modules marked as proposed].

Events/fields used: [evidence available; do not invent new data].

Stored data: [location, retention, how to delete, permissions].

Background-work boundary: [worker/controller; must not block Tk].

Failure and cancellation: [what remains stored, does not happen, or is uncertain].

<a id="penerimaan"></a>
### Acceptance

Synthetic scenarios: [initial, success, failure, cancel, late event, missing output, and others].

Keyboard/focus: [order and result].

Layout/DPI: [sizes, scale, long text].

Performance: [baseline, machine, measurements, agreed limits].

Evidence: [tests and synthetic screenshots; what is not yet tested].

Owner decision: [approved/needs revision, date, notes]. Design approval does not automatically authorize merge/deploy.

<a id="checklist-reviewer-sebelum-kode"></a>
## Reviewer checklist before code

- [ ] The feature solves a real problem and does not add unnecessary navigation.
- [ ] Direction B and Tkinter/ttk are retained, or a direction change has a separate decision.
- [ ] All relevant states, including failure, partial completion, and cancel, have a design.
- [ ] Titles, messages, and buttons are easy to understand without reading technical documentation.
- [ ] No status codes, developer directions, slogans, or unproven promises in main messages.
- [ ] Single origin remains (no free URLs), the meaning of tax year, NPWP, and the masa/model workbook separation remain accurate.
- [ ] The desktop JSON-hybrid default and saved preferences are not equated with the CLI/library DOM default; fallback is not labeled JSON success.
- [ ] Search that clears selection is distinguished from sorting that preserves it; the combined resume index is not equated with the job's COMPLETE coverage.
- [ ] The 51-ID catalog and required folder context follow the source, not the 44-ID snapshot before Phase 2.
- [ ] PR #53/#58 evidence is pinned to commits and their limits; faster filtering is not claimed to meet the opening or full-DPI targets.
- [ ] Every button has a genuinely supported action; no fake resume/queue.
- [ ] Keyboard, DPI, screen-reader, privacy, and performance criteria are testable.

<a id="checklist-pr-implementasi"></a>
## Implementation PR checklist

- [ ] Tests prove the changed state; do not only test that a string exists in source.
- [ ] Old job events, login versus export operations, exit mismatch, and cancellation do not produce false success.
- [ ] 99% does not enable results; COMPLETE still requires controller evidence.
- [ ] Empty results come from a complete inventory, not an exception or unknown total.
- [ ] PARTIAL always appears incomplete, even if the folder may be opened.
- [ ] Settings does not contain Check login/Cancel check/Alt+C; saving does not start a worker or mean login succeeded.
- [ ] SSO/timeout is not treated as valid/wrong password; no automatic credential retry.
- [ ] Delete login only on the application's single origin; failure to save both sources is not given success status.
- [ ] The personal-name footer is not restored; bugreport contact, subtitle, and applicable owner text remain as the baseline commit catalog/tests.
- [ ] NPWP is not normalized or stripped of leading zeros; source values and Excel links are unchanged.
- [ ] Tk callbacks do not do browser/Excel/large I/O; status details and queue remain bounded.
- [ ] Keyboard, dialog focus return, small screens, DPI, High Contrast, and screen readers are checked on Windows.
- [ ] Source and frozen self-tests are run per repo guidance; artifacts are referenced by exact run/commit/ID.
- [ ] The text catalog, mockups, documentation, and decision notes are updated in the same change.
- [ ] No real tax data, accounts, passwords, tokens, private logs, or bundled fonts in the PR.

A checkbox means evidence is available, not merely that work is planned. For documentation-only PRs, mark runtime tests **Not run: no executable change**, and run link, copy-consistency, manifest, and changed-asset render checks. Do not report old test results as results of a new revision.

<a id="review-dengan-pengguna"></a>
## Review with users

Use sample data and short tasks: start a download, fix an NPWP, complete login, explain an incomplete result, stop a process, change/save login, and find the output folder. Ask the user to explain what just happened and what the next step is. Record misinterpretations, not only whether the screen was liked.

Do not accept a design if users think an incomplete result is complete, that SSO tested a password, or that Start again resumes temporary data. Fix the text/layout causing that interpretation, then repeat the related task. Small studies help find friction, not a basis for general success-rate claims.

<a id="pemeliharaan-setelah-rilis"></a>
## Post-release maintenance

Record copy ID additions and the reason for changes. Remove text no longer used after confirming there are no references. Do not create two terms for the same action. Keep a behavior baseline per release so recent screenshots are not mistaken for old-contract evidence. Update active contracts when the backend changes through proper review; old design archives remain labeled historical.

