<a id="kebijakan-produksi-cpython-314"></a>
# CPython 3.14 production policy

[Back to documentation](README.md)

This guide contains the pin table, lock rules, migration and rollback. For setup/test/build commands use [development](pengembangan.md); for pipeline results and distribution bytes use [artifact verification](ci-dan-rilis.md#memverifikasi-artifact).

<a id="versi-yang-didukung"></a>
## Supported versions

| Component | Production pin | Contract |
| --- | --- | --- |
| Windows GUI and executable | **CPython 3.14.8**, Windows x64, GIL enabled | Single profile: `production`. |
| Worker on user machines | **Managed CPython 3.14.8**, Windows x64, GIL enabled | Created by `uv` under LocalAppData, not the system Python. |
| CLI `setup.cmd` | **Managed CPython 3.14.8**, Windows x64, GIL enabled | Same version as the GUI/worker. |
| `uv` | **0.14.0** | Exact pin for the managed Python catalog, build, and lock installation. |

The source of truth is `PYTHON_PROFILES`, `UV_VERSION`, `RUNTIME_LOCK`, and `WORKER_FILES` in [spt_desktop/runtime.py](../spt_desktop/runtime.py). The `candidate` evaluation profile has been retired: it must not become a distribution path or a quiet way to select 3.11. `build_desktop.py`, the `scripts/ci_route.py` matrix selector, the `scripts/ci_runtime.py` worker test, and `setup.cmd` use a single production version.

This change replaces the old **3.11.17** production profile. Earlier plan/audit documents may still record the version used when those experiments were run, but they do not determine the new distribution version.

The exact patch version, CPython, 64-bit, and GIL enabled must be proven. Minor version alone, a free-threaded interpreter, a 32-bit build, or a system Python available on PATH is not a substitute. `uv` uses the download key `cpython-3.14.8-windows-x86_64-none`; when finding an installed interpreter it uses the request `3.14.8+gil`. Those download and discovery requests remain explicit; the [Python 3.15 default in uv 0.13.0](https://github.com/astral-sh/uv/releases/tag/0.13.0) does not change the application production pin. Managed distributions are still verified through interpreter metadata, not only the download package name.

<a id="migrasi-mesin-yang-sudah-memiliki-python-311"></a>
## Migrating machines that already have Python 3.11

There is no need to delete `%LOCALAPPDATA%\\SPTDownloader`, browser profiles, checkpoints, or tax result files. Run the production 3.14.8 executable produced by CI according to the [artifact verification](ci-dan-rilis.md#memverifikasi-artifact) instructions. When the application needs a worker:

1. `ensure_runtime` checks the worker source bytes, locks, Python version, and uv, then retests the actual interpreter, package versions, architecture, GIL status, and managed interpreter location.
2. The old 3.11.17 worker does **not** meet the new profile, even if the `runtime-ready.txt` file still exists. The old readiness marker is rejected; the worker environment under `runtime` is rebuilt using 3.14.8 with `uv venv --clear`.
3. Dependencies are reinstalled from `locks/runtime.txt` with SHA-256 hashes and wheels only. A new readiness marker is created **after** all checks pass.
4. Failure/Stop is not treated as ready; setup can be retried. Worker changes must not remove profiles, checkpoints, exports, or recovery data stored in other directories.

Running jobs should be completed or stopped normally before replacing the executable. Do not run the old and new GUI for the same user job at the same time. A connection to Python/dependency downloads is required on first use after promotion.

<a id="dependensi-dan-lock"></a>
## Dependencies and locks

| Input | Verified lock | Purpose |
| --- | --- | --- |
| `requirements.txt` | `locks/runtime.txt` | Playwright/openpyxl runtime and worker transitives. |
| `requirements-test.txt` | `locks/test.txt` | Synthetic suite dependencies. |
| `requirements-build.txt` | `locks/build.txt` | PyInstaller, uv and all build requirements. |
| `requirements-audit.txt` | `locks/audit.txt` | Isolated audit tooling. |

<a id="memperbarui-dependensi-dan-lock"></a>
### Updating dependencies and locks

All direct versions are pinned and transitive locks use SHA-256 hashes. Universal
resolution and wheel requirements are not relaxed just because of a new Python. When
upgrading a package, update all four locks with [scripts/update_locks.py](../scripts/update_locks.py)
and review the changes separately. Put `uv==0.14.0` on `PATH` using an absolute
directory. The updater checks its version and no longer accepts `--uv`.
The lock regeneration module
imports the product runtime; the following example is a runner reference under the
[AGENTS execution limits](../AGENTS.md#verification), not a local command for
that restricted work:

```powershell
.venv/Scripts/python.exe -m scripts.update_locks --check
uv pip sync --python .venv/Scripts/python.exe --require-hashes --only-binary :all: locks/build.txt
```

For an explicitly approved lock update, run
`.venv/Scripts/python.exe -m scripts.update_locks` on a prepared Windows runner,
then repeat with `--check`; on Linux use `.venv/bin/python`.
The main CI only runs `--check`, so it does not rewrite locks for
contributors. Use `--upgrade` only when a transitive version must be raised
intentionally. Hashes confirm package integrity, not the absence of advisories;
security checks remain mandatory.

`playwright==1.66.1` requires `pyee>=13,<15`; the production profile pins `pyee==14.0.0` on the CPython 3.14.8 production profile. Lock regeneration uses the exact production version so that it does not include the unsupported Python 3.11 branch, while still using universal resolution, wheels only, and SHA-256 hashes.

<a id="verifikasi-produksi"></a>
## Production verification

Start with the [GitHub Actions verification flow](pengembangan.md#alur-verifikasi-melalui-github-actions).
Runner command references include [Windows setup](pengembangan.md#setup-windows-dengan-powershell),
[test workloads](pengembangan.md#pengujian-pada-runner), and [source/frozen build](pengembangan.md#membuat-executable-windows).
For portable only, use [Linux setup](pengembangan.md#linux-atau-container).
Those examples remain subject to the [AGENTS.md](../AGENTS.md#verification) execution limits.
Do not copy a second command list here when updating pins.

Toolchain changes also require `scripts.ci_runtime --profile production`
through the build environment interpreter. This check tests a fresh managed
install and ready-state reuse without an account, using the Windows job's
`RUNNER_TEMP` scratch directory. A readiness marker alone is not proof that the interpreter/packages are still correct.

CI binds the full Windows suite, portable subset, lock/audit, worker bootstrap,
source/frozen and artifact readback to the same commit. Linux does not prove
Tk/Edge, Windows APIs or native rollback. The complete artifact criteria are explained
once in [CI and release](ci-dan-rilis.md#memverifikasi-artifact).

<a id="batas-dan-langkah-kembali"></a>
## Limits and rollback steps

Technical migration is not the same as acceptance on the actual Coretax portal. Edge fixtures, GUI self-tests, and synthetic workbooks do not prove access, login, or real SPT results. Authorized Windows and Coretax acceptance still follows the [manual checklist](penerimaan-manual.md), and may be done after other features/UI are merged.

Rollback uses only artifacts explicitly selected and verified for the recovery scope; check commit, checksum, output compatibility and feature limits. The 3.11.17 artifact in [PR #6](https://github.com/cepeter-job/spt-downloader/pull/6) is historical migration evidence, not an automatic recommendation for current installation or a guarantee that its download is still available. There is no 3.11 profile in active builds. Stop all jobs before switching executables; do not copy a ready environment, delete profiles/results/checkpoints, or replace tax files to force a downgrade.

The executable does not automatically have an Authenticode signature. Provenance/checksum do not replace a publisher certificate. Branch rules, code signing, and real-data acceptance are gates distinct from unit/CI success.

