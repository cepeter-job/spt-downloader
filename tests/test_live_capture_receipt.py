import argparse
import hashlib
import json
import os
import subprocess
import sys
from copy import deepcopy
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import coretax  # noqa: E402
from scripts import live_capture_receipt as receipt  # noqa: E402

NPWP = '0' * 16
COMMIT = 'a' * 40
REAL_RUN = subprocess.run
IDENTITY_FIELDS = (
    'key', 'record_id', 'meta', 'list_url', 'list_page',
    'list_page_size', 'row_position', 'source_status',
)


def synthetic_record(index=1, *, capture_complete=True, used='json', requested='json-first',
                     tax_kind='PPh Badan'):
    identifier = f'rec-{index}'
    return {
        'key': f'key-{index}',
        'record_id': identifier,
        'scope': [NPWP, 2025, 'period'],
        'source_identity': {'record_id': identifier},
        'list_url': 'https://example.test/list',
        'list_page': 1,
        'list_page_size': 50,
        'row_position': index,
        'source_status': 'SPT Dilaporkan',
        'detail_url': 'https://example.test/detail',
        'meta': {
            'Jenis Pajak': tax_kind,
            'Jenis Surat Pemberitahuan Pajak': f'SPT {tax_kind}',
            'Masa Pajak': 'Januari 2025',
            'Model SPT': 'Normal',
            'Nomor Bukti Penerimaan': 'BP-1',
            'Tanggal Submit SPT': '2025-01-31',
        },
        'capture_complete': capture_complete,
        'sections': [],
        'attachments': [],
        'detail_source': {'requested': requested, 'used': used},
    }


def synthetic_run(*, complete=True, records=None, scope='spt-badan-only'):
    if records is None:
        records = [synthetic_record(1), synthetic_record(2, capture_complete=complete, used='dom')]
    return {
        'npwp': NPWP,
        'year': 2025,
        'year_basis': 'period',
        'taxpayer_name': 'Synthetic',
        'started_at': '2026-01-01T00:00:00+00:00',
        'scope_description': 'Synthetic scope',
        'complete': complete,
        'inventory_complete': True,
        'cli_detail_scope': scope,
        'sources': [{'label': 'Spt Dilaporkan', 'url': 'https://example.test/list'}],
        'selection': {'inventory_count': 2, 'selected_ids': [r['record_id'] for r in records]},
        'errors': [],
        'records': records,
    }


def held_inventory(run, records=None):
    source = run['records'] if records is None else records
    return {
        'npwp': run['npwp'],
        'year': run['year'],
        'year_basis': run['year_basis'],
        'inventory_complete': run['inventory_complete'],
        'records': [{field: deepcopy(record[field]) for field in IDENTITY_FIELDS}
                    for record in source],
    }


def held_selection(inventory, *, mode='badan', selected_ids=None, inventory_count=None):
    return {
        'schema': 1,
        'scope': {key: inventory[key] for key in ('npwp', 'year', 'year_basis')},
        'inventory_count': (len(inventory['records']) if inventory_count is None
                            else inventory_count),
        'selected_ids': ([record['record_id'] for record in inventory['records']]
                         if selected_ids is None else selected_ids),
        'detail_source': receipt.MODES[mode]['detail_source'],
        'cli_detail_scope': receipt.MODES[mode]['scope'],
    }


def write_held(folder, inventory, selection):
    raw = json.dumps(inventory, sort_keys=True).encode('utf-8')
    (folder / 'inventory.json').write_bytes(raw)
    saved = {**selection, 'inventory_sha256': hashlib.sha256(raw).hexdigest()}
    (folder / 'selection.json').write_text(json.dumps(saved), encoding='utf-8')


def write_inventory(folder, run, *, mode='badan'):
    """Write a hash-bound inventory.json and selection.json matching the run."""
    inventory = held_inventory(run)
    write_held(folder, inventory, held_selection(inventory, mode=mode))


def write_run(path, run, *, mode='badan'):
    path.write_text(json.dumps(run), encoding='utf-8')
    write_inventory(path.parent, run, mode=mode)
    return path


def build(path, *, complete=True, outcome='COMPLETE', mode='badan'):
    run = write_run(path, synthetic_run(complete=complete), mode=mode)
    return receipt.build_receipt(
        run, sample='gap-10', mode=mode, capture_commit=COMMIT,
        npwp=NPWP, year=2025, expected_outcome=outcome,
    )


