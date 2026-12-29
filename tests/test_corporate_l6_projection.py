"""Reviewed L6 (Angsuran PPh 25) projection contracts; GitHub-runner execution only.

Every displayed amount maps to one literal payload control of the pinned L6
owner, and the two subtractions that owner performs are re-checked exactly.
"""
import coretax_corporate_projection_l6 as l6_slice
import importlib

import pytest

from coretax_json import _CorporateNumber, _UnsupportedMetadata, adapt_corporate_detail
import support_json_corpus as corpus


def module():
    return importlib.import_module('coretax_corporate_projection')


def form(**overrides):
    value = {
        'IncomeAsTheBasisOfInstallment': _CorporateNumber('100000000'),
        'IncomeAsTheBasisOfInstallmentEdited': False,
        'FiscalLossCompensation': _CorporateNumber('25000000'),
        'TaxableIncome': _CorporateNumber('75000000'),
        'IncomeTaxPayable': _CorporateNumber('16500000'),
        'IncomeTaxPayableEdited': False,
        'TaxCreditWitheld': _CorporateNumber('1500000'),
        'TaxCreditWitheldEdited': False,
        'IncomeTaxSelfpaid': _CorporateNumber('15000000'),
        'FollowingFiscalYear': _CorporateNumber('1250000'),
    }
    value.update(overrides)
    return value


def project(payload=None, **overrides):
    helper = getattr(l6_slice, 'project_l6', None)
    assert callable(helper), 'Missing reviewed L6 projection'
    options = {'tax_type': 'ICT_RCIT', 'locale': 'id-ID'}
    options.update(overrides)
    return helper(form() if payload is None else payload, **options)


def module_or(name):
    return getattr(module(), name)


def observed():
    forms = corpus.observed()
    binding = {'name': 'L6', 'paths': [['FiscalYearIncomeTax']], 'grids': [],
               'responses': [], 'dependencies': [],
               'projection': {'kind': 'corporate-l6-v1',
                              'builds': {module_or('CIT_SOURCE'): module_or('BUILD_DIGESTS')[module_or('CIT_SOURCE')]},
                              'route': corpus.FRAME_URL}}
    forms.insert(1, binding)
    return forms


def payload_form(l6=None):
    """Same amounts, but wired as raw JSON number tokens for the adapter."""
    value = dict(form() if l6 is None else l6)
    for name, _ in l6_slice.L6_FIELDS:
        value[name] = corpus.Number(str(value[name]))
    return value


def primary(l6=None):
    form_value = corpus.current_form()
    form_value['FiscalYearIncomeTax'] = payload_form(l6)
    return corpus.primary(form_value)


def adapt(forms=None, payload=None, record=None):
    return adapt_corporate_detail(iter([primary() if payload is None else payload]),
                                  corpus.selected_record() if record is None else record,
                                  corpus.SCOPE, observed() if forms is None else forms)


def test_every_template_caption_comes_from_one_proven_payload_control():
    fields = getattr(l6_slice, 'L6_FIELDS', None)
    assert fields is not None, 'Missing reviewed L6 caption map'
    result = project()
    assert [field['field'] for field in result['fields']] == [name for name, _ in fields]
    assert [field['label'] for field in result['fields']] == [caption for _, caption in fields]
    assert [field['value'] for field in result['fields']] == [
        '100.000.000', '25.000.000', '75.000.000', '16.500.000',
        '1.500.000', '15.000.000', '1.250.000']
    assert [entry['path'] for entry in result['provenance'] if entry['type'] == 'number'] == [
        ['FiscalYearIncomeTax', name] for name, _ in fields]


@pytest.mark.parametrize('amount', ['1.001', '1250000.5', '1000000000000000'])
def test_rupiah_controls_never_round_fractional_or_unsafe_amounts(amount):
    # The pinned ICT_RCIT owner renders minFraction=maxFraction=0. Refuse
    # unreviewed inputs instead of silently changing the submitted amount.
    with pytest.raises(_UnsupportedMetadata) as error:
        project(form(FollowingFiscalYear=_CorporateNumber(amount)))
    assert str(error.value) == 'unsupported_corporate_l6_amount_precision'


@pytest.mark.parametrize('name', [
    'IncomeAsTheBasisOfInstallmentEdited', 'IncomeTaxPayableEdited', 'TaxCreditWitheldEdited'])
@pytest.mark.parametrize('value', [None, 'false', _CorporateNumber('0'), {}])
def test_edit_flags_have_the_reviewed_boolean_type(name, value):
    with pytest.raises(_UnsupportedMetadata) as error:
        project(form(**{name: value}))
    assert str(error.value) == 'unsupported_corporate_l6_edit_flag'


