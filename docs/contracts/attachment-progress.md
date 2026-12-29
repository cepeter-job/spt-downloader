# Attachment progress contract

Issue: #435. Related: #406, #474, #488, #411.
Status: L3-B pilot implemented, disabled by default. Enable only with SPT_L3B_ATTACHMENT_PILOT=1
for json-first desktop detail capture. Masa/PPN/PPh21 direct-grid progress uses the existing
desktop json-first Masa path and adds no acquisition transport or pilot flag. Default capture
transport unchanged.

## Purpose

Expose bounded, visible detail capture progress in desktop UI. The Corporate pilot covers L3-B;
reviewed Masa direct-grid producers cover PPN, PPh Unifikasi and PPh Pasal 21/26. Progress aids
presentation only. Never authorizes capture, changes capture budgets, or certifies completeness.

## Baseline

Desktop progress tracks SPTs:

- `Progress.inventory(done, total, scanned)` reports inventory.
- `Progress.details(done, total, verified)` reports selected SPT processing.
- `reduce_export` stores `inventory` and `details` counters.
- `collect_details` calls `on_progress(run, ordinal)` once per selected SPT.
- Corporate L3-B direct API and gated DOM fallback report bounded desktop progress under this pilot. Reviewed Masa direct grids (PPN, PPh Unifikasi, PPh Pasal 21/26) report desktop progress in the existing json-first path. Corporate L4, L9, L10-A, L11-A and financial-statement areas remain diagnostics/download-only.

`collect_details` may capture L3-B, Masa/PPh21 grids, L4, L10-A, L11-A, and financial-statement attachments. Only pilot-gated L3-B and verified Masa direct-grid boundaries report desktop progress.

## Pilot scope

Pilot only Corporate L3-B attachment progress.

In scope (implemented pilot):
- Emit L3-B page progress during direct API acquisition only when
  desktop pilot flag `SPT_L3B_ATTACHMENT_PILOT=1` is set and detail source is
  `json-first`. Default transport unchanged.
- After the existing fallback reset, emit verified DOM L3-B page counts with
  mode `dom` and an unknown page total.
- Emit PPN, PPh Unifikasi and PPh Pasal 21/26 direct-grid page progress from
  verified Masa acquisition in the existing desktop `json-first` path.
- Show one current attachment or Masa grid in desktop progress panel.
- Keep unknown totals unknown.
- Bind events to job, reject stale events, protect terminal state.

DOM fallback counts are cumulative pages for one verified DOM table capture.
They never add to the earlier direct-API count, and unverified, stopped or
portal-blocked boundaries emit no final attachment event.

Out of scope:
- L4, L10-A, L11-A, financial-statement attachments until own verified counters available.
- MPN or Faktur progress changes.
- New RPCs, page-size, capture-budget, or publication changes.
- Parallel capture or resumability claims.

## Event contract

Add one progress method:

```python
Progress.attachment(label, done, total, verified=None, *, mode=None)
```

Rules:
- `label` must be a bounded, allowlisted label: `L3-B`, `PPN`, `PPh Unifikasi`,
  or `PPh Pasal 21/26`. Never use raw taxpayer, endpoint, row or case identifiers.
- `done`, `total`, and `verified` must be non-negative integers when present.
- `total` may be `None` when unknown.
- `mode` must be `direct_api`, `observed_json`, `dom`, or `fallback`.
- Cap percent at 99 before terminal COMPLETE.
- Never let progress events set percent to 100.
- Never replace valid counters with missing or inconsistent counts.

Keep protocol keys bounded. Add only:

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
- Ignore foreign or missing `job_id`.
- Terminal state blocks later progress.
- Stopping state blocks later progress.
- Keep unknown totals `None`. Never fabricate totals.
- Ignore inconsistent counts. Never clamp.
- Never reuse `details` counters for attachment progress.
- Change SPT-level percent through existing stage mapping only.

## Worker contract

`collect_details` and L3-B helper path accept:

```python
on_attachment_progress(label, done, total, verified=None, *, mode=None)
```

