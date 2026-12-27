"""L11-B v3 controls: exact provider profile, unchanged hydrated arithmetic."""
from copy import deepcopy

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection as projection
import coretax_corporate_projection_l11b as l11b_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_l11b_hydrated import bindings, packet, populated, selected_hydrated


def inputs(monkeypatch, *, choice=True, part_ii=True, exact=True, legacy=False, rotated=False):
    builds = dict(l11b_slice.L11B_CONTROL_BUILDS)
    if rotated:
        builds[next(iter(builds))] = 'a' * 64
    monkeypatch.setattr(projection, '_current_urls', lambda: tuple(builds))
    monkeypatch.setattr(projection, '_corporate_pins',
                        lambda urls: {url: builds[url] for url in urls if url in builds})
    monkeypatch.setattr(adapter, '_current_corporate_reference_sources', lambda: tuple(builds))
    monkeypatch.setattr(adapter, 'load_build_pins', lambda: builds)
    forms = bindings(part_ii)
    cit = next(iter(builds))
    forms[0]['projection']['builds'] = {cit: builds[cit]}
    forms[-1]['projection'].update(builds=deepcopy(builds),
        kind='corporate-l11b-hydrated-v2' if legacy else l11b_slice.L11B_CONTROL_KIND)
    number = adapter._CorporateNumber
    value = populated(IsDocumentListForm=choice, BorrowingCostExpense=number('400000' if part_ii else '1'))
    if not exact:
        for row in value['EquityBalanceAverage']:
            row['Average'] = number('600')
    return packet(value), selected_hydrated(), forms


def decode(raw, record, forms):
    before = deepcopy((raw, record, forms))
    result = adapter.adapt_corporate_detail(iter([raw]), record, corpus.SCOPE, forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert (raw, record, forms) == before
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    section, = [s for s in result['sections'] if s['name'] == 'L11-B']
    report, = [p for p in result['provenance']['projections'] if p['form'] == 'L11-B']
    return result, section, report


@pytest.mark.parametrize('choice', [True, False])
@pytest.mark.parametrize(('part_ii', 'exact'), [(True, True), (True, False), (False, True)])
def test_v3_controls_extend_only_the_hydrated_contract(monkeypatch, choice, part_ii, exact):
    raw, record, forms = inputs(monkeypatch, choice=choice, part_ii=part_ii, exact=exact)
    result, section, report = decode(raw, record, forms)
    assert report['kind'] == l11b_slice.L11B_CONTROL_KIND
    legacy_forms = deepcopy(forms)
    legacy_forms[-1]['projection']['kind'] = 'corporate-l11b-hydrated-v2'
    _, old_section, old_report = decode(raw, record, legacy_forms)
    assert section['tables'] == old_section['tables']
    assert section['fields'][:6] == old_section['fields']
    assert report['values'][:-3] == old_report['values']
    assert report['der_exact'] is old_report['der_exact']
    assert section['projection_complete'] is (not part_ii or exact)
    assert section['projection_reason'] == (
        'unprojected_l11b_der_precision' if part_ii and not exact else None)
    assert {f['field']: f['value'] for f in section['fields'][-3:]} == {
        'TaxPeriodYear': '2025', 'CollectorTin': corpus.NPWP,
        'IsDocumentListForm': 'Ya' if choice else 'Tidak'}
    assert [(e['container'], e['path'], e['type'], e['value']) for e in report['values'][-3:]] == [
        (['Payload'], ['PeriodYear'], 'number', '2025'),
        (['Payload'], ['TIN'], 'string', corpus.NPWP),
        (['Payload', 'CurrentFormData'], ['L11BFormData', 'IsDocumentListForm'], 'boolean', choice)]
    assert result['provenance']['field_contracts']['L11-B']['fields_count'] == 9


@pytest.mark.parametrize(('choice', 'part_ii', 'exact'), [
    (True, True, True), (False, True, True), (True, True, False), (False, False, True)])
def test_saved_controls_preserve_amounts_and_der_formula_references(tmp_path, monkeypatch, choice, part_ii, exact):
    raw, record, forms = inputs(monkeypatch, choice=choice, part_ii=part_ii, exact=exact)
    _, section, _ = decode(raw, record, forms)
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'inventory_complete': True,
           'complete': True, 'errors': [], 'records': [record]}
    before = deepcopy(section)
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    assert section == before
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        sheet = book['L11-B']
        assert sheet['A1'].value == 'Tahun Pajak/Bagian Tahun Pajak' and sheet['E1'].value == '2025'
        assert sheet['A2'].value == 'NPWP' and sheet['E2'].value == corpus.NPWP
        assert sheet['E1'].data_type == sheet['E2'].data_type == 's'
        assert sheet.row_dimensions[1].hidden is True
        assert sheet.row_dimensions[2].hidden is True
        assert not sheet.row_dimensions[3].hidden
        assert [sheet.cell(row, 2).value for row in range(4, 10)] == [
            1000000, 200000, 50000, 400000 if part_ii else 1, 1250000, 312500]
        qrow, = [r for r in range(1, sheet.max_row + 1) if sheet.cell(r, 1).value ==
                 'Apakah Anda mempunyai utang swasta luar negeri?']
        assert sheet.cell(qrow, 5).value == ('Ya' if choice else 'Tidak')
        assert not sheet.row_dimensions[qrow].hidden
        assert sheet.cell(qrow - 1, 1).value is None
        assert f'A{qrow}:D{qrow}' in sheet.merged_cells
        assert sheet.max_row == qrow + int(choice)
        if choice:
            assert sheet.cell(qrow + 1, 1).value == 'Ya, silakan mengisi lampiran 11C'
        assert sum(cell.value == '0007' for row in sheet for cell in row) == (2 if part_ii else 0)
        if part_ii:
            row, = [r for r in range(1, sheet.max_row + 1) if sheet.cell(r, 1).value == 'PERHITUNGAN DER']
            debt = sheet.cell(row, 3).value.removeprefix('=')
            equity = sheet.cell(row + 1, 3).value.removeprefix('=')
            assert sheet[debt].value == 2000 and sheet[equity].value == (800 if exact else 1200)
            assert sheet.cell(row, 4).value == f'=C{row}/C{row + 1}'
        else:
            assert not any(cell.data_type == 'f' for row in sheet for cell in row)
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'L11-B']
    assert mapping['mapped_native_header_fields'] == 2 and mapping['mapped_native_question_fields'] == 1
    assert mapping['unmapped_fields'] == 0
    assert mapping['retained_evidence_tables'] == 1 and mapping['retained_evidence_rows'] > 0
    assert not mapping['complete']  # Raw evidence is still counted; not a blanket waiver.
    if part_ii and not exact:
        assert mapping['derived_reason'] == 'unprojected_l11b_der_precision'
        assert mapping['der_formula_available'] is True
        assert 'der_formula_reason' not in mapping
    elif not part_ii:
        assert mapping['derived_reason'] == 'missing_average'


