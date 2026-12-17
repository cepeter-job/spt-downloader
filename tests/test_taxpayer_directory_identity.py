"""NPWP-based destination resolution using only synthetic identities."""
from pathlib import Path

import pytest

import coretax
from spt_desktop import output

NPWP = '0000000000000001'
OTHER = '0000000000000002'
SCOPE = {'npwp': NPWP, 'year': 2025, 'year_basis': 'period',
         'taxpayer_name': 'PT SYNTHETIC WP'}


def _receipt(folder, **changes):
    folder.mkdir(parents=True, exist_ok=True)
    coretax.export_workbook({**SCOPE, **changes, 'complete': True, 'records': [],
                             'errors': [], 'audit': []},
                            folder / 'resume.xlsx', include_details=False)


def _attachment(downloads, name, kind='faktur', year=2025):
    return output._attachment_scope_folder(
        {**SCOPE, 'taxpayer_name': name, 'year': year}, downloads, '',
        'a' * 32, lambda: None, suffix=kind)


@pytest.mark.parametrize('first,second', [
    ('SYNTHETIC WP', 'PT SYNTHETIC WP'),
    ('PT SYNTHETIC WP', 'SYNTHETIC WP'),
])
def test_resolution_reuses_existing_root_regardless_of_display_name(tmp_path, first, second):
    initial = output._parent({**SCOPE, 'taxpayer_name': first}, tmp_path)
    initial.mkdir(parents=True)
    assert output._parent({**SCOPE, 'taxpayer_name': second}, tmp_path) == initial
    assert _attachment(tmp_path, second)[0] == initial
    assert _attachment(tmp_path, second, 'kkp-ews')[0] == initial
    assert _attachment(tmp_path, second, year=2026)[0] == initial.parent / '2026'
    assert output.taxpayer_directories(tmp_path, NPWP) == [initial.parent]


def test_faktur_first_then_spt_and_ews(tmp_path):
    folder, resume, audit = _attachment(tmp_path, 'SYNTHETIC WP')
    assert resume is None and not audit
    (folder / 'Detail Faktur').mkdir(parents=True)
    _receipt(output._parent(SCOPE, tmp_path))
    ews, receipt, _ = _attachment(tmp_path, 'PT SYNTHETIC WP', 'kkp-ews')
    assert ews == folder and receipt == folder / 'resume.xlsx'
    assert len(output.taxpayer_directories(tmp_path, NPWP)) == 1


def test_spt_first_then_faktur_and_ews(tmp_path):
    folder = output._parent(SCOPE, tmp_path)
    _receipt(folder)
    for kind in ('faktur', 'kkp-ews'):
        target, receipt, _ = _attachment(tmp_path, 'SYNTHETIC WP', kind)
        assert target == folder and receipt == folder / 'resume.xlsx'
    assert len(output.taxpayer_directories(tmp_path, NPWP)) == 1


def test_ews_first_then_faktur_and_spt(tmp_path):
    folder, _, _ = _attachment(tmp_path, 'PT SYNTHETIC WP', 'kkp-ews')
    (folder / 'KKP EWS').mkdir(parents=True)
    assert _attachment(tmp_path, 'SYNTHETIC WP')[0] == folder
    assert output._parent(SCOPE, tmp_path) == folder


@pytest.mark.parametrize('historical', [False, True])
def test_duplicate_prefers_unique_scope_verified_spt_root(tmp_path, historical):
    official = tmp_path / f'{NPWP} - PT SYNTHETIC WP' / '2025'
    alias = tmp_path / f'{NPWP} - SYNTHETIC WP' / '2025'
    alias.mkdir(parents=True)
    marker = alias / 'keep.txt'
    marker.write_text('synthetic', encoding='utf-8')
    receipt = official / '20251201-100000-000000-abcd' if historical else official
    _receipt(receipt)
    assert _attachment(tmp_path, 'SYNTHETIC WP')[0] == official
    assert output._parent({**SCOPE, 'year': 2026}, tmp_path) == official.parent / '2026'
    assert len(output.taxpayer_directories(tmp_path, NPWP)) == 2
    assert marker.read_text(encoding='utf-8') == 'synthetic'


def test_unproved_duplicate_refused_without_mutation(tmp_path):
    for name in ('SYNTHETIC WP', 'OTHER WP'):
        (tmp_path / f'{NPWP} - {name}' / '2025').mkdir(parents=True)
    before = sorted(tmp_path.iterdir())
    with pytest.raises(ValueError, match='Ambiguous taxpayer-year'):
        output._parent(SCOPE, tmp_path)
    assert sorted(tmp_path.iterdir()) == before


def test_two_official_receipts_in_different_years_are_ambiguous(tmp_path):
    _receipt(tmp_path / f'{NPWP} - PT SYNTHETIC WP' / '2025')
    _receipt(tmp_path / f'{NPWP} - OTHER WP' / '2026', year=2026,
             taxpayer_name='OTHER WP')
    with pytest.raises(ValueError, match='Ambiguous taxpayer-year'):
        output._parent(SCOPE, tmp_path)


