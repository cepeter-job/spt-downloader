<a id="dokumentasi-spt-downloader"></a>
# SPT Downloader Documentation

Latest quality audit: [source inventory and decisions](audits/2026-10-29-source-quality.md),
[exception boundaries](audits/2026-10-29-exception-inventory.md), and
[skip/xfail register](test-graveyard.md).
Maintained gate: [pinned typing and security](audits/2026-10-29-quality-gates.md).
Issue134 follow-up: [metadata, import and lint triage policy](audits/2026-11-01-issue134-hygiene.md).

To use the application or recover a checkpoint, read the [main README](../README.md).
Contributors start with [AGENTS.md](../AGENTS.md), then use the [development contract index](contracts/README.md) to read only the topics being changed. The access, privacy and execution-environment instructions in AGENTS remain in force; this documentation does not extend permissions.

Integration, acceptance and backlog status as of 25 December 2026: [project snapshot](status-2026-12-25.md). The [10 December snapshot](status-2026-12-10.md) remains historical. Use the [open PRs](https://github.com/cepeter-job/spt-downloader/pulls) and [open issues](https://github.com/cepeter-job/spt-downloader/issues) for status after that date.

<a id="mulai-dari-kebutuhan-anda"></a>
## Start from your need

| Need | Main guide | Content maintained there |
| --- | --- | --- |
| Setup, tests and build | [Development](pengembangan.md) | PR/runner flow, Windows/Linux command reference, test layers, build and review. |
| Finding the function to change | [Code map](peta-kode.md) | CLI/desktop flows, data owners, key functions and related tests. |
| Remaining API-first gaps | [API-first capture gaps](api-first-gaps.md) | Passive-only Masa endpoints, unreviewed Corporate projections and the test outcome table for issue #662. |
| Versions and dependencies | [Python policy](python-314.md) | Production pins, lock, worker migration and rollback limits; not a setup copy. |
| Backend contracts | [Architecture](arsitektur.md) | Scope, read access, processes, value sources, Excel/PDF and publication. |
| Preparing an Audit Program | [Audit Program Generator](audit-program-generator.md) | Workpaper, item and description options, live Coretax load, reference catalog sync, local draft saving, and confirmed posting to Coretax. |
| Interface design | [B UI/UX design](ui-ux/README.md) | Navigation to baselines, language, interactions and checklists; not a second backend contract. |
| Pipeline and distribution | [CI and release](ci-dan-rilis.md) | Routing, cache, gates, artifacts, provenance and branch cleanup. |
| Current errors | [Troubleshooting](pemecahan-masalah.md) | Symptoms, safe actions, and direction to detailed guides. |
| Collecting logs and reporting bugs | [Diagnostics](diagnostik.md) | How to collect evidence, schema, retention and privacy limits. |
| Maintaining private data and backups | [Private maintenance](pemeliharaan-privat.md) | Space inventory, profile ownership, approved retention and restore evidence. |
| Handling interrupted publication | [Publication recovery](pemulihan-publikasi.md) | Private journal, explicit recovery and rejection of changed files. |
| Saving releases and rollback | [Promotion and rollback](promosi-dan-rollback.md) | Verified main artifacts, provenance and retained assets. |
| Reporting security issues | [Private reporting](../SECURITY.md) | Private channel, maintainer responsibilities and administrative-control limits. |
| Checking the real portal/Excel | [Manual acceptance](penerimaan-manual.md) | Authorized-operator checklist; not acceptance results already performed. |

New-contributor order: development → code map → architecture of the changed area →
relevant tests → CI. For UI changes, start from the baseline linked in the UI/UX
guide; do not rebuild existing features. Do not use real accounts
to make automated tests pass.

<a id="sumber-kebenaran"></a>
## Source of truth

Check the code at the commit being worked on. Test counts, screenshots and
artifacts prove only the revision and scope written in their reports.

| Contract | Checked source |
| --- | --- |
| Interpreter, uv and worker resources | [runtime.py](../spt_desktop/runtime.py) |
| Direct dependencies and resolution hashes | [requirements.txt](../requirements.txt), [requirements-test.txt](../requirements-test.txt), [requirements-build.txt](../requirements-build.txt), [requirements-audit.txt](../requirements-audit.txt), and [locks/](../locks/) |
| Desktop defaults, saved choices and consent | [app.py](../spt_desktop/app.py), [interaction.py](../spt_desktop/interaction.py) |
| GUI text and status | [id-ID.xml](../resources/ui/id-ID.xml) (text source), [compile_ui_copy.py](../scripts/compile_ui_copy.py), [ui_copy.py](../spt_desktop/ui_copy.py), [ui_state.py](../spt_desktop/ui_state.py) |
| CI workload and routing | [ci_tests.py](../scripts/ci_tests.py), [ci_route.py](../scripts/ci_route.py) |
| Pipeline and distribution | [windows-build.yml](../.github/workflows/windows-build.yml), [build_desktop.py](../build_desktop.py), [ci_artifact.py](../scripts/ci_artifact.py) |

When a contract changes, update its topic-owner guide and link it from
other guides. Do not copy full setup procedures, version tables, benchmark results,
or PR status history into multiple places. Safety summaries may still appear
where the user performs the action.

<a id="catatan-teknis-dan-bukti-historis"></a>
## Technical notes and historical evidence

The following files retain source analysis, decisions or results at specific
revisions. Statuses such as “pending”, “draft”, old versions and test counts in them
are notes from when they were made, not an active work list or a guarantee of the latest build.
Use the main guides for current actions, then read these notes for the origins
of a contract. Old URLs/paths are preserved; no evidence is deleted.

<a id="aturan-retensi"></a>
### Retention rules

- Active contracts live in `docs/contracts/` and the topic-owner guides. Binding
  architecture decisions live in `docs/adr/`.
- Plans (`superpowers/plans/`) and reports (`superpowers/reports/`) that are
  finished or superseded are kept as revision evidence, but do not become an
  active work list. After two milestones or when superseded, summarize still-valid
  decisions into the owner guide/ADR, then move old files to archive or mark them historical.
- Implemented specifications (`superpowers/specs/`) remain historical unless their
  content is still an active contract; active contracts are moved to
  `docs/contracts/` or their owner guide.
- Audits (`docs/audits/`) are revision snapshots. Still-valid findings are linked
  from the owner guide or issue; finished findings remain as historical evidence
  and are not rewritten.
- Do not delete evidence or change old URLs/paths. When moving files,
  preserve links or add an archive note in this index.
- Do not copy setup procedures, version tables, benchmarks or PR history into multiple
  places; update the topic owner and link from elsewhere.

<a id="status-dokumen"></a>
#### Document status at a glance

| Status | Where | Rule |
| --- | --- | --- |
| Current | `docs/contracts/`, topic-owner guides, `docs/adr/` | Source of truth; update the owner guide when behavior changes. |
| Historical evidence | `docs/audits/`, `docs/superpowers/plans/`, `reports/`, `specs/` | Revision snapshots, not an active work list; paths and anchors are preserved. |
| Superseded | A plan/report/snapshot replaced by a later owner guide or ADR | Still-valid decisions are summarized into the owner guide; the original stays as evidence and is not rewritten as current. |

| Topic | Retained notes |
| --- | --- |
| Design/hygiene audit review | [issue134 follow-up corrections and order](audits/2026-10-28-issue134-review-follow-up.md); baseline and implementation status of each phase remain in the issue/PR. |
| All-branch consolidation | [22 October disposition](audits/2026-10-22-branch-consolidation.md); [closed accessibility runtime investigation](audits/2026-10-22-tk-accessibility-candidate.md). |
| DevOps finding closure | [22 October remediation map](audits/2026-10-22-devops-remediation.md); latest head evidence remains in PR #72. |
| CI audit and optimization | [12 October audit](audit-2026-10-12.md); [16 October evaluation](audits/2026-10-16-optimization-completion.md); [two Windows shard evaluation](audits/2026-10-21-windows-shard-evaluation.md); [browser fixture measurement](audits/2026-10-21-browser-fixture-performance.md); [browser reuse completion](audits/2026-10-21-browser-fixture-completion.md). |
| Contributor-guide audit | [21 October documentation and comment audit](audits/2026-10-21-developer-docs-comments.md). |
| DevOps audit and follow-up | [22 October audit](audits/2026-10-22-devops-audit.md); [repair plan](superpowers/plans/2026-10-22-devops-audit-repairs.md). |
| Inventory and period-year | [Source filter](inventory-year-filter.md); [filter acceptance](inventory-year-filter-acceptance.md); [grid vs auxiliary](inventory-list-binding.md). |
| Period metadata | [Cache diagnostics](period-cache-diagnostics.md); [limited readiness](period-cache-readiness.md); [verified code/label aliases](period-metadata-conflict.md). |
| PPN | [DOM phase](ppn-dom-release.md); [PR30 native integration](ppn-native-integration.md). |
| PPh21 and Unifikasi | [PPh21 DOM](pph21-dom-mapping.md); [PPh21 native ledger](pph21-json-native.md); [Unifikasi native ledger](unifikasi-json-native.md). |
| Badan JSON | [L7 business projection and eligibility limits](superpowers/reports/2026-10-23-corporate-l7-semantic.md); the old evidence-leaves form does not prove template mapping. |
| UI/UX snapshots | [20 October before Phase 2](ui-ux/baseline-2026-10-20.md); [21 October after Phase 2](ui-ux/baseline-2026-10-21.md), with their respective sources and measurement limits. |

<details>
<summary>Specifications, plans and reports by revision</summary>

Approved snapshots are not rewritten to look like today's status.
Old plans are not new authorization for live access, merge or deployment.

<a id="spesifikasi"></a>
### Specifications

- [SPT Downloader — Windows Desktop Design](superpowers/specs/2026-10-09-windows-desktop-design.md)
- [SPT selection and per-Masa workbook design](superpowers/specs/2026-10-12-period-selection-layout-design.md)
- [MagicPath B → Tkinter/ttk implementation specification](superpowers/specs/2026-10-13-magicpath-b-tkinter-design.md)
- [JSON-hybrid detail-source pilot for SPT Badan and Masa](superpowers/specs/2026-10-13-spt-json-hybrid-design.md)
- [Native JSON PPh Unifikasi](superpowers/specs/2026-10-19-unifikasi-native-json.md)
- [MagicPath B — Phase 2: SPT selection and result-replacement dialogs](superpowers/specs/2026-10-20-magicpath-b-phase2-dialogs-design.md)
- [SPT selection sorting design: type, Masa, and amendment](superpowers/specs/spt-selection-sorting-design.md)

<a id="rencana"></a>
### Plans

- [SPT Downloader Windows Desktop Implementation Plan](superpowers/plans/2026-10-09-windows-desktop.md)
- [Development, CI, and Python 3.14 preparation plan](superpowers/plans/2026-10-12-development-ci-py314.md)
- [SPT selection and per-Masa workbook implementation plan](superpowers/plans/2026-10-12-period-selection-layout.md)
- [MagicPath B — Phase 1: State, Copy, and Shell — Implementation Plan](superpowers/plans/2026-10-13-magicpath-b-tkinter-phase1.md)
- [PR consolidation implementation plan](superpowers/plans/2026-10-13-pr-consolidation.md)
- [Consolidation of PR18 and PR19 — Implementation Plan](superpowers/plans/2026-10-15-pr18-pr19-consolidation.md)
- [Local diagnostics for bug fixing — Implementation Plan](superpowers/plans/2026-10-15-safe-diagnostics.md)
- [SPT optimization completion](superpowers/plans/2026-10-16-optimization-completion.md)
- [Corporate observer missing-period repair](superpowers/plans/2026-10-19-corporate-missing-period.md)
- [Inventory/native readiness repair — trace and delivery plan](superpowers/plans/2026-10-19-inventory-native-readiness.md)
- [Masa capture and Unifikasi layout recovery](superpowers/plans/2026-10-19-masa-capture-layout-recovery.md)
- [Pagination, benchmark logging, and JSON-hybrid default implementation plan](superpowers/plans/2026-10-19-pagination-benchmark-json-default.md)
- [MagicPath B — Phase 2 Dialogs Implementation Plan](superpowers/plans/2026-10-20-magicpath-b-phase2-dialogs.md)
- [Phase 2 Dialog Performance Implementation Plan](superpowers/plans/2026-10-21-phase2-performance.md)
- [Priority 4 completion — synthetic browser fixtures](superpowers/plans/2026-10-21-browser-fixture-completion.md)

<a id="laporan"></a>
### Reports

- [Automated acceptance of the ten SPT Downloader requirements](superpowers/reports/2026-10-13-feature-acceptance.md)
- [B-TK-P1 — Phase 1 implementation evidence](superpowers/reports/2026-10-13-ui-b-phase1-evidence.md)
- [UI B evidence — Phase 2 selection and replacement dialogs](superpowers/reports/2026-10-20-ui-b-phase2-evidence.md)
- [Phase 2 Performance — evidence and remaining limits](superpowers/reports/2026-10-21-phase2-performance-evidence.md)
- [PR20 retirement — residual scenario disposition](superpowers/reports/2026-10-21-pr20-retirement.md)

</details>

