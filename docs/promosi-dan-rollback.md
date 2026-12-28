<a id="promosi-release-dan-verifikasi-rollback"></a>
# Release promotion and rollback verification

[Back to CI/release](ci-dan-rilis.md)

[release-promotion.yml](../.github/workflows/release-promotion.yml) provides
opt-in promotion from the **exact artifact ID** of a successful `main` push
build. The default `publish=false` only prepares a candidate with reviewable
evidence. The workflow does not rebuild the application and does not use
artifacts from PRs, forks, build dispatches, failed runs, or other attempts.

Promotion accepts the current eight-file format, including `update.json`, which
must be identical to `build-info.json`, and the previous seven-file format to
preserve historical rollback. Old artifacts with only five files still do not
meet this promotion schema. Both require the same five attestations;
`update.json` in the new format is covered by the manifest checksum and the
attested ZIP digest. The seven-file format is only for distribution
compatibility and historical rollback: **legacy artifacts do not contain
`update.json` and must not be used as the source of the Cloudflare update
manifest**. For manifest publication, select only verified eight-file
artifacts from a `main` push. Workflow availability and synthetic tests do not
prove that a production release has been published or that a rollback on a
user machine has been performed.

<a id="identitas-dan-gate-sumber"></a>
## Identity and source gates

The operator enters the run ID, attempt, 40-character commit, artifact ID and
`source_python_version` from one successful `main` build. The source version must be
written in full as ASCII digits `major.minor.patch`, without leading zeros or a
suffix. Its value does not use the latest production pin default: promotion and rollback
must stay bound to the original build version. The verifier reads the run metadata, all jobs on that
attempt, and the artifact metadata. Route, portable, every Windows shard of the
current twelve-shard plan, audit, package, provenance and the combined check
must succeed exactly once on the same identity, and the job list must match that
plan exactly. Schema 2 receipts record the twelve-shard plan; schema 1 receipts
remain verifiable for historical rollback because the retained bytes are
reverified in full. Artifact name, size, SHA-256 digest, branch, source repository and expiry
status are checked before the archive is downloaded.

The ZIP digest and size are checked before extraction. The ZIP must contain exactly seven
(legacy) or eight (new) distribution names; paths outside the root, extra
directories, links, duplicate names, encryption and out-of-bounds sizes are rejected.
The checksum manifest covers six (legacy) or seven (new) payloads. In the
new format, `update.json` must also match the source commit, run ID, and
attempt; the frozen self-test core, build identity, and SBOM binding to the
executable are always verified. The release
verifier uses a stable delivery contract; recovery of an old release does not
depend on the GUI control list in the latest source.

The following five subjects must have matching provenance:

| Subject | Function |
| --- | --- |
| `SPTDownloader.exe` | Binds the final executable bytes. |
| `SHA256SUMS.txt` | Binds the six-file (legacy) or seven-file (new) distribution manifest, including `update.json` in the new format. |
| `build-info.json` | Binds the commit, run ID and attempt embedded in the application. |
| `distribution-sbom.json` | Binds the native inventory and worker scope. |
| `SPTDownloader-Windows-x64.zip` | Binds the original Actions archive bytes, including after its retention expires. |