def build_run(tmp_path, run, *, outcome='COMPLETE', mode='badan'):
    return receipt.build_receipt(
        write_run(tmp_path / 'run.json', run, mode=mode), sample='gap-10', mode=mode,
        capture_commit=COMMIT, npwp=NPWP, year=2025, expected_outcome=outcome,
    )


class Completed:
    def __init__(self, returncode):
        self.returncode = returncode


def capture_args(tmp_path, *, mode='badan'):
    root = tmp_path / 'root'
    root.mkdir(exist_ok=True)
    return argparse.Namespace(
        sample='gap-10', mode=mode, year=2025, npwp=NPWP, profile=tmp_path / 'profile',
        root=root, run_id='99', attempt='1',
        receipt=tmp_path / 'receipt.json',
    )


def stub_child(monkeypatch, code, *, write=True, complete=None, malformed=False, mutate=None):
    def run(command):
        if write:
            output = Path(command[command.index('--output') + 1])
            if malformed:
                (output / 'run.json').write_text('{not json', encoding='utf-8')
            else:
                write_run(output / 'run.json',
                          synthetic_run(complete=(code == 0) if complete is None else complete))
            if mutate is not None:
                mutate(output)
        return Completed(code)
    monkeypatch.setattr(receipt.subprocess, 'run', run)
    monkeypatch.setattr(receipt, 'capture_commit', lambda root: COMMIT)


@pytest.mark.parametrize('mode', sorted(receipt.MODES))
def test_mode_matrix_is_accepted_by_the_cli_validator(mode):
    cli = coretax.parser()
    args = cli.parse_args([
        '--npwp', NPWP, '--year', '2025', '--non-interactive', *receipt.mode_arguments(mode),
    ])
    coretax._normalize_cli_arguments(cli, args)
    coretax._validate_cli_mode_flags(cli, args)
    assert args.detail_source in {'dom', 'json-first', 'json-only'}


def test_corporate_modes_keep_their_reviewed_opt_in():
    api_first = receipt.mode_arguments('badan-l3b-api-first')
    assert '--l3b-api-first' in api_first
    assert api_first[api_first.index('--spt-only') + 1] == 'badan'
    strict = receipt.mode_arguments('badan-json-only')
    assert 'json-only' in strict
    assert strict[strict.index('--spt-only') + 1] == 'badan'


@pytest.mark.parametrize('sample', list(receipt.GAP_SAMPLES))
def test_sample_accepts_only_listed_gap_ids(sample):
    assert receipt.validate_sample(sample) == sample


@pytest.mark.parametrize('sample', [
    '', 'Gap10', 'gap-2', 'gap-11', '../gap-10', 'gap/10', 'gap*', 'gap 10', 'gap_10',
    'x' * 33, 'a\\b', '0' * 16, '1234567890123456',
])
def test_sample_rejects_unlisted_labels_and_identifier_shaped_input(sample):
    with pytest.raises(ValueError):
        receipt.validate_sample(sample)


def test_fresh_output_directory_is_unique_per_run(tmp_path):
    folder = receipt.fresh_output_directory(tmp_path, '123', '1', 'gap-10')
    assert folder == tmp_path / 'run-123-attempt-1' / 'gap-10'
    assert folder.is_dir()
    with pytest.raises(ValueError):
        receipt.fresh_output_directory(tmp_path, '123', '1', 'gap-10')


def test_existing_run_parent_is_rejected(tmp_path):
    receipt.fresh_output_directory(tmp_path, '123', '1', 'gap-10')
    with pytest.raises(ValueError):
        receipt.fresh_output_directory(tmp_path, '123', '1', 'gap-3')


def test_junction_run_parent_is_rejected(tmp_path):
    outside = tmp_path / 'outside'
    outside.mkdir()
    link = tmp_path / 'run-5-attempt-1'
    if os.name == 'nt':
        REAL_RUN(
            ['cmd', '/c', 'mklink', '/J', str(link), str(outside)],
            check=True, capture_output=True,
        )
    else:
        link.symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        receipt.fresh_output_directory(tmp_path, '5', '1', 'gap-10')
    assert not (outside / 'gap-10').exists()


def test_fresh_output_directory_rejects_missing_root(tmp_path):
    with pytest.raises(ValueError):
        receipt.fresh_output_directory(tmp_path / 'missing', '1', '1', 'gap-10')


