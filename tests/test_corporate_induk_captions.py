"""Reviewed Induk v10 portal captions, AccountingMethod, and named residuals."""
import hashlib
import json
from types import SimpleNamespace

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate as observer
import coretax_corporate_projection as projection
import coretax_json as adapter
from coretax_contract_literals import INDUK_UNPROJECTED_CAPTIONS
from coretax_json_capture import DetailJsonCapture
from spt_desktop import diagnostics
from l1d_observer_fixture import ASSET
from test_corporate_l1d_observer import open_selected
from test_corporate_induk_inactive import InactiveFixture
from test_corporate_induk_amendment import inputs as amendment_inputs, original
from test_corporate_induk_independent import independent
from test_corporate_induk_dependent import decode
from test_corporate_induk_rate import inputs as rate_inputs
from test_json_hybrid_native import browser as browser
import support_json_corpus as corpus


CAPTION_KIND = 'corporate-induk-submitted-captions-v10'
Q2 = '2. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang dikenakan PPh yang bersifat final? *'
Q3 = '3. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang tidak termasuk objek pajak? *'
Q13 = '13. Apakah terdapat kredit pajak yang dibayarkan di luar negeri dan/atau dipotong/pungut oleh pihak lain?'
Q16 = '16. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan PPh Badan? *'
Q17B = '17.b. Apakah terdapat Surat Keputusan Persetujuan Pengangsuran atau Penundaan Pembayaran Pajak?'
Q18A = '18.a. PPh yang kurang atau lebih bayar pada SPT yang dibetulkan'
METHOD_LABEL = 'Metode Pembukuan/Pencatatan'
GANTI = 'Ganti SPT sebelumnya'


def with_method(raw, code='BO003'):
    current = json.loads(raw['Payload']['CurrentFormData'],
                         parse_int=corpus.Number, parse_float=corpus.Number)
    current['MainFormData']['AccountingMethod'] = code
    raw['Payload']['CurrentFormData'] = corpus.wire(current)
    return raw


def caption_proof(forms, *, rate=False, fiscal=True, amendment=True,
                  replacement='visible'):
    independent(forms, rate=rate, fiscal=fiscal, amendment=amendment)
    proof = forms[0]['projection']
    proof['kind'] = CAPTION_KIND
    if amendment:
        assert proof['controls'].pop() == 'ReplacementPrevious:absent'
        if replacement != 'unproved':
            proof['controls'].append('ReplacementPrevious:' + replacement)
    proof['controls'].append('AccountingMethod')
    return proof


def caption_amendment(monkeypatch, *, model='AMENDMENT', code='BO003',
                      replacement='visible', changes=None):
    raw = original(model, previous=0 if model == 'NORMAL' else -1000,
                   due=None if model == 'NORMAL' else -1000,
                   **(changes or {}))
    with_method(raw, code)
    packets, record, forms = amendment_inputs(monkeypatch, raw)
    caption_proof(forms, amendment=True, replacement=replacement)
    return packets, record, forms


def field_map(section):
    return {field['label']: field for field in section['fields']}


def test_v10_amendment_certifies_reviewed_captions_and_accounting_method(monkeypatch):
    packets, record, forms = caption_amendment(
        monkeypatch, replacement='visible', code='BO003',
        changes={'IsIncomeSubject': 0, 'IsIncomeExcluded': 0,
                 'IsIncomeTaxDeduction': 0, 'TotalIncomeSubject': 0,
                 'TotalIncomeExcluded': 0, 'TotalIncomeTaxDeduction': 0})
    _, section, report = decode(packets, record, forms)
    fields = field_map(section)
    assert fields[METHOD_LABEL]['group'] == 'HEADER'
    assert fields[METHOD_LABEL]['field'] == 'AccountingMethod'
    assert fields[METHOD_LABEL]['value'] == 'Pembukuan Stelsel Akrual'
    assert fields[Q2]['value'] == '0'
    assert fields[Q3]['value'] == '0'
    assert fields[Q13]['value'] == '2.345'
    assert fields[Q16]['value'] == '0'
    assert fields[Q17B]['value'] == '6.789'
    assert fields[Q18A]['value'] == '-1.000'
    assert fields[GANTI]['value'] == 'Tidak'
    assert not any('/ Tidak / Ya' in label for label in fields)
    assert report['kind'] == CAPTION_KIND
    assert report['unprojected_captions'] == section['unprojected_captions']
    assert len(report['unprojected_captions']) == 54
    assert '11. Tarif Pajak *' in report['unprojected_captions']
    assert 'Tidak' in report['unprojected_captions']
    assert 'Ya' in report['unprojected_captions']
    assert Q13 not in report['unprojected_captions']
    assert METHOD_LABEL not in report['unprojected_captions']
    assert section['projection_complete'] is False
    assert section['projection_reason'] == 'unprojected_induk_captions'


