"""F18 original submitted lifecycle, hidden replacement, and exact signed amounts."""
from copy import deepcopy

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection as projection
import coretax_corporate_projection_induk as induk_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_induk_fiscal import inputs as fiscal_inputs, value
from test_corporate_induk_dependent import decode
from test_corporate_l7_native import selected


REPLACEMENT = 'Ganti SPT sebelumnya'
F18A = '18.a. PPh yang kurang atau lebih bayar pada SPT yang dibetulkan / Ganti SPT sebelumnya'
F18B = '18.b. PPh yang kurang atau lebih bayar karena pembetulan'
NAMES = ['ReplacementPrevious', 'UnderpaymentIncomeInAmended', 'UnderpaymentIncomeDueAmended']


def original(model='AMENDMENT', *, current=-2000, previous=-1000, due=-1000,
             replacement=False, show=False, **changes):
    raw = value(**{
        'Status': model, 'UnderpaymentIncomeTax': current,
        'UnderpaymentIncomeInAmended': previous,
        'UnderpaymentIncomeDueAmended': due, 'ReplacementPrevious': replacement,
        **changes})
    raw['Payload'].update(ReturnSheetModel=model, IsShowReplacementPrevious=show)
    return raw


def inputs(monkeypatch, raw=None):
    raw = original() if raw is None else raw
    packets, record, forms = fiscal_inputs(monkeypatch, raw)
    if raw['Payload']['ReturnSheetModel'] == 'AMENDMENT':
        record = selected('Amendment 001')
    forms[0]['projection']['kind'] = projection.INDUK_AMENDMENT_KIND
    forms[0]['projection']['controls'].extend(projection.INDUK_AMENDMENT_CONTROLS)
    return packets, record, forms


def mapped(section):
    return {f['label']: f['value'] for f in section['fields']
            if f['label'] in (REPLACEMENT, F18A, F18B)}


@pytest.mark.parametrize(('current', 'previous', 'due', 'a', 'b'), [
    (1000, 1000, 0, '1.000', '0'), (-2000, -1000, -1000, '-1.000', '-1.000'),
    (1000, -2000, 3000, '-2.000', '3.000'), (-1000, 2000, -3000, '2.000', '-3.000'),
    (0, 0, 0, '0', '0'), (corpus.Number('0.0'), corpus.Number('0.0'), corpus.Number('0.0'), '0', '0'),
])
def test_amendment_retains_original_signed_amounts(monkeypatch, current, previous, due, a, b):
    packets, record, forms = inputs(monkeypatch, original(current=current, previous=previous, due=due))
    _, section, report = decode(packets, record, forms)
    assert mapped(section) == {REPLACEMENT: '', F18A: a, F18B: b}
    assert report['amendment_sources'] == NAMES
    assert not section['projection_complete']
    replacement, = [e for e in report['values'] if e.get('rule') == 'submitted-hidden-replacement'
                    and e['path'] == ['MainFormData', 'ReplacementPrevious']]
    assert replacement['type'] == 'boolean' and replacement['value'] is False
    flag, = [e for e in report['values'] if e.get('rule') == 'submitted-hidden-replacement'
             and e['path'] == ['IsShowReplacementPrevious']]
    assert flag['container'] == ['Payload'] and flag['value'] is False
    balance, = [e for e in report['values'] if e.get('rule') == 'submitted-amendment-fixed-point'
                and e['path'] == ['MainFormData', 'UnderpaymentIncomeDueAmended']]
    assert balance['type'] == 'number' and balance['value'] == str(due)


@pytest.mark.parametrize('legacy_inactive', [False, True])
def test_normal_zero_previous_null_balance_no_duplicate(monkeypatch, legacy_inactive):
    changes = (dict(IsIncomeSubject=0, IsIncomeExcluded=0, IsIncomeTaxDeduction=0,
                    TotalIncomeSubject=0, TotalIncomeExcluded=0, TotalIncomeTaxDeduction=0)
               if legacy_inactive else {})
    packets, record, forms = inputs(monkeypatch,
        original('NORMAL', previous=0, due=None, **changes))
    _, section, report = decode(packets, record, forms)
    assert mapped(section) == {REPLACEMENT: '', F18A: '0', F18B: ''}
    assert sum(f['label'] == F18B for f in section['fields']) == 1
    assert report['inactive_profile'] is legacy_inactive
    assert report['amendment_sources'] == (NAMES[:2] if legacy_inactive else NAMES)


