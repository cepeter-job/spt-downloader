<a id="log-diagnostik-untuk-bugfixing"></a>
# Diagnostic logs for bug fixing

[Back to documentation](README.md) · [Symptoms and initial actions](pemecahan-masalah.md)

This log explains the sequence of work and the location of application errors. The log is **not** a copy of captures, a tax audit, proof of SPT completeness, or telemetry. Data stays local; the application does not send logs to external services.

<a id="mengambil-log-yang-relevan"></a>
## Collecting the relevant logs

1. Run the build under investigation, reproduce the problem once, then note the time/stage and the last action without including NPWP or account identifiers in public reports.
2. Open **Pengaturan → Buka folder log**. The default Windows location is `%LOCALAPPDATA%\SPTDownloader\logs`. Do not send the `jobs`, `profile`, JSON checkpoint folders, or tax results together with the logs.
3. Match `job_ref` between the GUI and worker files. `session_id` distinguishes processes; `sequence` and UTC time help order events. `job_ref` is a digest of the job ID, not an NPWP or SPT ID.
4. Include the build commit/artifact, Windows/browser versions, reproduction steps, expected result, and actual result. Review the files before sharing them; activity counts/timing remain private operational information.

Filename: `diag-<gui|worker|cli>-<session UUID>-<segmen>.jsonl`. One line is one JSON object. The `.active` and `.diagnostics.lock` files are used for local coordination, not as bug report contents.

<a id="info-debug-dan-off"></a>
## INFO, DEBUG, and OFF

A new worker opens the sink only after receiving start permission; Stop/EOF before permission does not create the workspace/log folder. The GUI still records process reconciliation.

The default **INFO** records lifecycle, timed phases, consents, terminals validated by the controller, and errors. **DEBUG** adds progress/count and protocol refusals. No level opens access to tax data or secrets.

PowerShell, before opening the executable from the same terminal:

```powershell
$env:SPT_LOG_LEVEL = 'DEBUG'
.\SPTDownloader.exe
```

For the CLI, the same variable applies when running `coretax.py`. Remove the variable after reproduction:

```powershell
Remove-Item Env:SPT_LOG_LEVEL
```

`SPT_LOG_LEVEL=OFF` disables new diagnostics, **not** verification, workbook audit, checkpoints, or security checks. Unknown values fall back to INFO. For an alternative diagnostics location, set `SPT_LOG_ROOT` to a dedicated absolute directory; files go into its `logs` subfolder. Do not choose a folder that contains tax results/profiles. Relative roots or symlinks/junctions/reparse points are rejected. The Linux CLI default uses `~/.local/state/spt-downloader/logs`.

## Rejected detail JSON responses

If a detail capture reports `invalid-json`, look for `json.response_rejected`
in the matching worker or CLI log. The warning includes `failed_endpoint_role`,
`json_response_http_status` (an integer from 100 to 599, when available), and
`json_response_error_category`. `strict_policy` covers duplicate keys and
non-finite numbers. After the outer JSON decodes, `privacy_embedded_json` means
a JSON-like string could not be decoded for inspection. `privacy_nesting` means
inspection reached its depth limit. `privacy_inspection` is the general
inspection failure category and the only one older builds report for that stage.
Other decoder categories are `syntax`, `encoding`, `nesting`, and `decoder_value`.
For PPh Badan, the endpoint role distinguishes the main
form, the `loadcit` route family, reviewed reference data, and TIN lookup.
Unmatched routes use `other`. The event contains no raw response, URL or
exception text.

<a id="akuisisi-halaman-langsung-l4-di-cli"></a>
## L4 direct page acquisition in the CLI

The `corporate.l4_direct_acquisition` event records status, table ordinal,
number of pages/evidence received, total rows if known, and duration on the
opt-in API-first path. This event does not contain request or response
contents, and its status is not proof that the entire SPT was published via
API.

<a id="akuisisi-halaman-langsung-grid-masa-dan-pph-2126-di-cli-dan-desktop"></a>
## Direct page acquisition for the Masa and PPh 21/26 grids in the CLI and Desktop

The `masa.ppn_direct_acquisition`, `masa.unifikasi_direct_acquisition`, and
`pph21.direct_acquisition` events record status (`COMPLETE`/`PARTIAL`), the
fixed gate category `masa_direct_gate`, `masa_direct_role`
(`ppn`/`unifikasi`/`pph21`/`unresolved`), `table_ordinal`, page count (`pages`), `total` if known, and `duration_ms` on the direct Masa/PPh21 path (default for
new CLI `--detail-source json-first` and Desktop GUI `json-first` jobs;
`--masa-api-first` selects the family, `--no-masa-api-first` disables it in the
CLI). Unrecognized endpoints are no longer attributed to the PPN family: the
neutral event `masa.direct_acquisition_refused` is used with
`masa_direct_role=unresolved`. The `masa_direct_gate` gate distinguishes
`endpoint_role`, `family_opt_in`, `record_identity`, `binding`, `document`,
`route_policy`, `locale`, `timezone`, `budget`, and `stale_document`; the
observer gates `masa_observer_gate`/`pph21_observer_gate` forward `budget`,
`locale`, `timezone`, and `stale_document` instead of reporting them as
`grid_structure`. The PPN, Unifikasi and PPh 21/26 bounded `Rows=100` probe refusal uses
the fixed `page_size_probe` gate. Failures releasing table handles are recorded as
`masa.direct_grid_cleanup_failed` without changing the operation result. These
events contain no payload, identity, or error text.

The acquisition events also record `masa_seed_page_size`, `masa_final_page_size`,
and `masa_page_size_probe` (`adopted`, `rejected`, `skipped`, or `stopped`). An
adopted probe changes the final page size to 100, which reduces page count for
grids with more than 10 rows; a rejected probe falls back to the seed page size
and excludes the probe response from captured pages.

<a id="akuisisi-ulang-katalog-l4-di-cli"></a>
## L4 catalog reacquisition in the CLI

The `corporate.l4_catalog_acquisition` event records the number of L4 catalog
GETs not yet observed on the portal (`missing`) and scheduled for retrieval by
the downloader. This count is not the combined total of portal GETs and
downloader GETs, not the number of observed portal requests, and not proof
that requests were sent or their responses succeeded. Proof of each
response's success still comes from private manifests and adapter
verification.

<a id="flag-timing-katalog-cli-yang-dihapus"></a>
## Removed CLI catalog timing flags

The `--diag-l11a-catalog-timing` and `--diag-l4-catalog-timing` flags have been
removed. Invocations or scripts that still include these flags will fail CLI
argument parsing; remove the flags from saved invocations. There is no
replacement timing count. For L4 catalog reacquisition, use the
`corporate.l4_catalog_acquisition` event above.

<a id="kegagalan-akses-resource-runtime"></a>
## Runtime resource access failures

At normal Windows GUI startup, the application sets the process token's
default owner to the user SID before creating logs or the workspace. After
acquiring the instance lock, the application checks the owner of the cache
listed in the worker resource allowlist, the matching Python bytecode, the uv
binary, and the runtime-ready.txt/legacy runtime-ready.tmp markers. Owners
that are already correct are not changed; an owner of BUILTIN Administrators
may be returned to the user SID if the token holds WRITE_OWNER and WRITE_DAC
permissions and the DACL is fully inherited. Directories are only checked,
not have their owner or ACL changed. The runtime.cache_ownership event
records ownership_repaired_count or a sanitized error. No SID, account name,
or private path is logged. Windows receives back the exact same inherited
DACL during file owner replacement so inheritance is not broken; the DACL is
verified after the change. There are no added ACEs, no automatic elevation,
and no privilege activation. Reparse points, hardlinks, other owners, custom
ACLs, or denied permissions stop startup.
If old cache files from an elevated process cannot be checked/repaired from a
normal process, the official executable may be run once explicitly as
administrator with the same user account, then opened without elevation.
This recovery applies only to eligible files. If the workspace or cache
directory is owned by Administrators, elevated startup also refuses that
directory (CacheDirectoryOwnerError). Ask an administrator to inspect the
directory via Properties > Security > Advanced and restore the user account
as owner and verify ACL/inheritance; do not choose replacement of
owner/permissions on subcontainers or child objects and do not reset ACLs in
bulk. Access denial before the owner can be read also requires manual
inspection. If the LocalAppData Known Folder is redirected through a junction
or alias so that handle paths differ, startup deliberately refuses; use a
valid location without an alias or contact the administrator.
Sharing/lock violations (winerror 32/33) when opening handles are retried at
most five times with 50/100/200/400 ms delays. If it remains locked, the
special CacheSharingError message asks the user to close processes using the
cache, not to change ownership. The main workspace, profiles, credentials,
checkpoints, download results, and dependency directories are not recursively
owner-changed. Resource and dependency verification remains mandatory at
Start.


Before the SPT, Detail Faktur, MPN, or KKP worker starts, the
`runtime.resource_access` event indicates failures accessing the
application's built-in files. Recorded fields:

- `runtime_resource`: relative name of the allowed resource, not the full path.
- `runtime_resource_stage`: `source_check`, `source_read`, `destination_mkdir`,
  `destination_check`, `destination_read`, `destination_write`,
  `destination_remove`, or `temporary_cleanup`.
- `runtime_resource_outcome`: `retry` (WARNING) or `failed` (ERROR).
- `runtime_resource_attempt`: attempt 1?5; not recorded for cleanup
  because cleanup is not a resource replacement attempt.
- `error`: sanitized exception type and OS code, without raw messages/paths.

Only `PermissionError` or Windows sharing/lock violations (winerror 32/33)
are retried. Delays are 50, 100, 200, and 400 ms (at most 750 ms per
operation); other errors or failure on the last attempt stop preparation.
Stop is still checked. Files are updated atomically; if cleanup of a
temporary file belonging to an attempt fails, the application tries once
more after 50 ms for transient access conflicts (except on Stop). Files
belonging to other processes are not deleted. If cleanup still fails, inert
temporary files may be left behind; do not delete them while runtime
preparation is active. Match the event with `phase.failed` and
`worker.finished`; a runtime failure is not an API failure.

<a id="isi-yang-dicatat"></a>
## Recorded contents

Schema 1 contains UTC time, level, role, session ID, job reference, sequence, duration, phase, fixed status, limited counters, and exit/OS error code when valid. Python version and frozen status help distinguish environments. The error location consists of application file/function tokens and line numbers, at most eight frames.

New builds also record `build_commit`, `build_run_id`, and `build_run_attempt` from public metadata embedded during packaging and copied to the worker. Metadata is limited in size and schema; invalid files or source without metadata produce `build_commit=unknown`, without guessing from the environment. Match these coordinates with the artifact used. Extra fields are not a guarantee of log file authenticity; provenance is still verified at distribution.

Exception messages, chains, locals, code lines, full paths, URLs, NPWP, taxpayer year/name, accounts, passwords, cookies, tokens, HTTP headers/bodies, form/table values, consent payloads, and PDF names/hashes are **not copied**. Fields and values not on the allowlist are discarded without calling `str()` on unknown objects. There is no browser/network recording or copying of raw stdout/stderr.

`phase.completed` means the function exited normally, **not** proof of a COMPLETE tax result. Use `worker.finished`, which comes from controller reconciliation, together with the result Audit for the data scope. Errors already handled as PARTIAL still have diagnostic events without changing the business status.

Detail Faktur uses the fixed label `faktur_boundary` to distinguish
browser opening, login page, background session, portal menu, search form,
capture, browser closing, and publication. Within the publication phase:
- `pub_copy`: copy and verify the CSV to staging.
- `workbook`: write the XLSX workbook.
- `pub_finalize`: compute the workbook fingerprint and delete the staging CSV for a complete run.
- `pub_replace`: wait for user approval, then install the output and handle recovery.
  This duration includes user wait time, not only I/O.
- `pub_cleanup`: clean up staging.

The parent `publish` covers all phases. Use
`faktur_search_phase` if the failure occurs during search. For browser
failures, `operation.failed` records the main stage, including when closing
the browser produces an additional error. Sanitized labels and source frames
do not contain Playwright messages, form contents, or cookies.

## Kasus Saya case list diagnostics

When a Coretax **Kasus Saya** read ends `PARTIAL`, the worker records one
`my_cases.list_partial` warning. It carries bounded facts only:
`my_cases_selection` (`list`, `audit_program`, or `kkp`),
`my_cases_partial_reason`, the counts `my_cases_total` (portal
`TotalRecords`), `my_cases_admitted`, `my_cases_rows`, `my_cases_pages`, and
the boolean `my_cases_years_incomplete`. The reason is one fixed token:

- `duplicate_row`: a page repeated a case number or aggregate identifier.
- `total_changed`: the portal reported a different `TotalRecords` mid-scan.
- `total_mismatch`: a short page ended before `TotalRecords` was reached and
  the same-filter continuation probe did not verify an empty tail.
- `page_limit`: the scan used every page before `TotalRecords` was reached.
- `years_incomplete`: the per-case processing request list was incomplete.

The event never records NPWP, taxpayer names, case numbers, or row values. A
complete list records nothing, including a short filtered page whose
same-filter continuation probe returned an empty page with the same total.
`my_cases_pages` includes the continuation probe request. The Audit Program
and KKP pickers refuse a partial list, so this event names the stopping branch
instead of only the `PARTIAL` outcome.

<a id="diagnostik-coretax-kkp-generator"></a>
## Coretax KKP Generator diagnostics

`kkp.load_timing` breaks case loading time into fixed `kkp_load_step`
values: `navigation`, `frame`, `open_button`, `delete_grid`, and `network_idle`. These are
browser-side times, not pure backend times.

The KKP API path records `kkp.api_call` per call with
`kkp_api_route` (`case`, `reference`, `period`, `list`, `context`, `create`, `delete`),
`kkp_api_outcome` (`ok`, `rejected`, `http_error`, `malformed`, `token`,
`token_expired`, `origin`, `timeout`, `transport`, `too_large`), `kkp_api_status`,
and duration. `timeout` means the browser timer cancelled the call. If the
final list read before `create` is retried, each attempt is recorded as its
own `list` call. `kkp.api_result` records whether Coretax kept the submitted
owner ID (`preserved`/`replaced`).
The `kkp_existing_inventory` phase records one list read after
confirmation when all rows already exist.
`kkp.inventory_difference` contains only the
stage (`verification`, `result_verification`, or `delete_verification`) and the row count. No
tokens, case URLs, NPWP, names, row codes, or response contents are recorded.

<a id="pembacaan-katalog-kkp"></a>
### KKP catalog reads

The WARNING event `kkp.catalog_read_failed` indicates a catalog that could not
be read or was rejected. `kkp_catalog_source` is `bundled` (built-in EXE
resource) or `local` (catalog from a Coretax update on the local profile).
`kkp_catalog_read_reason` distinguishes:

| Value | Meaning |
| --- | --- |
| `missing` | Built-in catalog resource not found. |
| `unreadable` | Read access failed, for example file permissions or a locked file. |
| `oversized` | Catalog size exceeds the 1 MiB limit. |
| `schema` | Document structure or catalog version not supported. |
| `invalid_json` | JSON/encoding unreadable or structure depth cannot be processed. |
| `invalid_entries` | JSON is readable, but the list does not meet the SPT type, worksheet, or tax object contract. |