def test_v10_normal_omits_conditional_replacement_and_keeps_exact_18a(monkeypatch):
    packets, record, forms = caption_amendment(
        monkeypatch, model='NORMAL', replacement='absent', code='BO001')
    _, section, report = decode(packets, record, forms)
    fields = field_map(section)
    assert GANTI not in fields
    assert fields[Q18A]['value'] == '0'
    assert fields[METHOD_LABEL]['value'] == 'Pencatatan'
    assert Q13 in fields and '13. Apakah terdapat kredit pajak' in Q13
    assert '18.a' in Q18A and 'Ganti' not in Q18A
    assert report['unprojected_captions'] == section['unprojected_captions']
    assert len(report['unprojected_captions']) == 54
    assert '11. Tarif Pajak *' in report['unprojected_captions']
    assert GANTI not in report['unprojected_captions']


def test_v10_normal_marks_omitted_replacement_not_applicable_in_workbook(tmp_path, monkeypatch):
    packets, record, forms = caption_amendment(
        monkeypatch, model='NORMAL', replacement='absent', code='BO001')
    _, section, report = decode(packets, record, forms)
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period',
           'inventory_complete': True, 'complete': True, 'errors': [],
           'records': [record]}
    coretax.save_output(run, tmp_path)
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        labels = [row[0].value for row in book['Induk'].iter_rows() if row[0].value]
        assert GANTI not in labels
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'Induk']
    assert mapping['reviewed_slot_count'] == 27
    assert mapping['not_applicable_slot_count'] == 1
    assert mapping['resolved_slot_count'] == 26
    assert mapping['bound_blank_slot_count'] == 1
    assert mapping['unresolved_slot_count'] == 1
    slot, = [s for s in mapping['reviewed_slot_dispositions']
             if s['label'] == GANTI]
    assert slot['status'] == 'not_applicable'
    assert mapping['unprojected_captions'] == report['unprojected_captions']


def test_v10_all_emitted_reviewed_captions_leave_exact_53_portal_residuals(
        monkeypatch):
    from coretax_corporate_projection_induk import _induk_reviewed_caption_labels

    packets, record, forms = caption_amendment(monkeypatch)
    _, section, report = decode(packets, record, forms)
    assert len(INDUK_UNPROJECTED_CAPTIONS) == len(set(INDUK_UNPROJECTED_CAPTIONS)) == 53
    labels = _induk_reviewed_caption_labels('AMENDMENT')
    assert len(labels) == len(set(labels)) == 27
    assert not set(labels) & set(INDUK_UNPROJECTED_CAPTIONS)
    assert 'Ganti SPT sebelumnya' not in _induk_reviewed_caption_labels('NORMAL')
    assert report['unprojected_captions'][:53] == list(INDUK_UNPROJECTED_CAPTIONS)
    assert report['unprojected_captions'][53:] == ['11. Tarif Pajak *']


