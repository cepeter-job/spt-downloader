"""Contract tests for the unified per-scope coverage manifest."""

import json

import pytest

from spt_desktop import scope_coverage

NPWP = '0000000000000001'
YEAR = 2025
JOB = 'a' * 32
DIGEST = 'a' * 64


def mpn_section(**overrides):
    section = {
        'job_id': JOB,
        'state': 'complete',
        'workbook': {
            'path': 'MPN_2025.xlsx',
            'sha256': DIGEST,
            'bytes': 1234,
        },
        'proof_status': 'COMPLETE',
        'row_count': 7,
    }
    section.update(overrides)
    return section


def faktur_section(**overrides):
    section = {
        'job_id': JOB,
        'state': 'complete',
        'audit': {
            'path': 'Detail Faktur/Audit_Faktur.csv',
            'sha256': 'b' * 64,
            'bytes': 4321,
        },
        'workbook': {
            'path': 'Detail Faktur/Faktur Gabungan.xlsx',
            'sha256': 'c' * 64,
            'bytes': 9876,
        },
        'audit_complete': True,
        'month_role_rows': 24,
        'complete_rows': 20,
        'empty_rows': 4,
        'partial_rows': 0,
    }
    section.update(overrides)
    return section


def write_raw(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf-8')


def test_coverage_path_uses_exact_scope_name(tmp_path):
    path = scope_coverage.coverage_path(tmp_path, NPWP, YEAR)
    assert path.name == f'scope-coverage-{NPWP}-{YEAR}.json'


def test_read_missing_manifest_returns_none(tmp_path):
    assert scope_coverage.read_scope_coverage(tmp_path, NPWP, YEAR) is None


def test_update_creates_v2_manifest_and_preserves_other_sections(tmp_path):
    saved = scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'mpn', mpn_section())
    assert saved['version'] == 2
    assert saved['scope'] == [NPWP, str(YEAR), 'period']
    assert saved['tools']['mpn']['proof_status'] == 'COMPLETE'

    saved = scope_coverage.update_tool_section(
        tmp_path, NPWP, YEAR, 'faktur', faktur_section())
    assert set(saved['tools']) == {'mpn', 'faktur'}
    assert saved['tools']['mpn']['workbook']['sha256'] == DIGEST
    assert saved['tools']['faktur']['audit']['path'] == 'Detail Faktur/Audit_Faktur.csv'

    raw = json.loads(scope_coverage.coverage_path(tmp_path, NPWP, YEAR).read_text(encoding='utf-8'))
    assert raw == saved


def test_update_rejects_invalid_tool_name(tmp_path):
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'kkp', mpn_section())
    assert not list(tmp_path.glob('scope-coverage-*.json'))


@pytest.mark.parametrize('npwp,year', [
    ('123', YEAR),
    ('000000000000000A', YEAR),
    (NPWP, 1899),
    (NPWP, 2101),
    (NPWP, '20x5'),
])
def test_path_and_scope_validation_reject_unsafe_scope(tmp_path, npwp, year):
    with pytest.raises(ValueError):
        scope_coverage.coverage_path(tmp_path, npwp, year)


def test_read_rejects_wrong_scope(tmp_path):
    path = scope_coverage.coverage_path(tmp_path, NPWP, YEAR)
    write_raw(path, {
        'version': 2,
        'scope': [NPWP, '2024', 'period'],
        'tools': {'mpn': mpn_section()},
    })
    with pytest.raises(ValueError, match='scope'):
        scope_coverage.read_scope_coverage(tmp_path, NPWP, YEAR)


def test_read_rejects_unknown_top_level_key(tmp_path):
    path = scope_coverage.coverage_path(tmp_path, NPWP, YEAR)
    write_raw(path, {
        'version': 2,
        'scope': [NPWP, str(YEAR), 'period'],
        'tools': {'mpn': mpn_section()},
        'unexpected': True,
    })
    with pytest.raises(ValueError):
        scope_coverage.read_scope_coverage(tmp_path, NPWP, YEAR)


