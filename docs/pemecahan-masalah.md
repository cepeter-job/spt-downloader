<a id="pemecahan-masalah"></a>
# Troubleshooting

[Back to documentation](README.md)

Start from the visible phase and status. Preserve checkpoints and old results. An error or PARTIAL indicates that coverage cannot yet be certified; do not manually change status/JSON to continue.

<a id="setup-dan-runtime"></a>
## Setup and runtime

| Symptom | Checks and actions |
| --- | --- |
| `uv` not found or its version is rejected | Run `uv --version`, match it against the [Python policy](python-314.md), then install/update from a verified official distribution. Do not use a random executable from PATH. |
| Python is installed but the application still prepares the runtime | The worker uses the managed interpreter in the application workspace. Check the patch version, x64, CPython, GIL, and base location; the system Python does not replace this runtime. |
| Only system Python/an old version is available | Use the managed Python at the [production pin](python-314.md#versi-yang-didukung); do not lower the pin so an old interpreter is accepted. |
| Runtime/package download fails | Check the connection, proxy, trusted certificates, disk space, and LocalAppData permissions. Retry after the cause is resolved. Do not disable TLS or pass through raw stderr that may contain proxy credentials. |
| Lock hash does not match | Make sure the checkout/lock/toolchain is correct. Stop installation and check the package origin; do not remove hashes or add exceptions to make setup pass. |
| Tk unavailable during build | Run `python -m tkinter` with the correct interpreter on Windows. Fix the runtime/Tk distribution; do not skip the packaging self-test. |
| Setup stops but there is no ready marker | This is expected behavior after a cancellation/failure. Try preparation again; do not create readiness marker files manually. |

Do not delete the entire `%LOCALAPPDATA%\SPTDownloader` as a first step: that directory also contains private profiles and checkpoints. Identify the problematic runtime/cache subdirectory and save recovery data before any maintenance action that is truly necessary.

<a id="browser-dan-autentikasi"></a>
## Browser and authentication

| Symptom | Checks and actions |
| --- | --- |
| Edge/Chrome not found | Install the selected browser through the official/organizational channel, then retry. The fixture tests use installed Edge; installing generic Chromium does not automatically satisfy `channel='msedge'`. |
| Profile is in use | Close the application-specific automation window or wait for the previous job to finish. Do not kill the personal browser or copy personal profile cookies. |
| Download login not ready | Check the network and the application browser. Manually complete CAPTCHA/MFA or unrecognized forms; a timeout does not prove the password is wrong. An empty account in Pengaturan selects manual mode. |
| Manual login stops on the homepage | The application needs the `ObjectPermitNumber` search control, not just the homepage. Check intranet access and whether the search route actually loads. |
| CAPTCHA/MFA or a new form | Complete the challenge in the visible browser. Form changes require inspection and new fixtures before automatic login is extended. |
| `--reuse-browser` rejected | Use only an HTTP/HTTPS loopback origin without path, query, fragment, or credentials. Do not expose the debugging port to the network. |
| Login succeeds in the browser but headless is rejected | The browser can stay visible when the session transfer is not accepted. Do not force cookie transfer to another origin or profile. |

<a id="dialog-pemilihan-dan-penggantian-hasil"></a>
## Selection and result-replacement dialogs

Decision requests restore a minimized main window before opening a modal
dialog. An already maximized window stays maximized. The dialog still requires
an explicit choice; its appearance does not select SPT or approve file
replacement.

On old builds, a visible main window that cannot be clicked or maximized may be
waiting on a hidden modal dialog. Use Alt+Tab to find the **Pilih SPT yang akan
diunduh** or the result-replacement dialog. If the decision timeout expires, the
run ends ERROR without automatic approval. Preserve checkpoints and start a new
run through the application; do not resend decisions to a job that has already
ended.

<a id="capture-scope-dan-output"></a>
## Capture, scope, and output

On the CLI, an error or Ctrl+C closes command-owned resources and then only
attempts an atomically validated PARTIAL `run.json` checkpoint. The handler does
not export the workbook again. If checkpoint validation/saving fails, the old
files are retained; the exit code stays 1 for an error or 130 for Stop. Check
the private diagnostics and checkpoint, then use `--resume` after the cause is
resolved. An existing workbook may reflect an earlier export; its presence is
not proof that the interrupted run was COMPLETE.

| Symptom | Checks and actions |
| --- | --- |
| NPWP not found or ambiguous | Check the exact 16 digits and account authorization. Do not choose a partial match or remove leading zeroes. |
| NPWP search times out or the portal shows a refusal | Check `search.result` in the [search diagnostics](diagnostik.md#diagnostik-pencarian-wajib-pajak): observed request/response/failure, HTTP status and table state. A 403/429 response during the search window does not yet prove the source of the refusal or bot detection. Follow the portal message and complete the challenge manually under authorized access; header masking is not a verified fix. |
| Year cannot be determined | Look at the metadata in the private checkpoint. New source patterns must be understood and tested; do not silently exclude records. |
| Source count changed or does not match | Start a new inventory in a new folder and check Audit. Resume uses the same inventory, so it is not a replacement for reconciling a changed list. |
| Checkpoint has a different scope/provenance | Choose the correct checkpoint or create a new run. Do not edit checkpoint IDs/scope or merge data across taxpayers. |
| Unrecognized detail view/layout | Keep PARTIAL/BLOCKED. Inspect the authorized structure privately, then create synthetic fixtures and clear read selectors. |
| PARTIAL after inventory-only/detail-limit/page limit | Check the deliberately used limits. COMPLETE requires the entire supported scope; raising progress numbers does not change data completeness. |
| Old SPT Badan at the detail stage | Compare `list_restore`, `detail`, `table`, and `pdf` in the worker log. Large tables are still read until the row count matches the source. An already-maximum page size does not need to be reselected; this avoids repeated requests, not a guarantee of server duration. See [per-table measurements](diagnostik.md#pengukuran-per-tabel-dom). |
| Financial report PDF not downloaded | Check Audit and the attachment status. The combined label `a. 1. Laporan Keuangan/Laporan Keuangan yang Telah Diaudit*` is recognized, including filename links in the table clearly bound to that label. Besides ordinary PDF hrefs, the [supported Unduh FinancialStatement control](pdf-keuangan-post.md) may use one verified POST. Unrecognized builds/controls, changed identity, ambiguous labels, or invalid responses stay PARTIAL. Do not guess endpoints or use document-generation buttons as a fallback. |
| Value cannot be represented in Excel | Preserve the JSON source. Check the reported field location; do not truncate text, round numbers, or silently remove source characters. |
| Workbook locked or rollback blocked | Close the relevant workbook in Excel, save the staging/backup directory, then re-export from the capture to a new folder. Do not delete the reported recovery data. |
| Old output differs in NPWP/year/basis/file set | Use a new folder. Old Excel headers are checked even when `run.json` is newer. |
| Downloads cannot be written or path is rejected | Check Known Folder, permissions, network-location connectivity, and junction/symlink. Do not silently redirect to another directory. |
| Excel links do not work | Make sure the entire workbook set is together and its names are unchanged. Check the listed target files/sheets; do not copy only `resume.xlsx`. |

<a id="tes-dan-ci"></a>
## Tests and CI

If the Windows installation step fails with **`Failed to create Python minor version link directory`** and **`os error 267`** after the cache was successfully restored, check the `ci_python_cache.py` report in the bootstrap step. The fix applies only to minor aliases in the runner cache; do not delete user application directories, lower the Python pin, or disable hash verification. The cache-restore test in the production job must pass before this failure is declared resolved. See the [CI cache policy](ci-dan-rilis.md#cache-dan-cpu).

GUI tests that fail because the display is unavailable, Edge is missing, or Windows APIs are run on Linux are environment issues that must be distinguished from behavioral failures. Use the [appropriate workload](pengembangan.md#pengujian-lokal); portable success does not yet close the Windows gate.

If a new test only appears on the Windows workload, that is the test selector's conservative default. Classify it as portable only after checking all its fixtures/dependencies. Do not add broad skips just to make the matrix green.

A cache miss is valid and must still produce an install from the lock. If the cache is suspect, compare jobs with the correct key and a fresh install; do not put `.venv` or browser profiles into the cache. An advisory audit that fails to connect stays unverified and must be repeated after the service is available.

For Python 3.14.8 production, record the actual GUI and worker versions used, import/wheel/Tk/PyInstaller errors, and the first failing workload. Fix compatibility in a targeted way; do not use `continue-on-error` to skip tests.

<a id="melaporkan-bug-tanpa-data-rahasia"></a>
## Reporting bugs without confidential data

Follow the single [collect relevant logs](diagnostik.md#mengambil-log-yang-relevan) procedure:
record the build, phase, actions and synthetic reproduction; select only the logs
needed and review their contents before sharing. Do not send LocalAppData folders,
checkpoints, workbooks, profiles or real portal screenshots to public reports.
Real-data inspection requires separate authorization and a private path.

