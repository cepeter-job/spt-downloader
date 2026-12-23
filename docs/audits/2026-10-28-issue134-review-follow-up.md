<a id="tindak-lanjut-review-audit-desain-dan-hygiene-134"></a>
# Follow-up to the design and hygiene audit review (#134)

[Back to documentation](../README.md) · [Issue #134](https://github.com/cepeter-job/spt-downloader/issues/134)

The attached audit used baseline `b11a41c1`; the first implementation follow-up
is based on `main` `54ab897b`, after PR132–137. This note corrects the
recommendations for subsequent work. Historical documents and the original
audit attachments are not rewritten. Source/AST checks are not evidence of
execution, comprehensive security, startup speedup, Coretax acceptance or
interactive Excel acceptance.

<a id="koreksi-yang-digunakan-dalam-rencana-kerja"></a>
## Corrections used in the work plan

1. **D1: eager, lazy, and package are three different things.** The controller
   imports `coretax_json` at module level. The `coretax_corporate_projection`
   import is inside the adapter function, while `scripts.ci_runtime` is only
   called via `--runtime-self-test`. An AST graph that includes all imports
   inside functions shows possible dependencies, not modules that are
   automatically loaded when the GUI opens. PyInstaller may still include those
   imports in the package. Startup/memory measurements and artifact contents
   are required before claiming impact.
2. **D2: filesystem helpers are not the only recovery path.**
   `publication_recovery._recover_one` uses `coretax` and `output` for file
   checks/recovery. Moving only `_atomic_checkpoint`, `_directories` and
   `_safe_path` does not remove all backend dependencies. The worker does
   require a browser. The first goal is clear helper ownership; full recovery
   separation requires separate mapping and testing.
3. **H1: version metadata needs a decision, not a confirmed build diagnosis.**
   There is no explicit version source in pyproject. However,
   [setuptools84.2.1](https://github.com/pypa/setuptools/blob/v84.2.1/setuptools/config/pyprojecttoml.py#L286-L293)
   skips version retrieval without dynamic configuration, and
   [version metadata](https://github.com/pypa/setuptools/blob/v84.2.1/setuptools/_distutils/dist.py#L1182-L1183)
   has fallback 0.0.0. This does not prove the overall PEP517 build succeeds or
   fails. The current EXE build uses PyInstaller; version changes must follow a
   deliberate policy and preserve build-info.
4. **Re-export does not guarantee monkeypatch compatibility.** Check the names
   each caller looks up. The `test_selected_resume_recovery` test patches
   `coretax_resume._atomic_checkpoint`; import/call-site changes must still
   prove that the race is triggered. Aliases on the old owner alone are not
   enough.
5. **Metrics and durations must be bound to evidence.** State the commit, file
   list, AST/complexity/cycle counting rules and reproduction commands. No
   portable<60 seconds promise before the new suite is measured on a runner. All
   tests still run on Windows; adding portable adds Linux feedback.

Sources checked: `coretax_json.adapt_corporate_detail`, `spt_gui.main`,
`publication_recovery._write/_recover_one`, the `spt_desktop.output` import,
`build_desktop.build_command`, and the selected recovery tests. Original
baseline details and pinned source links are available in issue134; the latest
source remains the authority for every subsequent PR.

<a id="urutan-dan-batas-implementasi"></a>
## Implementation order and boundaries

First fix the CLI handler: on error/Stop, save a validated PARTIAL checkpoint
atomically, without calling the exporter again from the handler. Close
CLI-owned resources without masking the original failure; interrupts still exit
130 and errors exit 1. See the
[design](../superpowers/specs/2026-10-28-cli-failure-recovery.md) and
[test plan](../superpowers/plans/2026-10-28-cli-failure-recovery.md).

After that, issue134 still tracks version policy, coverage/dead-import
duplication, AGENTS navigation, helper extraction, portable/lint expansion and
TypedDict. The decisions on tax-domain separation, worker allowlist, identity
literals, Stop and the COMPLETE/PARTIAL gate are retained. The hash reader has a
different script-provider policy in addition to the 4/5MiB limits; unification
must not accept fetch/preload evidence on branches that require a
script-initiator.

PR137 improved MPN verification cost with an ordered iterator. That change is
retained; the CLI refactor grants no new capture or publication permission.