def test_receipt_is_content_free_and_traceable(tmp_path):
    built = build(tmp_path / 'run.json', complete=False, outcome='PARTIAL')
    assert built['outcome'] == 'PARTIAL'
    assert built['record_count'] == 2
    assert built['complete_records'] == 1
    assert built['partial_records'] == 1
    assert built['detail_used'] == {'json': 1, 'dom': 1, 'other': 0}
    assert built['integrity_digest'].startswith('sha256:')
    assert set(built) == receipt.RECEIPT_KEYS
    serialized = json.dumps(built)
    for forbidden in (NPWP, 'Synthetic', 'rec-1', 'example.test', 'Januari'):
        assert forbidden not in serialized


def test_receipt_round_trip_and_extra_field_rejection(tmp_path):
    built = build(tmp_path / 'run.json')
    destination = tmp_path / 'receipt.json'
    receipt.write_receipt(built, destination)
    loaded = json.loads(destination.read_text(encoding='utf-8'))
    assert receipt.validate_receipt(loaded) == built
    loaded['extra'] = 'taxpayer'
    with pytest.raises(ValueError):
        receipt.validate_receipt(loaded)


def test_receipt_rejects_complete_with_partial_records(tmp_path):
    built = build(tmp_path / 'run.json')
    built['partial_records'] = 1
    built['complete_records'] = 1
    with pytest.raises(ValueError):
        receipt.validate_receipt(built)


def test_receipt_rejects_inconsistent_counts(tmp_path):
    built = build(tmp_path / 'run.json')
    built['complete_records'] += 1
    with pytest.raises(ValueError):
        receipt.validate_receipt(built)


def test_build_rejects_contradictory_complete_flag(tmp_path):
    run = synthetic_run(complete=True, records=[synthetic_record(1, capture_complete=False)])
    with pytest.raises(ValueError):
        build_run(tmp_path, run)


def test_build_rejects_truthy_non_boolean_flag(tmp_path):
    run = synthetic_run()
    run['complete'] = 1
    with pytest.raises(ValueError):
        build_run(tmp_path, run)


def test_build_rejects_scope_and_mode_mismatch(tmp_path):
    run = synthetic_run()
    run['npwp'] = '1' * 16
    for record in run['records']:
        record['scope'] = ['1' * 16, 2025, 'period']
    with pytest.raises(ValueError):
        build_run(tmp_path, run)
    with pytest.raises(ValueError):
        build_run(tmp_path, synthetic_run(scope='spt-ppn-only'))
    with pytest.raises(ValueError):
        build_run(tmp_path, synthetic_run(), outcome='PARTIAL')


def test_build_rejects_detail_source_mismatch(tmp_path):
    run = synthetic_run(records=[synthetic_record(1, requested='json-only')])
    with pytest.raises(ValueError):
        build_run(tmp_path, run)


def test_build_rejects_selection_record_mismatch(tmp_path):
    run = synthetic_run()
    run['selection']['selected_ids'] = ['rec-1', 'rec-3']
    with pytest.raises(ValueError):
        build_run(tmp_path, run)
    missing = synthetic_run()
    missing['selection'] = {'inventory_count': 2, 'selected_ids': ['rec-1']}
    with pytest.raises(ValueError):
        build_run(tmp_path, missing)
    low = synthetic_run()
    low['selection']['inventory_count'] = 1
    with pytest.raises(ValueError):
        build_run(tmp_path, low)
    swapped = synthetic_run()
    swapped['selection']['selected_ids'] = ['rec-2', 'rec-1']
    with pytest.raises(ValueError):
        build_run(tmp_path, swapped)
    extra = synthetic_run()
    extra['selection']['taxpayer'] = NPWP
    with pytest.raises(ValueError):
        build_run(tmp_path, extra)


def test_build_rejects_source_identity_mismatch(tmp_path):
    run = synthetic_run()
    run['records'][0]['source_identity'] = {'record_id': 'rec-9'}
    with pytest.raises(ValueError):
        build_run(tmp_path, run)


def test_build_rejects_oversized_checkpoint(tmp_path, monkeypatch):
    import coretax_run_json
    monkeypatch.setattr(coretax_run_json, 'RUN_JSON_MAX_BYTES', 64)
    with pytest.raises(ValueError):
        build(tmp_path / 'run.json')


