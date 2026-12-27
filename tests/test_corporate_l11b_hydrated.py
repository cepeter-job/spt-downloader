import coretax_corporate_projection_l11b as l11b_slice
from conftest import pin_override
"""Bounded submitted L11-B View, not the edit-dialog monthly mean (Actions only)."""
from copy import deepcopy
from fractions import Fraction

import pytest
import coretax_browser as driver

from coretax_json import _CorporateNumber as Number, _UnsupportedMetadata, has_audit_dump_tables
import support_json_corpus as corpus
from test_corporate_l11b_projection import (module, form, primary, observed, adapt as legacy_adapt,
                                           route, selected)


DEBT_HEADERS = ['PEMBERI PINJAMAN / ' + label for label in ('Nomor Identitas', 'Nama', 'Hubungan')] + [
    'SALDO UTANG TIAP AKHIR BULAN (Rp) / ' + label for label in
    [*[f'Bulan - {month}' for month in range(1, 13)], 'RATA-RATA']]
EQUITY_HEADERS = ['RINCIAN MODAL'] + ['SALDO MODAL TIAP AKHIR BULAN (Rp) / ' + label for label in
    [*[f'Bulan - {month}' for month in range(1, 13)], 'RATA-RATA']]


def selected_hydrated():
    record = selected()
    # This source owner is mandatory for the manifest's existing SPA lifetime.
    # The restricted-v1 fixtures intentionally do not require that capability.
    record['source_fields']['ReturnSheetTypeCode'] = 'ICT_RCITR'
    return record


def adapt(forms=None, packet=None):
    return legacy_adapt(forms=forms, packet=packet, record=selected_hydrated())


def populated(**overrides):
    # Stored Average deliberately differs from BOTH sum/12 and populated mean.
    debt = {'IdentityNumber': '0007', 'Name': 'SYNTHETIC CREDITOR', 'Relationship': 'Independent',
            **{f'DebtMonth{month}': Number(str(month)) for month in range(1, 13)},
            'Average': Number('1000')}
    equity = {'TypeOfEquity': 'SYNTHETIC CAPITAL',
              **{f'EquityMonth{month}': Number(str(month * 2)) for month in range(1, 13)},
              'Average': Number('400')}
    return form(**{'BorrowingCostExpense': Number('400000'), 'DebtBalanceAverage': [debt, deepcopy(debt)],
        'EquityBalanceAverage': [equity, deepcopy(equity)],
        # These DTO controls are overwritten; they are NOT the View footer.
        'TotalDebtBalanceAverage': None, 'TotalEquityBalanceAverage': None,
        'DebtToEquityRatio': None, 'Ebitda': Number('7'), 'Ebitda25': Number('312500'), **overrides})


def tables(part_ii=True):
    labels = ([('rsh-citr-l11b-form-grid1', DEBT_HEADERS, [[3] + [1] * 13]),
               ('rsh-citr-l11b-form-grid2', EQUITY_HEADERS, [[1] * 14])] if part_ii else [])
    labels.append(('rsh-citr-l11b-form-grid3', l11b_slice.L11B_COST_HEADERS, [[1] * 5]))
    groups = ([['II. PERBANDINGAN ANTARA UTANG DAN MODAL (DEBT TO EQUITY RATIO)', group]
        for group in ('A. PENGHITUNGAN RATA-RATA SALDO UTANG', 'B. PENGHITUNGAN SALDO RATA-RATA MODAL')]
        if part_ii else []) + [['III. PENGHITUNGAN BIAYA PINJAMAN']]
    return [{'component': component, 'headers': list(headers), 'footer_spans': spans,
             'source_structure': {'form': 'L11-B', 'component': component, 'groups': group}}
            for (component, headers, spans), group in zip(labels, groups)]


def bindings(part_ii=True):
    forms = observed()
    forms[-1]['projection'] = {'kind': 'corporate-l11b-hydrated-v2',
        'builds': dict(module().L11C_BUILD_DIGESTS), 'route': route(),
        'part_ii': part_ii, 'tables': tables(part_ii)}
    return forms


def packet(value=None):
    result = primary(populated() if value is None else value)
    result['context']['component_lifetime'] = {
        'attempt': corpus.ATTEMPT, 'kind': 'corporate-submitted-spa-v1',
        'record_id': corpus.RECORD_ID, 'source_url': corpus.LIST_URL, 'detail_url': route(),
        'transition_count': 1, 'same_document': True, 'source_owner': True, 'detail_owner': True}
    return result


