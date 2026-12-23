# Developer Documentation and Indonesian Comments Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Update the development guides and explain important functions through a code map and Indonesian-language comments that match the implementation.

**Architecture:** Preserve existing application behavior and contracts. Topic-owning guides remain the reference; the new code map connects functions, data flow, and tests without copying architecture contracts.

**Tech Stack:** Python, Tkinter/ttk, Playwright, openpyxl, GitHub Actions, Markdown.

**Spec:** Project owner request on 21 October 2026 to audit/update development docs and Indonesian code comments; implementation boundaries follow [AGENTS.md](../../../AGENTS.md) and [architecture](../../arsitektur.md).

## Global Constraints

- Audit baseline: `main` at `310ba143b1f3eb9739a29620ce3931e82fa5fd14`; re-check main before publication.
- Python changes are `#` comments only; do not change docstrings, signatures, values, imports, control flow, or dependencies.
- Comments explain intent, correctness conditions, and decision reasons; avoid restating operations that are already obvious.
- Pytest, product imports, Tk/browser, self-tests, builds, and EXE only on GitHub runners per AGENTS.md; locally only source/AST/link/metadata checks.
- Preserve historical evidence, fixtures, workflows, private data, and other PR work.

## Review Focus

- Guides must distinguish runner commands, local source checks, and operator acceptance.
- Function names, modules, CLI options, pins, and artifact names must match the source.
- Comments must not claim stronger COMPLETE, atomicity, or privacy guarantees than the code.
- Every touched Python file must have the same AST and meaningful tokens as the baseline.
- CI claims must reference the correct revision/run; historical results are not candidate evidence.

## Tasks

<a id="1-audit-dan-rencana-koreksi"></a>
### 1. Audit and correction plan

- [x] Read AGENTS.md, verify the main baseline and open PRs, and prepare an isolated branch.
- [x] Split the audit into documentation, capture/export, and desktop for independent source review.
- [x] Record provable findings and the document owners that need updating.

<a id="2-perbarui-panduan-kontributor"></a>
### 2. Update contributor guides

**Files:** `README.md`, `docs/README.md`, `docs/pengembangan.md`, `docs/ci-dan-rilis.md`, `docs/python-314.md`, `docs/arsitektur.md`, `docs/peta-kode.md`.

- [x] Fix runtime/artifact instructions and the verification flow via PR/GitHub runner.
- [x] Write function and flow maps for CLI/desktop/capture/publication/CI with source links and related tests.
- [x] Link the code map from the active guide; store audit results in a dated report without rewriting old evidence.

<a id="3-tambahkan-komentar-yang-membantu-perubahan-berikutnya"></a>
### 3. Add comments that help future changes

**Files:** capture/export modules `coretax*.py`, lifecycle in `spt_desktop/`, and CI helpers selected after the audit.

- [x] Add Indonesian comments on capture invariants, fallback, process ownership, cancellation, publication, and CI coverage.
- [x] Preserve all non-comment tokens; do not add new tests for comment text.

<a id="4-review-dan-verifikasi"></a>
### 4. Review and verification

- [x] Compare AST/tokens of every changed Python file against baseline without importing the product.
- [x] Check diff, whitespace, local links/anchors, and matching function/test references.
- [x] Request independent review of document and comment accuracy, then fix findings.

<a id="5-publikasi-dan-bukti"></a>
### 5. Publication and evidence

The following two-step status is recorded on the candidate PR/run after this source
snapshot is published; this plan checklist is not an indicator of the latest CI results.

- [x] Publish the commit and [PR #68](https://github.com/cepeter-job/spt-downloader/pull/68) with findings, scope, and concrete verification limits.
- [ ] Read CI results at the candidate revision and report status, without changing gates or claiming live acceptance.