def test_run_refuses_replaced_checkpoint_file(tmp_path, monkeypatch):
    def replace_with_directory(output):
        target = output / 'run.json'
        target.unlink()
        target.mkdir()
    stub_child(monkeypatch, 0, mutate=replace_with_directory)
    args = capture_args(tmp_path)
    with pytest.raises(ValueError):
        receipt._run_capture(args)
    assert not args.receipt.exists()


def test_build_rejects_non_ordinary_checkpoint(tmp_path):
    folder = tmp_path / 'dir-run.json'
    folder.mkdir()
    with pytest.raises(ValueError):
        receipt.build_receipt(
            folder / 'run.json', sample='gap-10', mode='badan', capture_commit=COMMIT,
            npwp=NPWP, year=2025, expected_outcome='COMPLETE',
        )


def test_run_publishes_complete_receipt_for_exit_zero(tmp_path, monkeypatch):
    stub_child(monkeypatch, 0)
    args = capture_args(tmp_path)
    receipt._run_capture(args)
    loaded = json.loads(args.receipt.read_text(encoding='utf-8'))
    assert receipt.validate_receipt(loaded)['outcome'] == 'COMPLETE'


def test_run_publishes_partial_receipt_for_exit_two(tmp_path, monkeypatch):
    stub_child(monkeypatch, 2)
    args = capture_args(tmp_path)
    receipt._run_capture(args)
    loaded = json.loads(args.receipt.read_text(encoding='utf-8'))
    assert receipt.validate_receipt(loaded)['outcome'] == 'PARTIAL'
    assert loaded['partial_records'] == 1


def test_run_creates_missing_receipt_parent(tmp_path, monkeypatch):
    stub_child(monkeypatch, 0)
    args = capture_args(tmp_path)
    args.receipt = tmp_path / 'docs' / 'evidence' / 'receipt.json'
    receipt._run_capture(args)
    assert receipt.read_receipt(args.receipt)['outcome'] == 'COMPLETE'


@pytest.mark.parametrize('code', [1, 3, 130])
def test_run_refuses_other_exit_codes(tmp_path, monkeypatch, code):
    stub_child(monkeypatch, code)
    args = capture_args(tmp_path)
    with pytest.raises(RuntimeError):
        receipt._run_capture(args)
    assert not args.receipt.exists()


def test_run_refuses_missing_or_malformed_checkpoint(tmp_path, monkeypatch):
    stub_child(monkeypatch, 0, write=False)
    with pytest.raises(ValueError):
        receipt._run_capture(capture_args(tmp_path))
    stub_child(monkeypatch, 0, malformed=True)
    second = capture_args(tmp_path)
    second.root = tmp_path / 'root-2'
    with pytest.raises(ValueError):
        receipt._run_capture(second)


def test_run_refuses_outcome_disagreement(tmp_path, monkeypatch):
    stub_child(monkeypatch, 0, complete=False)
    with pytest.raises(ValueError):
        receipt._run_capture(capture_args(tmp_path))


def test_run_refuses_root_drift_after_child(tmp_path, monkeypatch):
    import types

    import spt_desktop.output_windows as output_windows
    monkeypatch.setattr(output_windows, 'sys', types.SimpleNamespace(platform='linux'))

    def replace_run_dir(output):
        run_dir = output.parent
        outside = tmp_path / 'outside-drift'
        outside.mkdir(exist_ok=True)
        (output / 'run.json').replace(outside / 'run.json')
        for extra in ('inventory.json', 'selection.json'):
            (output / extra).unlink(missing_ok=True)
        output.rmdir()
        run_dir.rmdir()
        if os.name == 'nt':
            REAL_RUN(['cmd', '/c', 'mklink', '/J', str(run_dir), str(outside)],
                           check=True, capture_output=True)
        else:
            run_dir.symlink_to(outside, target_is_directory=True)
    stub_child(monkeypatch, 0, mutate=replace_run_dir)
    args = capture_args(tmp_path)
    with pytest.raises(ValueError):
        receipt._run_capture(args)
    assert not args.receipt.exists()


def test_build_rejects_held_inventory_and_selection_changed_together(tmp_path):
    run = synthetic_run()
    path = write_run(tmp_path / 'run.json', run)
    inventory = json.loads((tmp_path / 'inventory.json').read_text(encoding='utf-8'))
    selection = json.loads((tmp_path / 'selection.json').read_text(encoding='utf-8'))
    inventory['records'] = inventory['records'][:1]
    selection['inventory_count'] = 1
    selection['selected_ids'] = ['rec-1']
    (tmp_path / 'inventory.json').write_text(json.dumps(inventory), encoding='utf-8')
    (tmp_path / 'selection.json').write_text(json.dumps(selection), encoding='utf-8')
    with pytest.raises(ValueError):
        receipt.build_receipt(
            path, sample='gap-10', mode='badan', capture_commit=COMMIT,
            npwp=NPWP, year=2025, expected_outcome='COMPLETE',
        )


