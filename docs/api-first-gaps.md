# API-first capture gaps

Inventory for issue [#662](https://github.com/cepeter-job/spt-downloader/issues/662). Scanned on 30 December 2026 against main `14fb9266565faf916657187864d11b47668beea7`.

This list records what still has no reviewed direct API acquisition or native projection. It grants no new route, projection, default change or live acceptance. Capture contracts remain in [native-masa.md](contracts/native-masa.md) and [native-corporate.md](contracts/native-corporate.md).

## Masa and PPh 21/26

Direct acquisition covers eighteen paginated grids: six PPN `loadndvat` grids (`la1`, `la2`, `lb1`, `lb2`, `lb3`, `lc`), five Unifikasi `loadwtr` grids (`list-i-bpu`, `list-i-bpnr`, `list-ii-sp`, `list-ii-cy`, `attachment-i`), and seven PPh 21/26 `loadarticle2126` attachment grids. The owners are listed in `coretax_json_capture._masa_grid_roles()`.

| Gap | Endpoint | Current state | Source |
| --- | --- | --- | --- |
| PPN Induk layout tables | `loadndvat` layout tables | Passive JSON only | `docs/contracts/native-masa.md:43` |
| PPN `C` footer | `/returnsheet/api/loadndvat/lc-grid/footer` | Passive only | `coretax_json_capture.py:2078` |
| Unifikasi Induk `income-taxes` tree | `loadwtr` tree | Passive only | `docs/contracts/native-masa.md:43` |
| PPh 21/26 Induk prefill (`onManualClick=false`) | `/returnsheet/api/prefillreturnsheet/withholding-tax` | Passive only | `coretax_json_capture.py:2074` |
| `Branch ID Summary` | Unpaginated grid | Passive only | `docs/contracts/native-masa.md:43` |

Passive capture still projects these forms when the portal issues the request during the owned traversal. The gap is acquisition, not projection: when the request is not observed, `json-first` falls back to DOM for the whole record.

## Corporate

| Gap | Form | Current state | Source |
| --- | --- | --- | --- |
| Corporate L1-B | `rshshr-citr-l1b-form` | DOM fallback only, no native capability | `coretax_corporate.py:32` |
| Corporate L9 full details | `l9-table-*` | `corporate-l9-details-v1` exists; recap-only stays incomplete | `docs/contracts/native-corporate.md` |
| Corporate L10-B | `L10bFormData` | Original-data custody only, no display projection | `coretax_corporate_projection_l10b.py` |
| Corporate L10-D | `L10dFormData` | Custody only, no checkbox or calendar presentation | `coretax_corporate_l10d.py` |
| Corporate Induk captions | Frontend-derived captions | Unprojected, `derived_complete=False` | `docs/contracts/native-corporate.md` |

## Test outcome

Each gap is closed only by a recorded authorized read-only run: exact head, workflow run, artifact, scope (redacted), mode and outcome. Missing or ambiguous evidence stays PARTIAL. Identity, authorization, privacy and source contradictions are fatal, not fallback.

| Gap | Outcome |
| --- | --- |
| PPN Induk layout tables | Pending |
| PPN `C` footer | Pending |
| Unifikasi Induk `income-taxes` tree | Pending |
| PPh 21/26 Induk prefill | Pending |
| `Branch ID Summary` | Pending |
| Corporate L1-B | Pending |
| Corporate L9 full details | Pending |
| Corporate L10-B | Pending |
| Corporate L10-D | Pending |
| Corporate Induk captions | Pending |