def project(value=None, part_ii=True):
    helper = getattr(l11b_slice, 'project_l11b_hydrated', None)
    assert callable(helper), 'Missing submitted hydrated L11-B projection'
    return helper(populated() if value is None else value, tax_type='ICT_RCIT',
                  locale='id-ID', part_ii=part_ii)


def test_view_projects_hydrated_ebitda_and_actual_saved_row_averages():
    result = project()
    assert [field['value'] for field in result['fields']] == [
        '1.000.000', '200.000', '50.000', '400.000', '1.250.000', '312.500']
    debt, equity, cost = result['tables']
    assert debt['headers'] == DEBT_HEADERS and equity['headers'] == EQUITY_HEADERS
    assert debt['rows'][:2] == [['0007', 'SYNTHETIC CREDITOR', 'Independent',
        *map(str, range(1, 13)), '1.000']] * 2
    assert debt['footer'] == [['JUMLAH', *map(str, range(2, 25, 2)), '2.000']]
    assert len(debt['footer'][0]) == len(debt['footer_spans'][0]) == 14
    assert sum(debt['footer_spans'][0]) == len(debt['headers']) == 16
    assert equity['footer'] == [['JUMLAH', *map(str, range(4, 49, 4)), '800']]
    assert result['der_operands'] == [2000, 800]
    assert Fraction(*result['der_operands']) == Fraction(5, 2)
    assert cost['body_row_count'] == 1
    ebitda = [e for e in result['provenance'] if e['rule'] == 'submitted-disable-ebitda-operand']
    assert {tuple(e['path']) for e in ebitda} == {('L11BFormData', name) for name in (
        'CommercialNettIncome', 'DepreciationAndAmortizationExpenses', 'IncomeTaxExpense')}
    assert any(e['path'] == ['L11BFormData', 'DebtBalanceAverage', 1, 'Average']
               and e['rule'] == 'view-model-ordered-sum-operand' for e in result['provenance'])


def test_conditional_hidden_profile_never_fabricates_empty_monthly_tables():
    result = project(populated(BorrowingCostExpense=Number('1')), part_ii=False)
    assert [t['name'] for t in result['tables']] == ['L11-B/costs']
    assert result['der_operands'] is None
    assert [f['value'] for f in result['fields']][-2:] == ['1.250.000', '312.500']
    hidden = [e for e in result['provenance'] if e['path'][1] in ('DebtBalanceAverage', 'EquityBalanceAverage')]
    assert hidden and all(e['rule'] == 'unused-hidden-view-model' and 'destination' not in e for e in hidden)


@pytest.mark.parametrize('shown,cost', [(True, '1'), (False, '400000')])
def test_conditional_observation_must_match_source_predicate(shown, cost):
    with pytest.raises(_UnsupportedMetadata, match='unverified_corporate_l11b_conditional'):
        project(populated(BorrowingCostExpense=Number(cost)), part_ii=shown)


@pytest.mark.parametrize('value', [None, []])
def test_empty_monthly_getters_preserve_original_null_vs_array(value):
    result = project(populated(DebtBalanceAverage=value, EquityBalanceAverage=value))
    assert result['der_operands'] == [0, 0]
    assert result['tables'][0]['footer'] == [['JUMLAH', *(['0'] * 13)]]
    evidence = [e for e in result['provenance'] if e['rule'] == 'empty-view-model-total']
    assert len(evidence) == 26
    assert all(e['type'] == ('null' if value is None else 'array') and e['value'] == value for e in evidence)


@pytest.mark.parametrize('key,value,reason', [
    ('Average', Number('0.3333333333333333'), 'average_precision'),
    ('Average', None, 'amount_type'), ('DebtMonth1', None, 'amount_type'),
    ('DebtMonth1', '', 'amount_type'), ('Average', True, 'amount_type'),
    ('Average', '1000', 'amount_type'), ('DebtMonth1', Number('-0'), 'signed_zero'),
    # The shared decimal validator refuses >binary64-safe before L11-B's bound.
    ('DebtMonth1', Number('9007199254740992'), 'amount_type'),
])
def test_monthly_precision_and_null_are_not_editor_mean_permission(key, value, reason):
    source = populated()
    source['DebtBalanceAverage'][0][key] = value
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l11b_' + reason):
        project(source)