def test_build_rejects_held_selection_scope_mismatch(tmp_path):
    run = synthetic_run()
    path = write_run(tmp_path / 'run.json', run)
    selection = json.loads((tmp_path / 'selection.json').read_text(encoding='utf-8'))
    selection['cli_detail_scope'] = 'spt-ppn-only'
    (tmp_path / 'selection.json').write_text(json.dumps(selection), encoding='utf-8')
    with pytest.raises(ValueError):
        receipt.build_receipt(
            path, sample='gap-10', mode='badan', capture_commit=COMMIT,
            npwp=NPWP, year=2025, expected_outcome='COMPLETE',
        )


def test_build_rejects_record_tax_kind_for_mode(tmp_path):
    run = synthetic_run(records=[synthetic_record(1, tax_kind='PPN')])
    with pytest.raises(ValueError):
        build_run(tmp_path, run)
    ppn = synthetic_run(
        scope='spt-ppn-only',
        records=[synthetic_record(1, tax_kind='PPN'), synthetic_record(2, tax_kind='PPN')],
    )
    assert build_run(tmp_path, ppn, mode='ppn')['outcome'] == 'COMPLETE'


def test_build_rejects_submission_year_basis(tmp_path):
    run = synthetic_run()
    run['year_basis'] = 'submission'
    with pytest.raises(ValueError):
        build_run(tmp_path, run)


def test_receipt_parse_rejects_duplicate_keys(tmp_path):
    built = build(tmp_path / 'run.json')
    text = json.dumps(built, sort_keys=True)
    duplicated = '{"schema":"x",' + text[1:]
    with pytest.raises(ValueError):
        receipt.parse_receipt(duplicated.encode('utf-8'))


def test_validate_writes_canonical_bytes_and_refuses_invalid(tmp_path):
    built = build(tmp_path / 'run.json')
    source = tmp_path / 'receipt.json'
    source.write_text(json.dumps(built, indent=2), encoding='utf-8')
    output = tmp_path / 'canonical.json'
    args = argparse.Namespace(receipt=source, output=output)
    receipt._validate_file(args)
    assert output.read_bytes() == receipt.canonical_bytes(built)
    assert receipt.parse_receipt(output.read_bytes()) == built
    invalid = tmp_path / 'invalid.json'
    invalid.write_text(json.dumps({**built, 'taxpayer': NPWP}), encoding='utf-8')
    with pytest.raises(ValueError):
        receipt._validate_file(argparse.Namespace(receipt=invalid, output=tmp_path / 'bad.json'))
    assert not (tmp_path / 'bad.json').exists()


def _git_repo(tmp_path):
    repo = tmp_path / 'repo'
    repo.mkdir()
    REAL_RUN(['git', 'init', '-q'], cwd=repo, check=True, capture_output=True)
    (repo / 'file.txt').write_text('one', encoding='utf-8')
    REAL_RUN(['git', 'add', 'file.txt'], cwd=repo, check=True, capture_output=True)
    REAL_RUN(
        ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
         'commit', '-q', '-m', 'one'], cwd=repo, check=True, capture_output=True)
    head = REAL_RUN(['git', 'rev-parse', 'HEAD'], cwd=repo, check=True,
                    capture_output=True, text=True).stdout.strip()
    REAL_RUN(['git', 'update-ref', 'refs/remotes/origin/main', head],
             cwd=repo, check=True, capture_output=True)
    return repo, head


def test_capture_commit_derives_clean_reviewed_head(tmp_path):
    repo, head = _git_repo(tmp_path)
    assert receipt.capture_commit(repo) == head
    (repo / 'file.txt').write_text('dirty', encoding='utf-8')
    with pytest.raises(ValueError):
        receipt.capture_commit(repo)
    (repo / 'file.txt').write_text('one', encoding='utf-8')
    (repo / 'file.txt').write_text('two', encoding='utf-8')
    REAL_RUN(['git', 'add', 'file.txt'], cwd=repo, check=True, capture_output=True)
    REAL_RUN(
        ['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.test',
         'commit', '-q', '-m', 'two'], cwd=repo, check=True, capture_output=True)
    with pytest.raises(ValueError):
        receipt.capture_commit(repo)


