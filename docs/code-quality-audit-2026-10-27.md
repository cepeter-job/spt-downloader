<a id="catatan-audit-kualitas-kode-dan-test-graveyard"></a>
# Code quality audit notes and test graveyard

Created: 2026-10-27
Branch: `chore/code-quality-gate-improvements`
Base: `origin/main` (`3e46baec`)

<a id="ringkasan-sinkronisasi"></a>
## Synchronization summary
- Local workspace synced to the latest `origin/main` commit (`3e46baec`).
- Working branch created from `origin/main`.

<a id="temuan-regression-test-graveyard"></a>
## Test graveyard regression findings
- 10 test files contain skip/xfail.
- Most are `@pytest.mark.skipif(sys.platform != 'win32', ...)`
  or `pytest.skip(...)` because the runtime is unavailable.
- No test is skipped without a reason.

<a id="temuan-kualitas-kode"></a>
## Code quality findings
- `ruff` F821/F822/F823: passed.
- Expanding the ruff selection to B/SIM/C4/UP/RET/RUF/PERF produced **254 violations** across 31 codes.
- Autofix touched 77 files (~496 lines) — too risky for one PR.
- Rules kept minimal: F821/F822/F823 + E9/W6.

<a id="rencana-tindak-lanjut-disarankan"></a>
## Follow-up plan (recommended)
1. This PR: add `pyproject.toml` and keep the minimum ruff gate. ✅ (PR #131)
2. PR `fix/broad-exception-handling`: narrow structural handlers and keep the type/frame sanitizer `error=exc` that does not read exception messages; DOM/inventory checkpoints use fixed failure categories. Probe drivers and diagnostic lookups remain defensive. Regression verification and the opt-in hook must be completed before merge.
3. PR `chore/ruff-bugbear`: fix B007/B008/B023 (12 issues, all potential bugs).
3. PR `chore/ruff-simplifications`: fix SIM102/SIM105/SIM117/SIM300.
4. PR `chore/ruff-pyupgrade`: replace `datetime.timezone.utc` -> `UTC`, string formatting, etc.
5. PR `chore/ruff-comprehensions`: C401/C408/C414/C416/C420.
6. PR `chore/ruff-return`: RET501/502/503/505.
7. PR `chore/ruff-ruf`: RUF005/RUF012/RUF015/RUF021/RUF100.
8. Consider adding `mypy` after the gates above are clean.
9. Consider pre-commit hooks after the gate is stable. ✅ Done (`.pre-commit-config.yaml` added; ruff check + trailing-whitespace + check-added-large-files; optional).

<a id="tindak-lanjut-kepemilikan-konfigurasi-2026-10-29"></a>
## Configuration ownership follow-up (2026-10-29)

Issue #130 item 2 and #134: remove only the duplicated `[tool.coverage.*]`
entries from `pyproject.toml`. `.coveragerc` remains the coverage source that
CI selects via `--rcfile=.coveragerc`, including the `RUNNER_TEMP` requirement
for the data file. pytest defaults stay in `pyproject.toml`; lint rule selection
stays in `ruff.toml`. Thresholds, omits, locks and CI commands are unchanged.
The Ruff migration and package metadata version policy are separate work.
Runner parity and full CI evidence are recorded on the changing PR; the
historical audit numbers above are not a recomputation of this baseline.

<a id="file-hasil-audit"></a>
## Audit result files
- `C:\Users\kpp096\AppData\Local\hermes\cache\scratch\code_quality_report.md`
- `C:\Users\kpp096\AppData\Local\hermes\cache\scratch\ruff_autofix_diff.patch`