A local catalog that does not yet exist on a new profile is normal and does
not produce a warning. Catalogs that fail to read are ignored when loading
choices; valid catalogs from other sources are still used. If choices remain
empty, use the catalog update from Coretax or direct selection during preview.
The event records only fixed categories, without paths, catalog contents, or
exception details. This differs from runtime preparation failures before the
worker starts.

<a id="tekanan-memori-dan-lifecycle-kkp"></a>
### KKP memory pressure and lifecycle

On Windows, KKP host sampling is opt-in for benchmarks:
run the EXE from PowerShell with `$env:SPT_DIAG_KKP_RUNTIME='1'` before
opening the application (disabled by default; close the old application
first). The worker takes samples every two seconds (at most 1.800 samples)
during catalog update, inventory read, write, and delete. Renderer gaps from
existing API timing are still recorded without this flag. Sampling runs on
the diagnostics thread, without additional subprocesses or Coretax calls.
`kkp.runtime_sample` records the fixed action `kkp_action`, total/free RAM,
commit limit/available (bytes), host CPU (%), Page Reads/sec and Pages
Input/sec, and the count and total working set/private bytes of the worker's
child Chromium processes. Working set is a per-process sum, so shared pages
may be counted more than once. Process names are used only locally for
classification; no PID, command line, path, payload, or tax data appears in
the log. Unavailable counters are omitted; an unreadable tree is not zero.
Intervals may be longer when the host is busy.

`kkp_renderer_gap_ms` is API evaluation minus resource duration (minimum
zero), only when resource timing matches. `kkp_renderer_stall` marks a gap of
at least 2 seconds and at least 75% of the evaluation. This indicates browser
overhead, not proof of a RAM, thread, IPC, or server-time cause. It triggers no
retry, no API mode change, and no result change.

After context/Playwright closure, `kkp.runtime_cleanup` compares the
identities of processes that were observed (at most 256) with the final child
tree. `clear_observed` means no observed process is still alive; `remaining`
means some processes are still alive; `unavailable` means observation was
incomplete. This is not global proof that no orphans exist.
Use `worker.finished` from the GUI (after the worker exits and the Job Object
is closed) to complete the check. If the probe is slow/unavailable, the
cleanup wait is bounded to three seconds and the
`kkp.runtime_probe_unavailable` event does not change the KKP result or Stop.
No process is terminated by the probe.

<a id="profiling-bersama-inventory-kkp"></a>
### Profiling alongside KKP inventory

The `kkp.profile` event measures the fixed steps `guard_before`,
`guard_after`, `json_decode`, `list_parse`, and `fingerprint`.
`kkp_api_route` distinguishes allowed routes; `duration_ms` is the duration
of each step, and `count` on parse/fingerprint is the number of rows (not
identities). The fingerprint is aggregated once per deletion list, not one
event per row. Before/after API guards still run; guard events are also
recorded when a guard refuses. `json_decode` is the JSON.parse time of the
response inside the iframe, part of the `kkp.api_call` duration, not an
addition outside the API. `fingerprint` is part of `list_parse`, not an
addition. Do not sum steps that overlap. `kkp.api_call` measures iframe
evaluation including transport, decoding, and cross-browser serialization;
it is not pure server time. Profile events contain no payload, fingerprint,
token, or ID. To separate browser latency from Coretax, successful guard
events also record `kkp_guard_route_ms` (Stop and route check),
`kkp_guard_frame_ms` (detached and frame URL check),
`kkp_guard_rpc_ms` (ElementHandle.evaluate round-trip),
`kkp_guard_renderer_ms` (execution of binding checks in the renderer), and
`kkp_guard_residual_ms` (RPC minus renderer, minimum zero). A refusing guard
still records the overall duration; guard details are available only on
successful results. There are no additional RPCs.

The `kkp.api_call` event records `kkp_eval_ms` (Frame.evaluate round-trip),
`kkp_script_ms` (script time inside the iframe), `kkp_fetch_headers_ms`
(up to response headers), `kkp_fetch_body_ms` (response.text),
`kkp_fetch_ms` (fetch and body until complete/failed), and
`kkp_eval_residual_ms` (eval minus script, minimum zero).
Fields unavailable when the token is rejected, on timeout, or on a failed
response are not faked as zero. Browser durations are elapsed time, not pure
CPU. Residual includes scheduling, Playwright/CDP communication,
serialization, and data transfer; it is not a pure IPC latency measurement.
Fetch includes network, server, and browser; it is not pure server time. Do
not sum nested durations. All numeric fields are bounded; no new URLs,
bodies, IDs, or tokens.

Additional observations on the `kkp.api_call` event:
`kkp_visibility_start/end` and `kkp_focus_start/end` record document status at
script start/end (not the OS window minimized state). `kkp_response_chars` is
the number of code units of text read, not network bytes.
`kkp_resource_state` records whether one Resource Timing entry matching the
internal URL, fetch initiator, and time range was found. Only one complete
candidate produces `kkp_resource_duration_ms`, `kkp_resource_ttfb_ms`
(requestStart to responseStart), `kkp_resource_body_ms` (responseStart to
responseEnd), `kkp_body_await_residual_ms` (responseEnd until response.text
completes), `kkp_resource_encoded_bytes`, and
`kkp_resource_decoded_bytes`. Missing, incomplete, or ambiguous entries
produce no fake numbers. Correlation by URL/time is a hint, not a proven
unique request ID; do not infer pure server/IPC latency from these metrics.
There are no active probes, requests, body reads, or additional RPCs. URLs,
bodies, headers, and tokens are not recorded. Resource Timing does not change
API results or safety decisions.

Combined RPC is active by default only for case/list/reference/period.
The worker environment accepts exactly the overrides 0 (legacy/rollback) or 1
(combined); they are not passed to bootstrap. Context/create/delete are always
legacy. The `kkp.api_call` event contains `kkp_rpc_mode`
(legacy/combined_read); combined_read mode includes the renderer guard inside
evaluate, not two separate guard events. Before/after guards and Stop remain
mandatory; the result is refused if the route, original iframe, or document
changes. There is no automatic fallback to legacy.
Pre-dispatch list retries already allowed are at most one for timeout or
transport error (one shared budget per eligible read, not per job). The
nominal request time limit is 30 seconds per attempt, so two attempts can
reach 60 seconds, excluding guard time and other overhead. Two
`kkp.api_call` events indicate the original attempt and the retry. A
`malformed` response is deliberately not retried. Retry also does not apply to
the initial list, post-dispatch verification, token/refusal, HTTP error, or
write requests.
For a read-only comparison, close the application then run the EXE from
PowerShell with `$env:SPT_KKP_COMBINED_READ_RPC = "0"` for legacy, or `"1"`
for combined. Open the catalog or deletion preview and cancel before write
confirmation. Check the mode, preview results, API count, latency, and the
absence of writes. Remove the env flag before rerunning the application to
use the combined default.

Combined write becomes the default for context/update, create, and delete
that the KKP flow has allowed. `SPT_KKP_COMBINED_WRITE_RPC=0` selects legacy
as an explicit rollback; `1` or no flag selects combined. Only the exact
values 0/1 are passed to the worker, not to bootstrap. Other values use the
default. Read and write can be rolled back separately. The flag is not
consent to write.
`kkp_rpc_mode=combined_write` identifies combined API results. The original
ElementHandle and document identity are checked before the request, at the
actual fetch boundary, and after the response. At most one fetch per RPC; no
write retry or fallback. A binding refusal proven to happen before fetch is
not considered a new dispatch; RPC loss or change after dispatch is still
treated as an uncertain result. Creation/deletion markers stay conservative
on Stop and are not removed if an earlier attempt already existed. Context
initialization still follows the old contract and must be rechecked before
create.

Stop is checked in Python before and after synchronous RPC.
A Stop arriving while an RPC is running cannot recall a fetch already sent;
do not interpret Stop as rollback. All consent, case/inventory checks before
write, and post-write reconciliation still apply. Synthetic tests alone do
not establish a live write contract. Before enabling the pilot on Coretax,
the operator must authorize a separate small batch and check the results. To
roll back, close the application, remove the flag, then reopen; first check
uncertain rows through a new preview.

Profile events remain INFO for live acceptance; check sequence and dropped
on every session because the log queue is bounded. For generate consent,
count is the number of approved plan rows (including `Sudah ada` rows), not the
number of creates; a refusal records 0.


<a id="diagnostik-pemeriksaan-pembaruan"></a>
## Update check diagnostics

`update.check` records the check status of the Cloudflare Worker **public
manifest** in the **GUI** log when the automatic check runs at startup or on
its daily schedule. The `update_check_trigger` field is `automatic` for new
events; the schema still accepts legacy `manual` rows in old logs. The
`update_check_result` field is limited to the following categories:

- `started`: local build identity is available and the asynchronous check
  job was scheduled; it does not yet mean the network succeeded.
- `up_to_date`: a valid response does not announce a build newer than the
  installed one.
- `update_available`: a valid manifest announces a newer run ID; it is not a
  guarantee of signature, review, or install eligibility.
- `unavailable`: network, HTTP, schema/manifest, or invocation failed; no
  exception text or address is recorded.
- `invalid_build`: installed build metadata could not be verified, so the
  application does **not** contact the Worker.
- `deferred_active`: the check is postponed while an SPT task is active;
  only one event for the automatic retry series per job.
- `already_pending`: a new request is ignored because a previous check has
  not finished.
- `notice_deferred`: the response contains a new manifest, but the
  notification dialog waits for the job/interaction/Pengaturan to finish; the
  event is not repeated on every dialog poll.

For results coming from the network, `duration_ms` measures the duration of
the check call on a background thread, **not** including Qt scheduling,
dialog delay, or browser navigation. Events that only check UI status have no
duration. Even if `update_available` is recorded, the application does **not
automatically download or install** the executable. The log contains no
Worker/OneDrive URLs, raw responses/manifests, announced update commit or run
IDs, tokens, tax data, or error messages. Installed build metadata already
allowed by the log schema remains available on the common envelope.
`SPT_LOG_LEVEL=OFF` disables this event, and the absence of the event in old
logs does not prove the update check did not run.

<a id="diagnostik-sumber-mpn"></a>
## MPN source diagnostics

`mpn.source_rejected` stores the first source refusal with the fixed stage
`mpn_source_stage`. For the `ownership` stage, new builds also record
`mpn_ownership_reason` from the first failed check:

- `navigation`: commit, Document identity, or attempt ownership of the
  capture was not yet proven or changed.
- `frame`: the request frame differs from the main frame at check time.
- `method`: the request method is not GET.
- `page_route`: the current page differs from the bound ledger route.
- `request_url`: the request URL differs from the URL held at admission.
- `resource_kind`: the resource type differs from the type at admission.

The initial categories follow the existing check order before response/body
reads. Rechecks after RPC, including body reads, may refuse ownership changes
that happen during the read; those bytes are not accepted as source evidence.
The compared values are not recorded. Refusals at other stages do not receive
an ownership category. A later fatal refusal still stops the capture even
though the first event was already recorded. Old logs that mention only
`ownership` do not yet prove a specific predicate; this diagnostic alone does
not prove the live issue is resolved. Accounting session setup precedes
capture and contributes no source evidence; final status still requires MPN
inventory, details, drain, and publication.

<a id="tahap-penolakan-corporate-json--mpn-143"></a>
<a id="tahap-penolakan-corporate-json-mpn-143"></a>
### Corporate JSON / MPN refusal stages (#143)

On builds after the #143 observability fix, `corporate.observe_unavailable`
marks Corporate observer eligibility failure before full DOM fallback with a
limited `corporate_observer_stage`: `build`, `tabs`, `tab`,
`panel`, `form`, `l3`, `l11a`, `l1d`, `l8`, `l7`,
`l11c`, `grid`, `induk`. `form_ordinal` is only an observed nonnegative tab
index, not a form name/contents. There is no event when native Corporate is
verified. Every refusal also carries `corporate_refusal_reason` from a fixed
enum: `build_unfamiliar`, `tabs_missing`, `tab_unrecognized`,
`tab_duplicate`, `panel_unavailable`, `form_unavailable`, `grid_unavailable`,
`induk_order`, `lifetime_unavailable`, `binding_unavailable`,
`projection_unavailable`, `grid_structure`, `grid_pagination`,
`incomplete_coverage`, `observation_error`, plus the L8 sub-guards
`l8_digest`, `l8_providers`, `l8_structure`, `l8_grid_structure`,
`l8_metadata`, and `l8_component_lifetime`, `l8_history_missing`,
`l8_state_shape`, `l8_not_clear`, `l8_no_root`, `l8_dependent`. A refusal
without an explicit reason uses the stage-derived class, so no Corporate gate
falls into an unnamed DOM fallback. Specifically
`corporate_observer_stage=build` with
`corporate_refusal_reason=build_unfamiliar` also records
`build.unfamiliar_build` (`build_source=corporate`, fixed enum only, no
digest/URL/bytes). Specifically for `corporate_observer_stage=l3`, the
sub-observer records `corporate_l3_reason` from fixed categories that separate
pins/build, MAIN source hash (`main_digest`), VENDOR source hash
(`vendor_digest`), L3 table count (`table_count`), initial/final component
lifetime, script source, form/grid structure, owner chain, table
title/metadata, paginator, request shape, footer, offset, and reference
catalog. For example `table_structure`, `reference_request`, and
`grid_or_footer_missing`. Category values take no strings, IDs, hashes/URLs,
or contents from the browser. A missing field is not proof of a successful
stage. A refusal still returns `None` and chooses whole-record fallback to
DOM; source, identity, and restriction verification remain mandatory.

<a id="penolakan-informasional-endpoint-prefill-corporate"></a>
### Informational refusal of the Corporate prefill endpoint

An optional prefill endpoint that answers 400 (for example `getinfotin` with
`IsSuccessful=false`) is not a capture failure and does not change JSON
eligibility, but the adapter already marked its event `informational_failure`
and previously there was no reader. Now the `WARNING`-level
`corporate.informational_failure` records two fixed enums:
`informational_endpoint` (`getinfotin`, `other`) and `informational_status`
(`http_400`). No URL, status text, sequence number, value, or record identity
is included; unrecognized endpoints fall to `other`, not free strings. The
event is published only for events actually marked by the adapter -- an
ordinary 400 status is not enough. This note does not change the JSON adoption
result.

<a id="waktu-tahap-observer-corporate"></a>
### Corporate observer stage timing

