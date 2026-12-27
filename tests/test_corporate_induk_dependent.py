"""Submitted C2/C3/E16 fixed points, with original L4 custody and unchanged v4."""
from copy import deepcopy
import json

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection as projection
import coretax_corporate_projection_induk as induk_slice
import coretax_corporate_projection_l4 as l4_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_induk_rate import inputs as rate_inputs
from test_corporate_induk_submitted import packet, source, DETAIL
from test_corporate_l4_populated_native import original_packets, populated_bindings
from test_corporate_l3_native import packet as l4_packet
from test_corporate_l4_projection import footer


SLOTS = ('TotalIncomeSubject', 'TotalIncomeExcluded', 'TotalIncomeTaxDeduction')
SELECTORS = ('IsIncomeSubject', 'IsIncomeExcluded', 'IsIncomeTaxDeduction')
CAPTIONS = (
    '2. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang dikenakan PPh yang bersifat final? * / Tidak / Ya',
    '3. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang tidak termasuk objek pajak? * / Tidak / Ya',
    '16. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan PPh Badan? * / Tidak / Ya',
)


def update_primary(raw, value):
    replacement = packet(value)
    for key in ('clock_interval', 'corporate_reference_providers'):
        replacement['context'][key] = deepcopy(raw[0]['context'][key])
    raw[0] = replacement


def original_value(**changes):
    return source(**{**dict.fromkeys(SELECTORS, 0),
        **dict.fromkeys(SLOTS, corpus.Number('0.0')),
        'UnderpaymentIncomeDueAmended': corpus.Number('0.0'), **changes})


def inputs(monkeypatch, *, value=None, active=False, callback=True):
    raw, record, forms = rate_inputs(monkeypatch, defect='absent')
    forms[0]['projection']['kind'] = projection.INDUK_DEPENDENT_KIND
    value = original_value() if value is None else value
    if active:
        originals = original_packets()
        prior = json.loads(originals[0]['body'])['Payload']
        l4 = json.loads(prior['CurrentFormData'], parse_int=corpus.Number,
                        parse_float=corpus.Number)[l4_slice.L4_ROOT]
        l4['TotalGrossIncome'] = corpus.Number('1000')
        for row in l4['ListOfIncomeExcludedFromIncomeTax']:
            row['GrossIncome'] = corpus.Number('500')
        current = json.loads(value['Payload']['CurrentFormData'], parse_int=corpus.Number,
                             parse_float=corpus.Number)
        current[l4_slice.L4_ROOT] = l4
        value['Payload']['CurrentFormData'] = corpus.wire(current)
        form = populated_bindings()[1]
        form['projection']['builds'] = deepcopy(forms[0]['projection']['builds'])
        if callback:
            originals.append(l4_packet({'IsSuccessful': True, 'Payload': footer(TaxBase=12000, IncomeTax=240)},
                7, projection.CORPORATE_L4_FOOTER_URL, {'ReturnSheetRecordId': corpus.RECORD_ID}))
            form['dependencies'].append({'endpoint': projection.CORPORATE_L4_FOOTER_URL,
                'request_json': {'ReturnSheetRecordId': corpus.RECORD_ID}})
        for item in originals[1:]:
            item['context'].update(frame_url=DETAIL,
                component_lifetime=deepcopy(raw[0]['context']['component_lifetime']),
                clock_interval=deepcopy(raw[0]['context']['clock_interval']),
                corporate_reference_providers=deepcopy(raw[0]['context']['corporate_reference_providers']))
        raw.extend(originals[1:])
        forms.append(form)
    update_primary(raw, value)
    return raw, record, forms


def decode(raw, record, forms):
    before = deepcopy((raw, record, forms))
    result = adapter.adapt_corporate_detail(iter(raw), record, corpus.SCOPE, forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert (raw, record, forms) == before
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    section = next(s for s in result['sections'] if s['name'] == 'Induk')
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'Induk')
    return result, section, report


def mapped(section):
    return {field['label']: field['value'] for field in section['fields'] if field['label'] in CAPTIONS}


@pytest.mark.parametrize('zero', ['0', '0.0', '0.00'])
def test_independent_zero_amounts_do_not_depend_on_amendment_balance(monkeypatch, zero):
    raw, record, forms = inputs(monkeypatch, value=original_value(
        **dict.fromkeys(SLOTS, corpus.Number(zero))))
    _, section, report = decode(raw, record, forms)
    assert mapped(section) == dict.fromkeys(CAPTIONS, '0')
    assert report['inactive_profile'] is False
    assert [entry['field'] for entry in report['dependent_sources']] == list(SLOTS)
    for name in SLOTS:
        entry, = [e for e in report['values'] if e['path'] == ['MainFormData', name]]
        assert entry['type'] == 'number' and entry['value'] == zero
    assert section['projection_complete'] is False


