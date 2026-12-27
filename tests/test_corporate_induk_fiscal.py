"""D7/D9: original saved amounts must satisfy the reviewed Rupiah fixed point."""
from copy import deepcopy
import json

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection as projection
import coretax_corporate_projection_induk as induk_slice
import coretax_corporate_projection_l7 as l7_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_induk_dependent import inputs as dependent_inputs, original_value, decode, update_primary
from test_corporate_l7_negative_native import offer, negative_packet
from test_corporate_l7_projection import raw_source


D7 = '7. Penghasilan Neto Fiskal Setelah Fasilitas Pajak'
D9 = '9. Penghasilan Kena Pajak'
NAMES = ['FiscalNetIncomeAfterTax', 'TaxableIncome']


def value(net='1234567', fiscal=None, taxable=None, **changes):
    if fiscal is None:
        fiscal = net
    if taxable is None:
        taxable = str(max(0, int(net)) // 1000 * 1000)
    return original_value(**{
        'NetIncomeBeforeTax': corpus.Number(net),
        'FiscalNetIncomeAfterTax': corpus.Number(fiscal),
        'TaxableIncome': corpus.Number(taxable),
        'IsNetIncomeReduction': 0, 'TotalNetIncomeReduction': corpus.Number('0.0'),
        'IsGrossIncomeVocational': 0, 'TotalGrossIncomeVocational': corpus.Number('0.0'),
        'IsCarriedForward': 0, 'TotalCarriedForward': corpus.Number('0.0'),
        **changes})


def inputs(monkeypatch, original=None, *, active_l7=False):
    original = value() if original is None else original
    raw, record, forms = dependent_inputs(monkeypatch, value=original)
    proof = forms[0]['projection']
    proof['kind'] = projection.INDUK_FISCAL_KIND
    proof['controls'].extend(NAMES)
    if active_l7:
        current = json.loads(original['Payload']['CurrentFormData'],
                             parse_int=corpus.Number, parse_float=corpus.Number)
        l7 = raw_source()
        l7[l7_slice.L7_BODY][1]['FiscalNetProfitIncome'] = current['MainFormData']['NetIncomeBeforeTax']
        current[projection.L7_ROOT] = l7
        current['MainFormData'].update(IsCarriedForward=corpus.Number('1'),
            TotalCarriedForward=l7['TotalFiscalLossCompensationYearCurrent'])
        original['Payload']['CurrentFormData'] = corpus.wire(current)
        pins = dict(proof['builds'])
        l7_binding = offer(pins=pins)[1]
        l7_binding['projection']['builds'] = {url: pins[url] for url in tuple(pins)[:2]}
        forms.append(l7_binding)
        update_primary(raw, original)
        held = negative_packet(original)
        raw[0]['context']['corporate_l7_lifetime'] = deepcopy(held['context']['corporate_l7_lifetime'])
        raw[0]['context']['component_lifetime'] = deepcopy(held['context']['component_lifetime'])
    return raw, record, forms


def mapped(section):
    return {f['label']: f['value'] for f in section['fields'] if f['label'] in (D7, D9)}


@pytest.mark.parametrize(('net', 'd7', 'd9'), [
    ('1234567', '1.234.567', '1.234.000'),
    ('999', '999', '0'), ('1000', '1.000', '1.000'), ('1001', '1.001', '1.000'),
    ('0', '0', '0'), ('-1', '-1', '0'), ('-1234567', '-1.234.567', '0'),
    ('999999999999999', '999.999.999.999.999', '999.999.999.999.000')])
def test_saved_fiscal_amounts_at_exact_thousand_boundaries(monkeypatch, net, d7, d9):
    raw, record, forms = inputs(monkeypatch, value(net))
    _, section, report = decode(raw, record, forms)
    assert mapped(section) == {D7: d7, D9: d9}
    assert report['fiscal_sources'] == NAMES and section['projection_complete'] is False
    entry, = [e for e in report['values'] if e.get('rule') == 'submitted-fiscal-fixed-point'
              and e['path'] == ['MainFormData', 'TaxableIncome']]
    assert entry['value'] == str(max(0, int(net)) // 1000 * 1000)
    assert entry['type'] == 'number' and entry['container'] == ['Payload', 'CurrentFormData']


@pytest.mark.parametrize(('changes', 'expected'), [
    ({'FiscalNetIncomeAfterTax': corpus.Number('1234568')}, {}),
    ({'TaxableIncome': corpus.Number('1234567')}, {D7: '1.234.567'}),
    ({'TaxableIncome': None}, {D7: '1.234.567'}),
    ({'TaxableIncome': '1234000'}, {D7: '1.234.567'}),
    ({'TaxableIncome': True}, {D7: '1.234.567'}),
    ({'TotalCarriedForward': corpus.Number('-0.0')}, {D7: '1.234.567'}),
    ({'TotalCarriedForward': 1}, {D7: '1.234.567'}),
    ({'IsCarriedForward': 1}, {D7: '1.234.567'}),
    ({'IsNetIncomeReduction': 1}, {}),
    ({'IsGrossIncomeVocational': 1}, {}),
    ({'TotalNetIncomeReduction': 1}, {}),
    ({'TotalGrossIncomeVocational': corpus.Number('0.01')}, {}),
    ({'TotalGrossIncomeVocational': '0'}, {}),
    ({'IsIncomeSolely': 1}, {}),
    ({'IsIncomeUnder': 1}, {}),
])
def test_unproved_saved_amount_or_callback_does_not_create_slot(monkeypatch, changes, expected):
    raw, record, forms = inputs(monkeypatch, value(**changes))
    _, section, _ = decode(raw, record, forms)
    assert mapped(section) == expected


def test_active_negative_l7_original_current_year_total_is_bound(monkeypatch):
    raw, record, forms = inputs(monkeypatch, value('-1234'), active_l7=True)
    _, section, report = decode(raw, record, forms)
    assert mapped(section) == {D7: '-1.234', D9: '0'}
    entry, = [e for e in report['values'] if e['path'] ==
              [projection.L7_ROOT, 'TotalFiscalLossCompensationYearCurrent']]
    assert entry['type'] == 'number' and entry['response_sequence'] == 1
    assert entry['destination'] == {'form': 'Induk', 'field': '', 'label': D9}


@pytest.mark.parametrize('defect', ['l13a', 'l13b', 'outer-flag', 'l7-mismatch', 'l7-no-history', 'l7-no-owner'])
def test_original_attachment_and_lifecycle_predicates_are_closed(defect):
    payload = value('-1234')['Payload']
    root = adapter._corporate_json(payload['CurrentFormData'])
    event = {'sequence': 1, 'corporate_l7_lifetime': {'synthetic': True}}
    forms = []
    if defect in ('l13a', 'l13b'):
        key = ('L13AListOfTaxFacilityInInvestment' if defect == 'l13a'
               else 'L13BListOfAdditionalGrossIncomeDeduction')
        root[key] = {'Other': None}
    elif defect == 'outer-flag':
        payload['IsNetIncomeReduction'] = adapter._CorporateNumber('1')
    else:
        root[projection.L7_ROOT] = {'TotalFiscalLossCompensationYearCurrent': adapter._CorporateNumber('1000')}
        root['MainFormData']['IsCarriedForward'] = adapter._CorporateNumber('1')
        root['MainFormData']['TotalCarriedForward'] = adapter._CorporateNumber(
            '999' if defect == 'l7-mismatch' else '1000')
        forms = [{'name': 'L7', 'paths': [[projection.L7_ROOT]], 'raw_negative_projection': {
            'kind': 'corporate-l7-stable-negative-v1', 'builds': dict(projection.INDUK_RATE_BUILDS)}}]
        if defect == 'l7-no-history':
            event.pop('corporate_l7_lifetime')
        if defect == 'l7-no-owner':
            forms = []
    before = deepcopy((root, payload, forms))
    result = induk_slice._induk_fiscal_operands(root, payload, event, forms)
    assert list(result) == (['FiscalNetIncomeAfterTax'] if defect.startswith('l7-') else [])
    assert (root, payload, forms) == before


def test_v5_replay_preserves_fields_and_saved_v6_workbook(tmp_path, monkeypatch):
    raw, record, forms = inputs(monkeypatch, value('-1234'))
    _, section, report = decode(raw, record, forms)
    legacy = deepcopy(forms)
    legacy[0]['projection']['kind'] = projection.INDUK_DEPENDENT_KIND
    legacy[0]['projection']['controls'] = legacy[0]['projection']['controls'][:-2]
    _, old_section, old_report = decode(raw, record, legacy)
    assert old_section['fields'] == section['fields'][:-2]
    assert old_section['tables'] == section['tables']
    assert old_report['values'] == report['values'][:len(old_report['values'])]
    assert 'fiscal_sources' not in old_report
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period',
           'inventory_complete': True, 'complete': True, 'errors': [], 'records': [record]}
    before = deepcopy(section)
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    assert before == section
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        rows = {row[0].value: row[1] for row in book['Induk'].iter_rows() if row[0].value}
        assert rows['Penghasilan Neto Fiskal Setelah Fasilitas Pajak'].value == -1234
        assert rows['Penghasilan Kena Pajak'].value == 0
        assert rows['Penghasilan Kena Pajak'].data_type == 'n'
        assert rows['PPh Terutang'].value == 123456
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'Induk']
    assert not mapping['complete'] and mapping['derived_reason'] == 'unprojected_induk_captions'


@pytest.mark.parametrize('defect', ['d7', 'd9', 'drop', 'operand', 'type', 'path', 'receipt'])
def test_independent_original_contract_rejects_fiscal_mutations(monkeypatch, defect):
    raw, record, forms = inputs(monkeypatch)
    result, section, report = decode(raw, record, forms)
    if defect in ('d7', 'd9'):
        section['fields'][-2 if defect == 'd7' else -1]['value'] = '7'
    elif defect == 'drop':
        section['fields'].pop()
    elif defect == 'receipt':
        report['fiscal_sources'].pop()
    else:
        operand = next(e for e in report['values'] if e.get('rule') == 'submitted-fiscal-fixed-point')
        if defect == 'operand':
            operand['value'] = '7'
        elif defect == 'type':
            operand['type'] = 'string'
        else:
            operand['path'][-1] = 'Unknown'
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