`corporate.observe_timing` records time per observer stage segment
(`corporate_observer_stage` + `duration_ms` + `form_ordinal`), without values,
URLs, digests, or page status. Records are published idempotently on both
success and refusal paths (the running segment is closed first), so
performance tracking (#208) still provides data on failed live runs. This note
does not change the JSON adoption result.

<a id="gate-bukti-l7-raw-negative-corporate"></a>
### Corporate L7 raw-negative evidence gate

`corporate.l7_negative_gate` records `corporate_l7_negative_gate` — the fixed
category `protocol`, `pins`, `enabled`, `structure_start`, `environment`,
`builds`, `table`, `route`, `enabled_end`, `structure_end`, or `lifetime` —
whenever the optional L7 `raw_negative_projection` evidence is unavailable.
This event is named only on refusal; complete evidence records nothing. No
URL, digest, route, identity, or value is recorded, and the availability of
optional evidence still does not change the v1 non-negative path.

`corporate.l7_capture_gate` names the custody layer under the
`structure_start` gate: fixed categories `component`, `component_end`,
`history`, `flagged`,
`handle_form`/`handle_grid`/`handle_table`/`handle_tab`/`handle_panel`,
`state_malformed`, `incomplete`, plus `js_*` for L7 child history script
reasons (`budget`, `chain`, `enabled`, `roles`, `shape`, `document`, `removed`,
`depth`, `visibility`, `identity`, `boundary`, `unknown`, `initial`,
`detached`, and `chain_owner_1..4`, `chain_form_1..4`,
`chain_prefix_ui|p|rsh|rshshr|other_1..4` for failed chain roles). The `js_*`
reasons come from page scripts and are only mapped to enums; free text, nodes,
attributes, and values are never recorded. This event does not change the JSON
adoption result.

`corporate.l7_history_arm` records the prerequisites for installing the L7
history script when the View is checked: `clear` (no corporate root/host in
the document), `occupied` (a corporate root/host already exists), `document`
(the retained document is not the active document), or `unsupported`. This
event contains no elements, attributes, URLs, or values, and does not change
admission.

<a id="gate-detail-l10-c-corporate"></a>
### Corporate L10-C detail gate

`corporate.l10c_detail_gate` records `corporate_l10c_detail_gate` — the fixed
category naming the first check that refuses the native L10-C detail
projection: `history_capture_api`, `history_source_controls`,
`history_grid_structure`, `history_lifetime`, `reference_catalogs`,
`build_pins`, `build_digests`, `environment`, `table_metadata`, and
`references_or_lifetime`. Handle handling failures are named
`history_bind_<phase>_<reason>` (`lifetime_or_history`, `handle_form`,
`handle_grid`, `handle_table`, `handle_tab`, `handle_panel`, `unknown`).
History script state failures are named
`history_bind_<phase>_state_<phase>_<reason>` (`eval`, `malformed`,
`unavailable`, `incomplete`); when `state.available` becomes false, the
history script's `stop()` reason is also named as `..._unavailable_<why>`,
with `why` one of `budget`, `ancestors`, `target_disconnected`,
`owner_chain`, `controls` (or `controls_years`, `controls_tins`,
`controls_radios`, `controls_business` for header controls that fail one by
one; `controls_business` includes the counted number of shell inputs, e.g.
`controls_business_5`), `radio_inputs`, `current_controls`, or `enabled`.
Inputs inside `ui-grid-offline` (offline search box, row inputs, paginator)
are not counted as shell controls; inputs added directly to the grid root
are still counted and still refuse binding.

The `why` reasons come from the `_L10C_HISTORY` script in
`coretax_json_capture.py` and are only mapped to enums; free text, nodes,
attributes, and DOM values are never recorded. This gate does not relax the
native JSON admission rules: a refusal still chooses DOM fallback and does
not change the workbook result.

<a id="gate-kontrol-induk-corporate"></a>
### Corporate Induk control gate

`corporate.induk_control_gate` records `corporate_induk_control_gate` — the
fixed category for the result of Induk projection capability checks. Unlike
gates that record only the first refusal, several events can appear for one
record because control groups are checked independently.

| Group | Fixed reason | Meaning |
| --- | --- | --- |
| Basic prerequisites | `base_pins`, `base_structure`, `base_lifetime`, `base_loaded_providers`, `base_provider_digests`, `base_environment` | Submitted v2 evidence is unavailable: pins, structure, lifetime, loaded provider scripts, digests, or environment do not qualify. |
| v3 structure | `inactive_structure`, `inactive_lifetime` | Additional v3 control evidence was refused; the v2 descriptor is retained. |
| Provider tuple | `reviewed_tuple` | The pin tuple does not match the reviewed tuple; the v3 descriptor is retained. |
| C2/C3/E16 | `dependent_admitted` | Structure prerequisites for the v8 dependent group are met; original value binding still has to be validated. |
| D11: wrapper | `rate_wrapper_count`, `rate_wrapper_owner`, `rate_wrapper_name`, `rate_wrapper_visibility` | The number, ownership, name, or visibility of TaxRate wrappers does not qualify. |
| D11: dropdown | `rate_dropdown_count`, `rate_dropdown_owner`, `rate_structure_unknown` | Dropdown count, dropdown ownership, or structure check result does not qualify. |
| D11: additional evidence | `rate_lifetime`, `rate_provider_receipt`, `rate_admitted` | Provider lifetime or receipt is unavailable/does not match, or D11 structure and receipt evidence was admitted. |
| D7/D9 | `fiscal_structure`, `fiscal_lifetime`, `fiscal_admitted` | Structure/lifetime refusal or admission of the fiscal group evidence. |
| F18 and replacement | `amendment_structure`, `amendment_lifetime`, `amendment_admitted` | Structure/lifetime refusal or admission of the amendment group evidence, including the requirement that replacement controls be absent. |
| Final check | `final_lifetime` | Final lifetime was not proven; the entire v8 descriptor is refused and v3 is retained. |

On the v9 descriptor, D11 uses the direct `p-dropdown` with reviewed ID/name
and option bindings, not the `ui-dropdown` wrapper.
`rate_option_binding` marks mismatched option attributes.
`amendment_amount_count`, `amendment_amount_owner`, and
`amendment_amount_disabled` separate F18 amount control refusals.
`amendment_replacement_absent`, `amendment_replacement_visible`, and
`amendment_replacement_unknown` distinguish checkbox evidence that is absent,
visible/disabled, or unproven. If the checkbox is unproven, both F18 amounts
can still be admitted independently.

D11 still requires a form-owned dropdown, a provider receipt, and passive
catalog binding to original codes. A D11 refusal does not automatically refuse
C2/C3/E16, D7/D9, or amendment controls. Each group still requires structure
evidence and valid original operand validation. `*_admitted` events only mark
evidence admission at the observer stage, not proof that values were mapped or
that the workbook is COMPLETE; final lifetime checks and source contracts
still apply. Check the final descriptor
`corporate-induk-submitted-controls-v9` (or v8 on old checkpoints) and the
Induk slot disposition in Audit to assess the export result.
This event records no identities, business values, raw DOM text/attributes,
URLs, or digests; it does not request new catalogs, read caches, or relax
admission rules. Historical PARTIAL status and JSON evidence are retained.

`native.paginator_timing` (Stage 0b for #161/#208) records *per-call
aggregates* of the existing native paginator, not one event per page.
The `native_paginator_step` field is limited to `reset_probe`,
`reset_click`, `reset_marker_wait`, `reset_overlay_wait`,
`advance_probe`, `advance_click`, `advance_marker_wait`,
`advance_overlay_wait`, `other`, and `total`. Probes read only the status and
paginator marker text from the same *p-table*, not business table contents.
Probe and click are each one browser evaluation with ownership recheck;
ambiguous/changed buttons and markers are still refused. Both reduce separate
locator calls per page without changing Next/Previous actions,
source/request, rows-per-page choices, or page limits. `duration_ms` is the
actual time at the Playwright boundary; `count` is the number of operations
for that stage. `total` contains one call, while `other` is a nonnegative
residual including host checks and handle disposal, **not automatically
network time**. On the new path, `*_probe` isolates the marker + native
control inspection time that previously fell under `other`; `*_click`
includes revalidation and the click call. `*_overlay_wait` waits for the
global loading overlay without the 180 ms stabilization delay after a
paginator marker change is observed; `*_marker_wait` uses checks every
100 ms. Backend latency must not be inferred directly from either. Stages
that do not run produce no event (except `other`/`total`). All stages are
still recorded on refusal, Stop, or exception as long as initial ownership
was acquired, without changing actions or deadlines. This event is used
together with the `corporate.observe_timing(l3)` sequence; because the
paginator is also used by other observers, do not attribute all
`native.paginator_timing` events to L3 without a matching timing-series
context. No row values, labels, requests, responses, query parameters, URLs,
identities, or file paths are recorded.

This stage does not yet separate request/response chronology or prove the
native page-size choice. Live acceptance requires a run matching the tested
build and scope plus separate source/parity/PDF validation.

<a id="rincian-penantian-first-yang-sudah-ada-161"></a>
### Existing First wait breakdown (#161)

Starting with builds that include this change, the
`table.first_page_timing` event appears automatically for large tables
(`max_page_size >= 250`) while worker diagnostics are active, **without new
flags/browser calls**. Each of the four existing stages is recorded at most
once on its path: `pilot_label_lookup` (one owner-bound evaluation that reads
the page-size label text without creating a second handle, and returns the
renderer duration for transport residual separation),
`pilot_label_text` (local `.strip()` normalization of that text, **not** an
additional Playwright RPC),
`first_overlay_wait` (the existing global hidden wait, timeout
`TABLE_OVERLAY_TIMEOUT_MS` 120.000 ms for table readiness; non-table callers
still use `TABLE_OVERLAY_LEGACY_TIMEOUT_MS` 45.000 ms), and
`first_settle_wait` (the existing 180 ms Playwright delay, only if the first
wait succeeds and `settle` is active; the First path still uses the default
`settle=True`). Each event has
`table_first_page_outcome=returned|raised`, `duration_ms`,
`table_rpc_thread_cpu_ms`, and form/table ordinals. The
`first_overlay_wait` time is Python host time, **not** the actual duration of
the target overlay or network time.

The `table_first_page_finished_requests` count shows only how many
request-objects were observed *finished* during the original First wait.
`table_first_page_last_finish_ms` is the local elapsed time from wait start
to the last finish event, only if any finished. The request-object callbacks
come from the **existing** observer and do not record URLs, headers,
responses, table contents, source code, or IDs. That lifecycle is
**unbound**: a finished request does not prove the target overlay/tab is
ready, and does not isolate backend, Chromium, Node, network, or timeout
causes. If callbacks are incomplete/dropped, evidence remains incomplete,
not 0 network activity.

This separation does not replace the global locator already used by
`wait_idle(page)`. Other overlays in the same tab may affect the wait, but
the overlay identity **remains unknown** without additional DOM reads (not
allowed in this diagnostics PR). On timeout, the settle stage **must not**
appear. On Stop or error, the original exception is still propagated; there
is no retry, no other polling, no 180-second deadline change, no additional
clicks, and no promotion of PARTIAL to COMPLETE. The event scope is only the
wait after the First click; not all `wait_idle` in the application.
`table.reset_timing:first_idle` remains an inclusive duration; do not sum it
with the two new child stages. Live acceptance testing must prove build
identity, complete events, and unchanged Playwright call counts, not assume
a root cause from a single run.

<a id="pembagian-waktu-reset-tabel-dom-besar-161"></a>
### Large DOM table reset time split (#161)

`table.reset_timing` is published only for tables with
`max_page_size >= 250` (the L3-B large path). The next optimization adds one
Previous-existence check limited to the initial owner, without reading
business table data. `table_reset_step` is a fixed category:

- `size_action`: one **existing** page-size selection call, including
  waiting for idle if the size changes; `count=1` means a call, not the
  number of changes or requests.
- `pilot_guard`: the **existing** page-size revalidation after
  `size_action` (including the original locator/label). `count=1` means
  verification was called, not that it succeeded or the size changed.
- `first_lookup`: only the existing First button lookup.
  `count=1` means the control was found, not clicked.
- `first_click`: only the existing First validation and click.
  `count=1` means the click was successfully submitted, not that the
  response finished.
- `first_idle`: the **original** global loading overlay wait and 180 ms
  settle, after the First click. `count=1` means the wait ran even if it
  timed out; it does not claim the overlay belongs to this table.
- `first_navigation`: the inclusive interval of lookup, click if available,
  and its original `wait_idle`; `count=0/1` is the number of First clicks
  successfully submitted. **Do not sum** this stage with child stages.
- `previous_stop_check`, `previous_lookup`, `previous_state`,
  `previous_click`, `previous_idle`, `previous_verify`, and
  `previous_limit_lookup`: aggregate durations of each **existing**
  operation type in the Previous loop. `count` is the number of stage
  calls/attempts, **not** the number of responses or successful clicks.
  All stages are published only once per large table, including on
  exception/Stop; stages not reached are not published.
  The large-table path uses **one** JavaScript `evaluate_handle` on the
  initial paginator owner with the same enabled Previous selector.
  `as_element()` returns the original button if present, or `None`; there
  is no separate probe stage before handle lookup. Temporary handles are
  always released, including on Stop/error/button-not-found. A found button
  must still pass action and original-owner validation immediately before
  clicking; there is no global re-search or speculative click. If the owner
  detaches or Previous disappears before the click, the exception is handled
  by `capture_panel`: the table is **not added** to results, the error is
  sanitized as `capture_failed`, and the record/job is non-COMPLETE. This is
  not a table PARTIAL with earlier rows retained. Ordinary pagination failure
  after the initial snapshot still returns `complete=False` with the valid
  pages already verified. `previous_lookup` now measures only one
  `evaluate_handle`. `previous_limit_lookup` is still checked independently
  after the loop (including at the page limit), but one owner-bound boolean
  `evaluate` creates no handle that would not be clicked. Small tables still
  use the old path. The same transport can still be slow; live timing has
  not been re-verified on this implementation. Source, Stop, rewind, the
  180-second limit, and PARTIAL results remain safe. The successful Previous
  click count remains in `previous_rewind.count`.
- `previous_rewind`: the entire Previous loop, state verification,
  `wait_idle`, and existing limit checks. `count` is the number of Previous
  clicks successfully submitted, **not** proof of server responses or total
  pages; the event is still recorded on Stop/exception.
- `total_pre_read`: total preparation time before starting to read the
  first page of cells (`TABLE_JS`). It excludes the first snapshot cost,
  already recorded as `table.page_timing:initial`.

All records carry only `form_ordinal`, `table_ordinal`, `duration_ms`, and
`count` that passed the sanitizer. No paginator labels, row
contents/identities, URLs, requests, or document names. Durations come from
the host/Playwright boundary and do not by themselves prove network time.
Per-stage events must not simply be summed with `total_pre_read`, because
the total includes all stages. Event spread is limited to large-table
candidates to prevent log spam for small tables.

<a id="probe-rpc-browserrenderer-opsional-untuk-l3-b-161"></a>
### Optional browser/renderer RPC probe for L3-B (#161)

This measurement **does not run by default**. On explicitly authorized
diagnostic runs, set the process environment
`SPT_DIAG_DOM_RPC_PROBE=1` together with diagnostic logging on the **GUI
process before the worker is started**. Only the exact value `1` is passed
through the worker allowlist; this flag is not passed to bootstrap/uv, and
is not available on already-running jobs. **Every worker run** is labeled
`table_rpc_probe_enabled=true/false` on `session.started`,
`operation.started`, `operation.finished`, and `session.closed`, based on
the worker flag when the session started. `true` means investigation mode
was allowed, **not** proof the probe actually ran: budget guards may skip
both, so there is no `table.browser_rpc_probe` event. Separate all runs
labeled `true` from baseline runs, including in COMPLETE/PARTIAL analysis,
execution time, and row comparisons. **If the `table_rpc_probe_enabled`
field is missing on run-boundary events, its status is UNKNOWN, not
`false`.** The logger can lose events when the queue is full, records
exceed 4096 bytes, or logging fails. Runs with missing/incomplete markers
**must not** be treated as probe-free baselines or included in performance
or completeness comparisons. The absence of a `table.browser_rpc_probe`
event is also not proof the probe was disabled. This marker is only worker
log metadata and is not added to `run.json`/workbook.

On tables with `max_page_size >= 250`, the read-only function attempts at
most two additional RPCs against the **initial paginator owner**: one just
before the first `previous_lookup` and one before the final
`previous_limit_lookup`. The first probe is **skipped** if the remaining
original budget is less than **120 seconds**; the pre-limit probe is skipped
if less than **150 seconds**. Both thresholds exceed the longest observed
Previous call of **108,80 seconds**, with a larger reserve in the final
stage. This observation is only one sample and not a maximum browser
latency; the 150-second guard **often skips the final-stage probe on slow
runs**, so diagnostic results may be empty. Record these skips in the run
report. Skipped stages produce no event. If the Previous loop has many
clicks, no per-click probe is done.

The `table.browser_rpc_probe` event carries only:
`table_rpc_stage` (fixed category `before_previous_lookup` or
`before_previous_limit_lookup`), `table_rpc_state`
(`present`/`absent`/`detached`/`unavailable`/`error`),
`form_ordinal`, `table_ordinal`, `duration_ms` (host time in Python),
`table_rpc_renderer_ms` (`performance.now()` selector duration **inside JS
execution**), and
`table_rpc_residual_ms=max(0, duration_ms-renderer_ms)`. The last two fields
are not published if the response is invalid/an error occurs. All fields go
through the diagnostic allowlist. No HTML text, selector results, labels,
rows, SPT values, URLs, headers, bodies, or identities.

**Interpretation:** residual is not a pure browser queue measurement; it
also includes the Playwright driver, serialization, IPC/transport,
scheduling, and clock rounding. The probe itself is a separate operation
from the original `query_selector`; its result is **not the JS execution
duration of the original `query_selector`**. Correlate it with
`table.reset_timing` to look for signs of stalls outside selector
execution, not to state a root cause. Opt-in mode adds up to two calls that
can consume capture time and change page counts or PARTIAL status. The
initial 120/150 second limits are **not RPC timeouts**: a synchronous
`evaluate` already running cannot be interrupted when the browser/transport
is stuck. Probe runs must not be used as a benchmark for performance
improvement or as COMPLETE proof. Click decisions still follow the original
path, but budget consumption can change the table's final result. Capture,
Stop, source proof, the 180-second limit, and publication verification are
not given new authority by the probe. Probe errors are sanitized as WARNING;
only probe exceptions are held.

<a id="waktu-rpc-playwright-asli-tanpa-browser-call-tambahan-161"></a>
### Existing Playwright RPC timing without additional browser calls (#161)

This passive measurement is **different** from
`SPT_DIAG_DOM_RPC_PROBE=1`, which sends additional browser probes. With a
normal diagnostic session and `max_page_size >= 250`, the
`table.existing_rpc_timing` event measures Playwright calls **already
required by scraping**: `pilot_label_lookup` (page-size label after
selection), `previous_lookup`, `previous_limit_lookup`,
`initial_snapshot`, `cursor_init`, `cursor_advance`, `cursor_poll`,
`cursor_snapshot`, and `cursor_turn`. Specifically for the L3-B 500-row
candidate table, `cursor_turn` combines the Next click, state-change check,
and owner-bound snapshot into one RPC if the page is ready within a maximum
850 ms renderer slice. If the state has not changed, polling and the old
snapshot still apply; the pending snapshot returns to Python for Stop
checks. This reduces the number of round-trips on the fast path, **not** the
cost per held round-trip. For combined-path page timing, `table_click_ms`
covers the entire `cursor_turn` RPC (including the snapshot if it succeeds
in that call), while `table_dom_ms` can approach zero. Compare the wall-clock
duration of `cursor_turn`, not the two fields separately. No real throughput
improvement is claimed without an equivalent live A/B.

<a id="bukti-stop-pada-rpc-dom-406"></a>
### Stop evidence on DOM RPC (#406)

For at most 48 already-measured RPCs per large table, the
`table.existing_rpc_started` event marks the Python dispatch boundary before
the original call; `table.existing_rpc_timing` uses the same
`table_rpc_sequence` (1–48). Match job/session, form/table ordinals, stage,
and pair number. The start marker is not proof the renderer received the
command, and the end marker can be lost if the worker is force-stopped or
the log queue fails. There are no additional browser RPCs.
`worker.stop_received` records the first Stop command received by the
listener on an active session; `worker.stop_observed` records the first
cooperative check in the export worker. If Stop is received before
authorization completes or before the diagnostic session is active
(including when the session is not opened because Stop was already
received), `worker.stop_received` is not recorded. This policy preserves the
rule that diagnostic files are not created before authorization. A missing
marker = UNKNOWN, not proof that Stop was not received. There are no
cross-thread browser commands, no new timeouts, and no change to the
15-second forced Stop escalation. The first snapshot returning after Stop is
not accepted; a Stop arriving during disposal does not validate a COMPLETE
result. This is not a guarantee of immediate interruption of a synchronous
Playwright RPC already running.

For a 500-row candidate with an inactive First button, the existing pilot
label read also returns negative evidence for the First button on the same
owner. `table.reset_timing` shows
`table_first_lookup_source=pilot_absence` if the separate lookup was
skipped, or `owner_query` if it was still performed. Before reading the
first page, the existing initial snapshot rechecks the held owner, page-size
label, and absence of an active First button atomically; changed conditions
are refused, not treated as the first page. The 250-row path, active First,
and native JSON still follow the old behavior.

On the existing `table.existing_rpc_timing` event,
`table_cursor_turn_outcome` and `table_cursor_snapshot_outcome` record only
safe categories: `ready`, `late_state`, `pending_overlay`,
`pending_settle`, `refused`, `budget`, `idle_timeout`, `not_advanced`, or
`unavailable` depending on the stage. `pending_overlay` means the global
overlay tested for readiness has not disappeared, while `pending_settle`
means the 180 ms interval has not finished within one slice boundary.
Neither is proof of a network request owner or a wall/renderer latency
source. No additional probes, JSON bodies, selectors, URLs, or row data in
the log. This change does not increase the 180-second budget or lengthen the
Stop slice. Events use form/table ordinals, the fixed enums
`table_existing_rpc_stage` and `table_existing_rpc_outcome`
(`returned`/`raised`), `duration_ms` (Python wall-clock),
`table_rpc_thread_cpu_ms` (Python thread CPU at call time), and only when
provided by the original call: `table_rpc_renderer_ms` and the residual
`table_rpc_residual_ms`. No control text, table contents, URLs, selectors,
request/response, raw exceptions, or user identities. At most **48 events
per table**; once the threshold is reached, no more are recorded, and logger
drops may also occur. Missing events do not prove the RPC did not run.

There are no additional `evaluate`/locator/handler/CDP/network calls, and no
modification of page JavaScript or capture contents. Python thread CPU
**does not** count Playwright Node or Chromium processes. High wall-clock
with low thread CPU is evidence the thread is waiting, **not a specific
measurement** of IPC, Chromium queues, Node event loop, serialization, or
network. The returned renderer duration measures only the previously
instrumented JavaScript scope. The wall-versus-renderer difference mixes
all latency outside that scope. The 180-second limit, Stop priority, row
source, and COMPLETE/PARTIAL are unchanged. The run flag
`table_rpc_probe_enabled` still represents only the **extra invasive probe**,
not passive events. Avoid claims of throughput/completeness improvement
from single-run differences, especially if catalog digests changed. Use it
as a basis for determining the bottleneck stage for separate investigation.

<a id="sample-cpu-proses-anak-milik-worker--opt-in-khusus-windows-161"></a>
<a id="sample-cpu-proses-anak-milik-worker-opt-in-khusus-windows-161"></a>
### Worker child-process CPU sampling — opt-in, Windows only (#161)

On new builds, **set `SPT_DIAG_HOST_CPU=1` before running the EXE from a
clean PowerShell**, and leave `SPT_DIAG_DOM_RPC_PROBE` *unset*. This mode
differs from the additional JavaScript probe: there are no new
RPC/DOM/browser commands. The `table_host_cpu_enabled` flag on
`session.started`, `operation.started`, `operation.finished`, and
`session.closed` proves opt-in status; a missing marker = **UNKNOWN**.

For the investigation of GUI-to-worker flag inheritance (#307), new builds
record only three booleans: `table_host_cpu_gui_start_enabled` on the
**GUI** `session.started` (exact value `1` when the GUI was created),
`table_host_cpu_gui_at_spawn` and
`table_host_cpu_worker_env_enabled` on the **GUI** `worker.spawned` (the
value when the worker was prepared and the value in the environment given
to the subprocess). Compare all three with `table_host_cpu_enabled` on the
**worker** `session.started`. A `false` marker only confirms the observation
point; it does not automatically show the root cause of flag loss. Missing
events/fields mean **UNKNOWN**, not `false`. Markers are only fixed
booleans; they do not store environment values, command lines, PIDs,
accounts, or tax contents. This measurement runs no additional scrape and
does not change the environment allowlist or browser access.

For large tables (`max_page_size >= 250`), just before/after **existing**
Playwright calls, the worker samples CPU counters through
Toolhelp/GetProcessTimes only for child processes under the worker's current
PID. Maximum samples: one `pilot_label_lookup` (page-size label), the first
Previous lookup, the first three `cursor_advance`, and the first three
`cursor_snapshot` — at most **8 pairs (16 Win32 snapshots) per table**.
No PID, executable name, path, command line, request, or tax content in the
log. If all process pairs match (PID + creation time + depth), the
`table.existing_rpc_timing` event adds `table_host_cpu_state=paired`,
`table_rpc_direct_child_cpu_ms`, and `table_rpc_nested_child_cpu_ms`
(**cumulative CPU** time, not wall duration). If a process cannot be
accessed, a subprocess is born/exits, a PID changes, or OS support is
missing, CPU metrics are not forced; Windows sampling events use
`table_host_cpu_state=unavailable`.
Beyond the eight-sample quota, host CPU fields are deliberately
unavailable. The `pilot_label_lookup` sample monitors one owner-bound
`evaluate` that replaces `query_selector` plus remote `inner_text` on large
tables. This removes one browser command but does **not** guarantee faster
transport/CPU time; the CPU instrument adds no browser RPC.
`table.first_page_timing` still measures the original operation; CPU
snapshots are outside the timer. Wall-clock variation across runs still does
not prove a root cause.

Process depth 1 often contains the Playwright Node driver, while deeper
levels may contain Chromium processes; **that is not proof of process
identity**. Low child-process CPU does not prove the cause is IPC queuing,
driver event-loop, Chromium scheduling, network blocking, or rendering. The
Win32 snapshot itself consumes a little time within the original 180-second
budget, even though it is outside the RPC wall-clock interval. Therefore,
opt-in runs **must not be compared as a benchmark** of
completeness/speed with normal runs. COMPLETE/PARTIAL status, data order,
Stop, source, deadlines, and file publication remain the same. Investigation
results must be discussed as CPU correlation, not certainty about the root
problem; scraper mechanism changes require separate design, regression
tests, and review.

**Follow-up 11 November 2026 (build `df60d3d7`):** operator-run
ended PARTIAL at form 4/table 3, `first_idle_timeout` after
60,14 seconds from preparation start. `size_action` was 1,49 seconds and
the `first_navigation` interval 45,18 seconds; a gap of about 13,5 seconds
before `first_navigation` was not yet separated. Two observed
request-objects had finished at timeout; that evidence does not confirm an
idle backend or the target overlay. The new stages only separate call
boundaries that **already happened**, without RPC/browser lookup, click
changes, deadlines, and without changing PARTIAL or native JSON. A new live
run must prove the visual idle cause before any behavior change.

**Follow-up 12 November 2026:** PR #242 build `a781e778`
(tree-identical to head `5cadfc9`) produced `previous_rewind`
53,83 seconds with **zero Previous clicks** on L3-B form 4/table 3.
The new stages separate time in Stop checks, locator, state, click, idle,
and verification that were previously indistinguishable. The table then
went PARTIAL at 1.500/4.654 rows due to the 180-second budget. Earlier logs
already contained `table.page_timing`: second/third page DOM reads
28,74/33,84 seconds and advance/click times up to 29,52 seconds. The new
instrumentation is **not** a latency fix or proof of a backend cause. There
are no additional browser operations and source selection/Stop/timeout/PARTIAL
are unchanged.

**Reason for addition:** on 11 November 2026 build `8726aae5`, the log
recorded `first_idle_complete` at 15:01:19 WIB but
`table.page_timing:initial` only at 15:03:20 WIB (a gap of ~121 seconds).
There were no events between them; the Previous loop was indeed run in that
area but the click count and timing were **not yet proven**. The new
measurements were made to separate reset cost from DOM reads, without
raising the 180-second time limit, without changing requests/clicks, and
without accepting unverified rows. Proof requires a matching operator-run
build and honest terminal results.

On a `table.elapsed_budget` refusal after a page action, the same event can
now include host durations for the whole-action `duration_ms`,
`table_click_ms`, `table_poll_ms`, `table_idle_ms`, and `table_dom_ms`
**only if that stage was reached**. The `before_next_click` category can
record the preparation duration of a cursor advance stopped before the
click. Extra fields use the existing numeric sanitizer, without responses,
markers, URLs, or PARTIAL decision changes. A missing field does not mean
zero duration.

`table.initial_loading` (PR #235) records the first DOM preparation stages:
`size_complete`, `size_idle_timeout`, `first_idle_complete`, and
`first_idle_timeout`, form/table ordinals, durations, and counts of the
temporarily monitored request-object lifecycle. No URLs, NPWP, record
identities, headers, bodies, tax contents, document names, or read DOM
values. Requests are not speculatively mapped to table owners;
`table_request_scope` is only `other_unbound` or `unavailable` if
overflow/registration is incomplete.

To preserve the original Stop and timeout paths, **there are no more CDP
probes, additional structural calls, WeakRef, setTimeout, or window
property writes from diagnostics**. All structural categories
`table_loading_scope`, `table_loading_first_match`, and
`table_owner_state` are deliberately reported as `unavailable`, including
when the table's own overlay, another table, or BlockUI is visible in a
fixture. `none` or `target_datatable` is not reported without evidence.
Request observation is stopped and references released when preparation
finishes or on failure/Stop through the cleanup capture already owns.
When logging is `OFF`, the observer is not installed. Click behavior, wait
durations, source selection, PARTIAL, and subsequent panel processing are
unchanged.

At the `l11a` stage, `corporate_l11a_reason` separates pin/provider, lifetime,
table count, ancestry/group, paginator, metadata changes, request shape/offset,
grid inventory, and unobserved catalogs. Example fixed categories are
`grid_ownership`, `stable_table_metadata`, `grid_request_missing`, and
`reference_request_missing`. `visibility_changed` on L3/L11-A refuses proof if
the active tab/panel binding changed after observation. Unexpected errors at
the L11-A stage use only `observation_error` and a sanitized type/frame
summary; no messages, business captions, requests, or URLs are stored.

For the L3 `table_count` refusal, `corporate_l3_table_shape` classifies the
structure read result from the same form only as `zero`, `one`, or
`more_than_two`; raw numbers, table contents, captions, and detail selectors
are not recorded. The **exactly two tables** requirement still applies. This
category determines the next DOM ownership check, not permission to accept
new table shapes or disable fallback. If there are more than two tables,
`corporate_l3_extra_layout` classifies the inspected source grid pair and
extra table only as `reviewed_pair_hidden_extra`,
`reviewed_pair_visible_extra`, or `reviewed_pair_unproved`. All still refuse
native JSON. No DOM contents, dynamic selectors, or raw counts are recorded.
For the `reviewed_pair_visible_extra` case, `corporate_l3_extra_owner` records
only `nested_in_reviewed_table`, `reviewed_grid_extra`, `other_form_owner`,
`mixed_owners`, `reviewed_pair_unproved`, or `no_visible_extra` after a DOM
structure check within the same form. No extra table is accepted as native
source data based on these categories.

On the MPN `open → search` step, the trial click remains one action test and
the real click happens only once. The Search click has a limit of at most 5
seconds, always bounded by the remaining 45-second preparation deadline from
DOMContentLoaded; dropdown controls and other actions still use a 1-second
limit. A real-click timeout is not retried because the request may already
have been distributed, so the PARTIAL path and original source evidence
remain in effect.

Before each attempt to clear the period filter after an MPN response not
proven unfiltered, `mpn.unfiltered_refused` records `mpn_filter_reason` from
the choices `request_shape`, `date_filter_present`, `additional_filter`,
`cancelled_filter_missing`, or `cancelled_filter_modified`, and
`mpn_clear_state` from `ambiguous`, `absent`, `present`, or `hidden`. These
categories are derived only from the *original source request* shape and the
inspected clear-control status. No filter names, dates, values, codes,
identities, taxes, URLs, or DOM contents are recorded; these enum values are
not permission to accept a filtered source. The two-attempt Search path,
control selection, and `MpnUnsupported` remain the same. A `present` status
only means the clear button was observed, **not** proof that a click
successfully removed the filter on the next request. Lookup now searches for
clear only within one original `ui-grid` that is the ancestor of exactly one
inventory-result `p-table`; this also includes a clear placed as a table
sibling in the grid header. Lookup does not scan the page generally. The
source filter must be proven gone on the next Search response before the
inventory is used.

`mpn.capture_failed` records an MPN terminal failure with the
`mpn_capture_stage` enum: `session` (UI creation including initialization),
`open` (UI readiness), `parent_inventory`, `parent_detail`, or
`final_drain`. If it occurs during `open`, `mpn_ui_stage` may indicate
`navigation`, `owner`, `environment`, `source`, `dropdowns`, `search`,
`period_clear`, or `ready` (stage category only, not control values).
`error` is only the exception class and selected frames through the
sanitizer. `mpn.source_rejected` remains the first source for source
ownership refusal; the new event is not its replacement.

`mpn.paginator_refused` is recorded just before the fatal refusal in the
MPN paginator check (`_pages`). `mpn_paginator_kind` is only `list` or
`detail`. `mpn_paginator_reason` separates three distinct forms in one
check: `first_mismatch` (the snapshot `First` offset differs from the
expected offset), `filter_changed` (only the list inventory is no longer
proven unfiltered), and `binding_changed` (a request binding other than
`First` changed). The priority is sequential: offset is checked first,
then the list filter, then general binding; a changed filter also changes
binding, so the filter reason is prioritized to avoid being masked.
`pages` is the refused page number. Query identity compares requests
without `First` through `normalized_mpn_query`: absent optional
`CaseSensitive`/`AsString` keys are filled with reviewed defaults
(`true`/`false`), so a Search serialization that omits keys and a
paginator serialization that writes defaults explicitly are considered
the same query. Only three nonzero Debit predicates that passed name,
type, value, operator, and default checks may be compared without order.
Inventory page logs store the a/c/d sequence codes
(Amount/IsCancelled/TransactionType) and the CaseSensitive/AsString
presence mask (two bits per predicate in a,c,d order). The original
request and direct dispatch are unchanged. Explicit non-default values
still differ, and all other fields are still compared exactly.
Normalization is for comparison only; raw requests and stored evidence
are not rewritten. Specifically for `binding_changed`,
`mpn_paginator_field` records the **first** binding field that differs in
a fixed order: `taxpayer`, `record_id`, `rows`, `sort_field`,
`sort_order`, `language`, `filters`, or `other` for unknown keys; and
`mpn_paginator_filter_shape` records presence changes of the optional
`CaseSensitive`/`AsString` keys on one filter rule: `none`,
`<kunci>_added`, `<kunci>_removed`, `both_added`, `both_removed`, or
`mixed`. Both categories come only from comparing existing request
shapes, contain no comparison values, and do not authorize action. These
two fields are not recorded for `first_mismatch`/`filter_changed`. No
offsets, request values, filters, dates, codes, identities, taxes, URLs, or
row contents are recorded; these categories only show the refusal form,
not its live cause and not permission to accept a new snapshot.
`MpnSafetyError` remains fatal, the PARTIAL checkpoint remains in effect,
and `mpn.capture_failed` still records its terminal stage.

`mpn.catalog_preparation` is a separate category during normal navigation
*before* `AccountingUI` source-binding starts. `request_seen` means a GET
exactly matching the reference route, method, main frame, and resource type
was *observed* during navigation; `not_observed` means no qualifying GET.
This event does **not** download, bind, store, or accept catalog bytes, and
is not permission to fetch a catalog from cache/leftover page state. The
temporary listener is always released when navigation finishes or fails.
Combine this category with `mpn.catalog_readiness` at the detail stage to
distinguish possible catalog loading before the source listener was active.
Neither proves payment identity matching.

The additional `mpn.catalog_readiness` status separates `accepted` (original
reference bytes successfully bound), `observed_unbound` (a qualifying source
GET was observed but no catalog was received), and `not_observed` (no
qualifying reference GET during the session). This is **not** an instruction
to perform a new fetch, use cache/browser state, or rename labels. If only
the DOM recording type differs and the original `ACCOUNTING_TYPE` code
inventory is unavailable, the refusal is `MpnUnsupported`, not claiming an
unproven `MpnSafetyError` contradiction; the detail button is still **not**
clicked. Other independent column mismatches remain fatal.

`mpn.parent_binding_mismatch` is recorded just before the fatal refusal when
the parent row identity visible in the DOM differs from the original source.
`mpn_parent_field` is only the **first** differing column category:
`accounting_type`, `accounting_detail`, `currency`, `revenue_code`,
`payment_code`, `tax_period`, or `transaction_number`.
`mpn_parent_secondary_field` is the second differing column category or
`none` if only one column; `mpn_parent_mismatch_count` is the number of
differing positions with a hard limit of 1 to 7. All three categories come
from the **existing comparison of source and DOM identities**, contain no
comparison values, and do not authorize action. If the catalog is missing
*but* other columns also differ, `MpnSafetyError` remains fatal. The
first/second categories do not by themselves explain why text or data
differs.

No DOM values, source data, transaction identities, tax numbers, or rupiah
amounts in the log. When `mpn_parent_field=accounting_type`,
`mpn_accounting_type_projection` distinguishes `catalog_label` (label from
the original reference that passed requirements), `raw_code_fallback` (code
exists in inventory but has no usable label), `catalog_missing` (inventory
unavailable), `code_not_in_catalog` (code not in inventory), and
`source_code_missing`. The five values are enums fixed in code, never text
from Coretax. All categories remain **not** proof that the label or DOM
should be changed. The mismatch category itself does not yet prove whether
the difference comes from label/mapping, data change, or wrong identity;
`MpnSafetyError` remains fatal and the detail button is not clicked.

Pagination state checks the entire row node text sequence with
`textContent`, not `innerText`. This avoids browser layout requests on each
poll, but does **not** change `TABLE_JS` as the table value source, paginator
clicks, deadlines, or PARTIAL rules; effectiveness in Coretax still needs
real testing.

DOM capture with a paginator has a **base elapsed limit of 180 seconds per
table** (not per overall return). Each **verified** page adds a rolling
allowance of `TABLE_CAPTURE_PAGE_BUDGET_SECONDS` (60 seconds) for the next
page, so a valid large grid is not cut off by a flat budget; the total is
still capped by the hard ceiling `TABLE_CAPTURE_MAX_SECONDS` (1800 seconds)
per table. A stuck page adds no allowance. Before each next-page click,
Stop is prioritized then the elapsed limit is checked. When exhausted, the
table becomes `PARTIAL` with the fixed reason
`Table capture elapsed budget exceeded`, already observed data is not
certified complete, and there is no next pagination click. One browser
operation already in progress still follows the old timeout until it
finishes; this number is not a hard interrupt or permission to retry an
uncertain click. The renderer deadline on a cursor is re-derived from the
host deadline on each dispatch (mapped from cursor creation time, not
dispatch time) and clamped to the hard ceiling, so commands queued in the
backlog cannot extend capture. When the limit is exceeded, the
`table.elapsed_budget` event sends the enum
`table_elapsed_stage=before_initial_snapshot`, `before_next_click`,
`state_poll`, `before_dom_read`, or `finalization` and the number of pages
already recorded. `finalization` means the source-total read exceeded the
pagination quota; verified rows are still stored but the table is never
certified `COMPLETE`.
`before_initial_snapshot` means the preparation phase (page-size selection,
pilot guard, first-page navigation, Previous inspection, and rewind)
exceeded its own quota so no pagination quota is given. The table is
returned as an empty PARTIAL: no initial snapshot, cursor, or source-total
read is sent after quota exhaustion, so no pages are retained and no rows
are fabricated.
This category adds no clicks, does not recover lost data, and does not yet
prove the cause of slow timing. Table cell text reads use text-node
traversal without DOM clone/mutation and keep the same text-cleaning
contract; synthetic regressions compare before and after results.
On pages after a paginator click, DOM reads now use a Playwright limit of at
most 10 seconds and the remaining table budget. If that read times out, the
`table.dom_read_failed` event with the fixed category
`table_dom_stage=post_pagination` is recorded; only pages that passed a
previous read are retained as PARTIAL, without retrying an already-sent
click or fabricating the latest page contents. This limit is not a
wall-clock interrupt guarantee if the browser process is stuck. Live
acceptance is needed for the impact.

There are no changes to checkpoint contents, `COMPLETE`/`PARTIAL`, Stop,
retry, or source/identity policy. Old logs lack the new fields; comparison
requires a build that actually runs this version.

<a id="diagnostik-cek-kredensial"></a>
## Credential check diagnostics

On builds with the redirect fix, INFO records `auth.state` and `auth.result` for checks that opened a browser. Earlier log versions had only terminal phase/status; `LOGIN_BLOCKED` or `LOGIN_MANUAL` alone do not prove the cause. This change adds no information to old logs.

`auth.state` distinguishes `waiting_redirect`, `waiting_form`, and `login_form_ready`. The state/origin combination is recorded only once per check, not on every poll. A Coretax shell that has not yet shown a form is not immediately compared with the credential origin: the application waits for a recognized form or observed session, with readiness polling for at most five seconds after initial navigation. Unsafe forms and CAPTCHA/MFA are not relaxed or retried.

`auth.result` adds `reason`, `expected_origin`, `observed_origin`, and `submitted`. Both origins are **only categories** `coretax`, `satu`, or `other`, not URLs. `submitted=true` means one submit-click attempt was started; it is not proof the server accepted the password or that login succeeded. The result tuple, IPC status, and worker event channel are unchanged.

| Reason | Meaning |
|---|---|
| `verified` | One credential submission followed by a recognized session marker |
| `origin_mismatch`, `origin_blocked` | The final form differs from the stored origin, or the origin is not allowed; not a reason to move credentials automatically |
| `credential_missing`, `account_mismatch` | The origin entry is not stored yet, or the identifier differs from Pengaturan |
| `challenge`, `unsafe_form`, `form_changed` | Manual login required; form/challenge must not be bypassed |
| `readiness_timeout`, `verification_timeout` | The page was not ready before submission, or the session was not verified after submission; **not** a wrong-password diagnosis |
| `existing_session`, `existing_home` | A session/home was available before submission; the stored password was not tested |
| `check_error`, `cancelled` | The check failed or was cancelled; without private exception messages |

The desktop application uses a fixed Satu `LOGIN_ORIGIN`: there is no origin choice in Pengaturan. New credentials are read only after the Satu form and account identifier are correctly bound. Old Coretax origin preferences are not a reason to move or read cross-origin credentials; fill in the account/password contents in Pengaturan then Simpan if the Satu entry is not yet available. Old log records describe only the build that produced them. There is no cross-origin fallback, direct POST, or Referer forgery.

<a id="request-diblokir-saat-pengecekan-login"></a>
### Requests blocked during login checks

`auth.request_blocked` records the destination category (`target_origin`: `satu`, `coretax`, `other`), method (`GET`, `HEAD`, `POST`, `OTHER`), resource type (`document`, `xhr`, `fetch`, `other`), and fixed reason (`origin_not_allowed` or `cross_origin_write`). The category combination is recorded once per check; `auth.result.blocked_requests` counts all blocked requests. No URL/path/query, headers, cookies, tokens, or request bodies are read for this diagnostic.

Network rules are not relaxed: foreign origins and non-GET/HEAD requests to origins other than the credential origin remain refused. The counter is not proof that blocked requests caused a reload loop, and a timeout is not a wrong-password diagnosis. Use the state sequence and blocking categories to determine further observation; do not send raw HAR or credentials.

<a id="diagnostik-pencarian-wajib-pajak"></a>
## Taxpayer search diagnostics

`search.result` summarizes passive observation from before Enter in search
until a row is verified, timeout, error, or Stop. Observation covers only new
XHR/fetch from the main frame to the approved Coretax origin while the
verified search document is still active. Request identity binds responses
and failures to that window; responses from requests started earlier,
iframes, other origins, images, and document navigations are not counted.

- `search_result`: `matched`, `timeout`, `error`, or `cancelled`. `matched`
  requires one row with a matching literal NPWP; partial matches and
  duplicates are still refused before Pilih.
- `search_observation`: `complete` if the listener could observe the scope;
  `limited` if the 128 request-identity limit was reached and additional
  traffic was observed; `unavailable` if observation failed. On `limited`,
  counts are a lower bound. On `unavailable`, counts that cannot be guaranteed
  are omitted.
- `search_requests`, `search_responses`, `search_failed`: counts of requests,
  headed responses, and bound transport failures. Requests may still be
  awaiting a response when the summary is made; headed responses may also be
  followed by transport failure. The three counts are not an always-equal
  equation.
- `search_http_1xx` through `search_http_5xx`, plus `search_http_401`,
  `search_http_403`, and `search_http_429`: observed status categories.
- `search_table`: `missing`, `hidden`, `empty`, `rows_present`, or
  `unavailable` from the table structure in `.main-content`. Row presence
  alone does not verify a taxpayer match.
- `duration_ms`: duration of the observation window before the structure
  snapshot.

Traffic in this window may include background activity. 403/429 statuses hint
to check portal messages; this observation does not yet bind responses to a
specific search endpoint or prove bot detection. Already-matching rows can
still be verified despite a background 403 response.

Timeout messages mention observed hints in a limited way. The worker forwards
only the `TaxpayerSearchTimeout` message built from fixed categories and
templates to the desktop; general browser exception messages are still
replaced with a generic message. If several statuses are observed, hints
prioritize 429, then 403 and 401; all counts remain stored in the event.
Browser headers/identity still come from the browser in use. The listener is
released on all paths, and Stop skips the DOM snapshot. The row wait budget
remains 45 seconds with Stop checks in between; there are no additional clicks
or repeated requests. Snapshots use a short structure read like the panel
probe, so locator limits are not a guarantee against stuck
JavaScript/browser latency.

The log stores only enums, counts, and durations. URL/path/query, NPWP,
headers, cookies, tokens, request/response bodies, form values, table text,
exception messages, and portal messages are not copied. Synthetic test
results are not live acceptance.

<a id="snapshot-setelah-timeout-panel"></a>
## Snapshot after panel timeout

The panel wait re-reads `aria-controls` over the same budget. If the DOM
changes the binding, the collector follows the latest candidate that is
single, visible, and owned by the same view. Hidden, ambiguous, or other-view
panels are still not captured. This change adds no budget or tab re-clicks.
Once a binding has been observed, a temporarily missing attribute must become
valid again; the collector does not switch to another panel that happens to be
visible. The no-ID fallback applies only to tabs that never had a binding and
must find exactly one truly visible panel, including ancestor visibility.
Caption, owning view, and binding are checked together before capture.

`capture.panel_timeout` is recorded once at WARNING when the panel wait budget
is exhausted, not on every poll. This event does not replace `capture.partial`
or change PARTIAL results, selectors, tab clicks, retries, or wait budgets.
`duration_ms` covers only the panel wait until budget exhaustion, not opening
details, earlier work, or the snapshot read afterward.

The snapshot contains only structure: `panel_controlled` states that the
`aria-controls` binding was observed; when the binding is temporarily missing,
the probe uses the last observed ID. `panel_matches` counts candidates in the
view currently in use; `document_panel_matches` counts matching same IDs in
the document and is **not filled** on the no-ID fallback path; `tab_views`
counts `.p-tabview` under `.main-content`. Actual IDs never enter the log.
`tab_state` is `selected`, `unselected`, or `unknown`; the last is used when the
tab association or its selection attribute is not single/observed.

`panel_state` uses fixed categories:

| State | Observation after timeout |
|---|---|
| `missing` | No candidate in the view nor a document ID match observed |
| `outside_view` | The ID has a match in the document, but not in the view currently in use |
| `hidden` | The single candidate has no positive-size box or its CSS visibility is hidden/collapse |
| `visible` | The single candidate has a positive-size box and observed CSS visibility is not hidden/collapse |
| `ambiguous` | More than one candidate in the view; diagnostics does not choose one |
| `unavailable` | Snapshot failed/unavailable; unknown counters are omitted, not written as zero |

State is an observation of structure and geometry at snapshot time, **not** a
copy of Playwright's internal visibility decision or proof of the timeout
cause. The DOM can change between failure and snapshot; `visible` after timeout
is not a reason to retry or validate capture. No form values, captions, HTML,
URLs, or table contents are read for this event. The logger still filters
enums, types, and counter ranges; probe exceptions do not replace the original
timeout.

If probe evaluation fails, `probe_failure=evaluation_error` and the `error`
summary records the exception type and allowed source frames. Exception
messages, DOM, panel IDs, and form values are still not recorded.
`unavailable` in old logs does not determine whether the failure came from
view lookup or browser evaluation; new fields are available only on runs using
this build.

The probe performs one synchronous read-only evaluation after failure. The
100 ms limit on `Locator.evaluate` bounds view lookup, **not** the entire
JavaScript execution or a stuck browser response. This is not a hard latency
guarantee; the application's Stop and process cleanup mechanisms still apply.
The snapshot also adds no information to historical logs. Using diagnostic
builds and live reproduction requires separate approval; synthetic tests do
not prove a live timeout was fixed.

<a id="benchmark-dom-versus-json-lokal-tanpa-payload"></a>
## DOM versus JSON benchmark (local, no payload)

### Phase profile summary (local, read-only)

`python -m scripts.profile_phases` reads the `diag-*.jsonl` files in the log
folder and prints one line per timed phase (`phase.completed` events):
count, total/median/max seconds, failures, plus a category rollup
(startup & login, inventory browse, detail capture, export, verify, publish)
with each category's share of the session wall time. Filters:
`--session`, `--job`, `--role`, `--json`; `--logs` overrides the folder.
The tool is read-only, runs locally, and its output is operational timing
information, not verification evidence.

`detail.source` records `source_requested` (`dom`/`json-first`),
`source_used` (`dom`/`json`), and `source_reason` from fixed categories:
`dom_requested`, `native_verified`, `capture_incomplete`,
`adapter_ineligible`, `coverage_incomplete`, `forms_unavailable`,
`unsupported_tax`, or `checkpoint_reuse`. It does not record raw adapter
reason strings. `tax_kind` is only `ppn`, `pph21`, `unifikasi`, `corporate`,
or `other`; `ordinal` is the anonymous position in the job selection, not an
SPT ID.

When the PPh21 observer refuses native coverage (`forms_unavailable`),
`pph21.observer_gate` records the concrete gate that returned `None` from
fixed categories: `unsupported_tax`, `build_digest`, `tab_set`,
`environment`, `tab_disabled`, `tab_caption`, `panel`, `form_root`, `fields`,
`grid_structure`, `table_shape`, `total`, `reference`,
`reference_bindings`, or `evaluation_error`. This is only a gate category —
no values, offsets, identities, or payload — and does not replace
`source_reason`.

When the Masa observer refuses native coverage (`forms_unavailable`),
`masa.observer_gate` records the concrete gate that returned `None` from
fixed categories: `unsupported_tax`, `build_digest`, `tab_set`,
`tab_disabled`, `panel`, `form_root`, `fields`, `grid_structure`,
`table_shape`, `total`, `reference`, `catalog`, or `evaluation_error`. This
is only a gate category — no values, offsets, identities, or payload.

If the PPN adapter refuses the compensation-choice projection because of
calendar evidence, `ppn.calendar_gate` records one fixed category on
`ppn_calendar_gate`: `clock_or_year_missing`, `clock_out_of_range`,
`threshold_crossed`, `facility_null_write`, `stored_choice_other`, or
`build_unreviewed`. If an interval crosses a calendar threshold,
`threshold_crossed` takes priority over fixed-point refusal reasons. This
event contains only categories, without values, offsets, identities, or
payload. The stored refusal reason remains
`unbound_ppn_carry_forward_calendar`.

When the live build digest is not in the reviewed allowlist
`resources/build-pins.json`, `build.unfamiliar_build` records `build_source`
(`main`, `article`, `ppn_chunk`, `unifikasi_chunk`) without
URLs/digests/values. Pins are reviewed versioned data; a missing/corrupt file
makes the allowlist empty (fail-closed to DOM). A pin update = one JSON
change in a reviewed PR with live measurement evidence, not scattered
constant edits.

The Corporate drift-detection gate looks for candidate filenames from loaded
script references, the shell script tag, and the runtime `id -> hash`
webpack map. Shell/runtime reads are size- and time-bounded; candidates must
be unique, same-origin, same-directory, and stay within reviewed bundle
roles. Changed or unfindable chunk IDs are not guessed. Each asset is
measured independently. Measurement overlay results are stored atomically
in `%LOCALAPPDATA%\SPTDownloader\build-pins.local.json` (version 3), per role
`cit`, `main`, `vendor`, `l1`, `l2`, `l3`. The role allowlist is not expanded.
The overlay is bound to the reviewed bundle identity (`base`) and
measurement time (`measured_at`, Unix seconds); overlays that are invalid,
retired, or older than seven days are not used.

Each asset that fails verification is recorded as a `WARNING`-level
`build.refresh_refused` with two fixed enums: `refresh_asset` (`cit`,
`main`, `vendor`, `l1`, `l2`, `l3`, `other`) and `refresh_asset_state`
(`missing` for non-2xx, `fallback_html` for 2xx that is not JavaScript — the
~8 KB SPA shell served for a retired chunk name, `too_large` for exceeding
the byte limit). No URLs, digests, byte counts, or values enter the record.
A `fallback_html` state on a non-CIT asset indicates a non-JavaScript
response, not definitive proof that the chunk ID changed. If the same-role
candidate cannot be found, keep the refusal; an ID change requires a reviewed
PR with live evidence.

Measurement and admission are two separate things. When the CIT filename
changes, the replacement digest referenced as a script on the same Document
is checked once before the overlay is written. A fetched resource entry
alone is not proof the script loaded. A positive digest mismatch refuses the
write and keeps the previous overlay. Unavailable loaded evidence only
allows recording the measurement for the next job, not admission. If the
loaded digest, the measured digest, and the stored pin match, the same job
may continue native observation without reloading or replaying taxpayer
requests. All identity, Stop, custody, structure, projection, completeness,
and publication gates remain in effect.

If CIT is healthy and the active overlay still does not cover all roles, an
optional repair may be attempted after 30 minutes, with a shared cooldown
between workers through the separate local marker `build-pins.retry`. The
marker is not pin evidence. A repair is written only if it adds verified
roles and all old overlay pin URLs and digests are re-measured unchanged. If
an already-known role changes filename (for example MAIN) or digest, the
optional repair refuses all candidates even if CIT is healthy; the CIT drift
path or measurement after overlay expiry is still required. Failed attempts
do not update overlay age. CIT drift is not cooldown-limited.

Corporate recovery events (all use only fixed enums, without URLs, digests,
bytes, or taxpayer values):

- `build.auto_admitted` (WARNING, `build_source=corporate`): post-drift pin
  check succeeded; not a guarantee of a COMPLETE job result.
- `build.contract_drift` (WARNING, `build_source=corporate`): drift did not
  obtain pin admission; existing structure gates and fallback remain in
  effect.
- `build.partial_refreshed` (INFO, `build_source=corporate`): one event when
  the optional repair adds missing roles and stored CIT pins still match job
  evidence. Not proof that all roles recovered or all forms are complete.

The overlay can be removed with `--reset-build-pins`; reviewed pins become
the reference again. If the build does not match, existing recovery gates
and fallback remain in effect.

The `return_detail` phase is inclusive time per record (including list
restore, opening View, observer/projection, DOM/PDF, and checkpoint).
`list_restore`, `open_detail`, `json_observe`, and `json_project` separate
that work; the old `detail` phase remains specific to DOM capture. Child
phases are inside the parent time: do not sum them again. The ordinal context
is reset before moving records/exiting due to error or Stop.

`return_detail` completion includes the result mode, `status`
COMPLETE/PARTIAL, and `cached`; `source_used=none` means no source result
could be assigned yet. A source decision may be recorded before later work
fails; that is not proof of successful export. Error/Stop produces
phase.failed/phase.cancelled, not completion. `forms`/`grids` count
section/table containers from projection, not unique endpoints.
`body_rows`/`pages` are recorded only when all tables provide explicit
counts; a missing field is not zero. Scalar/tree/grid representations may
differ between modes: align counter scope and meaning before comparing.

For benchmarks, use the same SPT/model/PDF options and build version,
separate login/selection and cache reuse, verify status and actual mode,
then measure repeatedly with alternating mode order. Do not compare a
timeout/PARTIAL job with a COMPLETE job as normal speed. This logging does
not remove re-navigation or relax identity binding, and makes no speed
improvement claim before measurement.

The new desktop Pengaturan default is JSON-hybrid; saved DOM choices remain
valid. The CLI/collector stays DOM without an explicit option. Old logs do
not retroactively receive these benchmark fields.

<a id="pengukuran-per-tabel-dom"></a>
### Per-DOM-table measurement

The `table` phase records the read duration of one table, including
page-size selection, reset to the first page, and all pagination.
`form_ordinal` and `table_ordinal` indicate form and table positions in the
traversal; `ordinal` still points to the selected SPT. No form names,
filenames, URLs, or cell contents in this event. Match positions with the
checkpoint privately if needed.

Table completion includes `pages`, `body_rows`, and `status` COMPLETE/PARTIAL.
Error and Stop still produce `phase.failed`/`phase.cancelled`. Table time is
included in `detail` and `return_detail`, so do not sum it again. Many pages
where all row counts match is not proof of a stuck loop. Compare runs with
the same scope and build before claiming speedup; old logs have only overall
detail duration.

In the credential check, `auth.state` may mark `code_exchange_allowed`,
`code_exchange_failed`, `home_detected`, and `search_opened` to trace the
Satu → Coretax callback → home → search flow. `auth.request_blocked`
distinguishes `request_kind=code_exchange` from `other`; that value is a fixed
category, not a URL. Code, state, PKCE verifier, tokens, headers, and bodies
are still not recorded. An allowed code exchange does not yet prove login
succeeded: the final result still comes from `auth.result` and visible search
markers.

<a id="pengamatan-tambahan-login-panel-dan-pdf"></a>
## Additional login, panel, and PDF observations

On an `auth.state` with reason `code_exchange_failed`, `exchange_failure`
distinguishes `fetch_exception`, `http_rejected`, `redirect_rejected`,
`response_url_changed`, `callback_changed`, and `fulfill_exception`.
All values come from fixed enums; exception messages, HTTP codes/response
bodies, callback URLs, code, state, and verifier are not copied. After a
definitive failure, the check stops without waiting for the next reload
cycle. Live transport causes must still be proven from categories observed
on that build.

For `exchange_failure=fetch_exception`, `transport_failure` adds the following
fixed subcategories. These values narrow observation, not prove a network
cause, password validity, or login success.

| `transport_failure` | Recognized observation |
|---|---|
| `timeout` | Recognized Playwright timeout type or timeout marker |
| `tls` | Recognized TLS/certificate failure marker |
| `dns` | `getaddrinfo` marker for name resolution failure |
| `proxy` | Explicit proxy connection/authentication/handshake failure marker |
| `connection` | Connection refused, dropped, or unreachable marker |
| `context_closed` | Page/context/browser closed or request context discarded marker |
| `unknown` | Unrecognized exception or format, safely |

Recognition uses Playwright error types and at most 512 characters from the
first line of string-typed messages, with patterns anchored to the message
start. Message contents are only processed in memory and are not copied to
diagnostics. URLs, call logs, chains, headers, and bodies are not used as
marker sources; unrecognized exceptions or values are not stringified. New or
ambiguous formats remain `unknown`. HTTP/redirect/callback/fulfill failures
keep the existing `exchange_failure` without additional transport
subcategories. Origin rules, one attempt, no transport retry/redirect, time
limits, session verification, and Stop priority remain in effect.

The `panel_ready`, `accordion_expand`, and `panel_extract` phases separate
panel wait, accordion expansion, and field/text extraction. Form position
uses `form_ordinal`; form names or field contents are not recorded. Child
phase durations are included in `detail`, not additional time to be summed
again.

`pdf.discovery` records the count of attachment/control tables, control
category (`anchor`, `button`, `input`, `other`, `none`), href/handler presence
as booleans, and binding result (`bound`, `unbound`, `ambiguous`, `no_control`).
For rows that observe a control, `pdf_discovery_source` is
`financial_statement` only for POST buttons supported by matching Corporate
`FinancialStatement` metadata: the document must carry the live
`DocumentType` code `CIT_DOC_001` (other uploads have other numbers, for
example AuditOpinion `CIT_DOC_003`). Other controls, including filter inputs
and buttons in other tables, remain `dom`. `no_control` rows do not contain
this field. The event contains no filenames, hrefs, HTML, free labels, or
attachment contents. Click permission still follows the checked control
binding. Unsupported controls remain PARTIAL. Old captures without control
structure cannot be used to guess endpoints.

<a id="batas-penyimpanan-dan-kegagalan"></a>
## Storage limits and failures

Maximum file size is 1 MiB, at most three segments per session. Seven-day
retention and a 32-file budget in the log folder; regular files belonging to
inactive loggers are cleaned oldest first. Foreign files, hardlinks,
symlinks/reparse points, and active sessions are not deleted. If capacity
cannot be safely reclaimed, the logger adds no files.

The queue is at most 256 records, record size at most 4 KiB. When the sink is
slow, the producer does not wait on I/O; `dropped` is the count of events that
could not be recorded. Flush/close waits at most two seconds. Event loss when
the process is force-stopped, the queue is full, storage is corrupt, or the
disk hangs remains possible. Retention works when new files are created, not
through a scheduled job.

There is no forensic guarantee, at-rest encryption, zero filesystem latency,
or resilience against an administrator/other process controlling the account.
DirectoryGuard holds the Windows directory; the portable implementation does
identity checks without Windows namespace pin guarantees. Failed logging does
not change exit codes, protocol output, Stop, overwrite decisions, or
checkpoints.

Existing CLI and checkpoint/audit files may still contain source data. The
sanitization policy here is only for new diagnostic files, not a claim that
all application output is safe to publish.

<a id="catatan-implementasi"></a>
## Implementation notes

`spt_desktop/diagnostics.py` holds schema, sanitization, queue, session, and
phase instrumentation. `diagnostic_store.py` holds file/lock/rotation/retention.
There is no root logger or filesystem configuration at import; each process
creates its own sink. Both modules are in the worker/frozen allowlist, with no
new dependencies.

Design basis: [Python Logging Cookbook](https://docs.python.org/3.14/howto/logging-cookbook.html) and [OWASP Logging Cheat Sheet](https://cheatsheetseries.owasp.org/cheatsheets/Logging_Cheat_Sheet.html). Actual gate and artifact evidence is in the logging PR; this document is not a live acceptance claim.


<a id="perbedaan-kegagalan-capture-dan-persetujuan-penggantian-file"></a>
### Capture failure versus file replacement consent

The *overwrite* flow can publish selected files only after an explicit
operator response. `consent.requested` in the controller means the request
was queued, **not** proof the dialog appeared. `consent.dialog_presented` is
recorded **once** when the *overwrite* dialog window has received the `Map`
event and is actually `winfo_viewable`; the event contains only the
`overwrite` decision type and the **number** of files. This event does not
yet prove the operator saw or approved the dialog. The dialog is raised
above the application window without enabling the approval button.

`consent.replied` remains proof of the approval/refusal sent to the worker.
If there is no valid answer within the 600-second limit, the worker records
`consent.timeout` with type `overwrite` or `selection`, ends the operation
with status **BLOCKED** (exit 3), and a message stating the decision was not
received. This is **not** a DOM scraping failure, does not promote PARTIAL to
COMPLETE, does not automatically approve overwrite, and does not overwrite
old files. Verified local results and checkpoints are retained without new
publication.


<a id="tindak-lanjut-issue-143-ukuran-l3-b-rute-katalog-dan-l3-ekstra"></a>
### Issue #143 follow-up: L3-B size, catalog route, and extra L3

DOM testing on 30 Oktober 2026 at 14.46?14.51 WIB on PR #153 build still
failed to read pages after pagination for **form 4/table 3**. The L3-B table
previously selected a size of 500 rows. To reduce the risk of unresponsive
large pages, DOM capture now uses **at most 100 rows per page** on the
inspected original page-size selector. No endpoint, offset, or source data
is synthesized. The process may require more clicks/pages, but row count,
order, Stop, forbidden re-pagination, total source, and the 180-second
per-table limit still have to be verified. If the 100 or smaller option is
unavailable, there is no guessed option; the table is not automatically
considered complete. Success can be determined only by *live acceptance* on
a matching build.

When both `mpn.catalog_preparation` and `mpn.catalog_readiness` are
`not_observed`, the `mpn_catalog_route_shape` field records
`alternate_reference_get` if an XHR/fetch GET in the main frame was observed
to **the same id-ID reference route prefix, but its URL is not the exact
reviewed catalog URL**, or `not_observed` if not. This is only identification
of a **possible route change**; no URLs, queries, bodies, labels, codes,
identities, or response bytes are read/recorded. An alternate endpoint must
not become a data source or enable detail clicks; all existing
pins/validations remain in effect.

`mpn_parent_tertiary_field` stores the third differing column category from
the seven verified columns, or `none` if none. All categories come from the
allowlist and do not record source/DOM values. If more than one column
mismatches, `MpnSafetyError` remains fatal.

JSON-hybrid mode for L3 with a visible third table still refuses the native
source and chooses DOM fallback, even if two original grids can be found.
Synthetic tests replicate this shape without accessing the portal or
taxpayer data. **Synthetic tests are not proof of live acceptance**.

<a id="issue-143-per-page-dom-timing-dan-bentuk-rute-katalog-mpn"></a>
### Issue #143: per-page DOM timing and MPN catalog route shape

table.page_timing records measurements only after a table page has finished
reading and remains verified: pages, page_rows, page_size_cap, duration_ms,
table_poll_ms, table_idle_ms, and table_dom_ms.
table_page_stage=initial|advanced distinguishes the first page from
pagination results. All time values are bounded numbers, without cell text,
URLs, identities, labels, requests, or responses. The 180-second limit and
PARTIAL decision are unchanged. The table.elapsed_budget event still records
the stage when the next page cannot be accepted as complete.

On PR #155 builds, the L3-B limit is still **100** rows per page. Synthetic
testing compares the available original 100 and 250 UI options, without
changing live policy; comparison can only choose the next size after live
time-per-page data shows a measurable slow cause.

mpn_catalog_variant_kind=not_observed|query_variant|path_variant
distinguishes an inexact original reference GET route from the approved
catalog URL, only on the main frame and same origin. This is route-shape
evidence only, not permission to read, bind, or use that route's response.
Parent mismatch remains fatal; there is no Detail click when the source is
unproven and Issue #143 remains open until build-matched live acceptance.


<a id="issue-143-uji-batas-l3-b-250-baris-31-oktober-2026"></a>
### Issue #143: L3-B 250-row limit test (31 Oktober 2026)

Build ac195741 measured an L3-B table of 41 pages containing 4.100 rows
with a 100-per-page limit from a total source of 4.654 rows.
The table went PARTIAL after 182,87 seconds and required six pages.
Click and verification times were not yet separated from other durations.
New diagnostics record table_click_ms and table_verify_ms only for
verified pages, without identity information or values.

For L3-B with proven original form, components, and group, the candidate
uses the UI page-size option of at most 250; 500 is forbidden. The option
must be available and the active choice <=250 verified. Without a safe
option, capture is refused, not forcing a new click/API. Other tables stay
<=100. The 180-second limit, Stop, no re-click after uncertain state,
total/row reconciliation, and PARTIAL remain in effect. Separate permission
is needed for the next live test.


<a id="issue-143-dom-pascapaginasi-gagal-pada-batas-250-31-oktober-2026"></a>
### Issue #143: post-pagination DOM failed at the 250 limit (31 Oktober 2026)

Live test of frozen Python 3.14.8 build `22239d7` (Actions `41176978943`)
selected the L3-B 250-row UI option. The initial page verified 250 rows
(read in about 168 ms), but the DOM read after the first click hit
`TimeoutError` at `coretax_browser.py:404` with
`table_dom_stage=post_pagination`. The table needed 19 pages for a total
source of 4.654 rows; this table was PARTIAL after about 62,32 seconds.
Overall job status was PARTIAL; MPN had an independent constraint in #156.

That failure did not prove the cause: paginator click, state replacement,
idle time, state verification, and DOM read must be distinguished. On a
post-pagination DOM failure, `table.dom_read_failed` includes
`page_size_cap`, the number of *previously* verified pages, `duration_ms`,
`table_click_ms`, `table_poll_ms`, `table_idle_ms`, `table_verify_ms`, and
`table_dom_ms`. All are bounded numbers and do not record row/DOM, URLs,
identities, cell values, request/response, or free exception messages. If a
page is not yet verified, the page counter must not be advanced, the
uncertain click retried, or COMPLETE declared. The 180-second limit, Stop,
source total, MPN guard, and other UI size choices remain the same.
Synthetic test results are not proof of live acceptance success.


<a id="issue-143-state-dom-lambat-setelah-pagination-31-oktober-2026"></a>
### Issue #143: slow DOM state after pagination (31 Oktober 2026)

On live build `3799767` (run `41184453836`), the initial 250-row L3-B table
read in ~139 ms. The next-page attempt recorded click 448 ms, state polling
85 ms, idle 855 ms, state verification 9041 ms, then
`Locator.evaluate(TABLE_JS)` failed after ~10037 ms.
The `timeout` parameter on `Locator.evaluate` bounds locator resolution,
**not** JS execution time after the element is found. Therefore
`table_dom_ms` alone does not prove `TABLE_JS` is slow: an unprepared
`table` element, browser rendering, or the evaluation itself still has to
be distinguished before changing pagination rules.

A Playwright timeout during the `STATE_JS` read **after** one paginator
click (at the `poll` or `verify` stage) now produces PARTIAL with the fixed
warning `Table state read timed out after pagination`, instead of
propagating an exception without table status. The
`table.state_read_failed` event records the enum stage `poll|verify`, the
number of **previously verified** pages, page-size cap, bounded duration,
and known phase timing sizes. No cell text, URLs, identities,
request/response, or free exception messages. A page whose state failed is
not promoted to COMPLETE and the paginator is not re-clicked. Stop, the
180-second deadline, the full row-text read contract, and MPN fail-closed
remain the same. Two timeout scenarios were tested with local synthetic
fixtures, not proof that the live failure is fixed. If `TABLE_JS` fails, one
read-only probe after timeout (`wait_for(state=attached, timeout=1000)`)
records only `table_locator_state=attached|not_attached|unavailable` as a
diagnosis of locator presence at probe time. This is not proof that the
initial locator failed, that the table is correct, or that data is complete.
`table_dom_ms` and `duration_ms` are computed before the probe so the added
probe time does not change earlier metrics. Issue #143 remains open.


<a id="issue-143-verifikasi-tabel-dalam-snapshot-dom-terikat-31-oktober-2026"></a>
### Issue #143: table verification in a bound DOM snapshot (31 October 2026)

In live build `430715d`, the L3-B table read 10/19 pages (2,500/4,654 rows). Page changes took ~16–17 seconds: verification state reading generally ~7.3–8.3 seconds followed by DOM ~7.8–8.2 seconds. After the next page failed, `table_locator_state=not_attached`, but this does **not** prove when/why the element detached. The 180-second capture remained PARTIAL and MPN identity failure stayed separate (#156).

This bound attempt replaces sequential state verification and table reading with one `TABLE_VERIFIED_JS` that uses the initial paginator owner (`p-table`/stored container) and reads it atomically with the full original raw-row state. The snapshot is rejected before adding rows when the table moves to another owner, header/group metadata changes, or page state repeats. Rebinding a table under the same owner may be tested only with that structural proof. No repeated paginator clicks, new requests, or row acceptance without a verified owner and metadata.

`table.identity_refused` records only the category `table_identity_reason=owner_changed|metadata_changed|repeated_state`, the number of previously verified pages, the page size limit, and the bounded duration. It does not record names, headers, cell values, DOM, URL, request, or response. `table_verify_ms=0` on a new page because state verification happens inside the same `table_dom_ms` evaluation; do not compare these two phase metrics directly across builds.

On the L3-B250 cursor path that combines loading and snapshot, there is no separate `wait_idle` RPC for following pages. `table_idle_ms` records only the now-empty host portion time; `table_dom_ms` includes the snapshot RPC plus overlay wait and settling 180 ms. `table_dom_renderer_ms` still measures extraction after that wait. A pending slice of at most 1000 ms gives Python a chance to check Stop; the loading deadline `TABLE_OVERLAY_TIMEOUT_MS` 120 s and table 180 s still run and are not repeated. Wall/renderer difference is not a pure queue size, and RPC reduction does not prove a live speed improvement.

This change tests the hypothesis of reducing duplicate state reads and limiting data acceptance to the same owner/metadata. Synthetic browser RED→GREEN evidence is not evidence of a speed improvement or live Coretax success. The 180-second limit, Stop, maximum L3-B option 250, other table option maximum 100, source count, PARTIAL status, and MPN safety remain preserved. Issue #143 stays OPEN until separately authorized build-matched live acceptance exists.

<a id="issue-161-rebind-tabel-hanya-di-dalam-owner-paginator-asal-31-oktober-2026"></a>
### Issue #161: rebind table only inside the original owner paginator (31 October 2026)

Live build `79e351a` / Actions `41198640120` recorded two `table.dom_read_failed` events after pagination at limits 250 and 100 rows, about 10 seconds each, and the probe after failure produced `table_locator_state=not_attached`. This proves only the locator state at probe time, not when the table detached.

The path after clicking now calls `TABLE_VERIFIED_JS` on the **ElementHandle of the paginator owner already checked before the click**, instead of asking Playwright to search again for the old table `Locator`. One browser callback finds the correct table **only under the same owner** and requires exactly one table with a matching `closest('p-table')` / `closest('.p-datatable')`. Only after that are `TABLE_JS` and the full row state read in the same synchronous snapshot. A table wrapper change under the same owner is acceptable when header/group, pagination state, and source count match.

If the owner detaches, no table belongs to it, or more than one table belongs to the owner, capture becomes PARTIAL before rows are merged; `table.identity_refused` emits the limited categories `owner_changed|table_missing|table_ambiguous`. There is no search across the whole page, no repeated click, no extra request, and no widening of the 250/100 or 180-second limits. Stop, single footer, source-total, header/group identity, and MPN remain separate. `ElementHandle.evaluate` has no Playwright locator timeout; the synchronous JS callback remains subject to external limits and must be verified separately live. Synthetic regression-test results do not state Corporate COMPLETE.


<a id="issue-156-pembuktian-owner-filter-periode-dan-ketersediaan-katalog-1-november-2026"></a>
### Issue #156: proof of period owner filter and catalog availability (1 November 2026)

Live build `7a1d143` / Actions `41220217018` still has `MpnSafetyError` on `parent_detail`. The original source still shows an uncleared date filter (`date_filter_present`), while the checked clear control was not found (`mpn_clear_state=absent`). The exact reference sources `ACCOUNTING_TYPE`, `ACCOUNTING_TYPE_DETAIL`, and `PERIOD` are not yet proven bound, and the three parent identity categories still differ. Do not equate an unproven catalog with permission to continue to Detail Transaksi.

When the list source still contains a disallowed filter, the new diagnosis `mpn_period_widget_state=absent|present|ambiguous` counts `#filterPeriodCode` in a `ui-grid` that is proven to have exactly one `p-table`. Clear-button uniqueness alone is not enough: two period widgets with only one clear button are now also refused without clicking. The category emits no label, DOM text, request data, URL, account code, or taxpayer identity.

If the source parent differs from the table projection, the `mpn_mismatch_reference_state` diagnostic distinguishes `all_reference_missing|some_reference_missing|references_observed|no_reference_mismatch` based on **whether the original reference code inventory exists** in the differing field. This diagnosis does not prove label match. All independent mismatches still go through `MpnSafetyError`, including combinations of `accounting_type`, `accounting_detail`, and `tax_period`. The catalog may still come only from the exact original GET with ownership pin, not from `path_variant` or a new request.

Synthetic regression tests cover absent, unique, two-icon, and duplicate-icon widgets, all three reference-availability categories, no Detail click, fail-closed PARTIAL, and allowlisted diagnostic serialization. There is no automatic live replay. Issue #156 stays OPEN until the original source/owner is proven and build-matched acceptance exists.

<a id="kesiapan-dialog-detail-mpn-3-november-2026"></a>
### MPN detail dialog readiness (3 November 2026)

`mpn.preparation_short_page` records a dated preparation response under the 17 December 2026 observation contract (First=0, Rows=10, TotalRecords=10, Index=null, shorter Data). The response must be bound to the action and taxpayer identity; it permits only a clear-date action that has already been verified. Private `preparation-cardinality` evidence does not enter inventory or replay. A second search without a date filter and all inventory pages must satisfy the original count contract; `mpn.inventory_page_cardinality` records pages that pass, with total fixed/frontier mode. The preparation response is not proof that TotalRecords is always the page limit or an exact count.

Rounded terminal frontier: on a nonzero Debit list with size 10, a short page preceded by frontier First+1 can have TotalRecords=First+10 and Index=null. Keep the original value with role rounded-tail-v1. After detail, make exactly one read request with the original query and the next page offset as empty-probe-v1 (origin terminal-probe-v1), including legacy mode. The data must be empty and metadata must satisfy the contract limits; `mpn.terminal_probe_verified` or `mpn.terminal_probe_refused` records the result. Without empty evidence, the result remains PARTIAL. Capture, custody, and replay check identity, duplication, contiguity, and terminal evidence; they do not rewrite TotalRecords.

MPN cardinality refusal records valid First, Rows, TotalRecords, expected/actual row count, Index shape, and diagnostic storage status. Responses that do not pass remain PARTIAL. At most one safe, identity-matching original response is stored in the private trial directory `rejected-cardinality` together with a SHA-256 receipt and normalized request. This evidence is not validated evidence or part of the workbook/Downloads.
A reference catalog variant is recorded only as type count, known count, unknown count, and PERIOD presence; it is not permission to accept a new path.

`mpn.filter_actionability` records fixed controls (zero_value, cancelled, debit_credit), selection/trigger/option/close stage, and readiness category. Matching labels are not clicked again. Disabled controls, loading overlay, click interception, timeout, and suspected renderer/RPC delay are reported without DOM text, selector, identity, token, or response content. RPC/evaluation duration difference is only an indication of delay, not proof of a stuck renderer. Preparation time limit and original query validation still apply.

`mpn.detail_readiness_failed` records one refusal from an existing readiness check. `mpn_ui_stage` distinguishes `detail_dialog`, `detail_title`, and `detail_grid`. The final `mpn_readiness_state` is only one of `unobserved`, `missing`, `hidden`, `visible`, or `ambiguous`; the `mpn_readiness_reason` is only `deadline` or `ambiguous`. `missing` means the already-checked selector produced zero matches, including an existing `:visible` filter on the dialog selector; this is not a statement that no hidden host dialog exists in the document.

`mpn_readiness_budget_ms` is the remaining budget when that readiness call started, limited to 0..5000 ms; `duration_ms` is the call's own duration. All three calls still use one shared five-second deadline. State `visible` with reason `deadline` means the final check result arrived late and still does not allow capture. `unobserved` means no count/visibility result yet, for example while Document identity is still pending. These numbers do not measure pure render time or full detail retrieval duration.

The event uses count/visibility results already read by the gate; there is no additional DOM probe after failure. No selector, caption, URL, exception message, table content, or taxpayer identity. Stop and safety failures from callbacks still take precedence. Other RPC failures retain the existing diagnostic error and are not fabricated as readiness results.

DOM and JSON-first modes still require the same dialog/grid owner before detail fallback. `mpn.capture_failed` still states `parent_detail`/PARTIAL and can now show a more accurate readiness stage. Synthetic test success does not prove a live structural cause or live MPN success. The earlier `catalog_readiness` event only described passive observation at that time; the catalog may later be obtained by an approved adapter with origin `adapter-get-v1` in private evidence. Do not conclude catalog failure from that passive event alone.

`mpn.reference_guard_failed` is recorded when the Document check around reference catalog acquisition still fails until the five-second transaction limit expires. `mpn_guard_error` is only `timeout` (Document evaluation exceeded its limit) or `other`. Retries inside the same transaction do not change ownership evidence: each attempt rechecks owner, scope, and provider before and after RPC. The event contains no exception message, selector, or value.

`mpn.scoped_only_verified` is recorded after the selected-year MPN inventory and details complete and private evidence is reverified. `pages` counts scoped inventory pages processed, including terminal probe when needed, and `mpn_actual_rows` counts validated parents. The event contains no taxpayer identity, filter, or response content, and does not state live acceptance.

<a id="diagnostik-pembersihan-job"></a>
## Job cleanup diagnostics

`jobs.incomplete_cleanup` is recorded once after manual deletion of PARTIAL/FAILED jobs is confirmed. Fields `selected`, `removed`, and `rejected` are counters: respectively the number of approved candidates, jobs actually removed, and the number of **jobs** rejected (`selected - removed`), not the number of reasons. `jobs.incomplete_rejected` includes field `reason` with fixed categories: `active`, `unknown`, `global_recovery`, `deadline`, `seal_or_recovery`, `no_terminal`, `wrong_status`, `recovery`, `changed`, `error`, and `disabled`. `rejected` counts rejected jobs (`selected - removed`), not reason rows; partial results do not get an aggregate reason category. No job ID, path, or free-form message is recorded.

`jobs.prune_attempt` is recorded by auto-clean every time it is called, including when no job is removed. Fields `removed`, `eligible`, `output_gone`, and `no_seal` are counters; `reason` is limited to `removed`, `no_candidates`, `no_eligible_candidates`, `verification_failed`, and `disabled`. `verification_failed` is used for every genuine failure: an interrupted check (timeout or OS error during removal), a candidate whose evidence exists but does not pass verification (source tree changed, workbook changed, seal replaced, fingerprint shifted), and a manually approved candidate that disappeared after preview. This reason always takes precedence over partial success, so one successful removal does not hide one rejection. Old jobs without a seal are skipped as ordinary housekeeping, are not reported as failures, and are counted in the `no_seal` counter; they are never removed by this path. A sealed job whose public output was already manually deleted by the operator can still be removed after the seal schema, job identity, `run.json` hash, source tree digest, and seal/run fingerprint are re-read through the same limited reader and proven; that removal is counted in `output_gone` (part of `eligible`, counted when verification passes—not when removal succeeds—so a failed removal still counts it and reports `verification_failed`). Output ancestry that still exists is pinned under the caller directory guard, and absence of output is rechecked after hashing the source tree and fingerprint, then once more inside verified removal immediately before the first mutation (after the final inventory comparison in `_remove_tree`, with revalidation of any new ancestry); output that reappears or a new ancestry redirect at any point is rejected (fail closed) and the private tree stays intact. The Downloads output folder is never touched. A damaged, oversized, redirected, or Downloads-escaping output path is reported as a failure.
This event does not prove that all old jobs are clean; it records only the result of the check that ran.

`jobs.seal_failed` is recorded at `WARNING` level when completion-seal creation is refused or fails partway. Field `reason` uses fixed categories without job ID, path, or free-form message: `ineligible`, `run_not_object`, `run_mismatch`, `recovery_present`, `downloads_mismatch`, `no_published_files`, `target_escape`, `missing_resume`, `changed`, `run_metadata_too_large`, `run_metadata_malformed`, `run_metadata_budget`, `deadline`, and `error`. For `error`, only the diagnostic error type summary is recorded. Seal failure does not change an already verified export result; a job without a seal is never eligible for auto-clean.

`jobs.run_metadata_refused` is recorded at `WARNING` level by the shared `run.json` reader during sealing, seal verification, or job classification. Field `reason` is limited to `run_metadata_too_large` (byte limit exceeded), `run_metadata_malformed` (invalid JSON/UTF-8, including duplicate keys), `run_metadata_budget` (structure, token, or key limit exceeded), and `deadline` (read/parse time budget exceeded). This event does not include job ID, path, metadata value, or exception message. The optional field `job_metadata_context` distinguishes storage inventory, seal verification, and pruning eligibility without changing security limits. On the sealing path, the same refusal also produces `jobs.seal_failed` with the same reason; both events explain one refusal, not two failed jobs. Identity change or I/O error is still handled fail-closed by the caller; this event is not a list of all verification failures.


To compare list recovery after View on the same tab, start the CLI or application with `SPT_LIST_RESTORE_HISTORY=1` in the process environment. Run the comparison without that variable on equivalent build, SPT selection, detail mode, PDF option, and cache conditions. Check result completeness and the `list_restore_history_enabled` operation limit. Use the `list_restore` phase duration as total recovery. Phases `list_restore_history_navigation` and `list_restore_history_response` are inside that total. History is accepted only when the new list response passes verification. A safe failure returns to ordinary goto and disables the next history attempt.

Event `faktur.csv_encoding_rejected` marks only CSV encoding rejection. Event `pdf.source_rejected` uses `pdf_source_reason` to distinguish unavailable pin, unobserved or ambiguous script, unavailable probe, differing digest, and changed document. Neither contains source values.

<a id="live-acceptance-penghapusan-kkp---16-desember-2026"></a>
<a id="live-acceptance-penghapusan-kkp-16-desember-2026"></a>
### Live acceptance of KKP deletion - 16 December 2026

Build `4d7998a625e17bf6418a1422fc5ca8c87bc9043c`, run `49704200318`. Worker log: deletion API HTTP 200, inventory check before and after completed, terminal COMPLETE (1/1), GUI exit 0; worker duration 220.72 seconds. This is application reconciliation evidence, not separate Coretax UI verification. GUI log records metadata-too-large and deadline refusals; one old `run.json` measured 456,164,303 bytes, exceeding the 128 MiB limit. The exact source of the old refusal cannot be attributed because there was no context field. The fail-closed limit still applies.

Event `kkp.delete_candidates` records only aggregates: `total` inventory, `count` passing status/ownership, `eligible` passing all requirements, and `rejected` as the number not passing local preview (total minus eligible), not a Coretax deletion request refusal. This includes failing status/ownership, duplicate combinations, or invalid identity/code/period. The difference between total and count shows status/ownership failure; the difference between count and eligible shows additional filtering. No caption, identity, or KKP content appears in the log. `consent.replied` for deletion records the number of rows if approved and 0 if rejected. Tax type is not a deletion filter.

Next live preview (build `fbaa1b0`, 16 December 2026) recorded total 61, count 61, eligible 61, rejected 0; the operator cancelled without deletion. Both metadata warnings have `storage_inventory` context, not KKP. For multi-selection, `consent.replied` counts confirmed rows; progress and terminal count verified deletions.

<a id="live-acceptance-penghapusan-jamak---16-desember-2026"></a>
<a id="live-acceptance-penghapusan-jamak-16-desember-2026"></a>
#### Live acceptance of multi-deletion - 16 December 2026

Build `fbc3b9abc1f21f481724d293c51f7fb13127e048`; two batches completed COMPLETE, GUI exit 0. First batch 3/3 of 46 candidates, second batch 43/43 of 43 candidates. All API calls recorded HTTP 200/ok. Consent counts were 3 and 43 respectively, matching terminal. No candidate was rejected in the second batch. Two metadata warnings on the GUI have `storage_inventory` context, not KKP API failure.

| Batch size | Worker duration | After confirmation to completion | Average cycle per row |
| --- | ---: | ---: | ---: |
| 3 | 407.45 s | 320.16 s | 106.31 s |
| 43 | 1,245.76 s | 1,200.74 s | 27.90 s |

After confirmation, batch 43: 43 case reads (199.81 s), 86 list reads (404.45 s), 43 deletions (205.92 s). Total API duration 810.18 s of 1,200.74 s; the remaining about 390.56 s covers browser binding checks, inter-call movement, parsing, and closing. Pre-dispatch phase 300.73 s; post-dispatch 603.55 s (including delete). These phases overlap API duration and are not summed again. All 43 cycles had exactly one list read after deletion; no extra polling or retry timeout was recorded. Latency differences between batches are real; there is no evidence that overhead comes entirely from one function or network. Keep per-row verification. Measure browser guard, parsing, and list reading separately before the next optimization proposal.

<a id="kegagalan-pembersihan-checkpoint-faktur"></a>
## Faktur checkpoint cleanup failure

Event `faktur.checkpoint_retire_failed` marks failure to delete the checkpoint index and failure to deactivate the manifest. The application refuses to continue from a job that has the private retirement marker `faktur-checkpoint.retired`. Already published workbooks remain valid. If the marker also cannot be written, run the browser visibly to retrieve all combinations again from Appportal.

