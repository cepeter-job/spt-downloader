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
from support_templates import section as make_section
from test_corporate_compact_export import export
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
        removed = proof['controls'].pop()
        assert removed == 'ReplacementPrevious:absent'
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


def test_v10_non_replacement_missing_slot_stays_unbound_not_not_applicable(
        tmp_path, monkeypatch):
    packets, record, forms = caption_amendment(
        monkeypatch, model='NORMAL', replacement='absent', code='BO001')
    _, section, _ = decode(packets, record, forms)
    section = json.loads(json.dumps(section))
    section['fields'] = [field for field in section['fields'] if field['label'] != Q13]
    book, reports = export(tmp_path, [section])
    try:
        report, = reports
        slot, = [item for item in report['reviewed_slot_dispositions']
                 if 'kredit pajak' in item['label']]
        assert slot['status'] == 'unbound'
        assert report['not_applicable_slot_count'] == 1
        assert report['unresolved_slot_count'] == 2
        assert sum(item['status'] == 'not_applicable'
                   for item in report['reviewed_slot_dispositions']) == 1
    finally:
        book.close()


def audit_slot_text(path):
    book = load_workbook(path / 'resume.xlsx')
    try:
        notes = ' '.join(str(cell.value) for row in book['Audit'] for cell in row)
    finally:
        book.close()
    start = notes.index('Slot template Induk:')
    end = notes.find(' Pemetaan kontrol', start)
    return notes[start:end if end != -1 else None]


@pytest.mark.parametrize(('model', 'replacement'), [
    ('NORMAL', 'absent'), ('AMENDMENT', 'visible')])
def test_v10_audit_separates_bound_blank_and_not_applicable(
        tmp_path, monkeypatch, model, replacement):
    packets, record, forms = caption_amendment(
        monkeypatch, model=model, replacement=replacement)
    _, section, _ = decode(packets, record, forms)
    book, _ = export(tmp_path, [section])
    book.close()
    note = audit_slot_text(tmp_path)
    if model == 'NORMAL':
        assert note == (
            'Slot template Induk: 25/27 terikat (24 terisi, 1 kosong), '
            '1 tidak berlaku; 1 belum terikat/ditolak (termasuk identitas '
            'opsional). Tarif Pajak (D11) belum terikat; tidak menyimpulkan '
            'tarif dari kode.')
    else:
        assert note == (
            'Slot template Induk: 26/27 terikat (26 terisi, 0 kosong); 1 '
            'belum terikat/ditolak (termasuk identitas opsional). Tarif Pajak '
            '(D11) belum terikat; tidak menyimpulkan tarif dari kode.')


def test_v10_normal_audit_all_bound_qualifies_not_applicable(tmp_path, monkeypatch):
    packets, record, forms = caption_amendment(
        monkeypatch, model='NORMAL', replacement='absent', code='BO001')
    _, section, _ = decode(packets, record, forms)
    section = json.loads(json.dumps(section))
    section['fields'].append({'group': 'D. PENGHITUNGAN PPh', 'field': 'TaxRate',
                              'label': '11. Tarif Pajak *',
                              'value': '1.SYNTHETIC GENERAL'})
    section['unprojected_captions'] = [
        caption for caption in section['unprojected_captions']
        if caption != '11. Tarif Pajak *']
    book, _ = export(tmp_path, [section])
    book.close()
    note = audit_slot_text(tmp_path)
    assert note == (
        'Slot template Induk: 26/27 terikat (25 terisi, 1 kosong), 1 tidak '
        'berlaku; 0 belum terikat/ditolak (termasuk identitas opsional). '
        'Semua slot template yang ditinjau terikat atau tidak berlaku; status '
        'historis PARTIAL dan bukti JSON tetap dipertahankan.')


def test_legacy_audit_keeps_original_bound_wording(tmp_path):
    from test_corporate_mapping_classification import complete_slots, raw_table

    section = make_section('Induk', fields=complete_slots(), tables=[raw_table()])
    section.update(projection_complete=False, projection_reason='unprojected_induk_captions')
    book, _ = export(tmp_path, [section])
    book.close()
    note = audit_slot_text(tmp_path)
    assert note == (
        'Slot template Induk: 27/27 terikat (25 terisi, 2 kosong); 0 belum '
        'terikat/ditolak (termasuk identitas opsional). Semua slot template '
        'yang ditinjau terikat; status historis PARTIAL dan bukti JSON tetap '
        'dipertahankan. Ganti SPT sebelumnya: slot kosong, bukan jawaban Tidak.')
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


