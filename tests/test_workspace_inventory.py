import pytest

from spt_desktop import workspace_inventory as inventory


NPWP = '0000000000000001'
YEAR = 2025


@pytest.fixture
def scope(tmp_path):
    folder = tmp_path / f'{NPWP} - Synthetic WP' / str(YEAR)
    folder.mkdir(parents=True)
    return folder


def test_empty_folders_do_not_verify_outputs(scope):
    (scope / 'Detail Faktur').mkdir()
    (scope / 'KKP EWS').mkdir()
    results = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert results.folder is None
    assert results.spt == results.mpn == 'missing'
    assert results.faktur == results.kkp_ews == 'unverified'


def test_receipt_proves_only_selected_spt_and_mpn_proof_is_scope_bound(scope, monkeypatch):
    (scope / 'resume.xlsx').touch()
    (scope / 'MPN_2025.xlsx').touch()
    monkeypatch.setattr(inventory, '_scope_receipt', lambda *_a, **_k: ({'record_count': 1}, 'Synthetic WP'))
    monkeypatch.setattr(inventory, '_mpn_proof',
                        lambda _path: {'scope': [NPWP, YEAR, 'period'], 'status': 'COMPLETE'})

    result = inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR)
    assert result.folder == scope
    assert result.spt == 'receipt'
    assert result.mpn == 'complete'

    monkeypatch.setattr(inventory, '_mpn_proof',
                        lambda _path: {'scope': [NPWP, YEAR - 1, 'period'], 'status': 'COMPLETE'})
    assert inventory.inspect_workspace(scope.parent.parent, NPWP, YEAR).mpn == 'unverified'


def test_ambiguous_taxpayer_folder_is_never_openable(scope):
    root = scope.parent.parent
    (root / f'{NPWP} - Other').mkdir()
    results = inventory.inspect_workspace(root, NPWP, YEAR)
    assert results.folder is None
    assert results.spt == results.mpn == results.faktur == results.kkp_ews == 'unverified'