def test_run_refuses_checkout_drift_after_child(tmp_path, monkeypatch):
    stub_child(monkeypatch, 0)
    commits = iter([COMMIT, 'b' * 40])
    monkeypatch.setattr(receipt, 'capture_commit', lambda root: next(commits))
    args = capture_args(tmp_path)
    with pytest.raises(RuntimeError):
        receipt._run_capture(args)
    assert not args.receipt.exists()


def test_build_rejects_held_inventory_scope_with_regenerated_digest(tmp_path):
    run = synthetic_run()
    path = write_run(tmp_path / 'run.json', run)
    for field, value in (('npwp', '1' * 16), ('year_basis', 'submission')):
        inventory = held_inventory(run)
        inventory[field] = value
        write_held(tmp_path, inventory, held_selection(inventory))
        with pytest.raises(ValueError):
            receipt.build_receipt(
                path, sample='gap-10', mode='badan', capture_commit=COMMIT,
                npwp=NPWP, year=2025, expected_outcome='COMPLETE',
            )


def test_build_rejects_held_inventory_completeness_mismatch(tmp_path):
    run = synthetic_run()
    path = write_run(tmp_path / 'run.json', run)
    inventory = held_inventory(run)
    inventory['inventory_complete'] = False
    write_held(tmp_path, inventory, held_selection(inventory))
    with pytest.raises(ValueError):
        receipt.build_receipt(
            path, sample='gap-10', mode='badan', capture_commit=COMMIT,
            npwp=NPWP, year=2025, expected_outcome='COMPLETE',
        )


def test_build_rejects_held_selection_subset_of_matching_tax(tmp_path):
    run = synthetic_run()
    run['selection']['inventory_count'] = 3
    path = write_run(tmp_path / 'run.json', run)
    inventory = held_inventory(run)
    extra = synthetic_record(3)
    inventory['records'].append(
        {field: deepcopy(extra[field]) for field in IDENTITY_FIELDS})
    write_held(tmp_path, inventory,
               held_selection(inventory, selected_ids=['rec-1', 'rec-2'],
                              inventory_count=3))
    with pytest.raises(ValueError):
        receipt.build_receipt(
            path, sample='gap-10', mode='badan', capture_commit=COMMIT,
            npwp=NPWP, year=2025, expected_outcome='COMPLETE',
        )


def test_build_accepts_held_inventory_with_other_tax_kind(tmp_path):
    run = synthetic_run()
    run['selection']['inventory_count'] = 3
    path = write_run(tmp_path / 'run.json', run)
    inventory = held_inventory(run)
    other = synthetic_record(3, tax_kind='PPN')
    inventory['records'].append(
        {field: deepcopy(other[field]) for field in IDENTITY_FIELDS})
    write_held(tmp_path, inventory,
               held_selection(inventory, selected_ids=['rec-1', 'rec-2'],
                              inventory_count=3))
    built = receipt.build_receipt(
        path, sample='gap-10', mode='badan', capture_commit=COMMIT,
        npwp=NPWP, year=2025, expected_outcome='COMPLETE',
    )
    assert built['outcome'] == 'COMPLETE'


def test_run_refuses_manifest_directory_swap_after_checkpoint_read(tmp_path, monkeypatch):
    import types

    import coretax_resume
    import spt_desktop.output_windows as output_windows
    monkeypatch.setattr(output_windows, 'sys', types.SimpleNamespace(platform='linux'))

    def swap_directory(output):
        aside = output.with_name(output.name + '-aside')
        output.rename(aside)
        output.mkdir()
        for name in ('run.json', 'inventory.json', 'selection.json'):
            (aside / name).rename(output / name)
        aside.rmdir()

    real_load = coretax_resume.load_resume_inventory_with_records

    def swapping(folder, *, detail_source=None):
        swap_directory(Path(folder))
        return real_load(folder, detail_source=detail_source)

    monkeypatch.setattr(
        coretax_resume, 'load_resume_inventory_with_records', swapping)
    stub_child(monkeypatch, 0)
    args = capture_args(tmp_path)
    with pytest.raises(ValueError):
        receipt._run_capture(args)
    assert not args.receipt.exists()
