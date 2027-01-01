import csv
import json
import os

import pytest
from openpyxl import Workbook, load_workbook

from coretax_resume_layout import AUDIT_HEADERS, INDEX_HEADERS, LABELS
from spt_desktop import workspace_inventory as inventory


NPWP = '0000000000000001'
YEAR = 2025


@pytest.fixture
def scope(tmp_path):
    folder = tmp_path / f'{NPWP} - Synthetic WP' / str(YEAR)
    folder.mkdir(parents=True)
    return folder


def write_resume(path, *, basis='Masa/Tahun Pajak', year=YEAR):
    book = Workbook()
    summary = book.active
    summary.title = 'Ringkasan'
    index = book.create_sheet('Daftar SPT')
    audit = book.create_sheet('Audit')
    values = (NPWP, year, 'Synthetic WP', basis, 'COMPLETE', 0, 0, 'Synthetic')
    for row, (label, value) in enumerate(zip(LABELS, values, strict=True), 2):
        summary.cell(row, 1, label)
        summary.cell(row, 2, value)
    for column, value in enumerate(INDEX_HEADERS, 1):
        index.cell(4, column, value)
    for column, value in enumerate(AUDIT_HEADERS, 1):
        audit.cell(3, column, value)
    book.save(path)
    book.close()


def write_complete_faktur(folder, *, note=''):
    faktur = folder / 'Detail Faktur'
    faktur.mkdir(parents=True, exist_ok=True)
    with (faktur / 'Audit_Faktur.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('NPWP', 'Tahun', 'Masa', 'Peran', 'Status',
                         'Faktur', 'Detil Objek Faktur', 'Keterangan'))
        for month in range(1, 13):
            for role in ('Penjual', 'Pembeli'):
                writer.writerow((NPWP, YEAR, f'{month:02d}', role, 'KOSONG', '', '', note))
    book = Workbook()
    purchase = book.active
    purchase.title = 'Faktur Pembelian'
    sales = book.create_sheet('Faktur Penjualan')
    for sheet in (purchase, sales):
        sheet.append([sheet.title])
        sheet.append(('Tahun', 'Masa', 'Peran', 'Status pencocokan',
                      'CSV Faktur', 'CSV Detil Faktur'))
    book.save(faktur / 'Faktur Gabungan.xlsx')
    book.close()
    return faktur


@pytest.mark.parametrize('replace_storage', [False, True], ids=['pinned-root', 'replaced-root'])
def test_owned_reader_accepts_results_only_from_its_pinned_storage(tmp_path, monkeypatch, replace_storage):
    from contextlib import nullcontext, redirect_stdout
    from io import StringIO
    import sys
    from types import SimpleNamespace

    from spt_desktop import controller, worker

    workspace = tmp_path / 'private'
    downloads = tmp_path / 'Downloads'
    folder = downloads / f'{NPWP} - Synthetic WP' / str(YEAR)
    folder.mkdir(parents=True)
    write_resume(folder / 'resume.xlsx')
    monkeypatch.setattr(controller, 'downloads_folder', lambda: downloads)
    monkeypatch.setattr(controller, 'ensure_runtime', lambda *_: tmp_path / 'python.exe')
    monkeypatch.setattr(controller, 'worker_source', lambda _: tmp_path)

    def spawn(argv, **_options):
        assert NPWP not in argv and str(YEAR) not in argv
        assert argv[4] == '--workspace-reader'
        child = SimpleNamespace()

        def communicate(packet, *, timeout):
            if replace_storage:
                previous = downloads.rename(tmp_path / 'Previous Downloads')
                folder.mkdir(parents=True)
                (previous / folder.relative_to(downloads) / 'resume.xlsx').replace(folder / 'resume.xlsx')
            with monkeypatch.context() as process, redirect_stdout(StringIO()) as stdout:
                process.setattr(sys, 'stdin', StringIO(packet))
                child.returncode = worker.main(argv[4:])
                return stdout.getvalue(), ''

        child.communicate = communicate
        return child

    monkeypatch.setattr(controller, 'ProcessJob', lambda: nullcontext(SimpleNamespace(spawn=spawn)))
    result = controller.read_workspace_results(workspace, NPWP, str(YEAR), lambda: False)
    if replace_storage:
        assert result is None
    else:
        evidence, storage = result
        assert storage['path'] == str(downloads)
        proof = evidence.pop('proof')
        assert evidence == {'folder': str(folder), 'spt': 'receipt',
                            'mpn': 'missing', 'faktur': 'missing', 'kkp_ews': 'missing',
                            'receipts': ['resume.xlsx'], 'consolidation': None,
                            'blockers': ['mpn_missing', 'faktur_missing']}
        assert len(proof) == 64


def test_empty_folders_do_not_verify_outputs(scope):
    (scope / 'Detail Faktur').mkdir()
    (scope / 'KKP EWS').mkdir()
    results = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert results.folder is None
    assert results.spt == results.mpn == 'missing'
    assert results.faktur == results.kkp_ews == 'unverified'


def test_kkp_ews_inventory_requires_verified_published_output(scope):
    from spt_desktop.kkp_monitor import write_monitor

    output = scope / 'KKP EWS'
    assert inventory.inspect_workspace(
        scope.parent.parent, NPWP, YEAR).kkp_ews == 'missing'
    output.mkdir()
    assert inventory.inspect_workspace(
        scope.parent.parent, NPWP, YEAR).kkp_ews == 'unverified'
    (output / 'monitor.xlsx').write_bytes(b'not a monitor workbook')
    assert inventory.inspect_workspace(
        scope.parent.parent, NPWP, YEAR).kkp_ews == 'unverified'
    (output / 'monitor.xlsx').unlink()
    write_monitor(output / 'monitor.xlsx', [], lambda: False)
    assert inventory.inspect_workspace(
        scope.parent.parent, NPWP, YEAR).kkp_ews == 'complete'