def test_all_edit_flags_keep_typed_source_provenance():
    result = project(form(IncomeAsTheBasisOfInstallmentEdited=True))
    flags = {entry['path'][-1]: entry for entry in result['provenance']
             if entry['type'] == 'boolean'}
    assert set(flags) == set(l6_slice.L6_EDIT_FLAGS)
    assert flags['IncomeAsTheBasisOfInstallmentEdited']['value'] is True
    assert flags['IncomeTaxPayableEdited']['value'] is False
    assert all(entry['path'][0] == 'FiscalYearIncomeTax' for entry in flags.values())
    assert all(entry['rule'] == 'retained-edit-flag' for entry in flags.values())


def test_different_well_formed_build_digest_does_not_grant_projection():
    forms = observed()
    forms[1]['projection']['builds'][module().CIT_SOURCE] = 'f' * 64
    result = adapt(forms)
    assert not result['eligible']
    assert result['reason'] == 'unverified_corporate_l6_binding'


def test_taxable_income_and_self_paid_tax_must_reconcile_exactly():
    with pytest.raises(_UnsupportedMetadata) as error:
        project(form(TaxableIncome=_CorporateNumber('74999999')))
    assert str(error.value) == 'unreconciled_corporate_l6_taxable_income'
    with pytest.raises(_UnsupportedMetadata) as error:
        project(form(IncomeTaxSelfpaid=_CorporateNumber('14000000')))
    assert str(error.value) == 'unreconciled_corporate_l6_self_paid_tax'


def test_loss_above_the_basis_floors_the_derived_amounts_at_zero():
    result = project(form(FiscalLossCompensation=_CorporateNumber('100000000'),
                          TaxableIncome=_CorporateNumber('0'),
                          IncomeTaxPayable=_CorporateNumber('0'),
                          TaxCreditWitheld=_CorporateNumber('0'),
                          IncomeTaxSelfpaid=_CorporateNumber('0'),
                          FollowingFiscalYear=_CorporateNumber('0')))
    assert [field['value'] for field in result['fields']][2] == '0'


@pytest.mark.parametrize('mutation,reason', [
    ({'TaxableIncome': '75000000'}, 'unsupported_corporate_l6_amount_type'),
    ({'FollowingFiscalYear': True}, 'unsupported_corporate_l6_amount_type'),
    ({'IncomeTaxPayable': _CorporateNumber('-1'),
      'IncomeTaxSelfpaid': _CorporateNumber('0')}, 'unsupported_corporate_l6_negative_amount'),
    ({'Synthetic': _CorporateNumber('0')}, 'unsupported_corporate_l6_source_shape'),
])
def test_unreviewed_l6_shapes_refuse(mutation, reason):
    with pytest.raises(_UnsupportedMetadata) as error:
        project(form(**mutation))
    assert str(error.value) == reason


def test_missing_edit_marker_refuses_the_source_shape():
    value = form()
    value.pop('IncomeTaxPayableEdited')
    with pytest.raises(_UnsupportedMetadata) as error:
        project(value)
    assert str(error.value) == 'unsupported_corporate_l6_source_shape'


def test_absent_l6_root_refuses_the_capture():
    forms = observed()
    form_value = corpus.current_form()
    result = adapt_corporate_detail(iter([corpus.primary(form_value)]), corpus.selected_record(),
                                    corpus.SCOPE, forms)
    assert not result['eligible']
    assert result['reason'] == 'missing_observed_corporate_source_path'


@pytest.mark.parametrize('projection', [
    {'kind': 'corporate-l6-v0'},
    {'kind': 'corporate-l6-v1', 'builds': {}, 'route': corpus.FRAME_URL},
    {'kind': 'corporate-l6-v1', 'builds': {module_or('CIT_SOURCE'): 'APPROVED'}, 'route': corpus.FRAME_URL},
    {'kind': 'corporate-l6-v1', 'builds': {module_or('CIT_SOURCE'): 'a' * 64},
     'route': corpus.FRAME_URL, 'timezone': 'Asia/Jakarta'},
])
def test_projection_proof_must_match_the_reviewed_shape(projection):
    forms = observed()
    binding, = [item for item in forms if item['name'] == 'L6']
    binding['projection'] = projection
    result = adapt(forms)
    assert not result['eligible']
    assert result['reason'] == 'unverified_corporate_l6_binding'


