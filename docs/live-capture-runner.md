# Live authorized capture with a content-free receipt

Issue [#668](https://github.com/cepeter-job/spt-downloader/issues/668) asks for a GitHub workflow run and artifact identifier for each recorded API-first gap sample. The portal needs a manual CAPTCHA/MFA login, so the authenticated capture runs locally on an operator-controlled machine. GitHub Actions only validates and publishes reviewed content-free receipts; it never receives the live browser profile, the NPWP or raw capture data.

## Local capture

Run from a clean checkout of a commit already merged to `origin/main`, on the operator machine, with a dedicated browser profile:

1. Keep the profile and raw captures in operator-controlled paths outside the repository. Never use a personal browser profile.
2. Authenticate the dedicated profile locally in Edge or Chrome, for example `msedge --user-data-dir="<profile>" https://coretax.intranet.pajak.go.id/returnsheets/id-ID/taxpayer-search`. Complete password, CAPTCHA and MFA, reach the taxpayer search page, then close the browser.
3. Run one capture while the session is valid. `--non-interactive` verifies the existing session and never prompts; if the session has expired the run fails closed.

```
.venv\Scripts\python.exe -m scripts.live_capture_receipt run ^
  --sample <gap-id> --mode <mode> --year <yyyy> --npwp <npwp> ^
  --profile <profile> --root <captures-root> ^
  --run-id <digits> --attempt <digits> --receipt <receipt-path>
```

The capture commit is not operator-supplied. `scripts/live_capture_receipt.py` derives it from `git rev-parse HEAD`, requires no tracked changes and requires HEAD to be merged to `origin/main` before capture. It repeats that check after the child exits and refuses drift.

The `sample` is a listed gap id (`gap-1`, `gap-3`, `gap-4`, `gap-5`, `gap-6`, `gap-7`, `gap-8`, `gap-9`, `gap-10`), never free text, so no taxpayer identifier can be used as a label. Each run creates the directory `<root>/run-<run-id>-attempt-<attempt>/<sample>` atomically, rejects an existing directory or any reparse point, and keeps directory custody through child exit and receipt generation. Raw output stays on the machine and is never uploaded.

## Validated mode matrix

The `mode` maps to reviewed CLI flags and is checked by `scripts/live_capture_receipt.py` and its tests:

| Mode | CLI flags | Use |
| --- | --- | --- |
| `ppn` | `--spt-only ppn --detail-source json-first` | Gap 1 PPN sample |
| `unifikasi` | `--spt-only unifikasi --detail-source json-first` | Gap 3 Unifikasi sample |
| `pph21` | `--spt-only pph21 --detail-source json-first` | Gap 4 and gap 5 PPh 21/26 samples |
| `badan` | `--spt-only badan --detail-source json-first` | Gap 6, 7, 8, 9 and 10 Corporate samples with the passive JSON-first path |
| `badan-l3b-api-first` | `--spt-only badan --detail-source json-first --l3b-api-first` | Corporate native direct acquisition (L3-B, L9, L10-A, L11-A) with whole-return DOM fallback |
| `badan-json-only` | `--spt-only badan --detail-source json-only` | Strict Corporate-only JSON, no DOM fallback |

Corporate `json-first` needs the explicit `--l3b-api-first` opt-in for native acquisition; `json-only` is Corporate-only.

## Receipt validation

`scripts/live_capture_receipt.py` accepts only child exit status `0` (COMPLETE) or `2` (PARTIAL) and refuses every other status. It reads the fresh `run.json` checkpoint under directory custody with the shared bounded reader, validates it with the existing `validate_export_run` rules, and requires exact booleans, matching NPWP/year/period basis/scope, matching mode scope and requested detail source, the requested per-record `Jenis Pajak` tax kind, present sources, and exact selection identity and count parity with the records. It also reuses `load_resume_inventory_with_records` on the held `inventory.json` and hash-bound `selection.json`, requiring the same ordered identifiers, original record identity fields, scope and detail source. It compares the held inventory NPWP, year, period basis and completeness with the checkpoint and requires the selection to cover every inventory record whose `Jenis Pajak` matches the mode, not an arbitrary subset. The original directory guard stays open through checkpoint read, manifest verification and receipt output, and the held directory identities are rechecked after each read. Agreement between the exit status and the checkpoint outcome is mandatory. COMPLETE requires verified inventory, at least one record and no partial records; validation of the receipt repeats the count and outcome consistency checks.

The receipt has exactly these fields: `schema`, `sample`, `mode`, `capture_commit`, `outcome`, `record_count`, `complete_records`, `partial_records`, `detail_used` (`json`/`dom`/`other` counts) and `integrity_digest` (SHA-256 of the private `run.json` bytes read under custody). `capture_commit` is the clean reviewed checkout HEAD that ran the capture; the publication workflow run has its own head SHA, and both are recorded in the evidence. No taxpayer identifier, amount, filename or raw value is included.

`validate` parses the receipt with duplicate-key rejection, rejects any extra field or inconsistent count, and can write canonical bytes with `--output`. `run` creates a missing parent directory for `--receipt`. Validation fails closed.

## Reviewed publication and artifact

The operator commits the receipt file under `docs/evidence/live-capture-receipts/` in a reviewed pull request. After merge to `main`, the `live-capture.yml` workflow runs on a GitHub-hosted `ubuntu-24.04` runner on the push (or an empty `workflow_dispatch`) on protected `refs/heads/main` in `cepeter-job/spt-downloader`. It installs the hash-locked runtime from `locks/runtime.txt`, validates every committed receipt, writes canonicalized bytes to a staging directory and uploads only those canonical bytes as the artifact `live-capture-receipts-<run-id>-attempt<attempt>`. The workflow never accepts free-form dispatch input, so no unvalidated text reaches the public repository or logs.

Preview locally before committing:

```
.venv\Scripts\python.exe -m scripts.live_capture_receipt validate --receipt <receipt-path> --output <canonical-path>
```

## Record the evidence

- Note the publication workflow run id, attempt, artifact id and exact workflow head, and keep them distinct from the receipt `capture_commit`.
- Read the receipt: outcome, counts and detail usage. Compare with the private `run.json` on the operator machine when needed.
- Update the row in [api-first-gaps.md](api-first-gaps.md) and replace the pending workflow run/artifact identifier. Keep the verdict scoped to the demonstrated sample. A workflow SHA or passing validation does not authenticate the actual local capture.
- The receipt artifact expires after 7 days. Raw captures stay local and are never attached to issues, PRs or docs.

A missing or ambiguous run stays pending. Stop, fallback and refusal behavior follow the [verification contract](contracts/verification.md).