Rules:
- Emit progress only at verified acquisition boundaries.
- Direct API progress counts verified pages/rows only.
- DOM fallback progress counts verified DOM pages/rows only.
- Never add fallback restart counts to prior counts.
- Count comparison-mode double reads once.
- Never emit final attachment-progress event on Stop or portal block.
- Never make extra network calls solely for progress.
- When native L3-B gate fails and return enters DOM fallback, emit one
  bounded fallback reset (`attachment_done=0`, unknown total, `mode=fallback`)
  at the existing verified fallback boundary. Verified DOM L3-B pagination
  then emits cumulative `mode=dom` page events with total `None`; the DOM row
  total is not a page total. Defer DOM page counting for Masa direct-grid progress.
- Masa direct-grid progress uses the family label and cumulative pages for the
  current verified grid. The direct `total` is the reviewed planned page count;
  the portal row total is not a page denominator. A failed initial natural seed
  emits no progress before quarantine/re-entry; the fresh admitted seed starts
  page reporting at one, and missing offset replies report each accepted page
  once without adding the failed attempt.
- After visible Masa direct progress, an ordinary whole-record DOM fallback may
  emit one reset for the last Masa family label (`done=0`, total `None`,
  `mode=fallback`). Stop, authorization, foreign identity, portal-block and
  fatal source contradictions do not emit a reset or final progress event.
  Generic Masa DOM/observed-JSON page counts remain unproduced until separately
  verified; the protocol modes do not authorize guessed counters.
- Producer and worker attachment progress messages use reviewed event-message
  codes (`progress.attachment` / `progress.attachment_unknown_total` for L3-B;
  `progress.masa_grid` / `progress.masa_grid_unknown_total` for Masa family
  labels) so packaged worker never shows generic unavailable-message fallback.
- Recheck cancellation and deadline after seed/page validation and immediately
  before each Masa callback; an observed Stop or expired deadline suppresses
  that event. Apply the same cancellation check to the whole-record fallback
  reset at the existing fallback boundary.
- Producer callback catches only `(RuntimeError, ValueError)`. Propagate other
  errors. Worker callback catches same pair because
  `Progress.attachment` raises only those for terminal or invalid progress.

## UI contract

- Show current attachment or Masa grid label and bounded counts.
- Keep unknown totals unknown. Show no ETA or throughput.
- Default to direct API mode without mode suffix. Keep bounded labels
  for other modes. L3-B uses the attachment copy; Masa family labels use the
  reviewed `Grid Masa ...` copy and the same mode suffixes.
- Preserve accessible Indonesian copy via `resources/ui/id-ID.xml`.
- Do not add new UI state machine.
- Preserve modal consent, Stop, worker isolation, and frozen Windows UX.

## Extension criteria

Before adding another attachment:
1. Verify page/row/attachment boundaries.
2. Close correctness/cancellation acceptance or provide equivalent evidence.
3. Add synthetic tests for unknown totals, cancellation, fallback, and repeated jobs.
4. Never reuse L3-B counters for another attachment.

## Required tests

- `Progress.attachment` rejects invalid counts and never reaches 100.
- `parse_event` rejects invalid attachment keys and inconsistent counts.
- `reduce_export` ignores foreign, terminal, stopping, and inconsistent attachment events.
- Worker L3-B direct and DOM fallback paths emit attachment progress only at
  verified boundaries; fallback reset precedes DOM page events.
- Masa producer tests cover family labels, cumulative page callbacks, unknown
  fallback totals, one fallback reset, failed seed/re-entry no double count,
  invalid events and reducer/UI rendering.
- Stop or portal block emits no final attachment progress; verified page events
  before Stop remain bounded and are not a completion event.
- UI renders unknown totals without fabrication.
- Frozen Windows UX and source/frozen self-tests stay green.

## Verification

Follow `docs/contracts/verification.md`. Use local checks for development only. Require exact-head hosted CI, Windows GUI, and source/frozen self-test evidence. Never include taxpayer data, captures, credentials, or private paths in tests or fixtures.