def test_route_or_lifecycle_contradiction_refuses_the_projection():
    forms = observed()
    binding, = [item for item in forms if item['name'] == 'L6']
    binding['projection'] = {**binding['projection'], 'route': corpus.FRAME_URL + '/changed'}
    result = adapt(forms)
    assert not result['eligible'] and result['reason'] == 'unverified_corporate_l6_binding'
    forms = observed()
    # Drop the Induk projection so this isolates the L6 lifecycle gate.
    forms[0].pop('projection')
    record = corpus.selected_record()
    record['meta']['Model SPT'] = 'Amendment 002'
    result = adapt(forms, record=record)
    assert not result['eligible']
    assert result['reason'] == 'unverified_corporate_l6_submitted_lifecycle'


def test_projected_l6_section_replaces_the_dump_and_reports_complete():
    forms = observed()
    result = adapt(forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    section, = [item for item in result['sections'] if item['name'] == 'L6']
    assert section['tables'] == []
    assert [field['field'] for field in section['fields']] == [name for name, _ in l6_slice.L6_FIELDS]
    projected, = [item for item in result['provenance']['projections'] if item['form'] == 'L6']
    assert projected['kind'] == 'corporate-l6-v1'
    assert len(projected['values']) == len(l6_slice.L6_FIELDS) + len(l6_slice.L6_EDIT_FLAGS)
    assert {tuple(entry['path']) for entry in projected['values']} == {
        ('FiscalYearIncomeTax', key) for key in form()}


def test_l6_projection_does_not_mutate_source_bindings_or_payload():
    from copy import deepcopy
    forms = observed()
    before = deepcopy(forms)
    payload = primary()
    raw = payload['body']
    adapt(forms, payload=payload)
    assert forms == before and payload['body'] == raw


def test_projected_l6_binds_every_template_amount_cell(tmp_path):
    from openpyxl import load_workbook
    import coretax_exporter as exporter
    from support_templates import section, source_run
    fields = project()['fields']
    run = source_run('PPh Badan', [section('L6', fields=fields)])
    run['year'] = 2025
    run['records'][0]['meta']['Masa Pajak'] = 'Januari - Desember 2025'
    run['records'][0]['capture_complete'] = True
    reports = []
    paths = exporter.export_split_workbooks(run, tmp_path, mapping_reports=reports)
    name, = [item for item in paths if item != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        sheet = book['L6']
        assert [sheet.cell(row, 2).value for row in range(2, 9)] == [
            100_000_000, 25_000_000, 75_000_000, 16_500_000, 1_500_000, 15_000_000, 1_250_000]
        assert all(sheet.cell(row, 2).data_type == 'n' for row in range(2, 9))
        assert reports[0]['complete'] is True
        assert reports[0]['unmapped_fields'] == reports[0]['unmapped_tables'] == 0
    finally:
        book.close()


@pytest.mark.parametrize('defect', [
    'missing-field', 'duplicate-field', 'empty-value', 'changed-value',
    'missing-evidence', 'duplicate-evidence', 'missing-edit-flag', 'wrong-source-path',
    'wrong-destination', 'wrong-sequence', 'all-wrong-sequences', 'wrong-type', 'unknown-kind',
    'missing-report', 'duplicate-report', 'duplicate-section', 'unexpected-table',
])
def test_l6_field_contract_refuses_incomplete_projection_even_with_section_ledger(defect):
    from coretax_browser import _reviewed_corporate_field_contracts_complete
    result = adapt()
    assert result['eligible'] and result['coverage']['complete']
    assert _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)
    section = next(s for s in result['sections'] if s['name'] == 'L6')
    ledger = result['provenance']['projections']
    report = next(p for p in ledger if p['form'] == 'L6')
    fields, values = section['fields'], report['values']
    if defect == 'missing-field':
        fields.pop()
    elif defect == 'duplicate-field':
        fields[-1] = fields[0].copy()
    elif defect == 'empty-value':
        fields[-1]['value'] = ''
    elif defect == 'changed-value':
        fields[-1]['value'] = '0'
    elif defect == 'missing-evidence':
        values.pop(0)
    elif defect == 'duplicate-evidence':
        values[-1] = values[0].copy()
    elif defect == 'missing-edit-flag':
        values.pop()
    elif defect == 'wrong-source-path':
        values[0]['path'] = ['FiscalYearIncomeTax', 'Synthetic']
    elif defect == 'wrong-destination':
        values[0]['destination'] = {'form': 'L6', 'field': 'Synthetic'}
    elif defect == 'wrong-sequence':
        values[-1]['response_sequence'] += 1
    elif defect == 'all-wrong-sequences':
        for entry in values:
            entry['response_sequence'] += 1
    elif defect == 'wrong-type':
        values[0]['type'] = 'string'
    elif defect == 'unknown-kind':
        report['kind'] = 'corporate-l6-unknown'
    elif defect == 'missing-report':
        ledger.remove(report)
    elif defect == 'duplicate-report':
        ledger.append(report.copy())
    elif defect == 'duplicate-section':
        result['sections'].append(section.copy())
    elif defect == 'unexpected-table':
        section['tables'].append({'rows': []})
    assert not _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)


