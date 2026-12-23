<a id="diagnostik-lokal-untuk-bugfixing--implementation-plan"></a>
<a id="diagnostik-lokal-untuk-bugfixing-implementation-plan"></a>
# Local diagnostics for bug fixing — Implementation Plan

**Goal:** A PR separate from main b8c0389 adds local logging that helps locate failure sources without recording tax data, secrets, or changing job results.

**Architecture:** One JSONL sink per process/session with a bounded queue. Instrumentation uses an event/field allowlist, not copying stdout/stderr or application objects. GUI, worker, and CLI share stdlib modules; job correlation uses a digest of the job ID, not an NPWP or record ID.

**Tech Stack:** CPython 3.14.8/GIL; stdlib; the existing Windows DirectoryGuard. No dependency/CI/PR18 change, telemetry, browser tracing, or automatic upload.

**Spec:** The contract below is the implementation scope requested by the user; it is not an acceptance claim until the runner gate passes.

<a id="kontrak-dan-batas"></a>
## Contract and limits

- Desktop path: `%LOCALAPPDATA%\SPTDownloader\logs`; CLI uses the same diagnostic workspace on Windows, local state on Linux. `SPT_LOG_ROOT` may point to a dedicated absolute diagnostic directory; it is not used to redirect tax results. No logs are created on import. Relative roots are rejected.

- Level `SPT_LOG_LEVEL=INFO|DEBUG|OFF`; INFO records lifecycle, phases, outcomes/errors; DEBUG adds progress and protocol-refusal details. No unsafe mode or HTTP bodies. OFF does not disable product validation, workbook audit, or checkpoints.

- JSONL schema 1: UTC, severity, fixed event, role, session UUID, job reference digest, sequence, elapsed/duration, fixed phase/status/operation, counters, exit/error codes. Errors contain only allowlisted types and at most eight allowlisted file/function/line frames. No exception message, chain, locals, source line, full path, URL, NPWP/year/WP name, account/password/cookie/token, request/reply payload, PDF name/hash, environment, or raw stdout/stderr.

- Maximum record 4 KiB, queue 256 records; overflow is recorded as a dropped count. I/O runs only on the sink thread. Flush/close waits at most two seconds and does not change business exceptions, exit codes, or protocol.

- One unique file per session/segment, maximum 1 MiB per file and three segments per session. Seven-day retention and a 32-file budget per folder; cleanup applies only to logger-owned names and regular single-hardlink inactive files. Active files are not deleted; if capacity cannot be reclaimed, logging may stop without failing the application. The document states concurrency/storage-damage limits, not a forensic guarantee.

- Phases: startup/setup, authentication, inventory/details, consent, PDF, export/verify/publish/rollback, Stop/forced cleanup, terminal reconciliation, GUI callback/poll. The logger does not set COMPLETE and does not read source data for diagnostics.

- User access: the **Open log folder** button in Settings, without changing locked text. Failure to open logs uses a safe message. CLI normal output and worker protocol stdout are not duplicated to the file.

## Review focus

1. Injection through exception/field/frame must not be stored, even at DEBUG.

2. Disk full/permission/rotation/thread failure must not change the product outcome.

3. GUI/worker must not share a handler or active file; queue and retention stay bounded.

4. Stop/stale IPC/exit mismatch must not become COMPLETE or re-consent.

<a id="eksekusi"></a>
## Execution

- [x] T1: Add synthetic backend contract and integration; publish test-only PR; read RED GitHub runner before source.

- [ ] T3: Independent source + privacy/path/concurrency review; fix blockers; run full Windows/portable/source/frozen/build through the existing workflow.

- [ ] T4: Read exact ID/digest/report artifacts; document how to reproduce the bug and logging limits. PR stays separate and is not merged.

<a id="referensi-desain"></a>
## Design references

Python Logging Cookbook: multi-process file handlers must not share a file without serialization; OWASP Logging Cheat Sheet: allowlist, data minimization, logging failure tests, storage limits. No legal compliance certification or full security audit is claimed.

<a id="bukti-antara-dan-penutupan"></a>
## Interim evidence and closure

T1 test-only `cb170751e4155be9857166daf36656b8d28e6af7` on run `38682575566` proved 40 new contract failures with 748 old tests passing. Integration `f4b37ae39d6c748d7fddaaf0ba1642e3528965a7`, run `38683897790`, exposed nine Windows failures (786 passed) and one portable; root discovery, concurrent mkdir, Windows retention metadata, orphan lease, and Stop before permission were later fixed after that evidence.

Commit `66cf0ad98b538c9a2e554af193a5e5a578359f44`, run `38686052589`, passed 794 Windows tests and all 369 portable tests, but one race test still failed together with a Tk finalizer warning outside the GUI thread. The new self-test fixture had not called `gc.collect()` on the GUI thread like other native fixtures. That cleanup was added without changing all race assertion timeouts; two threads that truly reach mkdir are now also asserted. No protocol, default logger, CI, or test skips were relaxed.

Source/integration privacy review and fixes were done independently. T3/T4 are closed only after the final run and artifacts from the same commit succeed; immutable coordinates and the latest result are recorded in [PR #19](https://github.com/cepeter-job/spt-downloader/pull/19), so the historical evidence in this document is not treated as the result of later commits. Real portal acceptance, PR #18 integration, and merge are not part of this logging work.