@pytest.mark.parametrize('changes', [{'npwp': OTHER}, {'year': 2024},
                                    {'year_basis': 'submission'}])
def test_existing_receipt_scope_must_match(tmp_path, changes):
    folder = tmp_path / f'{NPWP} - PT SYNTHETIC WP' / '2025'
    _receipt(folder, **changes)
    with pytest.raises(ValueError, match='scope differs'):
        output._parent(SCOPE, tmp_path)


def test_wrong_npwp_receipt_in_duplicate_blocks_resolution(tmp_path):
    _receipt(tmp_path / f'{NPWP} - PT SYNTHETIC WP' / '2025')
    _receipt(tmp_path / f'{NPWP} - OTHER WP' / '2025', npwp=OTHER,
             taxpayer_name='OTHER WP')
    with pytest.raises(ValueError, match='scope differs'):
        output._parent(SCOPE, tmp_path)


def test_name_matches_do_not_join_distinct_npwp(tmp_path):
    (tmp_path / f'{OTHER} - PT SYNTHETIC WP').mkdir()
    assert output._parent(SCOPE, tmp_path) == tmp_path / f'{NPWP} - PT SYNTHETIC WP' / '2025'
    assert output.taxpayer_directories(tmp_path, NPWP) == []


def test_reparse_alias_is_refused(tmp_path):
    import subprocess
    import sys

    other = tmp_path / 'outside'
    other.mkdir()
    alias = tmp_path / f'{NPWP} - ALIAS'
    if sys.platform == 'win32':
        subprocess.run(['cmd', '/d', '/c', 'mklink', '/J', str(alias), str(other)],
                       check=True, capture_output=True, timeout=10)
    else:
        alias.symlink_to(other, target_is_directory=True)
    with pytest.raises(ValueError, match='symbolic link or reparse point'):
        output._parent(SCOPE, tmp_path)
    assert list(other.iterdir()) == []


def test_discovery_never_creates_path(tmp_path):
    downloads = tmp_path / 'Downloads'
    assert output._parent(SCOPE, downloads) == Path(downloads / f'{NPWP} - PT SYNTHETIC WP' / '2025')
    assert not downloads.exists()


def test_legacy_receipt_verifies_faktur_without_name(tmp_path):
    folder = tmp_path / f'{NPWP} - PT SYNTHETIC WP' / '2025'
    legacy = folder / '20251201-100000-000000-abcd'
    _receipt(legacy)
    before = (legacy / 'resume.xlsx').read_bytes()
    target, receipt, audit_only = _attachment(tmp_path, '')
    assert target == folder and receipt == legacy / 'resume.xlsx' and not audit_only
    assert (legacy / 'resume.xlsx').read_bytes() == before


def test_wrong_npwp_legacy_receipt_in_unique_root_refused(tmp_path):
    _receipt(tmp_path / f'{NPWP} - ALIAS' / '2025' / '20251201-100000-000000-abcd',
             npwp=OTHER)
    with pytest.raises(ValueError, match='scope differs'):
        output._parent(SCOPE, tmp_path)


def test_corrupt_canonical_receipt_does_not_fall_back_to_label(tmp_path):
    from zipfile import BadZipFile

    folder = tmp_path / f'{NPWP} - PT SYNTHETIC WP' / '2025'
    folder.mkdir(parents=True)
    (folder / 'resume.xlsx').write_bytes(b'not a workbook')
    with pytest.raises((ValueError, BadZipFile)):
        output._parent(SCOPE, tmp_path)


def test_first_spt_publication_preserves_existing_tool_outputs(tmp_path):
    from support_runs import fixture_run

    downloads = tmp_path / 'Downloads'
    run = fixture_run()
    run['taxpayer_name'] = SCOPE['taxpayer_name']
    provisional, _, _ = _attachment(downloads, 'SYNTHETIC WP')
    faktur = provisional / 'Detail Faktur'
    faktur.mkdir(parents=True)
    # These independently owned attachments must not be scanned as SPT workbooks.
    previous = faktur / 'Faktur Gabungan.xlsx'
    previous.write_bytes(b'synthetic separate tool result')
    ews = provisional / 'KKP EWS'
    ews.mkdir()
    monitor = ews / 'monitor.xls'
    monitor.write_bytes(b'synthetic original monitor')
    source = tmp_path / 'local-job'
    coretax.save_output(run, source)
    published = output.publish_workbooks(run, source, downloads, 'synthetic-job')
    assert published == provisional
    assert (published / 'resume.xlsx').is_file()
    assert previous.read_bytes() == b'synthetic separate tool result'
    assert monitor.read_bytes() == b'synthetic original monitor'
    assert len(output.taxpayer_directories(downloads, NPWP)) == 1