@pytest.mark.parametrize('name', SLOTS)
@pytest.mark.parametrize('bad', [False, '0', None, corpus.Number('-0.0'), corpus.Number('0.1'), 1])
def test_bad_operand_leaves_only_its_slot_unresolved(monkeypatch, name, bad):
    raw, record, forms = inputs(monkeypatch, value=original_value(**{name: bad}))
    _, section, report = decode(raw, record, forms)
    assert mapped(section) == {caption: '0' for n, caption in zip(SLOTS, CAPTIONS) if n != name}
    assert name not in [entry['field'] for entry in report['dependent_sources']]


@pytest.mark.parametrize('callback', [False, True])
def test_active_l4_amounts_require_original_callback_and_body_proof(monkeypatch, callback):
    value = original_value(IsIncomeSubject=1, IsIncomeExcluded=1,
                           TotalIncomeSubject=corpus.Number('12000.0'),
                           TotalIncomeExcluded=corpus.Number('1000.0'))
    raw, record, forms = inputs(monkeypatch, value=value, active=True, callback=callback)
    _, section, report = decode(raw, record, forms)
    expected = {CAPTIONS[1]: '1.000', CAPTIONS[2]: '0'}
    if callback:
        expected[CAPTIONS[0]] = '12.000'
        assert report['dependent_sources'][0]['footers'] == [
            {'sequence': seq, 'sha256': next(x['context']['sha256'] for x in raw
              if x['context']['sequence'] == seq)} for seq in (4, 7)]
    assert mapped(section) == expected


@pytest.mark.parametrize('defect', ['solely', 'under', 'active-facility', 'present-facility'])
def test_unproved_lifecycle_or_facility_stays_partial(monkeypatch, defect):
    value = original_value(**({'IsIncomeSolely': 1} if defect == 'solely' else
        {'IsIncomeUnder': 1} if defect == 'under' else
        {'IsIncomeTaxDeduction': 1} if defect == 'active-facility' else {}))
    if defect == 'present-facility':
        # Test the semantic seam: unsupported nonempty L13-C is still
        # independently rejected by adapter/registry, never admitted here.
        current = json.loads(value['Payload']['CurrentFormData'], parse_int=adapter._CorporateNumber,
                             parse_float=adapter._CorporateNumber)
        current['L13CListOfTaxFacilityOfCorporateIncomeTaxReduction'] = {'Other': None}
        result = induk_slice._induk_dependent_operands(current, {'sequence': 1}, [], {})
        assert 'TotalIncomeTaxDeduction' not in result
        return
    raw, record, forms = inputs(monkeypatch, value=value)
    _, section, _ = decode(raw, record, forms)
    assert mapped(section) == ({} if defect in ('solely', 'under') else dict.fromkeys(CAPTIONS[:2], '0'))


def test_v4_checkpoint_facts_unchanged_and_v5_saved_workbook(tmp_path, monkeypatch):
    raw, record, forms = inputs(monkeypatch)
    _, section, report = decode(raw, record, forms)
    old = deepcopy(forms)
    old[0]['projection']['kind'] = projection.INDUK_RATE_KIND
    _, earlier, old_report = decode(raw, record, old)
    assert section['fields'][:-3] == earlier['fields']
    assert section['tables'] == earlier['tables']
    assert report['values'][:len(old_report['values'])] == old_report['values']
    assert 'dependent_sources' not in old_report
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
        rows = {row[0].value: row[1] for row in book['Induk'].iter_rows() if row[0].value}
        for caption in CAPTIONS:
            text = caption.split('. ', 1)[1]
            if caption.startswith(('2.', '3.')):
                text = text.removesuffix(' * / Tidak / Ya')
            cell, = [cell for label, cell in rows.items() if label.strip() == text]
            assert cell.value == 0 and cell.data_type == 'n'
        assert rows['PPh Terutang'].value == 123456
    finally:
        book.close()
    report, = [r for r in run['template_mapping'] if r['form'] == 'Induk']
    assert not report['complete'] and report['derived_reason'] == 'unprojected_induk_captions'


@pytest.mark.parametrize('defect', ['amount', 'drop', 'selector', 'receipt', 'footer-path', 'footer-sha'])
def test_original_contract_rejects_dependent_control_mutations(monkeypatch, defect):
    value = original_value(IsIncomeSubject=1, IsIncomeExcluded=1,
                           TotalIncomeSubject=corpus.Number('12000.0'),
                           TotalIncomeExcluded=corpus.Number('1000.0'))
    raw, record, forms = inputs(monkeypatch, value=value, active=True)
    result, section, report = decode(raw, record, forms)
    if defect == 'amount':
        section['fields'][-1]['value'] = '1'
    elif defect == 'drop':
        section['fields'].pop()
    elif defect == 'selector':
        entry, = [e for e in report['values'] if e['path'] == ['MainFormData', 'IsIncomeSubject']]
        entry['value'] = '0'
    elif defect == 'receipt':
        report['dependent_sources'][0]['footers'].pop()
    elif defect == 'footer-path':
        entry = next(e for e in report['values'] if e.get('source') == 'dependent-footer')
        entry['path'] = ['IncomeTax']
    else:
        event = next(e for e in result['provenance']['events'] if e['sequence'] == 7)
        event['sha256'] = '0' * 64
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
