<a id="rencana-pengembangan-ci-dan-persiapan-python-314"></a>
# Development plan, CI, and Python 3.14 preparation

**Goal:** merge the audited desktop application into `main`, strengthen reproducible builds, and prove Python 3.14 readiness without replacing the production runtime before the migration gates are complete.

**Basis:** desktop `013dd196c2a41384cae515aed5f5a1ed8b9cfb42`, audit PR #1 and #2. The user has authorized implementation, PRs, merges, and deletion of completed branches.

<a id="keputusan-desain"></a>
## Design decisions

- Production uses managed CPython 3.11.17; the candidate uses 3.14.8. Both are tested on Linux and Windows, including Tk, browser fixtures, native processes, and frozen executables. uv is pinned to 0.12.22 so the download catalog includes the production patch.
- Direct dependencies stay easy to review in `requirements*.txt`. Transitive locks in `locks/` store versions and hashes; installation uses `--require-hashes`. Worker locks become part of the source allowlist and the runtime fingerprint.
- CI always produces one aggregate status. Known documentation changes may skip expensive work; unknown files trigger full testing. Portable tests, Windows tests, dependency audit, and packaging are separate. The matrix is limited to two jobs per group; Windows tests that use shared state stay serial.
- Cache is only for package/interpreter downloads. Keys separate OS, architecture, Python version, dependency role, and lock contents. Cache writes and attestation are restricted to trusted `main` events.
- Detailed progress counting reads each result once. Verified numbers still follow the capture/checkpoint callback order; COMPLETE certification still requires existing output verification.
- Branch cleanup runs after `main` CI passes. Only completed PR branches from the same repository whose SHA still matches and that are already ancestors of `main` may be deleted. Default, protected, or open-PR branches are retained.
- Development documents and comments explaining security decisions use Indonesian. Source identities, output contracts, and read-only boundaries are unchanged.

<a id="urutan-implementasi-dan-bukti"></a>
## Implementation sequence and evidence

1. Integrate the desktop through PR #3. Check CI, CodeQL, and tree equality with the verified baseline.
2. Create hashed locks and validate interpreter selection. Test version/hash failures and the worker allowlist.
3. Split CI workloads and add routing checks, aggregate status, artifacts, and branch cleanup. Test fail-closed behavior with synthetic metadata.
4. Add linear-cost and progress-accuracy regressions, then fix the implementation.
5. Write setup, architecture, contribution, CI/release, troubleshooting, migration, and manual acceptance guides.
6. Run portable tests, independent cross-review, then Windows tests and builds of both versions on the final PR. Read back artifacts by run/SHA/ID and check digests, manifests, allowlists, licenses, and self-tests.
7. Merge only after the gates pass. Check post-merge CI, attestation, and the remote branch list. Report boundaries that still require a Coretax account or an official signing certificate.

<a id="batas-penerimaan"></a>
## Acceptance boundaries

No credentials, browser profiles, real NPWP, or tax outputs in commits, caches, or artifacts. Browser tests use synthetic HTML. SHA-256 and build-provenance attestation are not replacements for an Authenticode certificate. Real Coretax account testing requires user-granted authorization and scope.

