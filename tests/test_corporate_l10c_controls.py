"""L10-C v2: typed controls, original packet contracts, and exact saved layout."""
from copy import deepcopy
import json

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection as projection
import coretax_corporate_projection_l10c as l10c_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_l10c_consumer import inputs, packet


def reviewed_inputs(monkeypatch, token='true', *, empty=False, legacy=False, rotated=False):
    raw, record, forms = inputs()
    builds = dict(projection.L10C_CONTROL_BUILDS)
    if rotated:
        builds[next(iter(builds))] = 'a' * 64
    monkeypatch.setattr(projection, '_current_urls', lambda: tuple(builds))
    monkeypatch.setattr(projection, '_corporate_pins',
                        lambda urls: {url: builds[url] for url in urls if url in builds})
    monkeypatch.setattr(adapter, '_current_corporate_reference_sources', lambda: tuple(builds))
    monkeypatch.setattr(adapter, 'load_build_pins', lambda: builds)
    forms[1]['projection'].update(builds=deepcopy(builds),
                                  kind='corporate-l10c-v1' if legacy else l10c_slice.L10C_CONTROL_KIND)
    value = json.loads(raw[0]['body'])
    current = json.loads(value['Payload']['CurrentFormData'],
                         parse_int=corpus.Number, parse_float=corpus.Number)
    form = current[l10c_slice.L10C_ROOT]
    form['DeterminationOfTransactionQuestion'] = json.loads(
        token, parse_int=corpus.Number, parse_float=corpus.Number)
    if empty:
        form[l10c_slice.L10C_BODY] = None
    value['Payload']['CurrentFormData'] = corpus.wire(current)
    original = raw[0]['context']
    raw[0] = packet(value)
    raw[0]['context'].update({key: deepcopy(original[key]) for key in
        ('frame_url', 'component_lifetime', 'corporate_l10c_lifetime')})
    return raw, record, forms


def decoded_controls(raw, record, forms):
    before = deepcopy((raw, record, forms))
    result = adapter.adapt_corporate_detail(raw, record, corpus.SCOPE, forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert (raw, record, forms) == before
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    section, = [s for s in result['sections'] if s['name'] == 'L10-C']
    report, = [p for p in result['provenance']['projections'] if p['form'] == 'L10-C']
    return result, section, report


@pytest.mark.parametrize(('token', 'kind', 'answer'), [
    ('true', 'boolean', 'Ya'), ('false', 'boolean', 'Tidak'),
    ('1', 'number', 'Ya'), ('0', 'number', 'Tidak'),
    ('"1"', 'string', 'Ya'), ('"0"', 'string', 'Tidak'),
    ('null', 'null', 'Tidak'),
    ('""', 'string', None), ('"true"', 'string', None), ('2', 'number', None),
    ('1.0', 'number', None), ('"01"', 'string', None),
])
def test_reviewed_v2_keeps_exact_typed_source_and_bounded_choice(monkeypatch, token, kind, answer):
    raw, record, forms = reviewed_inputs(monkeypatch, token)
    result, section, report = decoded_controls(raw, record, forms)
    assert report['kind'] == l10c_slice.L10C_CONTROL_KIND
    entry, = [e for e in report['values'] if e['path'] == [
        l10c_slice.L10C_ROOT, 'DeterminationOfTransactionQuestion']]
    assert entry['type'] == kind
    assert entry['value'] == (token if kind == 'number' else json.loads(token))
    assert section['tables'][0]['footer'] == section['tables'][0]['footer_spans'] == []
    assert section['projection_complete'] is (answer is not None)
    if answer is None:
        assert section['fields'] == [] and len(section['projection_unresolved_fields']) == 3
        assert 'destination' not in entry
    else:
        assert {f['field']: f['value'] for f in section['fields']} == {
            'PeriodYear': '2025', 'CollectorTin': corpus.NPWP, 'Question': answer}
        assert section['projection_reason'] is None and section['projection_unresolved_fields'] == []
        assert entry['destination'] == {'form': 'L10-C', 'field': 'Question'}
        for key, destination in (('PeriodYear', 'PeriodYear'), ('TIN', 'CollectorTin')):
            header, = [e for e in report['values'] if e['container'] == ['Payload'] and e['path'] == [key]]
            assert header['destination'] == {'form': 'L10-C', 'field': destination}
            assert header['response_sequence'] == 1
        contract = result['provenance']['field_contracts']['L10-C']
        assert contract['fields_count'] == 3


@pytest.mark.parametrize('empty', [False, True])
def test_v2_saved_workbook_keeps_table_and_places_question_without_footer(tmp_path, monkeypatch, empty):
    raw, record, forms = reviewed_inputs(monkeypatch, 'false', empty=empty)
    _, section, _ = decoded_controls(raw, record, forms)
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
        sheet = book['L10-C']
        assert sheet['A1'].value == 'Tahun Pajak' and sheet['E1'].value == '2025'
        assert sheet['A2'].value == 'Nomor Identitas WP' and sheet['E2'].value == corpus.NPWP
        assert sheet.row_dimensions[1].hidden is True
        assert sheet.row_dimensions[2].hidden is True
        assert not sheet.row_dimensions[3].hidden
        assert sheet['E1'].data_type == sheet['E2'].data_type == 's'
        assert [sheet.cell(4, c).value for c in range(1, 6)] == l10c_slice.L10C_HEADERS
        question_row = 7 if empty else 8
        assert sheet.cell(question_row, 1).value == l10c_slice._L10C_QUESTION
        assert sheet.cell(question_row, 5).value == 'Tidak'
        assert sheet.cell(question_row - 1, 1).value is None
        assert f'A{question_row}:D{question_row}' in sheet.merged_cells
        assert 'A1:D1' in sheet.merged_cells and 'A2:D2' in sheet.merged_cells
        assert sheet.max_row == question_row
        if empty:
            assert sheet['E5'].value is None
        else:
            assert sheet['E5'].value == sheet['E6'].value == 1234.125
            assert sheet['C5'].value == 'SYNTHETIC TRANSACTION DESCRIPTION'
        assert 'Rp' in sheet['E5'].number_format
        assert all(c.value not in ('987654', 987654, 'JUMLAH') for row in sheet for c in row)
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'L10-C']
    assert mapping['complete'] and mapping['unmapped_fields'] == 0
    assert mapping['unmapped_rows'] == mapping['unmapped_tables'] == 0


