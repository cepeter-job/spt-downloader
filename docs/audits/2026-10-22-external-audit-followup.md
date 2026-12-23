<a id="tindak-lanjut-audit-eksternal-22-oktober-2026"></a>
# External audit follow-up — 22 October 2026

The external audit was checked against upstream
[`44969fcd73534153f5b656ec5ee9f5c8f11f42f4`](https://github.com/cepeter-job/spt-downloader/commit/44969fcd73534153f5b656ec5ee9f5c8f11f42f4).
The `main` build [39728441622](https://github.com/cepeter-job/spt-downloader/actions/runs/39728441622)
succeeded after PR #72 was merged. This note separates repository changes,
settings that were actually read, and operational evidence still required.

<a id="pengaturan-yang-diverifikasi"></a>
## Verified settings

The administrative check on 22 October 2026 found the following results. Alert
counts are a snapshot at check time, not a guarantee that no new findings
exist.

| Control | Check result |
| --- | --- |
| Private vulnerability reporting | Originally disabled; enabled and read back as `enabled: true`. |
| Dependabot alerts | Enabled; the check endpoint returned HTTP 204. No open alerts. |
| Dependabot security updates | Already enabled. |
| Secret scanning and push protection | Both already enabled. No open secret scanning alerts. |
| CodeQL | Default setup for Python and Actions, query suite `default`; no open alerts. |
| Actions default permissions | `read`; the workflow `GITHUB_TOKEN` is not allowed to approve PRs. |
| Old workflow registrations | Six workflows with no files on any branch at check time were disabled; each read back as `disabled_manually`. |

The disabled registrations are `browser-fixture-profile.yml`,
`p2-dialog-evidence.yml`, `p2-performance-evidence.yml`,
`pr20-50-reconciliation-evidence.yml`, `sso-fixture-diagnostic.yml`, and
`t5-native-visual-probe.yml`. No runs were active at disable time. Run history
is retained. UI workflows still present on the work branch, production builds,
release promotion, and manual benchmarks remain available.

Account notification preferences, actual email/web receipt, backup
maintainers, and form checks from the external reporter's account have not
been verified. The administrative connection has no access to account
notifications; there is no automatic scope expansion of credentials. Use the
[notification procedure in SECURITY.md](../../SECURITY.md#notifikasi-dan-bukti-penerimaan)
to close that evidence. Enabled scanning settings do not prove that anyone
receives or acts on their notifications.

<a id="perubahan-repository-dan-batas-penerimaan"></a>
## Repository changes and acceptance limits

The follow-up PR adds an undefined-name Python lint, portable-subset coverage
reports without a percentage threshold, and explicit capture of GUI self-test
callback variables. Tool dependencies are pinned and use hashes; lock
freshness checks, complete inventory, both Windows shards, packaging, and
provenance remain gates. Workflow mutation tests reject lint removal, changed
test selection, masked exits, missing reports, and overly broad artifact
paths.

Runner results on the PR head are the acceptance evidence for these changes.
AST, source reading, and local hash checks do not replace pytest, self-tests,
builds, or EXE execution on GitHub runners.

The first release-candidate attempt,
[39734888768](https://github.com/cepeter-job/spt-downloader/actions/runs/39734888768),
used `publish=false` and failed while downloading the ZIP before signature
verification. A read-only probe of the same artifact reproduced HTTP 415 for
the `Accept: application/octet-stream` header. The
`application/vnd.github+json` header successfully downloaded 28.631.766 bytes
with SHA-256
`0c169e36bfb2dd6b3ac1045676359e155c5938983ce69697869a42d601b245c2`,
matching the source artifact metadata. The Actions endpoint and the
release-asset endpoint require different media handling; binary headers remain
required for release assets, per the
[Actions documentation](https://docs.github.com/en/rest/actions/artifacts#download-an-artifact)
and [release assets](https://docs.github.com/en/rest/releases/assets#get-a-release-asset).

The first failure produced no release or tag. Acceptance evidence for the fix
must include a real verification run and candidate artifact readback; the
latest result coordinates are recorded in the
[PR #75 checklist](https://github.com/cepeter-job/spt-downloader/pull/75).
Publication and live acceptance still have separate evidence.

<a id="disposisi-temuan-eksternal"></a>
## External findings disposition

| Finding | Follow-up |
| --- | --- |
| U-1: disclosure path inactive | Settings fixed; reporter-account and notification evidence remains open. |
| U-2: temporary distribution | The candidate uses the exact `main` source; it is not considered released just because a workflow is available. |
| U-3: no independent approval | Requires a second reviewer who meets permissions and approves the role. Does not add an unmeetable gate. |
| U-4: unknown administrative controls | Scanning status, alerts, and Actions permissions were checked; notification delivery and backup remain open. |
| U-5: CI cost and WIP branches | Push cancellation already exists in the candidate workflow; WIP failures are not equated with `main` failures. |
| U-6: old workflows and CodeQL | Six old registrations were disabled. CodeQL default setup is retained after the configuration was verified. |
| U-7: lint and coverage | Changes are focused within the PR; no mass reformatting or refactoring for metrics. |
| U-8: support ownership | People's identities are not inferred from email addresses/handles. The approved application contact is retained. |
| U-9: Authenticode | Official signing identity is still required per the distribution policy. |
| U-10: community files | Informational; the contributor guide is available through the README and docs index. |
| U-11: repository name references | Informational; changes await an actual transfer or rename need. |
| U-12: mixed hygiene | Lambda capture clarified; independent workbook fixtures retained; version updates assessed from compatibility/advisories. |

`WORKER_FILES` contains 43 elements, including `RUNTIME_LOCK`. Benchmark
artifacts are retained for 7 days, not 14 days like the distribution. Identical
workbook fixtures have reference hashes and equality checks against production
resources; removing the reference copies without replacement would reduce test
independence.

Not finding secret or telemetry patterns in a static audit is not universal
proof of their absence. The SBOM inventories native bytes; the Python package
audit does not audit vulnerabilities in all native components. Five
prerequisites outside the PR refer to the
[remediation map](2026-10-22-devops-remediation.md#controls-requiring-evidence-outside-this-pr).

