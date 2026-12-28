# Packaged Operator Live-Acceptance Runbook

[Manual acceptance](penerimaan-manual.md) · [Verification contract](contracts/verification.md) · [Contract index](contracts/README.md)

**DRAFT checklist — not an executed acceptance result.** Baseline: packaged Windows EXE from current `main` at/after the Audit Program resume-reader worker (#618, `b368d618`), the KKP EWS mytask link (#627, `21f08df7`), and the #628 runbook + post-merge review follow-up. General SPT download/Excel/PDF acceptance stays in [`penerimaan-manual.md`](penerimaan-manual.md); CLI-first live rules and exact-head/run/artifact evidence stay in [`contracts/verification.md`](contracts/verification.md). Feature safety rules live in the owning guide under the [contract index](contracts/README.md).

This runbook aggregates the open packaged/live gates from #567 (Section C + P0 writes), #581 (gates/sequence), #612/#613/#614 (APG live), #618 (resume-reader packaged acceptance), #565 (monitor/concurrency), #561/#627 (EWS upload/mytask), #564 (saved login), #578 (checkpoint), and prior #490/#500 (Faktur/MPN). It is a session checklist, not a claim that any gate passed. Acceptance predicates follow the reviewed [`audit-program.md`](contracts/audit-program.md) and [`kkp-ews.md`](contracts/kkp-ews.md) contracts.

## 0. Hard rules — read before starting

- **Authorization/scope:** only your own authorized NPWP/year and the owned application browser/profile. Complete login, CAPTCHA and MFA manually; never bypass them, attach to a personal browser, or guess submit buttons/routes. Coretax (`*.intranet.pajak.go.id`) is reached **directly**; the SOCKS5 proxy `127.0.0.1:1080` is for GitHub/`gh` only — do not route the portal through it.
- **Read-only vs mutation requests.** Inventory, detail, catalog sync/load, resume read, monitor, download, reconciliation and Stop are read-only with respect to business writes. The Audit Program read routes may use query requests such as `POST /casemanagement/api/generichandler/view` and `.../caserouting/view` plus `GET referencedata` ([`audit-program.md`](contracts/audit-program.md)); these are form-load/reference reads, **not** Simpan or upload mutations. Count and gate **mutation/write dispatches** — the single `AuditProgramApi.save` Simpan write and the guarded EWS `upload-assignment` POST — never all HTTP POSTs. Read-only portal queries are also distinct from local draft/template/catalog/workbook **file save or publication**, which are local-file gates, not Coretax mutations.
- **Write outcome predicates (apply to W-APG and W-EWS; do not collapse them):**
  - Declined confirmation, or Stop / guard refusal **before** affirmative confirmation and before any dispatch, with no confirmed write → `CANCELLED` (operator Stop/decline) or `BLOCKED` (stale scope/digest, missing baseline, drift, invalid/changed bytes, wrong scope, missing file, or definitive pre-dispatch Coretax refusal). **Mutation dispatch count = 0**, no output/write, no retry.
  - After affirmative confirmation and the single guarded dispatch, any HTTP-error, malformed/empty response, timeout, lost terminal, exit mismatch, cleanup failure, Stop, crash or unknown post-dispatch outcome is conservative **`PARTIAL`**. The mutation **may already have been transmitted/applied**; record dispatch as `1` (or known/unknown) — **never record it as zero POST** — do **not** auto-retry or re-upload, invalidate loaded provenance, and reconcile read-only/read-back. A matching reviewed read-back is the only `COMPLETE`; post-confirmation controller failure preserves a verified `COMPLETE` or stays conservative `PARTIAL`, never a retryable `CANCELLED`.
  - EWS upload is **one guarded `upload-assignment` mutation per approved file**, not one per batch. Record per-file attempted / confirmed / rejected / uncertain counts and honor Stop before the next file; an unknown post-dispatch file cautions against re-upload until read-only reconciliation ([`kkp-ews.md`](contracts/kkp-ews.md)).
- **Scope of this runbook, not the app's only writes.** For this acceptance session the only portal mutation workflows exercised are W-APG Simpan and W-EWS upload. The desktop has other write capabilities that are **outside this runbook, remain `NOT-RUN`, and grant no additional route authority**: explicit KKP Generator create/delete follow their own confirmed workflow ([`kkp.md`](contracts/kkp.md), AGENTS.md data safety), and Audit Program Lampiran upload is authorized in principle with a defined boundary but is **not implemented/pinned** — no live upload route/endpoint is authorized until captured and pinned ([`audit-program.md`](contracts/audit-program.md) Lampiran boundary). The two in-scope workflows do not authorize other routes, jobs, document generation, signatures or submitted-return changes.
- **Stop first.** Honor visible Stop before gathering more probe evidence. Pre-dispatch Stop/decline is `CANCELLED` with zero mutation dispatches; a refused/late Stop after dispatch preserves the verified result or conservative `PARTIAL` — discard staged data only when cancellation actually wins and the contract says so. Limited/incomplete captures stay **PARTIAL** (CLI exit 2), never empty or COMPLETE. Missing/ambiguous evidence is **blocked/not tested**, not failure and not COMPLETE.
- **One owned job at a time per profile.** No concurrent CLI/GUI/shared-profile jobs. Let the app/CLI own its browser; close prior EXE/browser and confirm no owned worker/process tree remains after Stop (controller retirement / 15-second cleanup).
- **Evidence custody & redaction.** Keep only the minimum necessary authorized captures, outputs, workbooks, run JSON and digests in a guarded private job/evidence folder outside the repo. **Never copy passwords, cookies, session tokens or credentials into that folder, logs or reports** — enter them only in the local app dialog; they stay in app/OS custody. Actual NPWP, year, taxpayer name, case URL/query, row/case IDs, tokens and private paths stay in private notes/custody, never in public issues/PRs/logs. Public summaries use an **opaque scope alias** (for example `SCOPE-A`) plus internal report reference, statuses, counts, run/artifact IDs and digests — **do not publish even an NPWP last-4**. No real taxpayer data, credentials, sessions or private paths in git, logs, commits or public reports.
- **Exact-build binding.** Packaged gates use the verified Windows **EXE**, not `python -m`/source. Record commit, workflow run ID + attempt, artifact ID, SHA-256, build-info, GUI + managed-worker versions, date, Windows/browser/Excel versions. Verify archive/build-info per [`ci-dan-rilis.md`](ci-dan-rilis.md) and [`verification.md`](contracts/verification.md); launch from a separate Downloads directory. CLI source smoke is separate pre-acceptance and never proves frozen-EXE/auth/consent/worker-Stop/publication. If the tested head/tree changes after evidence, reassess and retest affected gates. One scope/machine/Normal return does not prove all types, amendments or the whole portal.
- **Result vocabulary.** Per scenario: `passed / failed / blocked / not tested`; terminal `COMPLETE / PARTIAL / ERROR / CANCELLED / BLOCKED`. Record whether Stop, fallback, consent, dispatch or retry were **actually triggered** or explicitly `NOT-TRIGGERED` — do not claim an untriggered path. A write gate not explicitly authorized this session is **NOT-RUN**, never passed.

## 1. Session board (fill privately)

Date/WIB · operator private/internal report ref · EXE version · commit/head · run ID/attempt · artifact ID · SHA-256 · Windows/browser/Excel · opaque scope alias + private scope note (actual NPWP/year/name kept private) · writes authorized? (none / W-APG / W-EWS, exact case/batch).

| Gate | Area | Mode R/W | Issue | Result | Run/artifact | Private evidence ref | Logged to |
|---|---|---|---|---|---|---|---|
| BASE | general manual baseline | R | — | | | | penerimaan-manual |
| R-APG | Audit Program read/Stop/resume/catalog | R | #612 #614 #618 #548 #558 #541 | | | | #567/#581 |
| R-MASA | JSON-first grids/fallback/Stop | R | #516 #542 #558 #585 #503 | | | | #567/#581 |
| R-LOGIN | saved login/Faktur/MPN/checkpoint | R | #564 #558 #490 #500 #578 | | | | #567/#581 |
| R-MON | EWS monitor/continuation + read-only My Task download | R | #565 #627 | | | | #565/#627/#581 |
| C-CONC | CLI concurrency 1→2→4 | R (CLI) | #565 | | | | #565/#581 |
| C-RESUME | CLI stopped-job resume evidence | R (CLI) | #581/#565 | | | | #581 |
| W-APG | Audit Program Simpan write/read-back | **W** | #588 #608 #613 #567 | | | | #567/#581/#613 |
| W-EWS | KKP EWS upload (per-file) + mytask | **W** | #561/#627 | | | | #561/#627/#581 |

## 2. General baseline (run once)

Follow the checkboxes in [`penerimaan-manual.md`](penerimaan-manual.md): artifact/distribution verification; login & readiness (manual CAPTCHA/MFA, saved-account match, no credential in shared logs); inventory reads **SPT Dilaporkan only**, View sample, footers/pagination, no fictitious types/periods; Stop/recovery and owned-process cleanup; Excel/publication/relative links/literal NPWP & leading zeros/`resume.xlsx` Audit; result recording; and ID vs EN session language + number format. Desktop-specific auth, selection/consent, worker/controller Stop, job cleanup, Settings/XML copy, publication to Downloads and frozen self-test are proven only by the EXE, not CLI.

## 3. Read-only feature gates (packaged EXE)

### R-APG — Audit Program: catalog, load, Stop, resume reader ([`audit-program.md`](contracts/audit-program.md); #612/#614/#618/#548/#558/#541)

- [ ] **Live catalog (#612 APG-15, #614 APG-05/06):** Sync Data Coretax read-only through the reviewed reference/read routes; capture the live catalog response and compare the bundled digest; export the live 21-code capture for the evidence wall; check the refreshed catalog for collisions/quarantine. Do **not** force `PARTIAL` on a digest change: per the Reference catalog sync rules, a valid refreshed catalog with a changed digest and surviving quarantined sections can still `COMPLETE`; a failed or cancelled sync preserves the previous catalog bytes; an empty required section refuses the whole sync. Record the actual matching or changed digest, quarantine outcome and resulting terminal. If a previously used/reviewed code disappears from the refreshed catalog (#614), perform explicit reselection/recovery from the available codes and document it; do not silently drop the code. No Simpan/upload mutation is sent.
- [ ] **Saran dari Data resume reader (#618/#615):** on a case with `Downloads/<NPWP - nama>/<tahun>/resume.xlsx`, run Suggestions. Verify derived-only path; missing/ambiguous/wrong NPWP-year folder refusal; Stop mid-read; correct advisory suggestions; explicit source/target confirmation required; Apply changes local paper selection only (a local UI/draft action, not a portal mutation); `resume.xlsx` source bytes preserved for the read; combined SPT+MPN resume export. Change/restore NPWP/year, case URL or period, or reload the case → old result/checkbox invalidated, fresh read + confirmation required; no overlapping replacement while retirement is alive.
- [ ] **Load/sync/local-save/Stop (#548/#569/#558):** Muat Data Live read-only load; Sync catalog; local Simpan Draft is a local-file action, not a Coretax write. Cover early accepted Stop and late/refused Stop after staged draft acknowledgement: pre-dispatch Stop/refusal keeps zero mutation dispatches and preserves the prior draft unless cancellation actually wins; terminal/UI truthful; failed refresh keeps previous draft/catalog; no automatic write retry.
- [ ] **Shared transport reads (#558):** representative Masa, KKP and Audit Program read operations; bounded abort/error classification; no auto write retry.
- [ ] **Corporate pilot fallback/reset/Stop (#541; [`native-corporate.md`](contracts/native-corporate.md), [`pilots.md`](contracts/pilots.md), [`attachment-progress.md`](contracts/attachment-progress.md)):** eligible multi-page Normal/amended Corporate; observe L3-B/L9/L10-A/L11-A/L4 progress; trigger DOM fallback/reset and Stop; no default expansion until accepted. Record fallback/Stop actually triggered vs `NOT-TRIGGERED` (6/6 direct native already documented; GUI fallback/Stop is the open gap).

### R-MASA — JSON-first direct grids, packaged ([`native-masa.md`](contracts/native-masa.md); #516/#542/#558/#585/#503)

- [ ] PPN, Unifikasi, PPh21 JSON-first grids: fresh run; natural Angular failed-seed tab reentry (do not force seed); whole-return DOM fallback; Stop; exact native-vs-DOM parity of values/types/formulas/footers/duplicates; saved/reopened parity; seed/refire. Intentional global native ordinals stay as designed (#503/#585). CLI #515 48/48 COMPLETE is not GUI proof.

### R-LOGIN — saved login, Faktur, MPN, checkpoint ([`faktur.md`](contracts/faktur.md), [`mpn.md`](contracts/mpn.md), [`inventory.md`](contracts/inventory.md), [`output.md`](contracts/output.md); #564/#558/#490/#500/#578)

- [ ] **Saved login (#564):** packaged saved-login smoke + manual fallback; credentials/cookies are entered only in the local dialog and are never copied into evidence, logs or reports.
- [ ] **Faktur resume:** interrupted background run automatically reuses verified private CSV pairs for the same authenticated account and search scope; fresh capture when checkpoint proof is unavailable; mismatched scope/manual-login starts fresh; all publication gates preserved.
- [ ] **MPN scoped-only:** year-only scope, no automatic all-years rollback; scoped guard/Stop/drift; first-paginator natural retained-offset recovery or explicitly `NOT-TRIGGERED`; negative payments may keep explicitly null accounting classification ([`mpn.md`](contracts/mpn.md)); the documented refused-dispatch/PARTIAL and receipt-replay behavior is preserved. Prior #490/#500 evidence is historical — record current packaged retest.
- [ ] **Streaming checkpoint (#578):** one large authorized capture; observe the 128 MiB cap and prior output retained on refusal/interrupt; Stop; do not invent an OOM or live speedup claim.

### R-MON — EWS read-only My Task download and monitor continuation (#565/#627; [`kkp-ews.md`](contracts/kkp-ews.md))

- [ ] **Read-only My Task download (#627):** on the packaged build, open the bound EWS case with the merged `/mytask/{uuid}?caseId={id}` link (the old `/mycase/` path is rejected), resolve the case-bound inventory, and perform a read-only Download KKP EWS of the verified workbooks. This is the download/read side and is separate from the W-EWS upload write; decline any upload consent and record zero upload mutations for the download run. Record downloaded file count/hashes and case binding; a failed/repeated download follows the existing retry/PARTIAL download rules.
- [ ] **monitor.xlsx partial→resume continuation (#565):** resubmit the same EWS case URL to continue a PARTIAL run. Existing verified workbooks keep their bytes, file identity and Mark of the Web (`:Zone.Identifier`); a changed or unverified existing workbook blocks continuation. Only missing verified workbooks are added with no-replace moves; the derived `monitor.xlsx` index is then refreshed and reconciled — **do not require monitor.xlsx hash to stay unchanged**, it is expected to gain the new verified rows. Stop/failure during additive publication may leave verified additions beside the previous monitor, and `.previous-monitor.xlsx` backup may remain; retries recheck and reconcile. A previous COMPLETE destination is replaced only through the explicit overwrite consent dialog (folder/file list, snapshot re-check, rollback); a partial download never replaces it. Legacy `.xls` monitor is refused without migration; Stop is truthful.

## 4. CLI live evidence (separate from packaged EXE)

Follow the CLI-first protocol in [`verification.md`](contracts/verification.md): exact `git rev-parse HEAD`, dedicated CLI browser profile, fresh private output outside the repo, owned browser, no concurrent jobs, manual CAPTCHA/MFA, redacted SHA/mode/scope/terminal/fallback. CLI evidence does not close packaged EXE gates.

- [ ] **C-CONC (#565):** on a verified multipage baseline, matched sequential vs `--direct-concurrency 2` then `4`; exact ordered IDs, original-byte digest, totals/metadata/selected records match; stale/missing baseline or failed/malformed batch discards the whole partition tail and uses verified DOM; Stop before the next batch; 32 MiB staged/per-response bounds. Desktop stays default 1 and exposes no advanced option until this passes.
- [ ] **C-RESUME (#581 prerequisite for desktop SPT continuation):** a stopped CLI job plus a desktop-origin private selection resume on matching authorized scope/account/year/basis/exact IDs/mode; cached COMPLETE skipped, incomplete retried, no selection expansion; corrupt/mismatched/pin-incompatible receipts rejected. This unblocks the focused "Continue incomplete SPT" desktop worker/PR. Read-only resume/capture only.

## 5. WRITE gates — only if explicitly authorized for this exact case/batch

Default for every write gate is **NOT-RUN**. Authorization is per exact case/batch for this session only. Pre-dispatch decline/Stop/guard refusal means zero mutation dispatches (`CANCELLED`/`BLOCKED`); post-dispatch uncertainty is conservative `PARTIAL` with the mutation possibly applied — never record zero, never auto-retry.

### W-APG — Audit Program Simpan / Posting KKP ke Coretax ([`audit-program.md`](contracts/audit-program.md); #588/#608/#613/#567 P0)

Prereq: R-APG read-only baseline on the same case, live-load stale-write digest/overlay present, catalog/draft validated; for #613 use only the designated controlled blank case.

- [ ] Confirmation dialog shows case/NPWP/year/papers/positions, drift added/removed/changed, pre-post checklist and local-only note; default **No**. The drift/checklist lines are counts only, never raw values.
- [ ] **Decline once before dispatch** (or stale view / missing digest / post-consent drift / scope guard): verify zero **Simpan mutation dispatch** — read-only `/view` query requests may still appear, but no `AuditProgramApi.save` write is sent; draft preserved, no retry; outcome `CANCELLED` (decline/Stop) or `BLOCKED` (stale/refusal).
- [ ] If explicitly authorized **Yes** on the exact case: the worker re-reads and re-verifies scope/digest after affirmative confirmation, then sends exactly one guarded save dispatch; no retry. A matching reviewed read-back (period, working papers, positions, borrow docs, exact `Taxpayer`/`Tin`, preserved non-overlay fields) is the only `COMPLETE`. Any post-dispatch HTTP/timeout/lost-terminal/exit/cleanup/Stop uncertainty is `PARTIAL`, provenance invalidated, no re-post; reconcile read-only. #613 blank-case Simpan only on the controlled blank case.
- [ ] Evidence: opaque scope alias + private exact-case note, before/after read-back digests/counts, consent shown/declined/accepted, mutation dispatch count (0 pre-dispatch; 1 or known/unknown post-dispatch), terminal, run/artifact. Log #567/#581/#613 and the owning PR.

### W-EWS — KKP EWS upload, per approved file ([`kkp-ews.md`](contracts/kkp-ews.md); #561/#627/#581)

- [ ] #627 merged to `main` (`21f08df7`): the bound case link is `/mytask/{uuid}?caseId={id}`; the shared parser accepts mytask and rejects the old `/mycase/` path. The read-only download side is R-MON; this gate is the upload write only.
- [ ] Read-only `detail-assignment` inventory + preflight first (status/`firstFile`/`finalFile`, `targetRole`, pending rows, mapped `.xlsm` SHA-256/identity/path guards, `TAX_SUPERVISORY` `0_0` where required). The merged live dry-run opened the mytask URL, preflighted 13 files, then declined upload consent → `CANCELLED`, zero upload mutations; the earlier 13/13 `FIRST_UPLOAD` was the old mycase path.
- [ ] Explicit private `upload` consent (verified scope/folder/file list) before the first POST; revalidate pinned paths/bytes before each file; one guarded `upload-assignment` mutation per approved file, no automatic retry, Stop before the next file. Decline/pre-dispatch Stop or definitive first refusal with no confirmed write → `CANCELLED`/`BLOCKED`, zero upload mutations. Any confirmed write followed by refusal/auth failure/Stop/unknown post-dispatch outcome → honest `PARTIAL` with confirmed `verified/total` per-file counts; unknown outcomes caution against re-upload until read-only reconciliation. A successful post-#627 authorized mytask upload + reconciliation remains operator-pending; without this write authorization the upload result stays **NOT-RUN** (the dry-run is decline/zero-mutation evidence, not a successful upload). Log #561/#627/#581.

## 6. End of session and evidence handling

- [ ] Stop all jobs first; close EXE/owned browser/workers; confirm no owned process remains; record final terminals.
- [ ] Redact to an opaque scope alias for anything public; keep actual NPWP/year/name/case/row IDs/tokens/paths only in private notes/custody; never include credentials, cookies, sessions or captures in reports/commits. Compute digests; fill the board; log to owning issues/PRs with exact head/run/attempt/artifact, opaque scope alias, mode (packaged/CLI), terminal, mutation-dispatch counts, and Stop/fallback/consent actually triggered, plus counts/digests and `PARTIAL`/`CANCELLED`/`BLOCKED`/`ERROR`/`NOT-TRIGGERED` as observed. Failure and untriggered paths are valid evidence. Do not promote `PARTIAL`, record an uncertain post-dispatch write as zero, rewrite history, or commit captures/outputs/credentials/private paths. Unauthorized writes stay NOT-RUN; missing evidence stays blocked/not tested.
- [ ] Map results: #567 (C + P0), #581 (gates/sequence), #612/#613/#614/#618 (APG), #565/#627 (EWS monitor/download/upload), #561 (EWS upload), #564 (login), #578 (checkpoint), #490/#500 (Faktur/MPN history).

### Appendix — evidence template

Private operator note (may carry the actual authorized scope and internal report ref; never credentials/cookies):

```
Gate: R-APG / R-MON / W-APG / W-EWS / C-CONC ...
Date/WIB:        Operator private/internal ref:
EXE/CLI:         Commit:        Run/attempt:        Artifact/SHA-256:
Scope (private: NPWP/year/name/case ref; public alias only in reports):
Mode: packaged EXE | CLI source   Terminal: COMPLETE/PARTIAL/ERROR/CANCELLED/BLOCKED
Stop triggered: yes/no (early/late/refused; before/after dispatch)
Fallback: yes/no/NOT-TRIGGERED
Consent: shown/declined/accepted/N-A
Mutation dispatches (writes only; read /view queries excluded):
  Simpan save: 0 | 1 | unknown(post-dispatch PARTIAL)
  EWS upload per file: attempted=  confirmed=  rejected=  uncertain=
Counts/digests/before-after:
Observed result + limitation:
```

Public summary (issues/PRs/logs — opaque alias, no NPWP last-4, no identity/paths/tokens):

```
Scope alias SCOPE-A · <gate> · <terminal> · run/artifact <id> · head <sha>
counts/status/digests only; Stop/fallback/consent/dispatch as actually triggered.
```
