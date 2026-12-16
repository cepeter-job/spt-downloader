"""Offline, fail-closed migration of legacy oversized desktop aggregate checkpoints.

The original detail checkpoints, inventory, selection and captured bodies are not
rewritten. Stop all processes accessing the target desktop job first. No
network or browser is used.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import time
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from coretax_build_pins import DECEMBER_7_VENDOR_SHA256  # noqa: E402
from coretax_browser import read_detail_checkpoint  # noqa: E402
from coretax_json import (UNIFIKASI_REFERENCE_URL, _object_pairs, _reference_order_proof,
                          _reject_constant)  # noqa: E402
from coretax_json_capture import checkpoint_bodies  # noqa: E402
from coretax_masa_projection import _evidence, _unifikasi_catalog_receipt  # noqa: E402
from coretax_resume import load_resume_inventory  # noqa: E402
from coretax_unifikasi_json import project_references  # noqa: E402
from spt_desktop.job_pruning import (SEAL, _MAX_RUN_BYTES, _checked_ancestors,
                                     _plain, _read_run_metadata)  # noqa: E402
from spt_desktop.output_windows import DirectoryGuard, locked_file  # noqa: E402

MAX_LEGACY = 512 * 1024**2
MAX_RECORD = 64 * 1024**2
DEST = {'form': 'INDUK', 'field': 'reference catalogs'}
IDENTITY = ('key', 'record_id', 'meta', 'list_url', 'list_page', 'list_page_size',
            'row_position', 'source_status')


class MigrationRefused(ValueError):
    """Fixed, privacy-safe operational refusal."""

    def __init__(self, code, age_seconds=None):
        super().__init__(code)
        self.code = code
        self.age_seconds = age_seconds


def existing_marker(path):
    # Age is diagnostic only: a marker is not proof that a process is dead.
    try:
        info = _plain(path)
        age = max(0, int(time.time() - info.st_mtime))
    except (OSError, ValueError):
        age = None
    return MigrationRefused('migration_marker_present', age)


def content_identity(info):
    """Compare copied bytes, not the distinct inode or modification time."""
    return info[2], info[4]


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def decode(raw):
    return json.loads(raw, object_pairs_hook=_object_pairs, parse_constant=_reject_constant)


def canonical(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=True, separators=(',', ':'),
                      allow_nan=False).encode('ascii')


def fingerprint(path):
    with locked_file(path) as stream:
        info = os.fstat(stream.fileno())
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest)


def legacy_parts(stream):
    """Accept the exact historical indent=2 writer shape, one record at a time."""
    head = bytearray()
    for line in stream:
        if line.rstrip() == b'  "records": [':
            yield 'head', bytes(head)
            break
        head.extend(line)
        require(len(head) <= MAX_RECORD, 'legacy header exceeds bound')
    else:
        raise ValueError('unsupported legacy aggregate layout')
    record = bytearray()
    previous_final = False
    for line in stream:
        if line.startswith(b'  ]'):
            require(not record and previous_final, 'incomplete legacy records')
            tail = line + stream.read(MAX_RECORD + 1)
            require(len(tail) <= MAX_RECORD, 'legacy tail exceeds bound')
            yield 'tail', tail
            return
        require(not previous_final, 'unexpected record after final record')
        record.extend(line)
        require(len(record) <= MAX_RECORD, 'legacy record exceeds bound')
        if line.rstrip() in (b'    },', b'    }'):
            previous_final = line.rstrip() == b'    }'
            yield 'record', decode(bytes(record).rstrip().rstrip(b','))
            record.clear()
    raise ValueError('unterminated legacy aggregate')


def compact_record(record, packets):
    """Reconstruct the entire legacy ledger from held source, then compact it."""
    audit = record['detail_source']
    provenance = audit['json']
    if 'reference_catalog_receipt' in provenance:
        return 0, 0
    bindings = provenance['bindings']
    catalogue = [x for x in bindings if x.get('destination') == DEST]
    require(catalogue and bindings[:len(catalogue)] == catalogue, 'unsupported legacy catalogue')
    other = bindings[len(catalogue):]
    require(all(x.get('destination') != DEST for x in other), 'mixed legacy catalogue')
    sequences = {x['sequence'] for x in catalogue}
    require(len(sequences) == 1, 'ambiguous legacy catalogue sequence')
    seq = next(iter(sequences))
    matches = [p for p in packets if p['context']['sequence'] == seq]
    require(len(matches) == 1, 'missing catalogue source')
    packet = matches[0]
    event, envelope = packet['context'], packet['payload']
    require(event['url'] == UNIFIKASI_REFERENCE_URL and 200 <= event['status'] < 300
            and envelope['IsSuccessful'] is True, 'unverified catalogue source')
    # Verify original source descriptor and all original binding semantics, not just
    # the raw body digest. checkpoint_bodies has already verified manifest custody.
    require(any(e.get('sequence') == seq and e.get('sha256') == event['sha256']
                and e.get('url') == event['url'] for e in provenance['events']),
            'catalogue event mismatch')
    projected = project_references(envelope['Payload'], clock_interval=event.get('clock_interval'))
    builds = {x['reference_order_build'] for x in catalogue if 'reference_order_build' in x}
    require(len(builds) <= 1, 'ambiguous catalogue order proof')
    proof = {'reference_order_build': next(iter(builds))} if builds else {}
    # Unifikasi has only a vendor-order proof, not the corporate provider tuple.
    # Exact historical vendor bytes plus full ledger reconstruction are required.
    historical = (type(audit['capture'].get('version')) is int
                  and audit['capture']['version'] == 1 and builds == {DECEMBER_7_VENDOR_SHA256})
    _reference_order_proof(proof, projected, historical_v1=historical)
    entries = projected['provenance']
    source = {'event': event}
    require(_evidence(entries, source, ['Payload'], DEST) == catalogue,
            'legacy catalogue differs from reconstructed source')
    retained, receipt = _unifikasi_catalog_receipt(entries, source, other)
    require(receipt['ledger_sha256'] == hashlib.sha256(canonical(catalogue)).hexdigest()
            and receipt['source_sha256'] == event['sha256']
            and receipt['entry_count'] == len(catalogue)
            and receipt['retained_entry_count'] == len(retained), 'compaction receipt mismatch')
    provenance['bindings'] = retained + other
    provenance['reference_catalog_receipt'] = receipt
    return len(catalogue), len(retained)


def write_candidate(source, target, job, inventory, mode):
    expected = inventory['records']
    scope = [inventory[k] for k in ('npwp', 'year', 'year_basis')]
    count = changed = before = after = 0
    proofs = []
    head = tail = None
    with locked_file(source) as inp, target.open('xb') as out:
        for kind, data in legacy_parts(inp):
            if kind == 'head':
                head = data
                out.write(data + b'  "records": [\n')
                continue
            if kind == 'tail':
                tail = data
                out.write(b'\n' + data)
                continue
            record = data
            count += 1
            require(count <= len(expected), 'record count mismatch')
            inv_record = expected[count - 1]
            require(all(record.get(k) == inv_record.get(k) for k in IDENTITY),
                    'aggregate identity mismatch')
            detail = read_detail_checkpoint(job / 'returns' / f'{count:04d}.json',
                                            inv_record, scope, detail_source=mode)
            require(all(record.get(k) == v for k, v in detail.items()),
                    'aggregate differs from detail checkpoint')
            audit = record.get('detail_source', {})
            if record['meta']['Jenis Pajak'] == 'PPh Unifikasi' and audit.get('used') == 'json':
                packets = checkpoint_bodies(job, audit['capture'], record, scope)
                a, b = compact_record(record, packets)
                before += a
                after += b
                changed += bool(a)
            proofs.append(hashlib.sha256(canonical(record)).hexdigest())
            out.write((b',\n' if count > 1 else b'') + b'    ' + canonical(record))
        out.flush()
        os.fsync(out.fileno())
    require(count == len(expected) and changed and head is not None and tail is not None,
            'no complete eligible legacy migration')
    require(target.stat().st_size <= _MAX_RUN_BYTES, 'compacted aggregate exceeds bound')
    with locked_file(target) as stream:
        candidate = decode(stream.read(_MAX_RUN_BYTES + 1))
    require([hashlib.sha256(canonical(r)).hexdigest() for r in candidate['records']] == proofs,
            'candidate record readback mismatch')
    require({**candidate, 'records': []} == decode(head + b'  "records": [\n' + tail),
            'candidate aggregate metadata mismatch')
    _read_run_metadata(target, deadline=time.monotonic() + 60, context='offline_migration')
    return count, changed, before, after


def migrate(job, backup_root, *, apply=False):
    job = Path(job).absolute()
    require(job.parent.name == 'jobs' and re.fullmatch(r'[a-f0-9]{32}', job.name),
            'not a desktop job')
    source = job / 'run.json'
    backup_root = Path(backup_root).absolute()
    require(not backup_root.is_relative_to(job.parent), 'backup must be outside jobs')
    require(not (job / SEAL).exists() and not (job / SEAL).is_symlink()
            and not any(job.glob('publication-recovery-*')), 'sealed or recovering job')
    temporary = job / f'.run-migration-{uuid4().hex}.tmp'
    marker = job / '.run-migration.lock'
    with DirectoryGuard() as guard:
        guard.include(_checked_ancestors(job))
        try:
            with marker.open('xb'):
                pass
        except FileExistsError:
            raise existing_marker(marker) from None
        try:
            original = fingerprint(source)
            require(_MAX_RUN_BYTES < original[2] <= MAX_LEGACY, 'unsupported source size')
            inventory, mode = load_resume_inventory(job)
            result = write_candidate(source, temporary, job, inventory, mode)
            require(load_resume_inventory(job) == (inventory, mode), 'selection changed')
            require(fingerprint(source) == original, 'source changed during migration')
            candidate = fingerprint(temporary)
            if not apply:
                return original[2], candidate[2], result
            backup_root.mkdir(parents=True, exist_ok=True)
            guard.include(_checked_ancestors(backup_root))
            backup = backup_root / (job.name + '.run.json.original')
            try:
                with locked_file(source) as inp, backup.open('xb') as out:
                    shutil.copyfileobj(inp, out, 1024 * 1024)
                    out.flush()
                    os.fsync(out.fileno())
            except FileExistsError:
                # A prior verified backup can be reused; never overwrite it.
                try:
                    identical = content_identity(fingerprint(backup)) == content_identity(original)
                except (OSError, ValueError):
                    identical = False
                if not identical:
                    raise MigrationRefused('existing_backup_unverified') from None
            require(content_identity(fingerprint(backup)) == content_identity(original),
                    'backup readback mismatch')
            require(fingerprint(source) == original and fingerprint(temporary) == candidate,
                    'source or candidate changed before replacement')
            # The operator must stop processes accessing this job. Windows read
            # handles deny writes during validation. Replace in the same directory.
            os.replace(temporary, source)
            return original[2], candidate[2], result
        finally:
            temporary.unlink(missing_ok=True)
            marker.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('root', type=Path, help='SPTDownloader private root')
    parser.add_argument('--apply', action='store_true', help='replace after verified backup')
    parser.add_argument('--job', help='restrict migration to one private job ID')
    args = parser.parse_args()
    if args.job is not None and not re.fullmatch(r'[a-f0-9]{32}', args.job):
        parser.error('invalid job ID')
    failed = False
    jobs = args.root.absolute() / 'jobs'
    try:
        _checked_ancestors(jobs)
        selected = [jobs / args.job] if args.job else sorted(jobs.iterdir())
    except (OSError, ValueError):
        print('REFUSED invalid_jobs_root', flush=True)
        return 2
    for job in selected:
        try:
            if not re.fullmatch(r'[a-f0-9]{32}', job.name):
                continue
            _plain(job, directory=True)
            source = job / 'run.json'
            if not source.exists() or _plain(source).st_size <= _MAX_RUN_BYTES:
                continue
            old, new, counts = migrate(job, args.root / 'migration-backups', apply=args.apply)
            print('APPLIED' if args.apply else 'VERIFIED DRY RUN', old, new, *counts, flush=True)
        except MigrationRefused as exc:
            age = () if exc.age_seconds is None else ('age_seconds', exc.age_seconds)
            print('REFUSED', exc.code, *age, flush=True)
            failed = True
        except Exception as exc:
            # Never emit raw paths, identifiers, data values or exception details.
            print('REFUSED', type(exc).__name__, flush=True)
            failed = True
    return 2 if failed else 0


if __name__ == '__main__':
    try:
        raise SystemExit(main())
    except KeyboardInterrupt:
        print('INTERRUPTED', flush=True)
        raise SystemExit(130) from None
