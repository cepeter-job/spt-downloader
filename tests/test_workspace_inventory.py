import os

import pytest
from openpyxl import Workbook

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
                            'receipts': ['resume.xlsx']}
        assert len(proof) == 64


def test_empty_folders_do_not_verify_outputs(scope):
    (scope / 'Detail Faktur').mkdir()
    (scope / 'KKP EWS').mkdir()
    results = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert results.folder is None
    assert results.spt == results.mpn == 'missing'
    assert results.faktur == results.kkp_ews == 'unverified'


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