def test_sum_and_ebitda_intermediates_are_checked_before_final_cancellation():
    source = populated()
    for row in source['DebtBalanceAverage']:
        row['Average'] = Number('999999999999999')
    with pytest.raises(_UnsupportedMetadata, match='unsafe_corporate_l11b_ordered_total'):
        project(source)
    source = populated(CommercialNettIncome=Number('999999999999999'),
                       DepreciationAndAmortizationExpenses=Number('1'), IncomeTaxExpense=Number('-1'))
    with pytest.raises(_UnsupportedMetadata, match='unsafe_corporate_l11b_ordered_total'):
        project(source)


@pytest.mark.parametrize('change', [
    {'Ebitda25': Number('1')}, {'IncomeTaxExpense': Number('1.5')},
    {'IsEbitdaManuallyEdited': False},
])
def test_unproved_callback_profiles_remain_unsupported(change):
    with pytest.raises(_UnsupportedMetadata):
        project(populated(**change))


def test_hydrated_borrowing_cost_total_alias_is_optional_and_null_only():
    """The hydrated path shares the gate: an omitted key and an explicit null
    project identical fields and tables."""
    omitted = populated()
    omitted.pop('TotalBorrowingCosts', None)
    nulled = populated(TotalBorrowingCosts=None)
    a, b = project(omitted), project(nulled)
    assert a['fields'] == b['fields'] and a['tables'] == b['tables']


@pytest.mark.parametrize('value', [
    Number('0'), Number('80'), False, True, '', '80', [], {}, [0], {'Total': 0},
])
def test_hydrated_non_null_borrowing_cost_total_alias_refuses(value):
    with pytest.raises(_UnsupportedMetadata, match='^unsupported_corporate_l11b_source_shape$'):
        project(populated(TotalBorrowingCosts=value))


def test_der_does_not_round_an_unsupported_ratio_into_a_supported_operand():
    source = populated()
    for row in source['EquityBalanceAverage']:
        row['Average'] = Number('600')
    result = project(source)  # 2000/1200 repeats; never round an operand or ratio.
    assert result['der_operands'] == [2000, 1200]
    assert result['der_exact'] is False


def test_hydrated_adapter_retains_original_overwritten_controls_and_custody():
    forms, source = bindings(), packet()
    before = deepcopy((forms, source))
    result = adapt(forms=forms, packet=source)
    assert result['eligible'], result['reason']
    assert (forms, source) == before
    section = next(s for s in result['sections'] if s['name'] == 'L11-B')
    assert len(section['fields']) == 6 and len(section['tables']) == 4
    assert section['projection_complete'] is False
    assert section['projection_reason'] == 'unprojected_l11b_header_question'
    projected = next(p for p in result['provenance']['projections'] if p['form'] == 'L11-B')
    assert all(e['response_sequence'] == 1 and e['container'] == (
        ['Payload'] if e['rule'] == 'submitted-hydration-predicate' else ['Payload', 'CurrentFormData'])
        for e in projected['values'])
    assert any(e['path'] == ['PreviousFormData'] and e['type'] == 'null' and e['value'] is None
               for e in projected['values'])
    assert any(e['path'] == ['L11BFormData', 'Ebitda'] and e['value'] == '7'
               and e['rule'] == 'unused-saved-control' for e in projected['values'])


@pytest.mark.parametrize('selector_rows', [(0,), (1,), (0, 1)],
                         ids=['first-row', 'second-row', 'multiple-rows'])