def test_controller_validates_faktur_status_and_blockers():
    from spt_desktop import controller

    base = {
        'folder': None, 'proof': None, 'spt': 'missing', 'mpn': 'missing',
        'faktur': 'missing', 'kkp_ews': 'missing', 'receipts': [],
        'consolidation': None, 'blockers': [],
    }
    controller._validate_workspace_results(dict(base))

    faktur_only = {
        **base,
        'folder': r'C:\Synthetic\0000000000000001 - WP\2025',
        'proof': 'c' * 64,
        'faktur': 'complete',
        'receipts': [
            'Detail Faktur/Audit_Faktur.csv',
            'Detail Faktur/Faktur Gabungan.xlsx',
        ],
        'blockers': ['spt_receipt_missing', 'mpn_missing'],
    }
    controller._validate_workspace_results(faktur_only)
    controller._validate_workspace_results({**faktur_only, 'kkp_ews': 'complete'})
    controller._validate_workspace_results({
        **faktur_only,
        'faktur': 'partial',
        'receipts': ['Detail Faktur/Audit_Faktur.csv'],
        'blockers': ['spt_receipt_missing', 'mpn_missing', 'faktur_audit_incomplete'],
    })

    with pytest.raises(ValueError):
        controller._validate_workspace_results({**base, 'faktur': 'receipt'})
    with pytest.raises(ValueError):
        controller._validate_workspace_results({**base, 'kkp_ews': 'complete'})
    with pytest.raises(ValueError):
        controller._validate_workspace_results({**base, 'kkp_ews': 'receipt'})
    with pytest.raises(ValueError):
        controller._validate_workspace_results({**base, 'blockers': ['not-a-code']})
    with pytest.raises(ValueError):
        controller._validate_workspace_results(
            {**base, 'blockers': ['faktur_missing', 'faktur_missing']})

    ready = {
        **base, 'folder': r'C:\Synthetic\0000000000000001 - WP\2025',
        'proof': 'a' * 64, 'spt': 'receipt', 'mpn': 'complete', 'faktur': 'complete',
        'receipts': ['resume.xlsx', 'MPN_2025.xlsx',
                     'Detail Faktur/Audit_Faktur.csv',
                     'Detail Faktur/Faktur Gabungan.xlsx'],
    }
    controller._validate_workspace_results({**ready, 'consolidation': 'b' * 64})
    with pytest.raises(ValueError):
        controller._validate_workspace_results(
            {**ready, 'consolidation': 'b' * 64, 'blockers': ['faktur_missing']})


def test_old_spt_v1_coverage_is_not_read_as_v2_scope_coverage(tmp_path):
    old = tmp_path / f'spt-coverage-{NPWP}-{YEAR}.json'
    old.write_text(json.dumps({
        'version': 1, 'scope': [NPWP, str(YEAR), 'period'],
        'job_id': 'old-job', 'required': [],
    }), encoding='utf-8')
    assert inventory.scope_coverage.read_scope_coverage(tmp_path, NPWP, YEAR) is None


def _gate_record():
    return {
        'record_id': 'jan-normal',
        'meta': {
            'Jenis Pajak': 'PPN', 'Masa Pajak': 'Januari 2025', 'Model SPT': 'Normal',
            'Jenis Surat Pemberitahuan Pajak': 'SPT Masa PPN',
            'Nomor Bukti Penerimaan': 'normal-receipt',
            'Tanggal Submit SPT': '01-01-2025',
        },
    }


def _write_gate_return(scope, record):
    from coretax_exporter import workbook_groups, workbook_proof, workbook_sheet_titles

    proof_record = {**record, 'capture_complete': True, 'sections': [{'name': 'Synthetic'}]}
    path = scope / next(iter(workbook_groups({'records': [proof_record]})))
    path.parent.mkdir(parents=True, exist_ok=True)
    book = Workbook()
    book.active.title = workbook_sheet_titles([proof_record], presentation=False)[0][0]
    run = {
        'npwp': NPWP, 'year': YEAR, 'year_basis': 'period', 'complete': True,
        'records': [proof_record],
    }
    book.properties.identifier = json.dumps(workbook_proof(run, presentation=False))
    book.save(path)
    book.close()
    return path


def _build_gate_scope(tmp_path, *, spt_coverage=True, mpn_coverage=True,
                      faktur_files=True, faktur_coverage=True):
    from coretax_mpn_export import export_mpn_workbook
    from test_mpn_publication import mpn_run

    scope = tmp_path / f'{NPWP} - Synthetic WP' / str(YEAR)
    scope.mkdir(parents=True)
    write_resume(scope / 'resume.xlsx')
    record = _gate_record()
    _write_gate_return(scope, record)

    payments = mpn_run()
    mpn_path = scope / f'MPN_{YEAR}.xlsx'
    export_mpn_workbook(payments, mpn_path)

    run = {
        'npwp': NPWP, 'year': YEAR, 'year_basis': 'period',
        'inventory_complete': True, 'records': [record],
    }
    if spt_coverage:
        inventory.remember_consolidation_inventory(tmp_path, run, 'spt-job', lambda: None)
    if mpn_coverage:
        inventory.remember_mpn_coverage(tmp_path, scope, NPWP, YEAR, 'mpn-job', lambda: None)
    if faktur_files:
        write_complete_faktur(scope)
    if faktur_files and faktur_coverage:
        inventory.remember_faktur_coverage(
            tmp_path, scope / 'Detail Faktur', NPWP, YEAR, 'faktur-job', lambda: None)
    return {'scope': scope, 'run': run, 'payments': payments, 'mpn_path': mpn_path}


def _assert_gate_code(tmp_path, scope, code):
    from spt_desktop import sedotan_kkp

    result = inventory.inspect_workspace(tmp_path, NPWP, YEAR, workspace=tmp_path)
    assert result.consolidation is None
    assert code in result.blockers
    with pytest.raises(sedotan_kkp.ConsolidationGateError) as caught:
        with sedotan_kkp.hold_consolidation_sources(tmp_path, scope, NPWP, YEAR):
            pass
    assert caught.value.code == code


def test_gate_missing_faktur_returns_fixed_code(tmp_path, monkeypatch):
    from spt_desktop import sedotan_kkp

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    env = _build_gate_scope(tmp_path, faktur_files=False)
    _assert_gate_code(tmp_path, env['scope'], 'faktur_missing')