def test_read_rejects_unknown_tool_key(tmp_path):
    path = scope_coverage.coverage_path(tmp_path, NPWP, YEAR)
    write_raw(path, {
        'version': 2,
        'scope': [NPWP, str(YEAR), 'period'],
        'tools': {'kkp': {}},
    })
    with pytest.raises(ValueError):
        scope_coverage.read_scope_coverage(tmp_path, NPWP, YEAR)


def test_duplicate_manifest_key_is_rejected(tmp_path):
    path = scope_coverage.coverage_path(tmp_path, NPWP, YEAR)
    path.write_text(
        '{"version": 2, "version": 2, "scope": ["%s", "2025", "period"], "tools": {}}' % NPWP,
        encoding='utf-8')
    with pytest.raises(ValueError, match='Duplicate'):
        scope_coverage.read_scope_coverage(tmp_path, NPWP, YEAR)


def test_malformed_existing_manifest_blocks_update(tmp_path):
    path = scope_coverage.coverage_path(tmp_path, NPWP, YEAR)
    path.write_text('{broken json', encoding='utf-8')
    before = path.read_bytes()
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'mpn', mpn_section())
    assert path.read_bytes() == before


def test_manifest_rejects_invalid_job_id_digest_and_path(tmp_path):
    bad_job = mpn_section(job_id='bad job id')
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'mpn', bad_job)

    bad_digest = mpn_section(workbook={'path': 'MPN_2025.xlsx', 'sha256': 'x' * 64, 'bytes': 1})
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'mpn', bad_digest)

    traversal = mpn_section(workbook={
        'path': '../MPN_2025.xlsx', 'sha256': DIGEST, 'bytes': 1})
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'mpn', traversal)

    absolute = mpn_section(workbook={
        'path': r'C:\private\MPN_2025.xlsx', 'sha256': DIGEST, 'bytes': 1})
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'mpn', absolute)


def test_mpn_state_must_match_proof_status(tmp_path):
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(
            tmp_path, NPWP, YEAR, 'mpn', mpn_section(state='partial', proof_status='COMPLETE'))


def test_faktur_partial_allows_null_workbook_but_complete_does_not(tmp_path):
    partial = faktur_section(
        state='partial', audit_complete=False, complete_rows=10, empty_rows=4,
        partial_rows=10, workbook=None)
    saved = scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'faktur', partial)
    assert saved['tools']['faktur']['workbook'] is None

    complete_without_workbook = faktur_section(workbook=None)
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(
            tmp_path, NPWP, YEAR, 'faktur', complete_without_workbook)


def test_faktur_counts_must_sum_to_24(tmp_path):
    bad = faktur_section(complete_rows=20, empty_rows=3, partial_rows=0)
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'faktur', bad)


def test_spt_section_requires_bounded_identity_records(tmp_path):
    valid = {
        'job_id': JOB,
        'state': 'complete',
        'inventory_complete': True,
        'required': [{'record_id': 'record-1', 'meta': {'Jenis Pajak': 'PPN'}}],
    }
    saved = scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'spt', valid)
    assert saved['tools']['spt']['required'][0]['record_id'] == 'record-1'

    duplicate = {
        **valid,
        'required': [
            {'record_id': 'same', 'meta': {}},
            {'record_id': 'same', 'meta': {}},
        ],
    }
    with pytest.raises(ValueError):
        scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'spt', duplicate)

    partial = {
        'job_id': JOB,
        'state': 'partial',
        'inventory_complete': False,
        'required': [],
    }
    saved = scope_coverage.update_tool_section(tmp_path, NPWP, YEAR, 'spt', partial)
    assert saved['tools']['spt']['state'] == 'partial'


def test_manifest_enforces_byte_budget_on_read(tmp_path, monkeypatch):
    path = scope_coverage.coverage_path(tmp_path, NPWP, YEAR)
    write_raw(path, {
        'version': 2,
        'scope': [NPWP, str(YEAR), 'period'],
        'tools': {'mpn': mpn_section()},
    })
    monkeypatch.setattr(scope_coverage, 'COVERAGE_MAX_BYTES', 10)
    with pytest.raises(ValueError, match='byte budget'):
        scope_coverage.read_scope_coverage(tmp_path, NPWP, YEAR)