@pytest.mark.parametrize('defect', [
    'valid', 'missing', 'wrapper', 'option', 'visible',
    'direct-visibility', 'inherited-visibility', 'direct-opacity',
    'inherited-opacity', 'zero-area'])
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
                style = ('display:none' if defect == 'visible' else
                         'display:block;visibility:hidden' if defect == 'direct-visibility' else
                         'display:block;opacity:0' if defect == 'direct-opacity' else
                         'display:block;width:0;height:0;padding:0;border:0;overflow:hidden'
                         if defect == 'zero-area' else 'display:block')
                markup = (f'<p-dropdown id="AccountingMethod" name="AccountingMethod" style="{style}" '
                          'optionlabel="' + ('Wrong' if defect == 'option' else 'CodeDescription') +
                          '" optionvalue="Code"><span>SYNTHETIC</span></p-dropdown>')
                if defect == 'wrapper':
                    markup = '<ui-dropdown>' + markup + '</ui-dropdown>'
                elif defect == 'inherited-visibility':
                    markup = '<div style="visibility:hidden">' + markup + '</div>'
                elif defect == 'inherited-opacity':
                    markup = '<div style="opacity:0">' + markup + '</div>'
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


@pytest.mark.parametrize(('model', 'replacement'), [
    ('NORMAL', 'absent'), ('AMENDMENT', 'visible')])
def test_v10_exported_badan_workbook_consolidates_into_kkp(
        tmp_path, monkeypatch, model, replacement):
    from test_sedotan_kkp import _template
    from spt_desktop.sedotan_kkp import merge_sedotan
    from spt_desktop.sedotan_kkp_projection import source_layout_matches

    packets, record, forms = caption_amendment(
        monkeypatch, model=model, replacement=replacement,
        changes={'NetIncomeBeforeTax': corpus.Number('2345678'),
                 'FiscalNetIncomeAfterTax': corpus.Number('2345678'),
                 'TaxableIncome': corpus.Number('2345000'),
                 'IncomeTaxInAYear': corpus.Number('123456')})
    _, section, _ = decode(packets, record, forms)
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period',
           'inventory_complete': True, 'complete': True, 'errors': [],
           'records': [record]}
    scope = tmp_path / f'{corpus.NPWP} - Synthetic WP' / '2025'
    coretax.save_output(run, scope)
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    source = load_workbook(scope / name)
    try:
        assert source_layout_matches(source, 'PPh Badan', corpus.NPWP)
        assert source['Induk']['A6'].value == '1. NPWP'
        assert source['Induk']['B6'].value == corpus.NPWP
        assert source['Induk']['A7'].value == '2. Nama'
        assert source['Induk']['B7'].value == 'SYNTHETIC COMPANY'
        assert source['Induk']['A17'].value == (
            'Penghasilan Neto Fiskal sebelum Fasilitas Pajak')
        assert source['Induk']['B17'].value == 2345678
        assert source['Induk']['A27'].value == 'PPh yang Kurang/Lebih Bayar'
        assert source['Induk']['B27'].value == -2000
    finally:
        source.close()
    template, output = tmp_path / 'template.xlsx', tmp_path / 'merged.xlsx'
    _template(template)
    merge_sedotan(scope, template, output)
    merged = load_workbook(output)
    try:
        badan = merged['Badan']
        assert badan['D17'].value == 2345678
        assert badan['D18'].value == 2345678
        assert badan['D19'].value == 123456
        assert badan['D20'].value == 2345
        assert badan['D21'].value == 3456
        assert badan['D22'].value == 4567
        assert badan['D23'].value == 0
        assert badan['D24'].value == -2000
        assert (merged['Induk']['C4'].value, merged['Induk']['E4'].value) == (
            'SYNTHETIC COMPANY', corpus.NPWP)
    finally:
        merged.close()
    wrong = load_workbook(scope / name)
    try:
        wrong['Induk']['B6'] = '0000000000000002'
        wrong.save(scope / name)
    finally:
        wrong.close()
    check = load_workbook(scope / name)
    try:
        assert not source_layout_matches(check, 'PPh Badan', corpus.NPWP)
    finally:
        check.close()
    refused = tmp_path / 'refused.xlsx'
    merge_sedotan(scope, template, refused)
    result = load_workbook(refused)
    try:
        assert result['Badan']['D17'].value is None
        assert result['Sumber']['B40'].value is None
        assert result['Induk']['C4'].value is None
    finally:
        result.close()