def test_hydrated_visible_debt_retains_the_explicit_null_identity_selector(selector_rows):
    value = populated()
    for row_index in selector_rows:
        value['DebtBalanceAverage'][row_index]['IsTinOrNik'] = None
    forms, source = bindings(), packet(value)
    before = deepcopy((forms, source))

    result = adapt(forms=forms, packet=source)

    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert (forms, source) == before
    section = next(s for s in result['sections'] if s['name'] == 'L11-B')
    selector_paths = [f'/L11BFormData/DebtBalanceAverage/{i}/IsTinOrNik' for i in selector_rows]
    assert [row for row in section['tables'][0]['rows'] if row[0].endswith('/IsTinOrNik')] == [
        [path, 'null', None] for path in selector_paths]
    assert not has_audit_dump_tables(result['sections'], provenance=result['provenance'])
    debt = next(t for t in section['tables'] if t['name'] == 'L11-B/debt')
    assert debt['headers'] == DEBT_HEADERS
    assert debt['rows'][:2] == [['0007', 'SYNTHETIC CREDITOR', 'Independent',
        *map(str, range(1, 13)), '1.000']] * 2
    assert section['projection_reason'] == 'unprojected_l11b_header_question'
    projected = next(p for p in result['provenance']['projections'] if p['form'] == 'L11-B')
    entries = [e for e in projected['values'] if e['path'][-1] == 'IsTinOrNik']
    assert [entry['path'] for entry in entries] == [
        ['L11BFormData', 'DebtBalanceAverage', i, 'IsTinOrNik'] for i in selector_rows]
    for entry in entries:
        assert entry['type'] == 'null' and entry['value'] is None
        assert entry['rule'] == 'retained-null-identity-selector'
        assert entry['response_sequence'] == 1 and entry['container'] == ['Payload', 'CurrentFormData']
        assert 'destination' not in entry


@pytest.mark.parametrize('defect', ['lifetime', 'wrong-pin', 'missing-pin', 'header', 'footer', 'component',
                                   'part-ii', 'previous', 'induk-order'])
def test_hydrated_binding_rejects_missing_or_contradictory_proof(defect):
    forms, source = bindings(), packet()
    proof = forms[-1]['projection']
    if defect == 'lifetime': source['context'].pop('component_lifetime')
    elif defect == 'wrong-pin': proof['builds'][module().VENDOR_SOURCE] = 'a' * 64
    elif defect == 'missing-pin': proof['builds'].pop(module().VENDOR_SOURCE)
    elif defect == 'header': proof['tables'][0]['headers'][0] += ' FOREIGN'
    elif defect == 'footer': proof['tables'][1]['footer_spans'] = [[14]]
    elif defect == 'component': proof['tables'][0]['component'] = 'foreign-grid'
    elif defect == 'part-ii': proof['part_ii'] = None
    elif defect == 'previous':
        source = primary(populated(), previous='{}')
        source['context']['component_lifetime'] = packet()['context']['component_lifetime']
    else: forms.reverse()
    result = adapt(forms=forms, packet=source)
    assert not result['eligible']


@pytest.mark.parametrize('selector_rows', [(), (0,), (1,), (0, 1)],
                         ids=['absent', 'first-row', 'second-row', 'multiple-rows'])