def test_observe_form_induk_v10_authorizes_optional_rate_acquisition(monkeypatch):
    calls = []
    proof = {'kind': CAPTION_KIND, 'controls': ['TaxRate', 'AccountingMethod'],
             'builds': {}, 'route': 'https://synthetic.invalid/form'}

    class Capture:
        @staticmethod
        def acquire_induk_rate_catalog(form, *, check_cancel):
            calls.append(form)
            return {'https://synthetic.invalid/rate': 2}

    page = SimpleNamespace(url=proof['route'])
    form = object()
    ctx = SimpleNamespace(name='Induk', binding={}, record={'record_id': 'SYNTHETIC'},
                          page=page, form=form, capture=Capture(), digest='a' * 64,
                          cit_url='https://synthetic.invalid/cit.js', check_cancel=None)
    monkeypatch.setattr(observer, '_observe_induk_submitted', lambda *a, **k: proof)
    observer._observe_form_induk(ctx)
    assert calls == [form]
    assert proof['controls'] == ['TaxRate:acquired', 'AccountingMethod']


@pytest.mark.parametrize(('code', 'caption'), [
    ('BO001', 'Pencatatan'), ('BO002', 'Pembukuan Stelsel Kas'),
    ('BO003', 'Pembukuan Stelsel Akrual')])
def test_v10_reviewed_accounting_method_code_table(monkeypatch, code, caption):
    packets, record, forms = caption_amendment(monkeypatch, code=code)
    _, section, _ = decode(packets, record, forms)
    assert field_map(section)[METHOD_LABEL]['value'] == caption


@pytest.mark.parametrize('code', ['BO999', 3, None])
def test_v10_unknown_accounting_method_is_named_not_guessed(monkeypatch, code):
    packets, record, forms = caption_amendment(monkeypatch, code=code)
    _, section, report = decode(packets, record, forms)
    fields = field_map(section)
    assert METHOD_LABEL not in fields
    assert METHOD_LABEL in report['unprojected_captions']
    assert report['unprojected_captions'] == section['unprojected_captions']


def test_v10_inactive_captions_cover_all_three_dependent_questions(monkeypatch):
    raw, record, forms = rate_inputs(monkeypatch, inactive=True, defect='absent')
    item = raw[0]
    envelope = json.loads(item['body'], parse_int=corpus.Number, parse_float=corpus.Number)
    with_method(envelope, 'BO003')
    item['body'] = corpus.wire(envelope).encode()
    item['context'].update(bytes=len(item['body']),
                           sha256=hashlib.sha256(item['body']).hexdigest())
    independent(forms)
    proof = forms[0]['projection']
    proof['kind'] = CAPTION_KIND
    proof['controls'].append('AccountingMethod')
    _, section, report = decode(raw, record, forms)
    fields = field_map(section)
    for caption in (Q2, Q3, Q16):
        assert caption in fields and fields[caption]['value'] == '0'
    assert METHOD_LABEL in fields
    assert len(report['unprojected_captions']) == 57
    assert '18.a. PPh yang kurang atau lebih bayar pada SPT yang dibetulkan' in report['unprojected_captions']


@pytest.mark.parametrize('defect', [
    'label', 'method', 'method-rule', 'method-path', 'residual-drop', 'residual-duplicate'])
def test_v10_contract_rejects_caption_or_residual_mutation(monkeypatch, defect):
    packets, record, forms = caption_amendment(monkeypatch)
    result, section, report = decode(packets, record, forms)
    if defect == 'label':
        next(f for f in section['fields'] if f['label'] == Q13)['label'] += ' / Tidak / Ya'
    elif defect == 'method':
        next(f for f in section['fields'] if f['field'] == 'AccountingMethod')['value'] = 'FABRICATED'
    elif defect == 'method-rule':
        next(e for e in report['values'] if e['path'] == ['MainFormData', 'AccountingMethod'])['rule'] = 'fabricated'
    elif defect == 'method-path':
        next(e for e in report['values'] if e['path'] == ['MainFormData', 'AccountingMethod'])['path'] = ['Unknown']
    elif defect == 'residual-drop':
        report['unprojected_captions'].pop()
    else:
        report['unprojected_captions'].append('SYNTHETIC DUPLICATE')
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