def test_legacy_descriptor_remains_partial_even_on_reviewed_provider(monkeypatch):
    raw, record, forms = reviewed_inputs(monkeypatch, legacy=True)
    _, section, report = decoded_controls(raw, record, forms)
    assert report['kind'] == 'corporate-l10c-v1'
    assert section['fields'] == [] and not section['projection_complete']
    assert len(section['projection_unresolved_fields']) == 3
    entry, = [e for e in report['values'] if e['path'][-1] == 'DeterminationOfTransactionQuestion']
    assert entry['rule'] == 'retained-unresolved-radio/no-selection-inference'


def test_rotated_configured_pin_cannot_claim_new_control_proof(monkeypatch):
    raw, record, forms = reviewed_inputs(monkeypatch, rotated=True)
    result = adapter.adapt_corporate_detail(raw, record, corpus.SCOPE, forms)
    assert not result['eligible'] and result['sections'] == []
    assert 'unverified_corporate_l10c_semantic_binding' in result['reason']
    forms[1]['projection']['kind'] = 'corporate-l10c-v1'
    _, section, report = decoded_controls(raw, record, forms)
    assert report['kind'] == 'corporate-l10c-v1' and not section['projection_complete']


@pytest.mark.parametrize('defect', ['wrong-answer', 'drop-header', 'duplicate-header', 'ledger-destination',
                                    'ledger-type', 'invented-unresolved', 'provider'])
def test_v2_independent_contract_refuses_mutated_control_evidence(monkeypatch, defect):
    raw, record, forms = reviewed_inputs(monkeypatch)
    result, section, report = decoded_controls(raw, record, forms)
    entry, = [e for e in report['values'] if e['path'][-1] == 'DeterminationOfTransactionQuestion']
    if defect == 'wrong-answer':
        section['fields'][-1]['value'] = 'Tidak'
    elif defect == 'drop-header':
        section['fields'].pop(0)
    elif defect == 'duplicate-header':
        section['fields'].append(deepcopy(section['fields'][0]))
    elif defect == 'ledger-destination':
        entry['destination']['field'] = 'CollectorTin'
    elif defect == 'ledger-type':
        entry['type'], entry['value'] = 'number', '1'
    elif defect == 'invented-unresolved':
        section['projection_unresolved_fields'] = [{'field': 'Question'}]
    else:
        key = next(iter(report['builds']))
        report['builds'][key] = forms[1]['projection']['builds'][key] = 'a' * 64
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