def _exported_badan(tmp_path, monkeypatch, name, changes):
    packets, record, forms = caption_amendment(
        monkeypatch, model='NORMAL', replacement='absent',
        changes={'NetIncomeBeforeTax': corpus.Number('2345678'),
                 'FiscalNetIncomeAfterTax': corpus.Number('2345678'),
                 'TaxableIncome': corpus.Number('2345000'),
                 'IncomeTaxInAYear': corpus.Number('123456'), **changes})
    _, section, _ = decode(packets, record, forms)
    if name == 'missing-fiscal':
        section['fields'] = [
            field for field in section['fields']
            if 'Setelah Fasilitas Pajak' not in str(field.get('label'))]
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period',
           'inventory_complete': True, 'complete': True, 'errors': [],
           'records': [record]}
    scope = tmp_path / name / f'{corpus.NPWP} - Synthetic WP' / '2025'
    coretax.save_output(run, scope)
    filename, = [item for item in run['output_files'] if item != 'resume.xlsx']
    return scope, filename


@pytest.mark.parametrize(('name', 'changes', 'row', 'label'), [
    ('null-tax', {'IncomeTaxInAYear': None}, 'A19', 'Penghasilan Kena Pajak'),
    ('missing-fiscal', {}, 'A18', 'Penghasilan Kena Pajak'),
])
def test_v10_compacted_export_never_rebinds_taxable_income_as_tax_or_fiscal(
        tmp_path, monkeypatch, name, changes, row, label):
    from test_sedotan_kkp import _template
    from spt_desktop.sedotan_kkp import merge_sedotan
    from spt_desktop.sedotan_kkp_projection import source_layout_matches

    scope, filename = _exported_badan(tmp_path, monkeypatch, name, changes)
    source = load_workbook(scope / filename)
    try:
        sheet = source['Induk']
        assert sheet[row].value == label
        assert sheet['A6'].value == '1. NPWP' and sheet['A17'].value == (
            'Penghasilan Neto Fiskal sebelum Fasilitas Pajak')
        assert not source_layout_matches(source, 'PPh Badan', corpus.NPWP)
    finally:
        source.close()
    template, output = tmp_path / f'{name}.xlsx', tmp_path / f'{name}-merged.xlsx'
    _template(template)
    merge_sedotan(scope, template, output)
    merged = load_workbook(output)
    try:
        badan = merged['Badan']
        assert badan['D19'].value is None
        assert badan['D18'].value in (None, 2345678)
        assert badan['D18'].value != 2345000
        assert merged['Sumber']['B40'].value is None
        assert merged['Induk']['C4'].value is None
    finally:
        merged.close()


@pytest.mark.parametrize('mutation', ['error', 'formula'])
def test_v10_legacy_layout_refuses_nonliteral_mapped_caption(
        tmp_path, monkeypatch, mutation):
    from test_sedotan_kkp import _template
    from spt_desktop.sedotan_kkp import merge_sedotan
    from spt_desktop.sedotan_kkp_projection import source_layout_matches

    scope, filename = _exported_badan(
        tmp_path, monkeypatch, f'null-tax-{mutation}', {'IncomeTaxInAYear': None})
    workbook = load_workbook(scope / filename)
    try:
        workbook['Induk']['A19'] = (
            '#REF!' if mutation == 'error' else '="Penghasilan Kena Pajak"')
        workbook.save(scope / filename)
    finally:
        workbook.close()
    source = load_workbook(scope / filename)
    try:
        assert source['Induk']['A19'].data_type in ('e', 'f')
        assert not source_layout_matches(source, 'PPh Badan', corpus.NPWP)
    finally:
        source.close()
    template, output = tmp_path / f'{mutation}.xlsx', tmp_path / f'{mutation}-merged.xlsx'
    _template(template)
    merge_sedotan(scope, template, output)
    merged = load_workbook(output)
    try:
        assert merged['Badan']['D19'].value is None
        assert merged['Sumber']['B40'].value is None
        assert merged['Induk']['C4'].value is None
    finally:
        merged.close()


@pytest.mark.parametrize(('caption', 'matches'), [
    (None, True),
    ('12. PPh Terutang', True),
    (' 12.a. PPh Terutang\u00a0* ', True),
    ('PPh Terutang**', False),
    ('PPh * Terutang', False),
])
def test_legacy_kkp_binds_only_supported_tax_captions(tmp_path, caption, matches):
    from test_sedotan_kkp import _write_badan
    from spt_desktop.sedotan_kkp_projection import source_layout_matches

    _write_badan(tmp_path)
    source = load_workbook(tmp_path / 'SPT_Badan_Januari - Desember 2025_Normal.xlsx')
    try:
        source['Induk']['A19'] = caption
        assert source_layout_matches(source, 'PPh Badan', '0000000000000001') is matches
    finally:
        source.close()