@pytest.mark.parametrize('bad_choice', [None, '1', 1])
def test_nonboolean_source_still_refuses(monkeypatch, bad_choice):
    raw, record, forms = inputs(monkeypatch, choice=bad_choice)
    result = adapter.adapt_corporate_detail(iter([raw]), record, corpus.SCOPE, forms)
    assert not result['eligible'] and 'unsupported_corporate_l11b_source_shape' in result['reason']


def test_rotated_pins_cannot_grant_control_permission(monkeypatch):
    raw, record, forms = inputs(monkeypatch, rotated=True)
    result = adapter.adapt_corporate_detail(iter([raw]), record, corpus.SCOPE, forms)
    assert not result['eligible'] and 'unverified_corporate_l11b_binding' in result['reason']
    forms[-1]['projection']['kind'] = 'corporate-l11b-hydrated-v2'
    _, section, report = decode(raw, record, forms)
    assert len(section['fields']) == 6 and not section['projection_complete']
    assert report['kind'] == 'corporate-l11b-hydrated-v2'


@pytest.mark.parametrize('defect', ['answer', 'header', 'missing-field', 'destination',
                                    'type', 'raw-table', 'der-exact', 'provider'])
def test_v3_independent_contract_rejects_mutations(monkeypatch, defect):
    raw, record, forms = inputs(monkeypatch)
    result, section, report = decode(raw, record, forms)
    if defect == 'answer':
        section['fields'][-1]['value'] = 'Tidak'
    elif defect == 'header':
        section['fields'][-3]['value'] = '2024'
    elif defect == 'missing-field':
        section['fields'].pop()
    elif defect == 'destination':
        report['values'][-1]['destination']['field'] = 'Ebitda'
    elif defect == 'type':
        report['values'][-1].update(type='string', value='1')
    elif defect == 'raw-table':
        section['tables'][0]['rows'].pop()
    elif defect == 'der-exact':
        report['der_exact'] = False
    else:
        key = next(iter(report['builds']))
        report['builds'][key] = forms[-1]['projection']['builds'][key] = 'a' * 64
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
