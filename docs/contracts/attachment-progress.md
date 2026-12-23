# Attachment progress contract

Issue: #435. Related: #406, #474, #488, #411.
Status: implemented pilot, disabled by default. Enabled only with SPT_L3B_ATTACHMENT_PILOT=1
for json-first desktop detail capture; the default capture transport is unchanged.

## Purpose

Expose bounded, user-visible progress for Corporate attachment capture in the desktop UI. The first pilot is L3-B only. Progress remains a presentation aid; it never authorizes capture, changes capture budgets, or certifies completeness.

## Baseline

Current desktop progress is SPT-level:

- `Progress.inventory(done, total, scanned)` reports inventory.
- `Progress.details(done, total, verified)` reports selected SPT processing.
- `reduce_export` stores `inventory` and `details` counters.
- `collect_details` calls `on_progress(run, ordinal)` once per selected SPT.
- Corporate L3-B/L11-A direct acquisition and L4 page acquisition report diagnostics/console progress only.

Attachment capture currently happens inside `collect_details` and may include L3-B, L4, L10-A, L11-A, and financial-statement attachments. None of these report desktop progress.

## Pilot scope

Pilot only Corporate L3-B attachment progress.

In scope (implemented pilot):
- L3-B page progress during direct API acquisition, emitted only when the
  desktop pilot flag `SPT_L3B_ATTACHMENT_PILOT=1` is set and detail source is
  `json-first`. Default transport stays unchanged.
- One current-attachment progress surface in the desktop progress panel.
- Unknown totals preserved as unknown.
- Job-bound, stale-event rejection and terminal protection.

Remaining for #435:
- DOM fallback page-counting producer (fallback reset exists; verified DOM
  page counts are not emitted yet).

Out of scope:
- L4, L10-A, L11-A, financial-statement attachments until their own verified counters are available.
- MPN or Faktur progress changes.
- New RPCs, page-size changes, capture-budget changes, or publication changes.
- Parallel capture or resumability claims.

## Event contract

Add one progress method:

```python
Progress.attachment(label, done, total, verified=None, *, mode=None)
```

Rules:
- `label` is a bounded attachment label from an allowlisted set, not raw tax data.
- `done`, `total`, and `verified` are non-negative integers when present.
- `total` may be `None` when unknown.
- `mode` is one of `direct_api`, `observed_json`, `dom`, `fallback`.
- Percent remains capped at 99 before terminal COMPLETE.
- No progress event may set percent to 100.
- Missing or inconsistent counts must not replace prior valid counters.

Allowed protocol keys remain bounded. Add only:

- `attachment`
- `attachment_done`
- `attachment_total`
- `attachment_verified`
- `attachment_mode`

`parse_event` must reject unknown keys, invalid types, negative values, and inconsistent pairs.

## UI state contract

Add to `Counters`-equivalent attachment state:

```python
@dataclass(frozen=True)
class AttachmentProgress:
    label: str | None = None
    done: int | None = None
    total: int | None = None
    verified: int | None = None
    mode: str | None = None
```

`ExportState` gains `attachment: AttachmentProgress | None`.

Reducer rules:
- Foreign or missing `job_id` is ignored.
- Terminal state blocks later progress.
- Stopping state blocks later progress.
- Unknown totals remain `None`; do not fabricate totals.
- Inconsistent counts are ignored, not clamped.
- `details` counters are not reused for attachment progress.
- Attachment progress does not change SPT-level percent except through the existing stage mapping.

## Worker contract

`collect_details` and the L3-B helper path accept:

```python
on_attachment_progress(label, done, total, verified=None, *, mode=None)
```

Rules:
- Progress is emitted only from verified acquisition boundaries.
- Direct API progress counts verified pages/rows only.
- DOM fallback progress counts verified DOM pages/rows only.
- Fallback restarts do not add to prior counts.
- Comparison-mode double reads are not counted twice.
- Stop and portal-blocked paths do not emit a final attachment-progress event.
- No additional network calls are made solely for progress.
- When the native L3-B gate fails and the return enters DOM fallback, emit one
  bounded fallback reset (`attachment_done=0`, unknown total, `mode=fallback`)
  at the existing verified fallback boundary. DOM page counting stays deferred.
- Producer and worker attachment progress messages use reviewed event-message
  codes (`progress.attachment` / `progress.attachment_unknown_total`) so the
  packaged worker never displays the generic unavailable-message fallback.
- Producer callback errors are narrowed to `(RuntimeError, ValueError)`; other
  errors propagate. The worker callback catches the same pair because
  `Progress.attachment` raises only those for terminal or invalid progress.

## UI contract

- Show current attachment label and bounded counts.
- Keep unknown totals as unknown; no ETA or throughput.
- Direct API mode is the default and shows no mode suffix; other modes keep
  their bounded label.
- Preserve accessible Indonesian copy via `resources/ui/id-ID.xml`.
- Do not add a new UI state machine.
- Preserve modal consent, Stop, worker isolation, and frozen Windows UX.

## Extension criteria

Before adding another attachment:
1. It has verified page/row/attachment boundaries.
2. It has closed correctness/cancellation acceptance or equivalent evidence.
3. It has synthetic tests for unknown totals, cancellation, fallback, and repeated jobs.
4. It does not reuse L3-B counters for a different attachment.

## Required tests

- `Progress.attachment` rejects invalid counts and never reaches 100.
- `parse_event` rejects invalid attachment keys and inconsistent counts.
- `reduce_export` ignores foreign, terminal, stopping, and inconsistent attachment events.
- Worker L3-B path emits attachment progress only on verified boundaries.
- No attachment progress is emitted on Stop or portal block.
- UI view renders unknown totals without fabrication.
- Frozen Windows UX and source/frozen self-tests remain green.

## Verification

Follow `docs/contracts/verification.md`. Local checks are development-only. Required evidence is exact-head hosted CI, Windows GUI, and source/frozen self-tests. No taxpayer data, captures, credentials, or private paths in tests or fixtures.