def test_gate_faktur_manifest_missing_returns_fixed_code(tmp_path, monkeypatch):
    from spt_desktop import sedotan_kkp

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    env = _build_gate_scope(tmp_path, faktur_coverage=False)
    _assert_gate_code(tmp_path, env['scope'], 'faktur_coverage_missing')


def test_gate_faktur_digest_mismatch_returns_fixed_code(tmp_path, monkeypatch):
    from spt_desktop import sedotan_kkp

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    env = _build_gate_scope(tmp_path)
    write_complete_faktur(env['scope'], note='changed after coverage')
    _assert_gate_code(tmp_path, env['scope'], 'faktur_coverage_digest_mismatch')


def test_gate_mpn_digest_mismatch_returns_fixed_code(tmp_path, monkeypatch):
    from coretax_mpn_export import export_mpn_workbook
    from spt_desktop import sedotan_kkp

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    env = _build_gate_scope(tmp_path)
    env['payments']['mpn']['rows'][0]['revenue_code'] = '411212'
    export_mpn_workbook(env['payments'], env['mpn_path'])
    _assert_gate_code(tmp_path, env['scope'], 'mpn_coverage_digest_mismatch')


def _coverage_manifest_path(tmp_path):
    return tmp_path / f'scope-coverage-{NPWP}-{YEAR}.json'


def _mutate_coverage_manifest(tmp_path, mutate):
    path = _coverage_manifest_path(tmp_path)
    packet = json.loads(path.read_text(encoding='utf-8'))
    mutate(packet['tools'])
    path.write_text(json.dumps(packet, ensure_ascii=False), encoding='utf-8')


@pytest.mark.parametrize(('code', 'mutate'), [
    ('mpn_coverage_digest_mismatch',
     lambda tools: tools['mpn'].__setitem__('row_count', tools['mpn']['row_count'] + 1)),
    ('mpn_coverage_digest_mismatch',
     lambda tools: tools['mpn']['workbook'].__setitem__(
         'bytes', tools['mpn']['workbook']['bytes'] + 1)),
    ('faktur_coverage_digest_mismatch',
     lambda tools: tools['faktur']['audit'].__setitem__(
         'bytes', tools['faktur']['audit']['bytes'] + 1)),
    ('faktur_coverage_digest_mismatch',
     lambda tools: tools['faktur']['workbook'].__setitem__(
         'bytes', tools['faktur']['workbook']['bytes'] + 1)),
], ids=['mpn-row-count', 'mpn-bytes', 'faktur-audit-bytes', 'faktur-workbook-bytes'])
def test_gate_rejects_manifest_metadata_mismatch_without_file_change(
        tmp_path, monkeypatch, code, mutate):
    from spt_desktop import sedotan_kkp

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    env = _build_gate_scope(tmp_path)
    _mutate_coverage_manifest(tmp_path, mutate)
    _assert_gate_code(tmp_path, env['scope'], code)


def test_coverage_writers_bind_actual_row_count_and_held_sizes(tmp_path):
    from coretax_mpn_export import read_mpn_proof

    env = _build_gate_scope(tmp_path)
    packet = json.loads(_coverage_manifest_path(tmp_path).read_text(encoding='utf-8'))
    mpn = packet['tools']['mpn']
    faktur = packet['tools']['faktur']
    mpn_workbook = load_workbook(env['mpn_path'], read_only=True)
    try:
        proof = read_mpn_proof(mpn_workbook)
    finally:
        mpn_workbook.close()

    assert mpn['row_count'] == len(proof['rows'])
    assert mpn['workbook']['bytes'] == env['mpn_path'].stat().st_size
    audit_path = env['scope'] / 'Detail Faktur' / 'Audit_Faktur.csv'
    workbook_path = env['scope'] / 'Detail Faktur' / 'Faktur Gabungan.xlsx'
    assert faktur['audit']['bytes'] == audit_path.stat().st_size
    assert faktur['workbook']['bytes'] == workbook_path.stat().st_size


@pytest.mark.parametrize('artifact', ['audit', 'workbook'])
def test_gate_holds_faktur_streams_against_replacement(tmp_path, monkeypatch, artifact):
    from spt_desktop import sedotan_kkp

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    env = _build_gate_scope(tmp_path)
    target = env['scope'] / 'Detail Faktur' / (
        'Audit_Faktur.csv' if artifact == 'audit' else 'Faktur Gabungan.xlsx')

    with pytest.raises((OSError, ValueError)):
        with sedotan_kkp.hold_consolidation_sources(tmp_path, env['scope'], NPWP, YEAR):
            if artifact == 'audit':
                target.write_text('replacement audit bytes', encoding='utf-8')
            else:
                target.write_bytes(b'replacement workbook bytes')


def test_gate_old_spt_v1_file_does_not_satisfy_v2_section(tmp_path, monkeypatch):
    from spt_desktop import sedotan_kkp

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    env = _build_gate_scope(tmp_path, spt_coverage=False)
    old = tmp_path / f'spt-coverage-{NPWP}-{YEAR}.json'
    old.write_text(json.dumps({
        'version': 1, 'scope': [NPWP, str(YEAR), 'period'],
        'job_id': 'old-job', 'required': [],
    }), encoding='utf-8')
    _assert_gate_code(tmp_path, env['scope'], 'spt_coverage_missing')


