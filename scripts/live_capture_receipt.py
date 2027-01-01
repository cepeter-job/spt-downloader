"""Run one authorized read-only capture locally and publish a content-free receipt.

The raw capture stays on the operator machine. Only the allowlisted receipt is
written for artifact upload; validation fails closed on any extra field.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from pathlib import Path

SCHEMA = 'spt-live-capture-receipt-v1'
GAP_SAMPLES = ('gap-1', 'gap-3', 'gap-4', 'gap-5', 'gap-6', 'gap-7', 'gap-8', 'gap-9', 'gap-10')
COMMIT_PATTERN = '0123456789abcdef'
DIGEST_PREFIX = 'sha256:'
OUTCOMES = ('COMPLETE', 'PARTIAL')
DETAIL_USED = ('json', 'dom', 'other')
SELECTION_KEYS = {'inventory_count', 'selected_ids'}

MODES = {
    'ppn': {
        'arguments': ('--spt-only', 'ppn', '--detail-source', 'json-first'),
        'scope': 'spt-ppn-only',
        'tax_kind': 'PPN',
        'detail_source': 'json-first',
    },
    'unifikasi': {
        'arguments': ('--spt-only', 'unifikasi', '--detail-source', 'json-first'),
        'scope': 'spt-unifikasi-only',
        'tax_kind': 'PPh Unifikasi',
        'detail_source': 'json-first',
    },
    'pph21': {
        'arguments': ('--spt-only', 'pph21', '--detail-source', 'json-first'),
        'scope': 'spt-pph21-only',
        'tax_kind': 'PPh Pasal 21/26',
        'detail_source': 'json-first',
    },
    'badan': {
        'arguments': ('--spt-only', 'badan', '--detail-source', 'json-first'),
        'scope': 'spt-badan-only',
        'tax_kind': 'PPh Badan',
        'detail_source': 'json-first',
    },
    'badan-l3b-api-first': {
        'arguments': ('--spt-only', 'badan', '--detail-source', 'json-first', '--l3b-api-first'),
        'scope': 'spt-badan-only',
        'tax_kind': 'PPh Badan',
        'detail_source': 'json-first',
    },
    'badan-json-only': {
        'arguments': ('--spt-only', 'badan', '--detail-source', 'json-only'),
        'scope': 'spt-badan-only',
        'tax_kind': 'PPh Badan',
        'detail_source': 'json-only',
    },
}
RECEIPT_KEYS = {
    'schema', 'sample', 'mode', 'capture_commit', 'outcome', 'record_count',
    'complete_records', 'partial_records', 'detail_used', 'integrity_digest',
}


def mode_arguments(mode):
    if mode not in MODES:
        raise ValueError(f'unknown mode: {mode}')
    return list(MODES[mode]['arguments'])


def validate_sample(sample):
    if not isinstance(sample, str) or sample not in GAP_SAMPLES:
        raise ValueError('sample must be a listed gap id')
    return sample


def _is_reparse(path):
    return path.is_symlink() or path.is_junction()


def _ordinary_directory(path):
    return path.is_dir() and not _is_reparse(path)


def _fresh_run_directory(root, run_id, attempt, sample):
    validate_sample(sample)
    if not str(run_id).isdigit() or not str(attempt).isdigit():
        raise ValueError('run id and attempt must be digits')
    root_path = Path(root)
    if any(_is_reparse(part) for part in (root_path, *root_path.parents)):
        raise ValueError('capture root has a reparse point')
    if not _ordinary_directory(root_path):
        raise ValueError('capture root must exist')
    run_root = root_path / f'run-{run_id}-attempt-{attempt}'
    try:
        run_root.mkdir()
    except FileExistsError:
        raise ValueError('capture run directory already exists') from None
    if not _ordinary_directory(run_root):
        raise ValueError('capture run directory is not ordinary')
    folder = run_root / sample
    try:
        folder.mkdir()
    except FileExistsError:
        raise ValueError('capture folder already exists') from None
    if not _ordinary_directory(folder):
        raise ValueError('capture folder is not ordinary')
    return folder


def fresh_output_directory(root, run_id, attempt, sample):
    """Return a new run/attempt/sample directory; reject reuse and reparse points."""
    return _fresh_run_directory(root, run_id, attempt, sample)


def _validate_run_scope(run, *, mode, npwp, year):
    if run['npwp'] != npwp or str(run['year']) != str(year):
        raise ValueError('checkpoint scope differs from the requested capture')
    if run.get('year_basis') != 'period':
        raise ValueError('checkpoint year basis must be period')
    if run.get('cli_detail_scope') != MODES[mode]['scope']:
        raise ValueError('checkpoint detail scope differs from the requested mode')
    if type(run.get('complete')) is not bool or type(run.get('inventory_complete')) is not bool:
        raise ValueError('checkpoint completion flags must be booleans')
    if run['complete'] and (not run['inventory_complete'] or not run['records']):
        raise ValueError('COMPLETE checkpoint requires verified inventory and records')
    return [npwp, int(year), run['year_basis']]


def _validate_sources(run):
    sources = run.get('sources')
    if not isinstance(sources, list) or not sources or any(not isinstance(item, dict) for item in sources):
        raise ValueError('checkpoint sources are missing')


def _validate_selection(run, records):
    selection = run.get('selection')
    if not isinstance(selection, dict) or set(selection) != SELECTION_KEYS:
        raise ValueError('checkpoint selection is missing')
    selected = selection['selected_ids']
    if (not isinstance(selected, list) or not selected
            or any(not isinstance(item, str) for item in selected)
            or len(selected) != len(set(selected))):
        raise ValueError('checkpoint selection ids are invalid')
    count = selection['inventory_count']
    if type(count) is not int or count < len(selected):
        raise ValueError('checkpoint inventory count is inconsistent')
    identifiers = [record.get('record_id') for record in records]
    if any(not isinstance(item, str) for item in identifiers) or identifiers != selected:
        raise ValueError('checkpoint records differ from the selected inventory')
    for record in records:
        identity = record.get('source_identity')
        if not isinstance(identity, dict) or identity.get('record_id') != record.get('record_id'):
            raise ValueError('record source identity differs from its identifier')


def _validate_held_inventory(folder, run, *, mode, requested, guard=None):
    from coretax_resume import load_resume_inventory_with_records
    from coretax_pdf import _directories

    selected, source, inventory = load_resume_inventory_with_records(
        folder, detail_source=requested)
    if guard is not None:
        # Recheck the held directory identities after the manifests were read.
        guard.include(_directories(folder))
    if source != requested:
        raise ValueError('held selection detail source differs from the requested mode')
    if selected.get('cli_detail_scope') != MODES[mode]['scope']:
        raise ValueError('held selection scope differs from the requested mode')
    _validate_held_scope(selected, inventory, run, mode)
    _validate_held_records(selected, run)


def _validate_held_scope(selected, inventory, run, mode):
    if (selected.get('npwp') != run.get('npwp')
            or str(selected.get('year')) != str(run.get('year'))
            or selected.get('year_basis') != run.get('year_basis')):
        raise ValueError('held inventory scope differs from the checkpoint')
    if selected.get('inventory_complete') is not run.get('inventory_complete'):
        raise ValueError('held inventory completeness differs from the checkpoint')
    if selected.get('selection') != run.get('selection'):
        raise ValueError('checkpoint selection differs from the held selection manifest')
    tax_kind = MODES[mode]['tax_kind']
    matching = [
        record.get('record_id') for record in inventory.get('records', [])
        if isinstance(record, dict) and isinstance(record.get('meta'), dict)
        and record['meta'].get('Jenis Pajak') == tax_kind
    ]
    if selected['selection']['selected_ids'] != matching:
        raise ValueError('held selection does not cover every matching-tax inventory record')


def _validate_held_records(selected, run):
    from coretax_resume import _IDENTITY_FIELDS

    originals = selected.get('records')
    records = run['records']
    if not isinstance(originals, list) or len(originals) != len(records):
        raise ValueError('checkpoint records differ from the held inventory')
    for actual, original in zip(records, originals):
        if not isinstance(original, dict) or any(
                actual.get(key) != original.get(key) for key in _IDENTITY_FIELDS):
            raise ValueError('checkpoint record identities differ from the held inventory')


def _validate_record(record, expected_scope, mode):
    if record.get('scope') != expected_scope:
        raise ValueError('record scope differs from the capture scope')
    meta = record.get('meta')
    if not isinstance(meta, dict) or meta.get('Jenis Pajak') != MODES[mode]['tax_kind']:
        raise ValueError('record tax kind differs from the requested mode')
    detail = record.get('detail_source')
    if not isinstance(detail, dict) or detail.get('requested') != MODES[mode]['detail_source']:
        raise ValueError('record detail source differs from the requested mode')


def _validate_run(run, *, folder, mode, npwp, year, guard=None):
    from coretax_exporter import validate_export_run

    validate_export_run(run)
    expected_scope = _validate_run_scope(run, mode=mode, npwp=npwp, year=year)
    _validate_sources(run)
    records = run['records']
    if not isinstance(records, list):
        raise ValueError('checkpoint records must be a list')
    _validate_selection(run, records)
    requested = MODES[mode]['detail_source']
    _validate_held_inventory(folder, run, mode=mode, requested=requested, guard=guard)
    for record in records:
        _validate_record(record, expected_scope, mode)


def _validate_commit(commit):
    if (not isinstance(commit, str) or len(commit) != 40
            or any(character not in COMMIT_PATTERN for character in commit)):
        raise ValueError('commit must be a full lowercase SHA')


def _read_checkpoint(path, guard):
    from coretax_run_json import RUN_JSON_MAX_BYTES, read_json_checkpoint
    from coretax_pdf import _directories
    from spt_desktop.output_windows import locked_file

    if (path.name != 'run.json' or not _ordinary_directory(path.parent)
            or not path.is_file() or _is_reparse(path)):
        raise ValueError('checkpoint file is missing or not ordinary')
    guard.include(_directories(path.parent))
    with locked_file(path) as stream:
        value, raw = read_json_checkpoint(
            stream, filename='run.json', max_bytes=RUN_JSON_MAX_BYTES,
            other_too_large='Checkpoint exceeds the supported size')
    return value, raw


def _receipt_counts(records):
    complete = sum(1 for record in records if record.get('capture_complete') is True)
    detail_used = {key: 0 for key in DETAIL_USED}
    for record in records:
        detail = record.get('detail_source')
        used = detail.get('used') if isinstance(detail, dict) else None
        detail_used[used if used in detail_used else 'other'] += 1
    return complete, detail_used


def build_receipt(run_path, *, sample, mode, capture_commit, npwp, year, expected_outcome):
    """Read the owned checkpoint under directory custody and build the receipt."""
    from spt_desktop.output_windows import DirectoryGuard

    validate_sample(sample)
    if mode not in MODES:
        raise ValueError(f'unknown mode: {mode}')
    _validate_commit(capture_commit)
    if expected_outcome not in OUTCOMES:
        raise ValueError('expected outcome invalid')
    path = Path(run_path)
    with DirectoryGuard() as guard:
        run, raw = _read_checkpoint(path, guard)
        return _build_validated_receipt(
            run, raw, folder=path.parent, sample=sample, mode=mode,
            capture_commit=capture_commit, npwp=npwp, year=year,
            expected_outcome=expected_outcome, guard=guard)


def _build_validated_receipt(run, raw, *, folder, sample, mode, capture_commit,
                             npwp, year, expected_outcome, guard=None):
    if not isinstance(run, dict):
        raise ValueError('checkpoint must be a JSON object')
    _validate_run(run, folder=folder, mode=mode, npwp=npwp, year=year, guard=guard)
    outcome = 'COMPLETE' if run['complete'] else 'PARTIAL'
    if outcome != expected_outcome:
        raise ValueError('checkpoint outcome disagrees with the subprocess exit status')
    records = run['records']
    complete, detail_used = _receipt_counts(records)
    return {
        'schema': SCHEMA,
        'sample': sample,
        'mode': mode,
        'capture_commit': capture_commit,
        'outcome': outcome,
        'record_count': len(records),
        'complete_records': complete,
        'partial_records': len(records) - complete,
        'detail_used': detail_used,
        'integrity_digest': DIGEST_PREFIX + hashlib.sha256(raw).hexdigest(),
    }


def _validate_receipt_counts(receipt):
    if receipt['complete_records'] + receipt['partial_records'] != receipt['record_count']:
        raise ValueError('receipt counts inconsistent')
    if receipt['outcome'] == 'COMPLETE' and (receipt['partial_records'] or not receipt['record_count']):
        raise ValueError('COMPLETE receipt requires complete records')
    detail_used = receipt['detail_used']
    if not isinstance(detail_used, dict) or set(detail_used) != set(DETAIL_USED):
        raise ValueError('receipt detail_used invalid')
    if any(type(value) is not int or value < 0 for value in detail_used.values()):
        raise ValueError('receipt detail_used invalid')
    if sum(detail_used.values()) != receipt['record_count']:
        raise ValueError('receipt detail_used inconsistent')


def validate_receipt(receipt):
    if not isinstance(receipt, dict) or set(receipt) != RECEIPT_KEYS:
        raise ValueError('receipt fields do not match the allowlist')
    if receipt['schema'] != SCHEMA:
        raise ValueError('receipt schema mismatch')
    validate_sample(receipt['sample'])
    if receipt['mode'] not in MODES:
        raise ValueError('receipt mode unknown')
    _validate_commit(receipt['capture_commit'])
    if receipt['outcome'] not in OUTCOMES:
        raise ValueError('receipt outcome invalid')
    for key in ('record_count', 'complete_records', 'partial_records'):
        if type(receipt[key]) is not int or receipt[key] < 0:
            raise ValueError(f'receipt {key} invalid')
    _validate_receipt_counts(receipt)
    digest = receipt['integrity_digest']
    if (not isinstance(digest, str) or not digest.startswith(DIGEST_PREFIX)
            or len(digest) != len(DIGEST_PREFIX) + 64
            or any(c not in COMMIT_PATTERN for c in digest[len(DIGEST_PREFIX):])):
        raise ValueError('receipt digest invalid')
    return receipt


def _unique_object(pairs):
    value = {}
    for key, item in pairs:
        if key in value:
            raise ValueError(f'duplicate receipt key: {key}')
        value[key] = item
    return value


def parse_receipt(raw):
    """Parse receipt bytes, rejecting duplicate keys, and validate the object."""
    try:
        text = raw.decode('utf-8')
    except UnicodeDecodeError:
        raise ValueError('receipt must be UTF-8') from None
    try:
        value = json.loads(text, object_pairs_hook=_unique_object)
    except json.JSONDecodeError:
        raise ValueError('receipt is not valid JSON') from None
    return validate_receipt(value)


def read_receipt(path):
    return parse_receipt(Path(path).read_bytes())


def canonical_bytes(receipt):
    validate_receipt(receipt)
    text = json.dumps(receipt, sort_keys=True, ensure_ascii=True, separators=(',', ':'))
    return (text + '\n').encode('utf-8')


def write_receipt(receipt, destination):
    destination = Path(destination)
    destination.parent.mkdir(parents=True, exist_ok=True)
    destination.write_bytes(canonical_bytes(receipt))


def _git(root, *arguments, check=True):
    completed = subprocess.run(
        ['git', *arguments], cwd=root, capture_output=True, text=True, check=False)
    if check and completed.returncode != 0:
        raise ValueError(f'git {" ".join(arguments)} failed')
    return completed


def capture_commit(root):
    """Return HEAD of a clean checkout merged to origin/main; refuse drift."""
    root = Path(root)
    commit = _git(root, 'rev-parse', 'HEAD').stdout.strip()
    _validate_commit(commit)
    if _git(root, 'status', '--porcelain', '--untracked-files=no').stdout.strip():
        raise ValueError('capture checkout has tracked changes')
    if _git(root, 'merge-base', '--is-ancestor', commit, 'origin/main', check=False).returncode != 0:
        raise ValueError('capture checkout HEAD is not merged to origin/main')
    return commit


def _run_capture(args):
    from coretax_pdf import _directories
    from spt_desktop.output_windows import DirectoryGuard

    root = Path(__file__).resolve().parent.parent
    commit = capture_commit(root)
    output = fresh_output_directory(args.root, args.run_id, args.attempt, args.sample)
    command = [
        sys.executable, str(root / 'coretax.py'),
        '--npwp', args.npwp, '--year', str(args.year), '--non-interactive',
        '--profile', str(args.profile), '--output', str(output), *mode_arguments(args.mode),
    ]
    with DirectoryGuard() as guard:
        guard.include(_directories(output))
        completed = subprocess.run(command)
        code = completed.returncode
        if code not in (0, 2):
            raise RuntimeError(f'capture exited with status {code}')
        run, raw = _read_checkpoint(output / 'run.json', guard)
        receipt = _build_validated_receipt(
            run, raw, folder=output, sample=args.sample, mode=args.mode,
            capture_commit=commit, npwp=args.npwp, year=args.year,
            expected_outcome='COMPLETE' if code == 0 else 'PARTIAL',
            guard=guard,
        )
        guard.include(_directories(output))
        if capture_commit(root) != commit:
            raise RuntimeError('capture checkout changed during the run')
        write_receipt(receipt, args.receipt)
    print(json.dumps({'receipt': str(args.receipt), 'outcome': receipt['outcome'],
                      'record_count': receipt['record_count']}))


def _validate_file(args):
    receipt = read_receipt(args.receipt)
    if args.output is not None:
        Path(args.output).write_bytes(canonical_bytes(receipt))
    print(json.dumps({'valid': True, 'outcome': receipt['outcome']}))


def main(argv=None):
    parser = argparse.ArgumentParser(description='Authorized live capture with a content-free receipt')
    commands = parser.add_subparsers(dest='command', required=True)
    run = commands.add_parser('run')
    run.add_argument('--sample', required=True)
    run.add_argument('--mode', required=True, choices=tuple(MODES))
    run.add_argument('--year', required=True, type=int)
    run.add_argument('--npwp', required=True)
    run.add_argument('--profile', required=True, type=Path)
    run.add_argument('--root', required=True, type=Path)
    run.add_argument('--run-id', required=True)
    run.add_argument('--attempt', required=True)
    run.add_argument('--receipt', required=True, type=Path)
    run.set_defaults(handler=_run_capture)
    check = commands.add_parser('validate')
    check.add_argument('--receipt', required=True, type=Path)
    check.add_argument('--output', type=Path, default=None)
    check.set_defaults(handler=_validate_file)
    args = parser.parse_args(argv)
    args.handler(args)


if __name__ == '__main__':
    main()
