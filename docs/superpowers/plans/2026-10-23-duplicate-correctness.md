<a id="perbaikan-correctness-dari-audit-fungsi-duplikat"></a>
# Correctness fixes from the duplicate-function audit

Goal: unify the PPh21/Unifikasi percentage contracts and the build identity
that differs between CI and runtime. The user authorized PR creation and
merge. Initial baseline: `8391dde2fa78afdbcc9f2ee07502d4f603fa15ee` (PR #88).

<a id="kontrak-dan-implementasi"></a>
## Contracts and implementation

The pure parser in `coretax_template_cells.py` returns an
`(fraction, valid)` pair. PPh21 and Unifikasi still handle cell writing and
their respective mapping audits. Preserve blanks, ASCII digit syntax with an
optional decimal comma, the 0–100 range, a maximum of 15 source coefficient
digits before division, and float conversion that preserves decimal values.
Reject nonzero subnormal results according to the Excel limits already
enforced by `coretax_exporter.validate_excel_value`. Unsafe values stay
literal and unresolved; checkpoints are unchanged. The Badan percentage
grammar is separate.

The pure predicate schema in `spt_desktop/build_info.py` is used by the
runtime reader and the CI validator. Preserve exactly four fields, schema
integer 1, a 40-digit lowercase hexadecimal commit, a positive 1–24 digit run
ID, and a run attempt integer 1–1.000.000. Booleans are not valid integers.
Runtime still returns `None`; the CI adapter still raises `ValueError`. File
checks, bounded reads and unknown diagnostics remain in effect.

<a id="urutan-kerja-dan-bukti"></a>
## Work order and evidence

1. Review PR #88, the main baseline, and the PR #93 interaction. The two
   shared modules are already in `WORKER_FILES`; no new dependency or route
   is needed.
2. Add regressions to four existing test modules. Push the test commit first
   and confirm the intended failures on GitHub runners. The saved export
   checks cell values/types, unresolved audits and unchanged sources.
   Identity tests check the producer and both readers.
3. Implement both shared functions, preserve the adapters, and record the
   actual contracts in `AGENTS.md`. Review the diff independently.
4. Run the existing PR pipeline without workflow changes. CI identity tests
   also go into portable; export and diagnostics go into the combined two
   Windows shards. Verify source/frozen self-tests, test inventory,
   checksums, metadata, and artifact bootstrap by exact artifact ID.
5. Check main/other PRs again before merge. Integrate new changes if any,
   wait for evidence for the final combined tree, then merge the verified
   head. Record commit/run/artifact in the PR description.

All pytest, product imports, builds and EXE execution only on GitHub
runners per `AGENTS.md`. Locally only AST/source checks and artifact
hash/metadata. RED/GREEN evidence is kept in commit history and the PR
description, so no documentation commit is needed after every run. Windows
cleanup audits and other duplicate refactors remain separate work.