def test_v10_proof_requires_accounting_method_control(monkeypatch):
    packets, record, forms = caption_amendment(monkeypatch)
    forms[0]['projection']['controls'].pop()
    result = adapter.adapt_corporate_detail(iter(packets), record, corpus.SCOPE, forms)
    assert not result['eligible'] or not driver._reviewed_corporate_field_contracts_complete(
        forms=forms, decoded=result)


def test_v10_partial_audit_names_unprojected_captions_in_saved_workbook(tmp_path, monkeypatch):
    packets, record, forms = caption_amendment(monkeypatch)
    _, section, report = decode(packets, record, forms)
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period',
           'inventory_complete': True, 'complete': True, 'errors': [],
           'records': [record]}
    coretax.save_output(run, tmp_path)
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        rows = {row[0].value: row[1] for row in book['Induk'].iter_rows() if row[0].value}
        assert rows['Metode Pembukuan/Pencatatan'].value == 'Pembukuan Stelsel Akrual'
        assert rows[GANTI].value == 'Tidak'
        assert rows['PPh yang kurang atau lebih bayar pada SPT yang dibetulkan'].value == -1000
        assert not any('/ Tidak / Ya' in str(label) for label in rows)
        assert rows['PPh Terutang'].value == 123456
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'Induk']
    assert mapping['complete'] is False and mapping['derived_complete'] is False
    assert mapping['derived_reason'] == 'unprojected_induk_captions'
    assert mapping['unprojected_captions'] == report['unprojected_captions']
    audit = load_workbook(tmp_path / 'resume.xlsx')
    try:
        notes = ' '.join(str(c.value) for row in audit['Audit'] for c in row)
        assert f"{len(report['unprojected_captions'])} caption" in notes
    finally:
        audit.close()


@pytest.mark.parametrize('defect', ['valid', 'missing', 'wrapper', 'option', 'visible'])
def test_observer_upgrades_exact_accounting_method_dropdown_to_v10(
        browser, tmp_path, monkeypatch, defect):
    fixture = InactiveFixture(browser, monkeypatch)
    try:
        monkeypatch.setattr(projection, 'INDUK_RATE_BUILDS', dict(fixture.pins))
        monkeypatch.setattr(adapter, 'load_build_pins', lambda: dict(fixture.pins))
        gates = []
        monkeypatch.setattr(diagnostics, 'record', lambda event, **fields: gates.append(
            fields['corporate_induk_control_gate']) if event == 'corporate.induk_control_gate' else None)
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            if defect not in ('valid', 'missing'):
                markup = ('<p-dropdown id="AccountingMethod" name="AccountingMethod" style="display:block" '
                          'optionlabel="' + ('Wrong' if defect == 'option' else 'CodeDescription') +
                          '" optionvalue="Code"><span>SYNTHETIC</span></p-dropdown>')
                if defect == 'wrapper':
                    markup = '<ui-dropdown>' + markup + '</ui-dropdown>'
                if defect == 'visible':
                    markup = markup.replace('display:block', 'display:none')
                page.evaluate('markup => document.querySelector("rshshr-citr-main-form")'
                              '.insertAdjacentHTML("beforeend", markup)', markup)
            elif defect == 'valid':
                markup = ('<p-dropdown id="AccountingMethod" name="AccountingMethod" style="display:block" '
                          'optionlabel="CodeDescription" optionvalue="Code"><span>SYNTHETIC</span></p-dropdown>')
                page.evaluate('markup => document.querySelector("rshshr-citr-main-form")'
                              '.insertAdjacentHTML("beforeend", markup)', markup)
            proof = observer._observe_induk_submitted(page, page.locator('rshshr-citr-main-form'),
                capture, fixture.pins[ASSET], None)
            if defect == 'valid':
                assert proof['kind'] == CAPTION_KIND
                assert proof['controls'][-1] == 'AccountingMethod'
                assert page.evaluate('window.businessReads') == 0
                assert page.evaluate('window.forbiddenClicks') == 0
            else:
                assert proof['kind'] == projection.INDUK_LIVE_KIND
                assert 'AccountingMethod' not in proof['controls']
    finally:
        fixture.close()
