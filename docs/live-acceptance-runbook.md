# Packaged Operator Live-Acceptance Runbook

[Manual acceptance](penerimaan-manual.md) · [Verification contract](contracts/verification.md) · [Contract index](contracts/README.md)

**DRAFT checklist — not an executed acceptance result.** Baseline: packaged Windows EXE from current `main` at/after the Audit Program resume-reader worker (#618, `b368d618`) and the KKP EWS mytask link (#627, `21f08df7`, merged 2026-12-28). General SPT download/Excel/PDF acceptance stays in [`penerimaan-manual.md`](penerimaan-manual.md); CLI-first live rules and exact-head/run/artifact evidence stay in [`contracts/verification.md`](contracts/verification.md). Feature safety rules live in the owning guide under the [contract index](contracts/README.md).

This runbook aggregates the open packaged/live gates from #567 (Section C + P0 writes), #581 (gates/sequence), #612/#613/#614 (APG live), #618 (resume-reader packaged acceptance), #565 (monitor/concurrency), #561/#627 (EWS upload/mytask), #564 (saved login), #578 (checkpoint), and prior #490/#500 (Faktur/MPN). It is a session checklist, not a claim that any gate passed.

## 0. Hard rules — read before starting

- **Authorization/scope:** only your own authorized NPWP/year and the owned application browser/profile. Complete login, CAPTCHA and MFA manually; never bypass them, attach to a personal browser, or guess submit buttons/routes. Coretax (`*.intranet.pajak.go.id`) is reached **directly**; the SOCKS5 proxy `127.0.0.1:1080` is for GitHub/`gh` only — do not route the portal through it.
- **Read-only by default.** Inventory, detail, catalog sync/load, resume read, monitor, reconciliation and Stop are read-only. The **only** write exceptions are the two explicitly confirmed workflows: **Audit Program Simpan / Posting KKP ke Coretax** and **KKP EWS upload**. Each requires exact-case operator confirmation, the stale/scope guard to pass, and **no POST on stale data or declined consent**. On uncertainty/unknown outcome: **PARTIAL, no automatic retry**, reconcile read-only.
- **Stop first.** Honor visible Stop before gathering more probe evidence. A refused/late Stop keeps the prior draft/result; discard staged data only when cancellation actually wins. Limited/incomplete captures stay **PARTIAL** (CLI exit 2), never empty or COMPLETE. Missing/ambiguous evidence is **blocked/not tested**, not failure and not COMPLETE.
- **One owned job at a time per profile.** No concurrent CLI/GUI/shared-profile jobs. Let the app/CLI own its browser; close prior EXE/browser and confirm no owned worker/process tree remains after Stop (controller retirement / 15-second cleanup).
- **Evidence & redaction.** Keep captures, workbooks, `resume.xlsx`, run JSON, cookies, passwords, NPWP/names/case URLs/query and private paths in a **private local evidence folder outside the repo**. Public issues/PRs/logs get only: redacted scope (e.g. NPWP last-4), counts, statuses, digests, run/artifact IDs, and an internal private-note reference. No real taxpayer data, credentials, sessions or private paths in git, logs, commits or public reports.
- **Exact-build binding.** Packaged gates use the verified Windows **EXE**, not `python -m`/source. Record commit, workflow run ID + attempt, artifact ID, SHA-256, build-info, GUI + managed-worker versions, date, Windows/browser/Excel versions. Verify archive/build-info per [`ci-dan-rilis.md`](ci-dan-rilis.md) and [`verification.md`](contracts/verification.md); launch from a separate Downloads directory. CLI source smoke is separate pre-acceptance and never proves frozen-EXE/auth/consent/worker-Stop/publication. If the tested head/tree changes after evidence, reassess and retest affected gates. One scope/machine/Normal return does not prove all types, amendments or the whole portal.
- **Result vocabulary.** Per scenario: `passed / failed / blocked / not tested`; terminal `COMPLETE / PARTIAL / ERROR / CANCELLED`. Record whether Stop, fallback, consent or retry were **actually triggered** or explicitly `NOT-TRIGGERED` — do not claim an untriggered path. A write gate not explicitly authorized this session is **NOT-RUN**, never passed.

## 1. Session board (fill privately)

Date/WIB · operator private ref · EXE version · commit/head · run ID/attempt · artifact ID · SHA-256 · Windows/browser/Excel · authorized redacted scope(s) · writes authorized? (none / W-APG / W-EWS, exact case/batch).

| Gate | Area | Mode R/W | Issue | Result | Run/artifact | Private evidence ref | Logged to |
|---|---|---|---|---|---|---|---|
| BASE | general manual baseline | R | — | | | | penerimaan-manual |
| R-APG | Audit Program read/Stop/resume | R | #612 #614 #618 #548 #558 #541 | | | | #567/#581 |
| R-MASA | JSON-first grids/fallback/Stop | R | #516 #542 #558 #585 #503 | | | | #567/#581 |
| R-LOGIN | saved login/Faktur/MPN/checkpoint | R | #564 #558 #490 #500 #578 | | | | #567/#581 |
| R-MON | monitor.xlsx partial→resume | R | #565 | | | | #565/#581 |
| C-CONC | CLI concurrency 1→2→4 | R (CLI) | #565 | | | | #565/#581 |
| C-RESUME | CLI stopped-job resume evidence | R (CLI) | #581/#565 | | | | #581 |
| W-APG | Audit Program Simpan write/read-back | **W** | #588 #608 #613 #567 | | | | #567/#581/#613 |
| W-EWS | KKP EWS upload + mytask | **W** | #561/#627 | | | | #561/#627/#581 |

## 2. General baseline (run once)

Follow the checkboxes in [`penerimaan-manual.md`](penerimaan-manual.md): artifact/distribution verification; login & readiness (manual CAPTCHA/MFA, saved-account match, no credential in shared logs); inventory reads **SPT Dilaporkan only**, View sample, footers/pagination, no fictitious types/periods; Stop/recovery and owned-process cleanup; Excel/publication/relative links/literal NPWP & leading zeros/`resume.xlsx` Audit; result recording; and ID vs EN session language + number format. Desktop-specific auth, selection/consent, worker/controller Stop, job cleanup, Settings/XML copy, publication to Downloads and frozen self-test are proven only by the EXE, not CLI.

## 3. Read-only feature gates (packaged EXE)

### R-APG — Audit Program: catalog, load, Stop, resume reader ([`audit-program.md`](contracts/audit-program.md); #612/#614/#618/#548/#558/#541)

- [ ] **Live catalog (#612 APG-15, #614 APG-05/06):** Sync Data Coretax read-only; capture live catalog response and compare bundled digest; export the live 21-code capture for the evidence wall; check refreshed catalog for a collision. Mismatch/collision → quarantine/PARTIAL per catalog contract; do not force. No POST.
- [ ] **Saran dari Data resume reader (#618/#615):** on a case with `Downloads/<NPWP - nama>/<tahun>/resume.xlsx`, run Suggestions. Verify derived-only path; missing/ambiguous/wrong NPWP-year folder refusal; Stop mid-read; correct advisory suggestions; explicit source/target confirmation required; Apply changes local paper selection only (no POST); `resume.xlsx` byte-preserved (hash before/after); combined SPT+MPN resume export. Change/restore NPWP/year, case URL or period, or reload the case → old result/checkbox invalidated, fresh read + confirmation required; no overlapping replacement while retirement is alive.
- [ ] **Load/sync/local-save/Stop (#548/#569/#558):** Muat Data Live read-only load; Sync catalog; local Simpan is local JSON only (not portal POST). Cover early accepted Stop and late/refused Stop after staged draft acknowledgement: draft preserved unless cancellation actually wins, terminal/UI truthful, failed refresh keeps previous draft/catalog, no automatic write retry.
- [ ] **Shared transport reads (#558):** representative Masa, KKP and Audit Program read operations; bounded abort/error classification; no auto write retry.
- [ ] **Corporate pilot fallback/reset/Stop (#541; [`native-corporate.md`](contracts/native-corporate.md), [`pilots.md`](contracts/pilots.md), [`attachment-progress.md`](contracts/attachment-progress.md)):** eligible multi-page Normal/amended Corporate; observe L3-B/L9/L10-A/L11-A/L4 progress; trigger DOM fallback/reset and Stop; no default expansion until accepted. Record fallback/Stop actually triggered vs `NOT-TRIGGERED` (6/6 direct native already documented; GUI fallback/Stop is the open gap).

### R-MASA — JSON-first direct grids, packaged ([`native-masa.md`](contracts/native-masa.md); #516/#542/#558/#585/#503)

- [ ] PPN, Unifikasi, PPh21 JSON-first grids: fresh run; natural Angular failed-seed tab reentry (do not force seed); whole-return DOM fallback; Stop; exact native-vs-DOM parity of values/types/formulas/footers/duplicates; saved/reopened parity; seed/refire. Intentional global native ordinals stay as designed (#503/#585). CLI #515 48/48 COMPLETE is not GUI proof.

### R-LOGIN — saved login, Faktur, MPN, checkpoint ([`faktur.md`](contracts/faktur.md), [`mpn.md`](contracts/mpn.md), [`inventory.md`](contracts/inventory.md), [`output.md`](contracts/output.md); #564/#558/#490/#500/#578)

- [ ] **Saved login (#564):** packaged saved-login smoke + manual fallback; no credential/cookie data in evidence.
- [ ] **Faktur resume:** interrupted background run automatically reuses verified private CSV pairs for the same authenticated account and search scope; fresh capture when checkpoint proof is unavailable; mismatched scope/manual-login starts fresh; all publication gates preserved.
- [ ] **MPN scoped-only:** year-only scope, no automatic all-years rollback; scoped guard/Stop/drift; first-paginator natural retained-offset recovery or explicitly `NOT-TRIGGERED`; negative payments may keep explicitly null accounting classification ([`mpn.md`](contracts/mpn.md)); refused pinned dispatch stays PARTIAL; legacy receipt replay + workbook verification preserved. Prior #490/#500 evidence is historical — record current packaged retest.
- [ ] **Streaming checkpoint (#578):** one large authorized capture; observe the 128 MiB cap and prior output retained on refusal/interrupt; Stop; do not invent an OOM or live speedup claim.

### R-MON — monitor.xlsx partial→resume, packaged (#565/#581; [`kkp-ews.md`](contracts/kkp-ews.md))

- [ ] Partial run then Stop; repeat the same case; missing files only; old monitor bytes preserved (hash); four-column monitor; legacy `.xls` refused without migration; previous COMPLETE unchanged; Stop truthful.

## 4. CLI live evidence (separate from packaged EXE)

Follow the CLI-first protocol in [`verification.md`](contracts/verification.md): exact `git rev-parse HEAD`, dedicated CLI browser profile, fresh private output outside the repo, owned browser, no concurrent jobs, manual CAPTCHA/MFA, redacted SHA/mode/scope/terminal/fallback. CLI evidence does not close packaged EXE gates.

- [ ] **C-CONC (#565):** on a verified multipage baseline, matched sequential vs `--direct-concurrency 2` then `4`; exact ordered IDs, original-byte digest, totals/metadata/selected records match; stale/missing baseline or failed/malformed batch discards the whole partition tail and uses verified DOM; Stop before the next batch; 32 MiB staged/per-response bounds. Desktop stays default 1 and exposes no advanced option until this passes.
- [ ] **C-RESUME (#581 prerequisite for desktop SPT continuation):** a stopped CLI job plus a desktop-origin private selection resume on matching authorized scope/account/year/basis/exact IDs/mode; cached COMPLETE skipped, incomplete retried, no selection expansion; corrupt/mismatched/pin-incompatible receipts rejected. This unblocks the focused "Continue incomplete SPT" desktop worker/PR. Read-only resume/capture only.

## 5. WRITE gates — only if explicitly authorized for this exact case/batch

Default for every write gate is **NOT-RUN**. Authorization is per exact case/batch for this session only; decline/stale/uncertain means zero POST and PARTIAL, no retry.

### W-APG — Audit Program Simpan / Posting KKP ke Coretax ([`audit-program.md`](contracts/audit-program.md); #588/#608/#613/#567 P0)

Prereq: R-APG read-only baseline on the same case, live-load stale-write digest/overlay present, catalog/draft validated; for #613 use only the designated controlled blank case.

- [ ] Confirmation dialog shows case/NPWP/year/papers/positions, drift added/removed/changed, pre-post checklist and local-only note; default **No**.
- [ ] **Decline once** (or stale view / missing digest / scope drift): verify zero POST, draft preserved, no retry; PARTIAL/ERROR.
- [ ] If explicitly authorized **Yes** on the exact case: single guarded dispatch with before/after consent stale re-check; no retry; matching reviewed read-back; protected fields, identity, NPWP/year/case/period preserved; uncertain/unknown → PARTIAL, no re-POST, read-only reconciliation; late Stop/ack race preserves truthful COMPLETE/PARTIAL and prior draft (#548). #613 blank-case Simpan only on the controlled blank case.
- [ ] Evidence: redacted exact case, before/after read-back digests/counts, consent shown/declined/accepted, POST count (0 or 1), terminal, run/artifact. Log #567/#581/#613 and the owning PR.

### W-EWS — KKP EWS upload ([`kkp-ews.md`](contracts/kkp-ews.md); #561/#627/#581)

- [ ] #627 merged to `main` (`21f08df7`, 2026-12-28): the case link is now `/mytask/{uuid}?caseId={id}`; the shared parser accepts mytask and rejects the old `/mycase/` path (`ValueError`). Code and hosted CI are merged; packaged EXE read-only verification still belongs in the operator session.
- [ ] Read-only reconciliation + preflight first. The merged live dry-run opened the mytask URL, preflighted 13 files (`firstFile`), then declined consent → CANCELLED, zero POST; the earlier 13/13 `FIRST_UPLOAD` was the old mycase path before the parser change.
- [ ] Explicit confirmation; decline → CANCELLED, zero POST. If the session explicitly authorizes the EWS **write** for an exact batch: one upload, honest PARTIAL/unknown, no unattended retry, then read-only reconciliation. A successful post-#627 mytask upload + reconciliation remains operator-pending; without that write authorization, the upload result stays **NOT-RUN** (the dry-run is decline/zero-POST evidence, not a successful upload). Log #561/#627/#581.

## 6. End of session and evidence handling

- [ ] Stop all jobs first; close EXE/owned browser/workers; confirm no owned process remains; record final terminals.
- [ ] Redact; compute digests; fill the board; log to owning issues/PRs with exact head/run/attempt/artifact, redacted scope, mode (packaged/CLI), terminal, and Stop/fallback/consent actually triggered, plus counts/digests and PARTIAL/CANCELLED/ERROR/NOT-TRIGGERED as observed. Failure and untriggered paths are valid evidence. Do not promote PARTIAL, rewrite history, or commit captures/outputs/credentials/private paths. Unauthorized writes stay NOT-RUN; missing evidence stays blocked/not tested.
- [ ] Map results: #567 (C + P0), #581 (gates/sequence), #612/#613/#614/#618 (APG), #565 (monitor/concurrency), #561/#627 (EWS), #564 (login), #578 (checkpoint), #490/#500 (Faktur/MPN history).

### Appendix — per-gate evidence template (private note; public summary is redacted)

```
Gate: R-APG / W-APG / C-CONC / W-EWS ...
Date/WIB:        Operator private ref:
EXE/CLI:         Commit:        Run/attempt:        Artifact/SHA-256:
Scope (redacted NPWP last4, year, kinds):
Mode: packaged EXE | CLI source   Terminal: COMPLETE/PARTIAL/ERROR/CANCELLED
Stop triggered: yes/no (early/late/refused)   Fallback: yes/no/NOT-TRIGGERED
Consent: shown/declined/accepted/N-A   POST count: 0/1/N-A
Counts/digests/before-after:
Observed result + limitation:
Public log: issue/PR #...  (no identity, paths, cookies, captures)
```