@pytest.mark.parametrize('coded_workbook', [False, True])
def test_consolidation_requires_fresh_full_inventory_and_its_latest_returns(
        scope, tmp_path, monkeypatch, coded_workbook):
    from coretax_exporter import workbook_groups, workbook_proof, workbook_sheet_titles
    from coretax_mpn_export import export_mpn_workbook
    from spt_desktop import sedotan_kkp
    from spt_desktop.qt_workspace_storage import TaskProgress
    from test_mpn_publication import mpn_run

    def record(identifier, period, model, receipt, submitted):
        return {'record_id': identifier, 'meta': {
            'Jenis Pajak': 'PPN', 'Masa Pajak': period, 'Model SPT': model,
            'Jenis Surat Pemberitahuan Pajak': 'SPT Masa PPN',
            'Nomor Bukti Penerimaan': receipt,
            'Tanggal Submit SPT': submitted,
        }}

    normal = record('normal', 'Januari 2025', 'Normal', 'normal-receipt', '01-01-2025')
    caption = ('Januari 2025', 'Pembetulan Ke-2')
    coded = ('01012025', 'Amendment 02')
    workbook_period, workbook_model = coded if coded_workbook else caption
    index_period, index_model = caption if coded_workbook else coded
    amendment = record('latest', workbook_period, workbook_model, 'latest-receipt', '01-01-2025')
    february = record('february', 'Februari 2025', 'Normal',
                      'february-receipt', '01-02-2025')
    run = {'npwp': NPWP, 'year': YEAR, 'year_basis': 'period', 'inventory_complete': True,
           'records': [normal, amendment, february]}
    write_resume(scope / 'resume.xlsx')
    mpn_path = scope / f'MPN_{YEAR}.xlsx'
    payments = mpn_run()
    export_mpn_workbook(payments, mpn_path)
    write_complete_faktur(scope)
    inventory.remember_mpn_coverage(tmp_path, scope, NPWP, YEAR, 'synthetic-mpn', lambda: None)
    inventory.remember_faktur_coverage(
        tmp_path, scope / 'Detail Faktur', NPWP, YEAR, 'synthetic-faktur', lambda: None)

    def write_return(row, *, npwp=NPWP):
        import json

        record_proof = dict(row, capture_complete=True, sections=[{'name': 'Synthetic'}])
        path = scope / next(iter(workbook_groups({'records': [record_proof]})))
        path.parent.mkdir(exist_ok=True)
        book = Workbook()
        book.active.title = workbook_sheet_titles([record_proof], presentation=False)[0][0]
        proof = workbook_proof(dict(run, npwp=npwp, complete=True, records=[record_proof]), presentation=False)
        book.properties.identifier = json.dumps(proof)
        book.save(path)
        book.close()
        return path

    def write_index_rows(rows):
        write_resume(scope / 'resume.xlsx')
        book = load_workbook(scope / 'resume.xlsx')
        summary = book['Ringkasan']
        summary.cell(7, 2, len(rows))
        summary.cell(8, 2, sum(row['status'] == 'OK' for row in rows))
        sheet = book['Daftar SPT']
        for offset, row in enumerate(rows):
            values = (row['family'], row['kind'], row['period'], row['model'], 'Terlapor',
                      row['receipt'], row['submitted'], row['status'])
            for column, value in enumerate(values, 2):
                sheet.cell(5 + offset, column, value)
        book.save(scope / 'resume.xlsx')
        book.close()

    def jan_row(**overrides):
        row = {'family': 'PPN', 'kind': 'SPT Masa PPN', 'period': 'Januari 2025',
               'model': 'Pembetulan Ke-2', 'receipt': 'latest-receipt',
               'submitted': '01-01-2025', 'status': 'OK'}
        row.update(overrides)
        return row

    def feb_row(**overrides):
        row = {'family': 'PPN', 'kind': 'SPT Masa PPN', 'period': 'Februari 2025',
               'model': 'Normal', 'receipt': 'february-receipt',
               'submitted': '01-02-2025', 'status': 'OK'}
        row.update(overrides)
        return row

    monkeypatch.setattr(sedotan_kkp, 'source_layout_matches', lambda *args: True)
    old = write_return(normal)
    write_return(february)

    def inspect():
        return inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR, workspace=tmp_path)

    assert inspect().consolidation is None
    inventory.remember_consolidation_inventory(tmp_path, run, 'synthetic-spt', lambda: None)
    assert inspect().consolidation is None
    old.unlink()
    write_return(amendment, npwp='0000000000000002')
    assert inspect().consolidation is None
    latest = write_return(amendment)
    token = inspect().consolidation
    assert token is not None
    with sedotan_kkp.hold_consolidation_sources(tmp_path, scope, NPWP, YEAR, expected=token) as (_, sources, mpn):
        assert sources['PPN', 1].meta['Model SPT'] == workbook_model
        assert len(sources) == 2
        assert len(mpn) == 1
    spt = TaskProgress(tmp_path, 'synthetic-spt', 'spt', scope=(NPWP, YEAR))
    mpn = TaskProgress(tmp_path, 'synthetic-mpn', 'mpn', scope=(NPWP, YEAR))
    assert inspect().consolidation is None
    spt.finish('COMPLETE', 100)
    mpn.finish('PARTIAL', 50)
    assert inspect().consolidation is None
    (tmp_path / 'task-progress' / 'synthetic-mpn.json').unlink()
    assert inspect().consolidation == token
    payments['mpn']['rows'][0]['revenue_code'] = '411212'
    export_mpn_workbook(payments, mpn_path)
    inventory.remember_mpn_coverage(tmp_path, scope, NPWP, YEAR, 'synthetic-mpn', lambda: None)
    with pytest.raises(ValueError, match='evidence changed'), sedotan_kkp.hold_consolidation_sources(
            tmp_path, scope, NPWP, YEAR, expected=token):
        pytest.fail('Changed sources must be refused before consolidation')
    inventory.remember_consolidation_inventory(tmp_path, dict(run, inventory_complete=False),
                                               'synthetic-partial', lambda: None)
    assert inspect().consolidation is None
    inventory.remember_consolidation_inventory(tmp_path, run, 'synthetic-spt', lambda: None)
    assert inspect().consolidation is not None
    january = jan_row()
    alias = jan_row(period=index_period, model=index_model)
    write_index_rows([alias])
    with sedotan_kkp.hold_consolidation_sources(tmp_path, scope, NPWP, YEAR) as (_, sources, _):
        assert sources['PPN', 1].meta['Nomor Bukti Penerimaan'] == 'latest-receipt'
        assert ('PPN', 2) in sources
    assert inspect().consolidation is not None

    for contradictory_rows in (
        [dict(alias, receipt='different-receipt')],
        [dict(alias, status='ERROR')],
        [jan_row(period=workbook_period, model=workbook_model), alias],
        [dict(alias, model='Pembetulan Ke-3')],
    ):
        write_index_rows(contradictory_rows)
        evidence = inspect()
        assert evidence.consolidation is None
        assert evidence.blockers == ('resume_index_mismatch',)
        with pytest.raises(sedotan_kkp.ConsolidationGateError) as refusal, \
                sedotan_kkp.hold_consolidation_sources(tmp_path, scope, NPWP, YEAR):
            pytest.fail('A contradictory resume row must block consolidation')
        assert refusal.value.code == 'resume_index_mismatch'

    write_index_rows([january, feb_row(status='ERROR')])
    with pytest.raises(ValueError, match='Resume index contradicts'), \
            sedotan_kkp.hold_consolidation_sources(tmp_path, scope, NPWP, YEAR):
        pytest.fail('A contradictory legacy-filename resume row must block consolidation')

    write_index_rows([january, feb_row()])
    with sedotan_kkp.hold_consolidation_sources(tmp_path, scope, NPWP, YEAR) as (_, sources, _):
        assert len(sources) == 2
    latest.unlink()
    assert inspect().consolidation is None