def test_hydrated_saved_workbook_keeps_unrounded_der_references_and_partial_resume(tmp_path, selector_rows):
    from openpyxl import load_workbook
    import coretax_exporter as exporter
    from support_templates import source_run
    value = populated()
    for row_index in selector_rows:
        value['DebtBalanceAverage'][row_index]['IsTinOrNik'] = None
    result = adapt(forms=bindings(), packet=packet(value))
    assert result['eligible'], result['reason']
    section = next(s for s in result['sections'] if s['name'] == 'L11-B')
    run = source_run('PPh Badan', [section])
    run['year'] = 2025
    run['records'][0]['meta']['Masa Pajak'] = 'Januari - Desember 2025'
    reports = []
    paths = exporter.export_split_workbooks(run, tmp_path, mapping_reports=reports)
    name, = [p for p in paths if p != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        sheet = book['L11-B']
        assert sheet['B6'].value == 1250000 and sheet['B7'].value == 312500
        assert sum(cell.value == '0007' for row in sheet for cell in row) == 2
        row, = [r for r in range(1, sheet.max_row + 1) if sheet.cell(r, 1).value == 'PERHITUNGAN DER']
        debt = sheet.cell(row, 3).value.removeprefix('=')
        capital = sheet.cell(row + 1, 3).value.removeprefix('=')
        assert sheet[debt].value == 2000 and sheet[capital].value == 800
        assert sheet.cell(row, 4).value == f'=C{row}/C{row + 1}'
        assert reports[0]['complete'] is False
        assert reports[0]['derived_reason'] == 'unprojected_l11b_header_question'
        assert reports[0]['unmapped_rows'] > 0
    finally:
        book.close()
    resume = load_workbook(tmp_path / 'resume.xlsx')
    try:
        assert any('header/pertanyaan L11-B' in str(cell.value)
                   for sheet in resume for row in sheet for cell in row)
    finally:
        resume.close()


def test_fractional_quarter_workbook_export_shows_rounded_cell_and_exact_provenance(tmp_path):
    # Ebitda25 = 1.25 (ebitda 5 * 0.25) renders at 0 decimals in the workbook
    # while the provenance keeps the exact lexeme; the export completes cleanly.
    from openpyxl import load_workbook
    import coretax_exporter as exporter
    from support_templates import source_run
    frac = populated(CommercialNettIncome=Number('5'),
                     DepreciationAndAmortizationExpenses=Number('0'),
                     IncomeTaxExpense=Number('0'), BorrowingCostExpense=Number('2'),
                     Ebitda25=Number('1.25'))
    result = adapt(forms=bindings(part_ii=True), packet=packet(frac))
    assert result['eligible'], result['reason']
    section = next(s for s in result['sections'] if s['name'] == 'L11-B')
    fields = {f['field']: f for f in section['fields']}
    assert fields['Ebitda25']['value'] == '1'
    # The adapter provenance keeps the exact original quarter lexeme (1.25).
    projected = next(p for p in result['provenance']['projections'] if p['form'] == 'L11-B')
    saved = [e for e in projected['values'] if e.get('path') == ['L11BFormData', 'Ebitda25']]
    assert saved and saved[0]['value'] == '1.25'
    run = source_run('PPh Badan', [section])
    run['year'] = 2025
    run['records'][0]['meta']['Masa Pajak'] = 'Januari - Desember 2025'
    reports = []
    paths = exporter.export_split_workbooks(run, tmp_path, mapping_reports=reports)
    book = load_workbook(tmp_path / [p for p in paths if p != 'resume.xlsx'][0])
    try:
        sheet = book['L11-B']
        # The saved EBITDA (25%) cell renders the exact 1.25 at 0 decimals.
        assert sheet['B7'].value == 1
    finally:
        book.close()


def test_live_quarter_evidence_exact_while_rendered_cell_matches_dom(tmp_path):
    """Acceptance for the live -207205419.25 quarter (EBITDA -828821677).

    The native evidence keeps the exact quarter, the workbook cell renders at
    0 decimals, and the DOM display is the same 0-decimal rendering. DOM/Excel
    parity is compared on rendered numeric values, not raw evidence values.
    """
    from decimal import Decimal
    from openpyxl import load_workbook
    import coretax_exporter as exporter
    from support_templates import source_run
    frac = populated(CommercialNettIncome=Number('-828821677'),
                     DepreciationAndAmortizationExpenses=Number('0'),
                     IncomeTaxExpense=Number('0'), BorrowingCostExpense=Number('0'),
                     Ebitda25=Number('-207205419.25'))
    result = adapt(forms=bindings(part_ii=True), packet=packet(frac))
    assert result['eligible'], result['reason']
    projected = next(p for p in result['provenance']['projections'] if p['form'] == 'L11-B')
    saved = [e for e in projected['values'] if e.get('path') == ['L11BFormData', 'Ebitda25']]
    # 1. exact native evidence keeps the quarter
    assert saved and Decimal(str(saved[0]['value'])) == Decimal('-207205419.25')
    section = next(s for s in result['sections'] if s['name'] == 'L11-B')
    fields = {f['field']: f for f in section['fields']}
    # 3. rendered DOM display is 0 decimals with id-ID thousands separators
    assert fields['Ebitda25']['value'] == '-207.205.419'
    run = source_run('PPh Badan', [section])
    run['year'] = 2025
    run['records'][0]['meta']['Masa Pajak'] = 'Januari - Desember 2025'
    paths = exporter.export_split_workbooks(run, tmp_path, mapping_reports=[])
    book = load_workbook(tmp_path / [p for p in paths if p != 'resume.xlsx'][0])
    try:
        sheet = book['L11-B']
        # 2. native workbook cell renders 0 decimals
        assert sheet['B7'].value == -207205419
        # 4. parity on rendered numeric values, not raw evidence
        assert Decimal(str(sheet['B7'].value)) == Decimal(fields['Ebitda25']['value'].replace('.', ''))
    finally:
        book.close()


@pytest.mark.parametrize('commercial,quarter,display', [
    ('-200004', '-1', '-1'), ('-200001', '-0.25', '0'), ('-200000', '0', '0')])
def test_nonpositive_ebitda_uses_exact_quarter_product(commercial, quarter, display):
    # The portal stores Ebitda25 = Ebitda * 0.25 exactly (binary64), so a
    # non-multiple-of-4 EBITDA leaves a .25/.5/.75 fraction; the cell renders
    # at 0 decimals. A whole-rupiah floor would reject the real submitted value.
    source = populated(CommercialNettIncome=Number(commercial), IncomeTaxExpense=Number('0'),
                       BorrowingCostExpense=Number('0'), Ebitda25=Number(quarter))
    result = project(source)
    assert result['tables'][0]['name'] == 'L11-B/debt'
    assert result['fields'][-1]['value'] == display


@pytest.mark.parametrize('commercial,quarter,display,part_ii', [
    ('5', '1.25', '1', False), ('3', '0.75', '1', False), ('2', '0.5', '1', False),
    ('-2', '-0.5', '-1', True), ('-3', '-0.75', '-1', True)])
def test_fractional_quarter_products_admit_both_signs(commercial, quarter, display, part_ii):
    # Ebitda25 = Ebitda * 0.25 for a non-multiple-of-4 EBITDA leaves .25/.5/.75
    # fractions in both signs; the saved lexeme survives independently of the
    # 0-decimal rendered cell. Positive EBITDA hides part II (debt/equity).
    source = populated(CommercialNettIncome=Number(commercial),
                       DepreciationAndAmortizationExpenses=Number('0'),
                       IncomeTaxExpense=Number('0'), BorrowingCostExpense=Number('0'),
                       Ebitda25=Number(quarter))
    result = project(source, part_ii=part_ii)
    assert result['fields'][-1]['value'] == display
    saved = [e for e in result['provenance'] if e.get('path') == ['L11BFormData', 'Ebitda25']]
    assert saved and str(saved[0]['value']) == quarter


@pytest.mark.parametrize('quarter,reason', [
    ('1.3', 'unverified_corporate_l11b_quarter_hydration'),
    ('1.123', 'unsupported_corporate_l11b_amount_precision')])
def test_mismatched_or_excess_precision_quarter_refuses(quarter, reason):
    source = populated(CommercialNettIncome=Number('5'),
                       DepreciationAndAmortizationExpenses=Number('0'),
                       IncomeTaxExpense=Number('0'), BorrowingCostExpense=Number('0'),
                       Ebitda25=Number(quarter))
    with pytest.raises(_UnsupportedMetadata, match=reason):
        project(source)


def test_signed_zero_quarter_refuses():
    source = populated(CommercialNettIncome=Number('0'),
                       DepreciationAndAmortizationExpenses=Number('0'),
                       IncomeTaxExpense=Number('0'), BorrowingCostExpense=Number('0'),
                       Ebitda25=Number('-0.0'))
    with pytest.raises(_UnsupportedMetadata, match='signed_zero'):
        project(source)


@pytest.mark.parametrize('borrowing,visible', [(1, False), (2, True)])
def test_fractional_quarter_visibility_threshold(borrowing, visible):
    # Part II is visible exactly when BorrowingCost > quarter (ebitda > 0).
    # With quarter = 1.25, the integer BorrowingCost threshold is >= 2; 1 hides.
    source = populated(CommercialNettIncome=Number('5'),
                       DepreciationAndAmortizationExpenses=Number('0'),
                       IncomeTaxExpense=Number('0'),
                       BorrowingCostExpense=Number(str(borrowing)), Ebitda25=Number('1.25'))
    result = project(source, part_ii=visible)
    assert len(result['tables']) == (3 if visible else 1)


def test_exact_quarter_boundary_hides_part_ii():
    result = project(populated(BorrowingCostExpense=Number('312500')), part_ii=False)
    assert len(result['tables']) == 1


@pytest.mark.parametrize('key,value', [('DebtBalanceAverage', {}), ('EquityBalanceAverage', [None]),
                                     ('DebtBalanceAverage', [{'Average': Number('1')}])])
def test_monthly_container_and_closed_row_contract(key, value):
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l11b_month_'):
        project(populated(**{key: value}))


@pytest.mark.parametrize('group,selector,part_ii', [
    ('DebtBalanceAverage', False, True),
    ('DebtBalanceAverage', True, True),
    ('DebtBalanceAverage', Number('0'), True),
    ('DebtBalanceAverage', 'null', True),
    ('EquityBalanceAverage', None, True),
    ('DebtBalanceAverage', None, False),
])
def test_identity_selector_outside_visible_null_debt_profile_refuses(group, selector, part_ii):
    value = populated(BorrowingCostExpense=Number('400000' if part_ii else '1'))
    value[group][0]['IsTinOrNik'] = selector
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l11b_month_row'):
        project(value, part_ii=part_ii)


@pytest.mark.parametrize('defect', ['missing-field', 'unreviewed-field'])
def test_null_debt_identity_selector_preserves_the_closed_row_contract(defect):
    value = populated()
    row = value['DebtBalanceAverage'][0]
    row['IsTinOrNik'] = None
    if defect == 'missing-field':
        del row['IdentityNumber']
    else:
        row['Unreviewed'] = None
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l11b_month_row'):
        project(value)


def test_numeric_token_is_not_literal_identity_text():
    source = populated()
    source['DebtBalanceAverage'][0]['IdentityNumber'] = Number('7')
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l11b_text'):
        project(source)


def test_zero_equity_still_refuses_an_infinite_der():
    source = populated()
    source['DebtBalanceAverage'] = [source['DebtBalanceAverage'][0]]
    source['EquityBalanceAverage'] = [source['EquityBalanceAverage'][0]]
    source['DebtBalanceAverage'][0]['Average'] = Number('1')
    source['EquityBalanceAverage'][0]['Average'] = Number('0')
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l11b_der_precision'):
        project(source)


@pytest.mark.parametrize('debt,equity', [('0', '1'), ('999999999999999', '1')])
def test_unrepresentable_der_is_partial_and_never_emits_a_formula(debt, equity):
    source = populated()
    source['DebtBalanceAverage'] = [source['DebtBalanceAverage'][0]]
    source['EquityBalanceAverage'] = [source['EquityBalanceAverage'][0]]
    source['DebtBalanceAverage'][0]['Average'] = Number(debt)
    source['EquityBalanceAverage'][0]['Average'] = Number(equity)
    result = project(source)
    assert result['der_exact'] is False
    assert result['der_operands'] == [int(debt), int(equity)]
    assert result['tables'][0]['complete'] is True


def test_saved_totals_are_unused_metadata_not_captured_view_footer_aliases():
    source = populated(TotalDebtBalanceAverage={'Average': Number('999')},
                       TotalEquityBalanceAverage={'Average': Number('999')}, DebtToEquityRatio=Number('999'))
    before = deepcopy(source)
    result = project(source)
    assert result['der_operands'] == [2000, 800] and source == before
    raw = packet(source)
    result = adapt(forms=bindings(), packet=raw)
    assert result['eligible'], result['reason']
    section = next(s for s in result['sections'] if s['name'] == 'L11-B')
    assert any('TotalDebtBalanceAverage' in str(row[0]) for row in section['tables'][0]['rows'])


def test_hydrated_missing_configured_pin_never_matches_missing_provider(monkeypatch):
    forms = bindings()
    pins = dict(module().L11B_HYDRATED_BUILD_DIGESTS)
    pins[module().VENDOR_SOURCE] = None
    forms[-1]['projection']['builds'][module().VENDOR_SOURCE] = None
    pin_override(monkeypatch, pins)
    result = adapt(forms=forms, packet=packet())
    assert not result['eligible'] and result['reason'] == 'unverified_corporate_l11b_binding'


def test_hydrated_headers_are_the_approved_existing_slots():
    from openpyxl import load_workbook
    from test_corporate_l11b_projection import RESOURCE
    book = load_workbook(RESOURCE, read_only=True)
    try:
        assert [cell.value for cell in book['L11-B'][11]][:16] == DEBT_HEADERS
        assert [cell.value for cell in book['L11-B'][17]][:14] == EQUITY_HEADERS
    finally: book.close()


def test_encoded_null_predecessor_retains_the_original_string_provenance():
    source = primary(populated(), previous='null')
    source['context']['component_lifetime'] = packet()['context']['component_lifetime']
    result = adapt(forms=bindings(), packet=source)
    assert result['eligible'], result['reason']
    values = next(p['values'] for p in result['provenance']['projections'] if p['form'] == 'L11-B')
    assert any(e['path'] == ['PreviousFormData'] and e['type'] == 'string' and e['value'] == 'null'
               and e['container'] == ['Payload'] for e in values)


def test_real_fractional_saved_averages_and_der_are_admitted_and_stay_partial():
    """The ordinary submitted target stores sum/12 means, not rupiah integers.

    Exact raw operands stay in custody; the worksheet cell keeps the reviewed
    zero-digit display rounding; the DER dependency is reported partial rather
    than refusing the whole form or manufacturing a rounded ratio.
    """
    source = populated()
    for row in source['DebtBalanceAverage']:
        row['Average'] = Number('1000.125')
    for row in source['EquityBalanceAverage']:
        row['Average'] = Number('400.0625')
    from decimal import Decimal
    result = project(source)
    assert [Decimal(value) for value in result['der_operands']] == [Decimal('2000.25'), Decimal('800.125')]
    assert result['der_exact'] is False
    debt, equity, _cost = result['tables']
    assert debt['rows'][0][-1] == '1.000' and equity['rows'][0][-1] == '400'
    assert debt['footer'] == [['JUMLAH', *map(str, range(2, 25, 2)), '2.000']]
    assert equity['footer'] == [['JUMLAH', *map(str, range(4, 49, 4)), '800']]
    # The exact saved mean is retained as typed custody evidence, not re-rounded.
    raw = [e for e in result['provenance']
           if e['path'][:3] == [l11b_slice.L11B_ROOT, 'DebtBalanceAverage', 0]
           and e['path'][-1] == 'Average']
    assert raw and raw[0]['type'] == 'number' and raw[0]['value'] == '1000.125'


def test_fractional_average_outside_the_binary64_subset_still_refuses():
    source = populated()
    source['DebtBalanceAverage'][0]['Average'] = Number('1000.10000000000001')
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l11b_average_precision'):
        project(source)


@pytest.mark.parametrize('part_ii', [True, False])
@pytest.mark.parametrize('defect', [None, 'contract', 'field', 'table', 'raw', 'row', 'footer',
                                    'ledger', 'sequence', 'der', 'condition'])
def test_l11b_hydrated_closed_contract(part_ii, defect):
    forms = bindings(part_ii)
    raw = packet(populated(**({} if part_ii else {'BorrowingCostExpense': Number('1')})))
    result = adapt(forms=forms, packet=raw)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    section = next(s for s in result['sections'] if s['name'] == 'L11-B')
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L11-B')
    if defect == 'contract':
        result['provenance']['field_contracts'].pop('L11-B')
    elif defect == 'field':
        section['fields'].pop()
    elif defect == 'table':
        section['tables'].pop()
    elif defect == 'raw':
        section['tables'][0]['rows'].pop()
    elif defect == 'row':
        section['tables'][-1]['rows'].pop(0)
    elif defect == 'footer':
        section['tables'][-1]['footer'][0][1] = 'WRONG'
    elif defect == 'ledger':
        report['values'].pop()
    elif defect == 'sequence':
        report['values'][0]['response_sequence'] = 99
    elif defect == 'der':
        report['der_exact'] = not report['der_exact']
    elif defect == 'condition':
        result['provenance']['field_contracts']['L11-B']['part_ii'] = not part_ii
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result) is (defect is None)


@pytest.mark.parametrize('state', ['missing', 'null', 'array'])
def test_hydrated_empty_collections_preserve_source_presence(state):
    value = populated()
    keys = ('BorrowingCosts', 'DebtBalanceAverage', 'EquityBalanceAverage')
    for key in keys:
        if state == 'missing':
            value.pop(key)
        else:
            value[key] = None if state == 'null' else []
    forms = bindings()
    result = adapt(forms=forms, packet=packet(value))
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    report, = [p for p in result['provenance']['projections'] if p['form'] == 'L11-B']
    entries = [e for e in report['values'] if e['rule'] in ('empty-grid-total', 'empty-view-model-total')]
    assert len(entries) == 30
    assert all(e['type'] == state and e['value'] == ([] if state == 'array' else None) for e in entries)
    section, = [s for s in result['sections'] if s['name'] == 'L11-B']
    assert all(t['body_row_count'] == 0 and all(v == '0' for v in t['footer'][0][1:])
               for t in section['tables'][1:])
    entries[0]['type'] = 'null' if state == 'missing' else 'missing'
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