Verification uses `gh attestation verify` with the repository, workflow signer
`.github/workflows/windows-build.yml`, source ref `refs/heads/main`, source digest,
signer digest and self-hosted runner rejection. Bundles are saved and then
re-verified; previous verification-result JSON does not replace signature checks.
These options follow the [official GitHub CLI manual](https://cli.github.com/manual/gh_attestation_verify).
Bundle download follows [gh attestation download](https://cli.github.com/manual/gh_attestation_download).

<a id="menyiapkan-kandidat-tanpa-publikasi"></a>
## Preparing a candidate without publication

Use GitHub Actions → **Verify or promote a retained Windows release** →
**Run workflow**, select `main`, fill in the source identity and new tag, leave
`rollback_tag` empty and `publish=false`. Equivalent CLI invocation:

```powershell
$SptRepo = "cepeter-job/spt-downloader"
$SptRun = "GANTI_RUN_ID"
$SptAttempt = "GANTI_ATTEMPT"
$SptCommit = "GANTI_SHA_MAIN_40_KARAKTER"
$SptArtifact = "GANTI_ARTIFACT_ID"
$SptPython = "GANTI_VERSI_PYTHON_BUILD_ASAL"
$SptNewTag = "v2026.10.22"
gh workflow run release-promotion.yml --repo $SptRepo --ref main -f source_run_id=$SptRun -f source_run_attempt=$SptAttempt -f source_commit=$SptCommit -f source_python_version=$SptPython -f artifact_id=$SptArtifact -f tag=$SptNewTag -f publish=false
```

This command triggers verification on the runner; it does not run the product on the
operator's computer. Read back the resulting dispatch run and match all inputs and
the workflow SHA. The `release-candidate-<workflow-sha>-attempt<nomor>` artifact contains the original
ZIP, source receipt, verification results, five Sigstore bundles and the asset manifest.
This candidate has a 14-day retention. There is no new release/tag yet and no
real-account acceptance claim.

<a id="publikasi-eksplisit"></a>
## Explicit publication

After the candidate and its identity are reviewed, redispatch with the same inputs and
`publish=true`. The verify job still runs in full. The publish job is only available from
`refs/heads/main`, has `contents: write` and `attestations: read`, and
reads the candidate using the verify job's output artifact ID on the same run.
The verify job has only `contents: read`, `actions: read` and `attestations: read`.

The publisher re-verifies the candidate and all five signatures before any remote mutation.
Existing tags/releases are rejected. A new ref is created create-only at the source
SHA, then REST `POST /releases` creates a draft and returns the release ID.
The same numeric ID is used for asset upload, draft readback, publication status
change and final readback. The release lookup endpoint by tag is only
used for published releases, not to find a new draft.
Each draft asset is downloaded back by asset ID, its digest/size checked,
compared with the candidate, and verified again. Immediately before publication,
the tag must still point directly to the same source SHA; a tag that moved or
changed into an annotated tag stops the process with the draft kept private.
Only afterward is the draft published as the latest release; assets and tag
are read back after publication.

There is no force-update, `--clobber`, automatic deletion or replacement of an old
release. If publication fails midway, the draft/tag already created are left for
review; do not assume a rerun can overwrite them. The process follows the
[REST create/get/update release](https://docs.github.com/en/rest/releases/releases),
[upload release asset](https://docs.github.com/en/rest/releases/assets#upload-a-release-asset)
and [gh api](https://cli.github.com/manual/gh_api) file/JSON input contracts.
Tag checks do not atomically lock the ref during the publication request.
Release immutability and tag protection are separate GitHub
settings; the workflow does not enable or assume those settings.

GitHub restricts release create/update when the target commit has changes to
`.github/workflows/` files compared with the current default branch. The operation
may require `Workflows: write` permission, which is not available to `GITHUB_TOKEN`.
As a result, re-promoting an old source may stop with 403/404 even though all
bytes and signatures are valid. Candidate verification and old-release readback remain
available; the workflow does not automatically swap tokens or expand permissions. A blocked
publication requires a maintainer decision and separately authorized manual
credentials/procedure. This boundary follows the
[create-release permission requirements](https://docs.github.com/en/rest/releases/releases#create-a-release)
and [update release](https://docs.github.com/en/rest/releases/releases#update-a-release).

<a id="memeriksa-dan-menggunakan-release-terdahulu"></a>
## Inspecting and using a previous release

Fill `rollback_tag` with the previous release tag, the source identity with the original run,
attempt, SHA, artifact ID and `source_python_version` recorded on that release receipt,
and `publish=false`. Fill `tag` with a safe new recovery-candidate name. This path
reads release assets by ID and verifies tag → commit, asset digest,
manifest, payload identity and all five provenance bundles. It does not require
the old Actions artifact or run to still be available.

After successful verification, the operator may choose the old release executable for
distribution according to the authorized acceptance procedure. If old bytes must be republished
as the latest release, use a **new tag** and `publish=true` if the
release create/update permissions for that source commit are sufficient; the source and
old bytes stay the same, and the previous release remains intact. Executable recovery
does not automatically downgrade, delete output, change checkpoints,
replace the credential store, or claim user-data compatibility. Record the
build identity to be recovered and verify the acceptance scope
according to the [manual acceptance guide](penerimaan-manual.md).

Delivery tests use clearly synthetic metadata, archives and signature adapters
to prove wrong-source rejection, byte/receipt/bundle changes, draft readback
failure, a tag changed before publication, release ID binding and
publish attempts outside main. The source Python version is tested separately from the
current production pin. These tests do not present
synthetic signatures as valid GitHub signatures. Real promotion success
requires a dispatch run that reads and verifies actual GitHub attestations;
real rollback acceptance requires separate evidence on an authorized target.

