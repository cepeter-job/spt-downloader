"""Reviewed v4 DER disposition, exact saved averages and unchanged custody."""
from copy import deepcopy

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection_l11b as l11b_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_l11b_controls import inputs, decode
from test_corporate_l11b_hydrated import populated, packet


@pytest.mark.parametrize(('debt', 'equity', 'status', 'display'), [
    ('1000.125', '400.0625', 'rendered', '2,50'),
    ('1.49', '0.51', 'rendered', '2,92'),
    ('0', '0', 'not_applicable', None),
    ('0', '2', 'not_applicable', None),
    ('2', '0', 'not_applicable', None),
])
def test_der_v4_source_contract_and_workbook(tmp_path, monkeypatch, debt, equity, status, display):
    _, record, forms = inputs(monkeypatch)
    source = populated()
    for key, amount in (('DebtBalanceAverage', debt), ('EquityBalanceAverage', equity)):
        source[key] = source[key][:1]
        source[key][0]['Average'] = adapter._CorporateNumber(amount)
    raw = packet(source)
    forms[-1]['projection']['kind'] = l11b_slice.L11B_DER_KIND
    result, section, report = decode(raw, record, forms)
    receipt = report['der_display']
    assert receipt['status'] == status and receipt.get('display') == display
    assert section['l11b_der_display'] == receipt
    assert section['projection_complete'] is True
    assert result['provenance']['field_contracts']['L11-B']['section_facts']['l11b_der_display'] == receipt
    for key, amount in (('DebtBalanceAverage', debt), ('EquityBalanceAverage', equity)):
        assert any(e['path'] == ['L11BFormData', key, 0, 'Average'] and e['value'] == amount
                   and e['type'] == 'number' for e in report['values'])
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period',
           'inventory_complete': True, 'complete': True, 'errors': [], 'records': [record]}
    before = deepcopy(section)
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    assert section == before
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        sheet = book['L11-B']
        row, = [r for r in range(1, sheet.max_row + 1)
                if sheet.cell(r, 1).value == 'PERHITUNGAN DER']
        assert sheet.cell(row, 3).value == float(debt)
        assert sheet.cell(row + 1, 3).value == float(equity)
        assert sheet.cell(row, 4).value == ('N/A' if status == 'not_applicable'
                                           else f'=C{row}/C{row + 1}')
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'L11-B']
    assert mapping['der_disposition'] == status and mapping['derived_complete'] is True
    assert mapping['retained_evidence_tables'] == 1 and not mapping['complete']
    assert mapping['reviewed_mapping_complete'] is True
    assert mapping['reviewed_mapping_status'] == 'complete_with_retained_evidence'


def test_hidden_part_ii_is_not_an_unmapped_der(monkeypatch):
    raw, record, forms = inputs(monkeypatch, part_ii=False)
    forms[-1]['projection']['kind'] = l11b_slice.L11B_DER_KIND
    _, section, report = decode(raw, record, forms)
    assert report['der_display'] == section['l11b_der_display'] == {'status': 'hidden'}
    assert section['projection_complete'] is True


@pytest.mark.parametrize('target', ['section', 'report', 'original'])
def test_der_receipt_mutation_refused(monkeypatch, target):
    raw, record, forms = inputs(monkeypatch, exact=False)
    forms[-1]['projection']['kind'] = l11b_slice.L11B_DER_KIND
    result, section, report = decode(raw, record, forms)
    if target == 'section':
        section['l11b_der_display'] = {'status': 'hidden'}
    elif target == 'report':
        report['der_display'] = {'status': 'hidden'}
    else:
        entry = next(e for e in report['values'] if e['path'][-1] == 'Average')
        entry['value'] = '1'
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


@pytest.mark.parametrize(('operands', 'footers', 'display'), [
    (['1000.125', '400.0625'], [1000, 400], '2,50'),
    (['1.49', '0.51'], [1, 1], '2,92'),
    (['1.25e-07', '1'], [0, 1], '0,00'),
])
def test_der_export_guard_accepts_decimal_and_scientific_operands(operands, footers, display):
    from openpyxl import Workbook
    from coretax_badan_template import _l11b_der

    sheet = Workbook().active
    sheet['P3'], sheet['N5'] = footers
    receipt = {'status': 'rendered', 'operands': operands, 'display': display}
    result = _l11b_der(sheet, 8, {0: 'P3', 1: 'N5'}, receipt=receipt)
    assert result == {'derived_complete': True, 'der_disposition': 'rendered',
                      'der_formula_available': True}
    assert [sheet['C8'].value, sheet['C9'].value] == list(map(float, operands))
    assert sheet['D8'].value == '=C8/C9'
    assert sheet['D8'].number_format == '0.00'
    assert [sheet['P3'].value, sheet['N5'].value] == footers


@pytest.mark.parametrize(('operands', 'footers', 'display'), [
    (['1x49', '0.51'], [1, 1], '2,92'),
    (['1,49', '0.51'], [1, 1], '2,92'),
    ([r'1\.49', '0.51'], [1, 1], '2,92'),
    (['1.49', '0.51'], [2, 1], '2,92'),
    (['1.49', '0.51'], [1, 1], '1,00'),
])
def test_der_export_guard_rejects_malformed_or_unreconciled_operands(operands, footers, display):
    from openpyxl import Workbook
    from coretax_badan_template import _l11b_der

    sheet = Workbook().active
    sheet['P3'], sheet['N5'] = footers
    receipt = {'status': 'rendered', 'operands': operands, 'display': display}
    result = _l11b_der(sheet, 8, {0: 'P3', 1: 'N5'}, receipt=receipt)
    assert result == {'derived_complete': False,
                      'derived_reason': 'unprojected_l11b_der_precision'}
    assert all(sheet[address].value is None for address in ('C8', 'C9', 'D8'))
    assert [sheet['P3'].value, sheet['N5'].value] == footers