def test_l6_field_contract_uses_selected_primary_not_first_sequence_or_ledger():
    from coretax_browser import _reviewed_corporate_field_contracts_complete
    # Identical primary snapshots can repeat. Preserve the actual adapter
    # selection even when the iterator order is not sequence order.
    root = corpus.current_form()
    root['FiscalYearIncomeTax'] = payload_form()
    later = corpus.primary(root, sequence=7)
    earlier = corpus.primary(root, sequence=3)
    lookup = corpus.packet({'IsSuccessful': False, 'ErrorCode': 0, 'Payload': None},
                           1, endpoint=corpus.ORIGIN + '/returnsheet/api/prefillreturnsheet/getinfotin',
                           request={'synthetic_lookup': True}, status=400)
    result = adapt_corporate_detail(iter([lookup, later, earlier]), corpus.selected_record(),
                                    corpus.SCOPE, observed())
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert result['provenance']['primary_sequence'] == 7
    assert _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L6')
    assert all(e['response_sequence'] == 7 for e in report['values'])
    for wrong_sequence in (1, 3):
        for entry in report['values']:
            entry['response_sequence'] = wrong_sequence
        assert not _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)


@pytest.mark.parametrize('sequence', [None, 0, -1, True, '1', 2])
def test_l6_field_contract_requires_verified_primary_sequence(sequence):
    from coretax_browser import _reviewed_corporate_field_contracts_complete
    result = adapt()
    assert _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)
    if sequence is None:
        result['provenance'].pop('primary_sequence')
    else:
        result['provenance']['primary_sequence'] = sequence
    assert not _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)


@pytest.mark.parametrize('absent', [False, True])
def test_l6_field_contract_preserves_reviewed_null_or_absent_compensation(absent):
    from coretax_browser import _reviewed_corporate_field_contracts_complete
    value = payload_form()
    value['TaxableIncome'] = corpus.Number('100000000')
    if absent:
        value.pop('FiscalLossCompensation')
    else:
        value['FiscalLossCompensation'] = None
    root = corpus.current_form()
    root['FiscalYearIncomeTax'] = value
    result = adapt(payload=corpus.primary(root))
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)
    section = next(s for s in result['sections'] if s['name'] == 'L6')
    assert section['fields'][1]['value'] == '0'
    report, = [p for p in result['provenance']['projections'] if p['form'] == 'L6']
    entry, = [e for e in report['values'] if e['path'] == ['FiscalYearIncomeTax', 'FiscalLossCompensation']]
    assert entry['type'] == ('missing' if absent else 'null') and entry['value'] is None
    entry['value'] = '0'
    assert not _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=result)


def test_l6_field_contract_does_not_require_disabled_or_unobserved_form():
    from coretax_browser import _reviewed_corporate_field_contracts_complete
    for forms in ([], [{'name': 'Induk'}], [{'name': 'L6', 'disabled': True}]):
        assert _reviewed_corporate_field_contracts_complete(forms=forms, decoded={})


@pytest.mark.parametrize('defect', [
    'null-decoded', 'null-sections', 'malformed-sections', 'null-provenance',
    'malformed-provenance', 'null-projections', 'malformed-projections',
])
def test_l6_field_contract_refuses_malformed_decoded_containers(defect):
    from coretax_browser import _reviewed_corporate_field_contracts_complete
    decoded = adapt()
    assert _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=decoded)
    if defect == 'null-decoded':
        decoded = None
    elif defect == 'null-sections':
        decoded['sections'] = None
    elif defect == 'malformed-sections':
        decoded['sections'] = 1
    elif defect == 'null-provenance':
        decoded['provenance'] = None
    elif defect == 'malformed-provenance':
        decoded['provenance'] = []
    elif defect == 'null-projections':
        decoded['provenance']['projections'] = None
    elif defect == 'malformed-projections':
        decoded['provenance']['projections'] = 1
    assert not _reviewed_corporate_field_contracts_complete(forms=observed(), decoded=decoded)


