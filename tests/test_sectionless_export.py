"""A record with no captured form must never look like a normal empty form.

Option C: the sheet says the capture produced nothing (and the audit row carries
the fixed reason), while publication of a run where *every* record is
section-less is refused. The export/CLI paths keep their audited PARTIAL
behaviour, so a json-only run still exits 2.
"""
import pytest
from openpyxl import load_workbook

from coretax_exporter import (NO_SECTIONS_REASON, export_split_workbooks,
                              export_workbook)
from support_templates import section


def _record(key, sections, *, captured):
    return {'key': key, 'record_id': key, 'source_status': 'Fixture',
            'meta': {'Jenis Pajak': 'PPh Pasal 21/26',
                     'Jenis Surat Pemberitahuan Pajak': '1',
                     'Masa Pajak': 'Januari 2025', 'Model SPT': 'Normal'},
            'capture_complete': captured, 'detail_url': '', 'sections': sections}


def _run(records):
    return {'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
            'taxpayer_name': 'SYNTHETIC FIXTURE ONLY', 'complete': False,
            'started_at': 'fixture', 'audit': [], 'errors': [], 'records': records}


def _populated():
    return section('I', fields=[{'label': 'Nama', 'value': 'SYNTHETIC'}])


def test_sectionless_record_states_the_failure_instead_of_an_empty_form(tmp_path):
    run = _run([_record('populated', [_populated()], captured=True),
                _record('empty', [], captured=False)])
    reports = []
    paths = export_split_workbooks(run, tmp_path, mapping_reports=reports)
    form_name, = [name for name in paths if name != 'resume.xlsx']
    book = load_workbook(tmp_path / form_name)
    try:
        sheet = book['SPT']
        text = ' '.join(str(cell.value) for row in sheet for cell in row if cell.value)
        assert 'CAPTURE TIDAK MENGHASILKAN FORM' in text
        assert NO_SECTIONS_REASON in text
        # The good record still renders its own populated form.
        assert book['I']['A1'].value is not None
    finally:
        book.close()
    report, = [item for item in reports if item['form'] == 'SPT']
    assert report['complete'] is False
    assert report['derived_complete'] is False
    assert report['derived_reason'] == NO_SECTIONS_REASON
    audit = load_workbook(tmp_path / 'resume.xlsx')
    try:
        assert any(NO_SECTIONS_REASON in str(cell.value)
                   or 'tidak memiliki bagian formulir' in str(cell.value)
                   for row in audit['Audit'] for cell in row)
    finally:
        audit.close()


def test_publication_refuses_a_claimed_capture_that_delivered_nothing():
    from spt_desktop.output import _refuse_sectionless_publication
    # capture_complete=True with zero sections is a contradiction.
    run = _run([_record('empty', [], captured=True)])
    with pytest.raises(ValueError, match='publication is refused'):
        _refuse_sectionless_publication(run)
    # A deliberate not-captured PARTIAL run stays publishable, and so does a run
    # with one captured record.
    _refuse_sectionless_publication(_run([_record('empty', [], captured=False)]))
    mixed = _run([_record('empty', [], captured=False),
                  _record('populated', [_populated()], captured=True)])
    _refuse_sectionless_publication(mixed)


def test_sectionless_export_keeps_the_audited_partial_path(tmp_path):
    # json-only / not-captured runs are a legitimate PARTIAL export, not a
    # publication: they must still produce a workbook (the CLI exits 2).
    run = _run([_record('empty', [], captured=False)])
    paths = export_split_workbooks(run, tmp_path)
    assert 'resume.xlsx' in paths
    export_workbook(run, tmp_path / 'detail.xlsx', include_administration=False)
    assert (tmp_path / 'detail.xlsx').exists()