def test_completed_monitor_is_preferred_and_missing_snapshot_falls_back(tmp_path):
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'spt')
    index.parent.mkdir()

    def write_index(value):
        index.write_text(json.dumps(value), encoding='utf-8')

    def write_snapshot(job_id, *, status='COMPLETE', percent=100, tool='spt'):
        (index.parent / f'{job_id}.json').write_text(json.dumps({
            'schema': 1, 'job_id': job_id, 'tool': tool,
            'status': status, 'percent': percent,
        }), encoding='utf-8')

    assert completed_download_monitor(tmp_path, NPWP, YEAR, 'spt') is None
    write_index({'job_id': 'job-1', 'inventory_job': 'inventory-1'})
    assert completed_download_monitor(tmp_path, NPWP, YEAR, 'spt') is None
    write_snapshot('job-1', status='PARTIAL', percent=40)
    with pytest.raises(ValueError, match='not complete'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'spt')
    write_snapshot('job-1')
    assert completed_download_monitor(tmp_path, NPWP, YEAR, 'spt') == 'inventory-1'
    write_index({'job_id': 'bad job', 'inventory_job': 'inventory-1'})
    with pytest.raises(ValueError, match='Invalid scoped task'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'spt')


def test_failed_scope_index_registration_blocks_stale_complete_pointer(tmp_path, monkeypatch):
    from spt_desktop import qt_workspace_storage
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    old = TaskProgress(tmp_path, 'old-complete', 'mpn', scope=(NPWP, YEAR))
    old.finish('COMPLETE', 100)
    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    new = TaskProgress(tmp_path, 'new-failed', 'mpn', scope=(NPWP, YEAR))
    real_replace = qt_workspace_storage._replace_json

    def fail_latest_pointer(path, data):
        if path.name.startswith('latest-') and path.suffix == '.json':
            raise PermissionError('synthetic locked pointer')
        return real_replace(path, data)

    monkeypatch.setattr(qt_workspace_storage, '_replace_json', fail_latest_pointer)
    assert new.finish('PARTIAL', 50) is False
    blocked = index.with_suffix('.blocked')
    assert blocked.is_file()
    index.write_text(json.dumps({'job_id': 'old-complete', 'inventory_job': 'old-complete'}),
                     encoding='utf-8')
    with pytest.raises(ValueError, match='registration is incomplete'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')


def test_delayed_terminal_retry_cannot_overwrite_newer_pointer(tmp_path, monkeypatch):
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    old = TaskProgress(tmp_path, 'old-complete', 'mpn', scope=(NPWP, YEAR))
    old_write = old._write

    def deny_terminal(snapshot):
        if snapshot['status'] == 'COMPLETE':
            raise PermissionError('synthetic terminal lock')
        return old_write(snapshot)

    monkeypatch.setattr(old, '_write', deny_terminal)
    assert old.finish('COMPLETE', 100) is True

    new = TaskProgress(tmp_path, 'new-partial', 'mpn', scope=(NPWP, YEAR))
    assert new.finish('PARTIAL', 50) is False
    assert json.loads(index.read_text(encoding='utf-8'))['job_id'] == 'new-partial'

    monkeypatch.setattr(old, '_write', old_write)
    assert old.retry_terminal() is False

    pointer = json.loads(index.read_text(encoding='utf-8'))
    assert pointer['job_id'] == 'new-partial'
    assert (index.parent / 'old-complete.json').is_file()
    with pytest.raises(ValueError, match='not complete'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')


def test_delayed_terminal_retry_cannot_clear_newer_blocked_marker(tmp_path, monkeypatch):
    from spt_desktop import qt_workspace_storage
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    blocked = index.with_suffix('.blocked')
    old = TaskProgress(tmp_path, 'old-complete', 'mpn', scope=(NPWP, YEAR))
    old_write = old._write

    def deny_terminal(snapshot):
        if snapshot['status'] == 'COMPLETE':
            raise PermissionError('synthetic terminal lock')
        return old_write(snapshot)

    monkeypatch.setattr(old, '_write', deny_terminal)
    assert old.finish('COMPLETE', 100) is True

    real_replace = qt_workspace_storage._replace_json
    fail_latest = {'on': True}

    def fail_pointer(path, data):
        if (fail_latest['on'] and path.name.startswith('latest-')
                and path.suffix == '.json'):
            raise PermissionError('synthetic locked pointer')
        return real_replace(path, data)

    monkeypatch.setattr(qt_workspace_storage, '_replace_json', fail_pointer)
    new = TaskProgress(tmp_path, 'new-blocked', 'mpn', scope=(NPWP, YEAR))
    assert new.finish('PARTIAL', 50) is False
    assert blocked.is_file()
    assert json.loads(blocked.read_text(encoding='utf-8'))['job_id'] == 'new-blocked'

    fail_latest['on'] = False
    monkeypatch.setattr(old, '_write', old_write)
    assert old.retry_terminal() is False

    assert blocked.is_file()
    assert json.loads(blocked.read_text(encoding='utf-8'))['job_id'] == 'new-blocked'
    assert json.loads(index.read_text(encoding='utf-8'))['job_id'] == 'old-complete'
    with pytest.raises(ValueError, match='registration is incomplete'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')


def test_older_marker_owner_cannot_override_newer_pointer(tmp_path, monkeypatch):
    from pathlib import Path

    from spt_desktop import qt_workspace_storage
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    blocked = index.with_suffix('.blocked')
    real_replace = qt_workspace_storage._replace_json
    locks = {'old_pointer': True, 'marker': False}

    def fail_locked_replace(path, data):
        if (path.name.startswith('latest-') and path.suffix == '.json'
                and data.get('job_id') == 'old-generation' and locks['old_pointer']):
            raise PermissionError('old pointer is locked')
        if path.name.endswith('.blocked') and locks['marker']:
            raise PermissionError('marker is locked')
        return real_replace(path, data)

    real_unlink = Path.unlink

    def fail_locked_unlink(path, *args, **kwargs):
        if path.name.endswith('.blocked') and locks['marker']:
            raise PermissionError('marker deletion is locked')
        return real_unlink(path, *args, **kwargs)

    monkeypatch.setattr(qt_workspace_storage, '_replace_json', fail_locked_replace)
    monkeypatch.setattr(Path, 'unlink', fail_locked_unlink)

    old = TaskProgress(tmp_path, 'old-generation', 'mpn', scope=(NPWP, YEAR))
    assert json.loads(blocked.read_text(encoding='utf-8'))['job_id'] == 'old-generation'
    old_write = old._write

    def deny_old_terminal(snapshot):
        if snapshot['status'] == 'COMPLETE':
            raise PermissionError('old terminal is locked')
        return old_write(snapshot)

    monkeypatch.setattr(old, '_write', deny_old_terminal)
    assert old.finish('COMPLETE', 100) is True

    locks['marker'] = True
    new = TaskProgress(tmp_path, 'new-pointer', 'mpn', scope=(NPWP, YEAR))
    assert new.finish('PARTIAL', 50) is False
    assert json.loads(index.read_text(encoding='utf-8'))['job_id'] == 'new-pointer'
    assert json.loads(blocked.read_text(encoding='utf-8'))['job_id'] == 'old-generation'

    locks['old_pointer'] = False
    locks['marker'] = False
    monkeypatch.setattr(old, '_write', old_write)
    assert old.retry_terminal() is False

    pointer = json.loads(index.read_text(encoding='utf-8'))
    marker = json.loads(blocked.read_text(encoding='utf-8'))
    assert pointer['job_id'] == 'new-pointer'
    assert marker['job_id'] == 'old-generation'
    with pytest.raises(ValueError, match='registration is incomplete'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')


def test_newer_blocked_job_retry_repairs_its_own_registration(tmp_path, monkeypatch):
    from spt_desktop import qt_workspace_storage
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    blocked = index.with_suffix('.blocked')
    real_replace = qt_workspace_storage._replace_json
    lock_pointer = {'on': True}

    def fail_pointer(path, data):
        if (lock_pointer['on'] and path.name.startswith('latest-')
                and path.suffix == '.json'):
            raise PermissionError('pointer is locked')
        return real_replace(path, data)

    monkeypatch.setattr(qt_workspace_storage, '_replace_json', fail_pointer)
    job = TaskProgress(tmp_path, 'new-blocked-owner', 'mpn', scope=(NPWP, YEAR))
    assert blocked.is_file()
    job_write = job._write

    def deny_terminal(snapshot):
        if snapshot['status'] == 'COMPLETE':
            raise PermissionError('terminal is locked')
        return job_write(snapshot)

    monkeypatch.setattr(job, '_write', deny_terminal)
    assert job.finish('COMPLETE', 100) is True

    lock_pointer['on'] = False
    monkeypatch.setattr(job, '_write', job_write)
    assert job.retry_terminal() is False

    assert not blocked.exists()
    assert json.loads(index.read_text(encoding='utf-8'))['job_id'] == 'new-blocked-owner'
    assert completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn') == 'new-blocked-owner'


def test_failed_generation_allocation_marker_blocks_old_retry(tmp_path, monkeypatch):
    from spt_desktop import qt_workspace_storage
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    blocked = index.with_suffix('.blocked')
    counter = index.with_name(index.name.replace('latest-', 'generation-', 1))
    real_replace = qt_workspace_storage._replace_json

    old = TaskProgress(tmp_path, 'old-generation', 'mpn', scope=(NPWP, YEAR))
    old_write = old._write

    def deny_old_terminal(snapshot):
        if snapshot['status'] == 'COMPLETE':
            raise PermissionError('old terminal is locked')
        return old_write(snapshot)

    monkeypatch.setattr(old, '_write', deny_old_terminal)
    assert old.finish('COMPLETE', 100) is True

    def fail_generation_counter(path, data):
        if path.name.startswith('generation-') and path.suffix == '.json':
            raise PermissionError('generation counter is locked')
        return real_replace(path, data)

    monkeypatch.setattr(qt_workspace_storage, '_replace_json', fail_generation_counter)
    new = TaskProgress(tmp_path, 'new-counter-failed', 'mpn', scope=(NPWP, YEAR))
    assert new.finish('PARTIAL', 50) is False

    assert json.loads(counter.read_text(encoding='utf-8'))['generation'] == 1
    assert json.loads(blocked.read_text(encoding='utf-8'))['job_id'] == 'new-counter-failed'
    assert json.loads(blocked.read_text(encoding='utf-8'))['generation'] == 0

    monkeypatch.setattr(old, '_write', old_write)
    assert old.retry_terminal() is False

    assert json.loads(index.read_text(encoding='utf-8'))['job_id'] == 'old-generation'
    marker = json.loads(blocked.read_text(encoding='utf-8'))
    assert marker['job_id'] == 'new-counter-failed'
    assert marker['generation'] == 0
    with pytest.raises(ValueError, match='registration is incomplete'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')


def test_advanced_counter_invalidates_stale_pointer_after_restart(tmp_path, monkeypatch):
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    counter = index.with_name(index.name.replace('latest-', 'generation-', 1))
    old = TaskProgress(tmp_path, 'stale-complete', 'mpn', scope=(NPWP, YEAR))
    old_write = old._write

    def deny_terminal(snapshot):
        if snapshot['status'] == 'COMPLETE':
            raise PermissionError('terminal is locked')
        return old_write(snapshot)

    monkeypatch.setattr(old, '_write', deny_terminal)
    assert old.finish('COMPLETE', 100) is True
    counter.write_text(json.dumps({'schema': 1, 'generation': 2}), encoding='utf-8')

    monkeypatch.setattr(old, '_write', old_write)
    assert old.retry_terminal() is False
    assert json.loads(index.read_text(encoding='utf-8'))['generation'] == 1
    with pytest.raises(ValueError, match='registration'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')

    (index.parent / 'restarted-complete.json').write_text(json.dumps({
        'schema': 1, 'job_id': 'restarted-complete', 'tool': 'mpn',
        'status': 'COMPLETE', 'percent': 100,
    }), encoding='utf-8')
    index.write_text(json.dumps({
        'job_id': 'restarted-complete', 'inventory_job': 'inventory-restarted',
        'generation': 2,
    }), encoding='utf-8')
    assert completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn') == 'inventory-restarted'


def test_counter_only_registration_blocks_without_pointer(tmp_path):
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    counter = index.with_name(index.name.replace('latest-', 'generation-', 1))
    counter.parent.mkdir(parents=True)
    counter.write_text(json.dumps({'schema': 1, 'generation': 1}), encoding='utf-8')

    with pytest.raises(ValueError, match='registration'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')

    counter.write_text('{invalid counter', encoding='utf-8')
    with pytest.raises(ValueError):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')

    counter.unlink()
    assert completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn') is None


def test_unreadable_foreign_marker_blocks_retry_until_read_recovers(tmp_path, monkeypatch):
    from contextlib import contextmanager

    from spt_desktop import qt_workspace_storage
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import completed_download_monitor, task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    blocked = index.with_suffix('.blocked')
    counter = index.with_name(index.name.replace('latest-', 'generation-', 1))
    real_replace = qt_workspace_storage._replace_json

    old = TaskProgress(tmp_path, 'old-generation', 'mpn', scope=(NPWP, YEAR))
    old_write = old._write

    def deny_terminal(snapshot):
        if snapshot['status'] == 'COMPLETE':
            raise PermissionError('terminal is locked')
        return old_write(snapshot)

    monkeypatch.setattr(old, '_write', deny_terminal)
    assert old.finish('COMPLETE', 100) is True

    def fail_counter(path, data):
        if path.name.startswith('generation-') and path.suffix == '.json':
            raise PermissionError('counter is locked')
        return real_replace(path, data)

    monkeypatch.setattr(qt_workspace_storage, '_replace_json', fail_counter)
    new = TaskProgress(tmp_path, 'new-unreadable-marker', 'mpn', scope=(NPWP, YEAR))
    assert new.finish('PARTIAL', 50) is False
    assert json.loads(blocked.read_text(encoding='utf-8'))['generation'] == 0

    real_locked_file = qt_workspace_storage.locked_file
    failure = {'remaining': 1}

    @contextmanager
    def flaky_locked_file(path):
        if failure['remaining'] and str(path).endswith(blocked.name):
            failure['remaining'] -= 1
            raise PermissionError('marker read is temporarily locked')
        with real_locked_file(path) as stream:
            yield stream

    monkeypatch.setattr(qt_workspace_storage, 'locked_file', flaky_locked_file)
    monkeypatch.setattr(old, '_write', old_write)
    assert old.retry_terminal() is False

    assert failure['remaining'] == 0
    assert blocked.is_file()
    assert json.loads(blocked.read_text(encoding='utf-8'))['job_id'] == 'new-unreadable-marker'
    assert json.loads(index.read_text(encoding='utf-8'))['job_id'] == 'old-generation'
    assert json.loads(counter.read_text(encoding='utf-8'))['generation'] == 1
    with pytest.raises(ValueError, match='registration is incomplete'):
        completed_download_monitor(tmp_path, NPWP, YEAR, 'mpn')


def test_unrecorded_registration_without_generation_records_keeps_owner_guard(tmp_path):
    from spt_desktop.qt_workspace_storage import TaskProgress
    from spt_desktop.workspace_evidence import task_progress_index

    index = task_progress_index(tmp_path, NPWP, YEAR, 'mpn')
    blocked = index.with_suffix('.blocked')
    index.parent.mkdir(parents=True)
    index.write_text(json.dumps({'job_id': 'legacy-a', 'inventory_job': 'inv-a'}),
                     encoding='utf-8')
    blocked.write_text(json.dumps({'schema': 1, 'job_id': 'legacy-b'}), encoding='utf-8')

    monitor = TaskProgress.__new__(TaskProgress)
    monitor.workspace = tmp_path
    monitor.job_id = 'legacy-a'
    monitor.tool = 'mpn'
    monitor._generation = 0
    monitor._index_binding = (NPWP, YEAR, 'inv-a')

    assert monitor._write_index() is False
    assert json.loads(index.read_text(encoding='utf-8'))['job_id'] == 'legacy-a'

    blocked.unlink()
    assert monitor._write_index() is True
    pointer = json.loads(index.read_text(encoding='utf-8'))
    assert pointer['job_id'] == 'legacy-a'
    assert pointer['generation'] == 0
    assert not index.with_name(index.name.replace('latest-', 'generation-', 1)).exists()


def test_receipt_proves_only_selected_spt_and_mpn_proof_is_scope_bound(scope, monkeypatch):
    write_resume(scope / 'resume.xlsx')
    historical = scope / '20250101-120000-000000-synthetic'
    historical.mkdir()
    write_resume(historical / 'resume.xlsx')
    (scope / 'MPN_2025.xlsx').touch()
    monkeypatch.setattr(inventory, '_mpn_proof',
                        lambda _path: {'scope': [NPWP, YEAR, 'period'], 'status': 'COMPLETE'})

    result = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert result.folder == scope
    assert result.spt == 'receipt'
    assert result.mpn == 'complete'
    assert result.receipts == ('resume.xlsx', f'{historical.name}/resume.xlsx', 'MPN_2025.xlsx')

    monkeypatch.setattr(inventory, '_mpn_proof',
                        lambda _path: {'scope': [NPWP, YEAR - 1, 'period'], 'status': 'COMPLETE'})
    assert inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR).mpn == 'unverified'


def test_submission_year_receipt_cannot_open_tax_period_folder(scope):
    write_resume(scope / 'resume.xlsx', basis='Tanggal Submit SPT')
    result = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert result.folder is None
    assert result.spt == 'unverified'
    assert not result.receipts


@pytest.mark.parametrize('canonical', [True, False])
def test_historical_scope_contradiction_blocks_open_even_with_valid_evidence(scope, canonical, monkeypatch):
    prior = scope / '20250101-120000-000000-synthetic'
    prior.mkdir()
    write_resume(prior / 'resume.xlsx', year=YEAR - 1)
    if canonical:
        write_resume(scope / 'resume.xlsx')
    else:
        (scope / 'MPN_2025.xlsx').touch()
        monkeypatch.setattr(inventory, '_mpn_proof',
                            lambda _path: {'scope': [NPWP, YEAR, 'period'], 'status': 'COMPLETE'})
    result = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert result.folder is None
    assert result.spt == 'unverified'
    assert result.mpn == ('missing' if canonical else 'complete')


def test_ambiguous_taxpayer_folder_is_never_openable(scope):
    root = scope.parent.parent
    (root / f'{NPWP} - Other').mkdir()
    results = inventory.inspect_workspace(root, NPWP, YEAR)
    assert results.folder is None
    assert results.spt == results.mpn == results.faktur == results.kkp_ews == 'unverified'


@pytest.mark.parametrize('change', ['folder', 'removed', 'changed', 'added'])
def test_open_evidence_changes_with_folder_or_receipt(scope, change):
    from spt_desktop.workspace_evidence import hold_workspace_evidence

    root = scope.parent.parent
    receipt = scope / 'resume.xlsx'
    write_resume(receipt)
    result = inventory.inspect_workspace(root, NPWP, YEAR)
    assert result.folder == scope
    with hold_workspace_evidence(scope, expected=result.proof) as proof:
        assert proof == result.proof

    if change == 'folder':
        prior = scope.with_name('prior')
        scope.rename(prior)
        scope.mkdir()
        (prior / 'resume.xlsx').replace(receipt)
    elif change == 'removed':
        receipt.unlink()
    elif change == 'added':
        historical = scope / '20250101-120000-000000-synthetic'
        historical.mkdir()
        write_resume(historical / 'resume.xlsx', year=YEAR - 1)
    else:
        info = receipt.stat()
        with receipt.open('r+b') as stream:
            stream.write(b'XX')
        os.utime(receipt, ns=(info.st_atime_ns, info.st_mtime_ns))

    with pytest.raises(ValueError, match='Workspace receipts changed'), hold_workspace_evidence(
            scope, expected=result.proof):
        pytest.fail('Changed evidence must be refused before opening the folder')


def _write_audit_only_faktur(folder):
    detail = folder / 'Detail Faktur'
    detail.mkdir(parents=True, exist_ok=True)
    with (detail / 'Audit_Faktur.csv').open('w', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('NPWP', 'Tahun', 'Masa', 'Peran', 'Status',
                         'Faktur', 'Detil Objek Faktur', 'Keterangan'))
        for month in range(1, 13):
            for role in ('Penjual', 'Pembeli'):
                if month == 1 and role == 'Penjual':
                    writer.writerow((
                        NPWP, YEAR, '01', role, 'PARTIAL', '',
                        f'{YEAR}-01-{role}-Detail.csv', 'Detail tidak tersedia'))
                else:
                    writer.writerow((NPWP, YEAR, f'{month:02d}', role, 'KOSONG', '', '', ''))
    return detail


@pytest.mark.parametrize('mutation', [
    'audit-content', 'audit-remove', 'workbook-content', 'workbook-remove', 'directory-replace',
])
def test_open_evidence_binds_faktur_receipts_and_directory(tmp_path, scope, mutation):
    from spt_desktop.workspace_evidence import hold_workspace_evidence

    detail = write_complete_faktur(scope)
    inventory.remember_faktur_coverage(
        tmp_path, detail, NPWP, YEAR, 'faktur-evidence', lambda: None)
    audit = detail / 'Audit_Faktur.csv'
    workbook = detail / 'Faktur Gabungan.xlsx'
    audit_bytes = audit.read_bytes()
    workbook_bytes = workbook.read_bytes()
    result = inventory.inspect_workspace(
        scope.parent.parent, NPWP, YEAR, workspace=tmp_path)
    assert result.folder == scope
    assert result.faktur == 'complete'
    assert 'Detail Faktur/Audit_Faktur.csv' in result.receipts
    assert 'Detail Faktur/Faktur Gabungan.xlsx' in result.receipts

    with hold_workspace_evidence(scope, expected=result.proof) as proof:
        assert proof == result.proof

    if mutation == 'audit-content':
        with audit.open('ab') as stream:
            stream.write(b' ')
    elif mutation == 'audit-remove':
        audit.unlink()
    elif mutation == 'workbook-content':
        with workbook.open('ab') as stream:
            stream.write(b' ')
    elif mutation == 'workbook-remove':
        workbook.unlink()
    else:
        replacement = scope / 'Detail Faktur Replaced'
        detail.rename(replacement)
        detail.mkdir()
        (detail / audit.name).write_bytes(audit_bytes)
        (detail / workbook.name).write_bytes(workbook_bytes)

    with pytest.raises(ValueError, match='Workspace receipts changed'), hold_workspace_evidence(
            scope, expected=result.proof):
        pytest.fail('Changed Faktur evidence must be refused before opening the folder')


@pytest.mark.parametrize('remove', [False, True], ids=['replace-audit', 'remove-audit'])
def test_open_evidence_binds_audit_only_partial_faktur(scope, remove):
    from spt_desktop.workspace_evidence import hold_workspace_evidence

    detail = _write_audit_only_faktur(scope)
    audit = detail / 'Audit_Faktur.csv'
    result = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert result.folder == scope
    assert result.faktur == 'partial'
    assert 'faktur_audit_incomplete' in result.blockers
    assert result.receipts == ('Detail Faktur/Audit_Faktur.csv',)

    if remove:
        audit.unlink()
    else:
        with audit.open('ab') as stream:
            stream.write(b' ')

    with pytest.raises(ValueError, match='Workspace receipts changed'), hold_workspace_evidence(
            scope, expected=result.proof):
        pytest.fail('Audit-only Faktur mutation must be refused before opening the folder')