@pytest.mark.parametrize(('changes', 'expected'), [
    ({'replacement': True}, {F18A: '-1.000', F18B: '-1.000'}),
    ({'show': True}, {F18A: '-1.000', F18B: '-1.000'}),
    ({'replacement': 'false'}, {F18A: '-1.000', F18B: '-1.000'}),
    ({'show': None}, {F18A: '-1.000', F18B: '-1.000'}),
    ({'previous': None}, {REPLACEMENT: ''}),
    ({'previous': '-1000'}, {REPLACEMENT: ''}),
    ({'previous': corpus.Number('-0.0')}, {REPLACEMENT: ''}),
    ({'previous': corpus.Number('0.5')}, {REPLACEMENT: ''}),
    ({'due': 1}, {REPLACEMENT: '', F18A: '-1.000'}),
    ({'due': None}, {REPLACEMENT: '', F18A: '-1.000'}),
    ({'due': False}, {REPLACEMENT: '', F18A: '-1.000'}),
    ({'due': '-1000'}, {REPLACEMENT: '', F18A: '-1.000'}),
])
def test_unsupported_representation_remains_unresolved(monkeypatch, changes, expected):
    packets, record, forms = inputs(monkeypatch, original(**changes))
    _, section, _ = decode(packets, record, forms)
    assert mapped(section) == expected


@pytest.mark.parametrize('defect', ['missing-show', 'missing-replacement', 'missing-prior', 'missing-balance',
                                    'nonzero-normal-prior', 'numeric-normal-balance', 'old-return', 'overflow'])
def test_lifecycle_seam_refuses_unproved_slot(defect):
    raw = original('NORMAL', previous=0, due=None)
    payload = adapter._corporate_json(corpus.wire(raw['Payload']))
    main = adapter._corporate_json(payload['CurrentFormData'])['MainFormData']
    expected = set(NAMES)
    if defect == 'missing-show':
        payload.pop('IsShowReplacementPrevious')
        expected.remove(NAMES[0])
    elif defect == 'missing-replacement':
        main.pop('ReplacementPrevious')
        expected.remove(NAMES[0])
    elif defect == 'missing-prior':
        main.pop('UnderpaymentIncomeInAmended')
        expected = {NAMES[0]}
    elif defect == 'missing-balance':
        main.pop('UnderpaymentIncomeDueAmended')
        expected.remove(NAMES[2])
    elif defect == 'nonzero-normal-prior':
        main['UnderpaymentIncomeInAmended'] = adapter._CorporateNumber('1')
        expected = {NAMES[0]}
    elif defect == 'numeric-normal-balance':
        main['UnderpaymentIncomeDueAmended'] = adapter._CorporateNumber('0')
        expected.remove(NAMES[2])
    elif defect == 'old-return':
        payload['PreviousFormData'] = '{}'
        expected = set()
    else:
        main.update(Status='AMENDMENT', UnderpaymentIncomeTax=adapter._CorporateNumber('999999999999999'),
                    UnderpaymentIncomeInAmended=adapter._CorporateNumber('-999999999999999'),
                    UnderpaymentIncomeDueAmended=adapter._CorporateNumber('1999999999999998'))
        payload['ReturnSheetModel'] = 'AMENDMENT'
        expected.remove(NAMES[2])
    assert set(induk_slice._induk_amendment_operands(main, payload, inactive=False)) == expected


def test_v6_replay_unchanged_and_saved_amendment_workbook(tmp_path, monkeypatch):
    packets, record, forms = inputs(monkeypatch)
    _, section, report = decode(packets, record, forms)
    legacy = deepcopy(forms)
    legacy[0]['projection']['kind'] = projection.INDUK_FISCAL_KIND
    legacy[0]['projection']['controls'] = legacy[0]['projection']['controls'][:-3]
    _, old_section, old_report = decode(packets, record, legacy)
    assert old_section['fields'] == section['fields'][:-3]
    assert old_section['tables'] == section['tables']
    assert old_report['values'] == report['values'][:len(old_report['values'])]
    assert 'amendment_sources' not in old_report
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
        assert REPLACEMENT not in rows  # Hidden, not a fabricated No.
        assert rows[F18A[6:]].value == -1000
        assert rows[F18B[6:]].value == -1000
        assert rows[F18A[6:]].data_type == rows[F18B[6:]].data_type == 'n'
        assert rows['PPh Terutang'].value == 123456
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'Induk']
    assert not mapping['complete'] and mapping['derived_reason'] == 'unprojected_induk_captions'


@pytest.mark.parametrize('defect', ['choice', 'previous', 'balance', 'receipt', 'type', 'path', 'sequence'])
def test_original_contract_rejects_amendment_mutations(monkeypatch, defect):
    packets, record, forms = inputs(monkeypatch)
    result, section, report = decode(packets, record, forms)
    if defect in ('choice', 'previous', 'balance'):
        section['fields'][-3 + ('choice', 'previous', 'balance').index(defect)]['value'] = '7'
    elif defect == 'receipt':
        report['amendment_sources'].pop()
    else:
        operand = next(e for e in report['values'] if e.get('rule') == 'submitted-hidden-replacement'
                       and e.get('path') == ['MainFormData', 'ReplacementPrevious'])
        assert operand['type'] == 'boolean' and operand['value'] is False
        if defect == 'type':
            operand['type'] = 'string'
        elif defect == 'path':
            operand['path'][-1] = 'Unknown'
        else:
            operand['response_sequence'] = 2
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