@pytest.mark.parametrize('mode,used', [('json-first', 'dom'), ('json-only', 'none')])
@pytest.mark.parametrize('defect', [
    'missing-field', 'all-wrong-sequences', 'null-sections', 'malformed-sections',
    'null-provenance', 'malformed-provenance', 'null-projections', 'malformed-projections',
    'malformed-events', 'malformed-section-entry', 'malformed-table-container',
    'malformed-field-container', 'malformed-ledger-entry',
])
def test_l6_field_contract_refusal_preserves_whole_record_source_dispatch(monkeypatch, mode, used, defect):
    browser = importlib.import_module('coretax_browser')
    coretax_json = importlib.import_module('coretax_json')

    decoded = adapt()
    assert decoded['eligible'] and decoded['coverage']['complete']
    section = next(s for s in decoded['sections'] if s['name'] == 'L6')
    if defect == 'missing-field':
        section['fields'].pop()
        assert browser._corporate_contract_complete(forms=observed(), decoded=decoded)
    elif defect == 'all-wrong-sequences':
        report = next(p for p in decoded['provenance']['projections'] if p['form'] == 'L6')
        for entry in report['values']:
            entry['response_sequence'] += 1
        assert browser._corporate_contract_complete(forms=observed(), decoded=decoded)
    elif defect == 'null-sections':
        decoded['sections'] = None
    elif defect == 'malformed-sections':
        decoded['sections'] = 1
    elif defect == 'null-provenance':
        decoded['provenance'] = None
    elif defect == 'malformed-provenance':
        decoded['provenance'] = 1
    elif defect == 'null-projections':
        decoded['provenance']['projections'] = None
    elif defect == 'malformed-projections':
        decoded['provenance']['projections'] = 1
    elif defect == 'malformed-events':
        decoded['provenance']['events'] = 1
    elif defect == 'malformed-section-entry':
        decoded['sections'].append(1)
    elif defect == 'malformed-table-container':
        section['tables'] = 1
    elif defect == 'malformed-field-container':
        section['fields'] = 1
    elif defect == 'malformed-ledger-entry':
        decoded['provenance']['projections'].append(1)
    if defect not in ('missing-field', 'all-wrong-sequences'):
        # Shape refusals must precede both old projection consumers, even if
        # a malformed item would have been ignored rather than raised on.
        def unexpected_gate(*args, **kwargs):
            pytest.fail('Malformed projection reached an earlier gate')

        monkeypatch.setattr(coretax_json, 'has_audit_dump_tables', unexpected_gate)
        monkeypatch.setattr(browser, '_corporate_contract_complete', unexpected_gate)

    record = corpus.selected_record()
    held_url = corpus.held_detail_url(record)
    page = corpus.HeldDetailPage(held_url)

    class Capture:
        def request_observations(self):
            return []

        def drain(self, **kwargs):
            return {'complete': True, 'reasons': [], 'detail_url': held_url}

        def iter_bodies(self, **kwargs):
            return iter(())

    dom_calls = []
    sentinel = {'name': 'DOM SENTINEL'}

    def dom(*args, **kwargs):
        dom_calls.append(True)
        return {'sections': [sentinel], 'capture_complete': True,
                'attachments': [], 'errors': []}

    def unexpected_financial(*args, **kwargs):
        pytest.fail('Incomplete native projection reached native publication')

    monkeypatch.setattr(browser, 'observe_corporate_forms', lambda *args, **kwargs: observed())
    monkeypatch.setattr(coretax_json, 'adapt_corporate_detail', lambda *args, **kwargs: decoded)
    monkeypatch.setattr(browser, 'capture_detail', dom)
    monkeypatch.setattr(browser, 'capture_financial_detail', unexpected_financial)
    events = []
    monkeypatch.setattr(browser.diagnostics, 'record', lambda event, **kwargs: events.append((event, kwargs)))
    result = browser._hybrid_detail(page, record, corpus.SCOPE,
                                    None, Capture(), 1, None, detail_source=mode)
    audit = result['detail_source']
    assert audit['used'] == used
    assert audit['coverage']['complete'] is True and audit['projection']['complete'] is False
    assert any(event == 'detail.source' and data.get('source_reason') == 'projection_incomplete'
               for event, data in events)
    assert dom_calls == ([True] if mode == 'json-first' else [])
    assert result['sections'] == ([sentinel] if mode == 'json-first' else [])
    assert result['capture_complete'] is (mode == 'json-first')
