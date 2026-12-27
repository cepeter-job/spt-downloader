"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import math
import re
from copy import deepcopy
from decimal import Decimal
from fractions import Fraction

from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD, TAX_YEAR_OR_PART_LABEL
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _closed_form_complete,
    _closed_form_expectation,
)
from coretax_json import (
    ORIGIN,
    JsonSafetyError,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_json,
    _corporate_rows,
    _corporate_table,
)
from coretax_masa_bindings import _decimal, _evidence, _number, _presence_evidence

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins calls in _apply_l11b (the l11b control tests
# monkeypatch projection._current_urls/_corporate_pins) and for the shared
# L10C_CONTROL_BUILDS snapshot, whose canonical home is the base leaf; core
# re-imports it and Induk copies it into INDUK_RATE_BUILDS. The endgame removes
# this bridge once tests repoint to the pin_override/load_build_pins seam.
L10C_CONTROL_BUILDS = _core.L10C_CONTROL_BUILDS

L11B_ROOT = 'L11BFormData'
# Only the first four literal controls have a stable submitted/manual branch.
# EBITDA, its quarter and conditional Part II remain explicit omissions.
L11B_FIELDS = (
    ('CommercialNettIncome', '1. PENGHASILAN NETO KOMERSIAL'),
    ('DepreciationAndAmortizationExpenses', '2. BEBAN PENYUSUTAN DAN AMORTISASI'),
    ('IncomeTaxExpense', '3. BEBAN PAJAK PENGHASILAN'),
    ('BorrowingCostExpense', '4. BEBAN BIAYA PINJAMAN'),
)
L11B_COST_ROW = ('Name', 'AverageDebtBalances', 'BorrowingCostAmount',
                 'BorrowingCostThatCanBeDeducted', 'BorrowingCostThatAreNotDeductible')
L11B_COST_HEADERS = ['PEMBERI PINJAMAN', 'Saldo Rata-Rata Utang', 'Biaya Pinjaman (Bunga)',
    'Biaya Pinjaman Yang Dapat Diperhitungkan', 'Biaya Pinjaman Yang Tidak Dapat Diperhitungkan']
L11B_PART_II_GROUP = 'II. PERBANDINGAN ANTARA UTANG DAN MODAL (DEBT TO EQUITY RATIO)'
L11B_GROUPS = ('A. PENGHITUNGAN RATA-RATA SALDO UTANG',
              'B. PENGHITUNGAN SALDO RATA-RATA MODAL', 'III. PENGHITUNGAN BIAYA PINJAMAN')
L11B_MONTH_HEADERS = (
    ['PEMBERI PINJAMAN / ' + label for label in ('Nomor Identitas', 'Nama', 'Hubungan')]
    + ['SALDO UTANG TIAP AKHIR BULAN (Rp) / ' + label for label in
       [*[f'Bulan - {month}' for month in range(1, 13)], 'RATA-RATA']],
    ['RINCIAN MODAL'] + ['SALDO MODAL TIAP AKHIR BULAN (Rp) / ' + label for label in
       [*[f'Bulan - {month}' for month in range(1, 13)], 'RATA-RATA']],
)


def l11b_tables(part_ii):
    indices = (0, 1, 2) if part_ii else (2,)
    return [{'component': f'rsh-citr-l11b-form-grid{index + 1}',
             'headers': list((*L11B_MONTH_HEADERS, L11B_COST_HEADERS)[index]),
             'source_structure': {'form': 'L11-B', 'component': f'rsh-citr-l11b-form-grid{index + 1}',
                                  'groups': ([L11B_PART_II_GROUP] if index < 2 else []) + [L11B_GROUPS[index]]},
             'footer_spans': [[3, *([1] * 13)]] if index == 0 else [[1] * (14 if index == 1 else 5)]}
            for index in indices]
# getFormData reads n.TotalBorrowingCosts, which is not a FormGroup control:
# undefined is omitted by JSON. A present alias (even null) is unreviewed.
L11B_KEYS = frozenset({
    *(name for name, _ in L11B_FIELDS), 'Ebitda', 'Ebitda25',
    'DebtBalanceAverage', 'TotalDebtBalanceAverage', 'EquityBalanceAverage',
    'TotalEquityBalanceAverage', 'DebtToEquityRatio', 'BorrowingCosts',
    'TotalBorrowingCosts', 'IsDocumentListForm', 'IsEbitdaManuallyEdited'})


def _l11b_amount(value):
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l11b_amount_type')
    try:
        number = _decimal(value)
    except _UnsupportedMetadata:
        raise _UnsupportedMetadata('unsupported_corporate_l11b_amount_type') from None
    if number != number.to_integral_value() or abs(number) > _MAX_INTEGER:
        raise _UnsupportedMetadata('unsupported_corporate_l11b_amount_precision')
    return int(number)


def project_l11b(form, *, tax_type, locale, null_defaults=False):
    """Only stable literal controls and the unconditional Part III grid.

    Submitted disables user editing, but does not suppress every callback.
    Manual=true/number-one excludes the L1-derived first-two-control overwrite;
    the IncomeTaxExpense overwrite separately requires not-submitted. Null
    scalar defaults, EBITDA hydration and conditional Part II remain unproved.
    Editor-only month means are NOT View lifecycle evidence. Preserve them in
    custody, never round an average into a different Excel DER denominator.
    """
    if tax_type != 'ICT_RCIT' or locale != 'id-ID' or not isinstance(form, dict):
        raise _UnsupportedMetadata('unsupported_corporate_l11b_structure')
    l11b_optional = {'BorrowingCosts', 'DebtBalanceAverage', 'EquityBalanceAverage',
                     'TotalBorrowingCosts'}
    if (set(form) - L11B_KEYS or not L11B_KEYS - l11b_optional <= set(form)
            or type(form['IsDocumentListForm']) is not bool):
        raise _UnsupportedMetadata('unsupported_corporate_l11b_source_shape')
    # The live source serializes the borrowing-cost total as an explicit null
    # (or omits it); the projector footers the grid itself, so any non-null
    # alias value is unreviewed and refuses closed.
    if 'TotalBorrowingCosts' in form and form['TotalBorrowingCosts'] is not None:
        raise _UnsupportedMetadata('unsupported_corporate_l11b_source_shape')
    manual = form['IsEbitdaManuallyEdited']
    if not (manual is True or type(manual) is _CorporateNumber and manual == '1'):
        raise _UnsupportedMetadata('unverified_corporate_l11b_manual_lifecycle')
    evidence = []

    def cell(value, path, destination, rule):
        entry = _evidence(value, path)
        entry.update(rule=rule, destination=destination)
        evidence.append(entry)
        return _number(value, 0, locale=locale)

    fields = []
    for name, caption in L11B_FIELDS:
        value = form[name]
        # The separately proven hydrated View defaults only an explicit null
        # scalar to zero. Restricted v1 never gains this permission.
        defaulted = null_defaults and value is None
        if not defaulted:
            _l11b_amount(value)
        path = [L11B_ROOT, name]
        destination = {'form': 'L11-B', 'field': name}
        entry = _evidence(value, path)
        entry.update(rule=('submitted-null-default-zero' if defaulted
                           else 'stable-submitted-manual-control'),
                     destination=destination)
        evidence.append(entry)
        fields.append({'group': '', 'field': name, 'label': caption,
                       'value': '0' if defaulted else _number(value, 0, locale=locale)})
    manual_path = [L11B_ROOT, 'IsEbitdaManuallyEdited']
    manual_evidence = ({'path': manual_path, 'type': 'boolean', 'value': manual}
                       if manual is True else _evidence(manual, manual_path))
    evidence.append({**manual_evidence, 'rule': 'exclude-l1-auto-overwrite'})
    source = form.get('BorrowingCosts')
    if source is not None and (not isinstance(source, list) or len(source) > 10000):
        raise _UnsupportedMetadata('unsupported_corporate_l11b_cost_body')
    rows = [] if source is None else source
    sums = dict.fromkeys(L11B_COST_ROW[1:], 0)
    body = []
    for index, row in enumerate(rows):
        if not isinstance(row, dict) or set(row) != set(L11B_COST_ROW):
            raise _UnsupportedMetadata('unsupported_corporate_l11b_cost_row')
        if type(row['Name']) is not str:
            raise _UnsupportedMetadata('unsupported_corporate_l11b_text')
        entry = _evidence(row['Name'], [L11B_ROOT, 'BorrowingCosts', index, 'Name'])
        entry.update(rule='literal-grid-value',
                     destination={'table': 'L11-B/costs', 'row': index, 'column': 1})
        evidence.append(entry)
        rendered = [row['Name']]
        for column, key in enumerate(L11B_COST_ROW[1:], 2):
            amount = _l11b_amount(row[key])
            if amount < 0:
                raise _UnsupportedMetadata('unsupported_corporate_l11b_negative_amount')
            sums[key] += amount
            if sums[key] > _MAX_INTEGER:
                raise _UnsupportedMetadata('unsafe_corporate_l11b_ordered_total')
            rendered.append(cell(row[key], [L11B_ROOT, 'BorrowingCosts', index, key],
                                 {'table': 'L11-B/costs', 'row': index, 'column': column},
                                 'literal-grid-value'))
        body.append(rendered)
    # The owner computes this footer from Grid3Data, not a submitted DTO total.
    footer = ['JUMLAH']
    for column, key in enumerate(L11B_COST_ROW[1:], 2):
        footer.append(_number(str(sums[key]), 0, locale=locale))
        destination = {'table': 'L11-B/costs', 'footer': 0, 'column': column}
        if not rows:
            empty_path = [L11B_ROOT, 'BorrowingCosts']
            empty_evidence = (_presence_evidence(source, empty_path, missing='BorrowingCosts' not in form) if source is None else
                              {'path': empty_path, 'type': 'array', 'value': []})
            evidence.append({**empty_evidence,
                             'rule': 'empty-grid-total', 'destination': destination})
        for index, row in enumerate(rows):
            evidence.append({**_evidence(row[key], [L11B_ROOT, 'BorrowingCosts', index, key]),
                             'rule': 'checked-model-ordered-sum-operand',
                             'destination': destination})
    table = {'name': 'L11-B/costs', 'headers': list(L11B_COST_HEADERS),
             'rows': body + [footer], 'footer': [footer], 'footer_spans': [[1] * 5],
             'body_row_count': len(body), 'source_total': len(body), 'complete': True}
    return {'fields': fields, 'tables': [table], 'provenance': evidence}


def _l11b_exact(value):
    amount = _l11b_amount(value)
    if amount == 0 and value.startswith('-'):
        raise _UnsupportedMetadata('unsupported_corporate_l11b_signed_zero')
    return amount


def _l11b_quarter(value):
    """EBITDA (25%) is ebitda * 0.25 in binary64; a non-multiple-of-4 EBITDA
    leaves a .25/.5/.75 fraction. Admit exactly 2 decimals, reject more."""
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l11b_amount_type')
    number = _decimal(value)
    if abs(number) > _MAX_INTEGER or number != number.quantize(Decimal('0.01')):
        raise _UnsupportedMetadata('unsupported_corporate_l11b_amount_precision')
    if number == 0 and number.is_signed():
        raise _UnsupportedMetadata('unsupported_corporate_l11b_signed_zero')
    return number


def _l11b_average(value):
    """Saved row Average is a computed mean, not a rupiah control.

    The ordinary submitted profile stores sum/12 as a fractional saved value.
    Admit only the reviewed binary64-exact subset (<=15 coefficient digits,
    finite round-trip, no signed zero); the raw Decimal stays the DER operand
    and the worksheet cell keeps the reviewed zero-digit display rounding.
    """
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l11b_amount_type')
    try:
        number = _decimal(value)
    except _UnsupportedMetadata:
        raise _UnsupportedMetadata('unsupported_corporate_l11b_amount_type') from None
    normalized = number.normalize()
    if (abs(number) > _MAX_INTEGER or len(normalized.as_tuple().digits) > 15
            or number.is_zero() and number.is_signed()
            or Decimal(str(float(number))) != number):
        raise _UnsupportedMetadata('unsupported_corporate_l11b_average_precision')
    # Integral group means keep the exact integer operand shape; only a truly
    # fractional saved mean introduces a Decimal operand.
    return int(number) if number == number.to_integral_value() else number


def _l11b_add(total, amount):
    total = total + amount
    if abs(total) > _MAX_INTEGER:
        raise _UnsupportedMetadata('unsafe_corporate_l11b_ordered_total')
    return total


def project_l11b_hydrated(form, *, tax_type, locale, part_ii, reviewed_der=False):
    """Fresh submitted eager-child hydration, never an edit-dialog mean.

    The caller proves the three loaded providers and fresh parent lifetime.
    Subscriptions precede the asynchronous primary hydration; submitted disable
    emits all three operands after patchValue. Manual excludes later L1 writes.
    Saved row Average is copied unchanged and summed, not recomputed from months.
    """
    result = project_l11b(form, tax_type=tax_type, locale=locale, null_defaults=True)
    numbers = [0 if form[name] is None else _l11b_exact(form[name])
               for name, _ in L11B_FIELDS]
    ebitda = _l11b_add(_l11b_add(numbers[0], numbers[1]), numbers[2])
    quarter = Decimal(ebitda) / 4  # binary64 multiplication by .25 is exact in this bound
    quarter_null = form['Ebitda25'] is None
    if (quarter != 0 if quarter_null else _l11b_quarter(form['Ebitda25']) != quarter):
        raise _UnsupportedMetadata('unverified_corporate_l11b_quarter_hydration')
    if type(part_ii) is not bool or part_ii != (numbers[3] > quarter or ebitda <= 0):
        raise _UnsupportedMetadata('unverified_corporate_l11b_conditional')
    evidence = result['provenance']
    for name, value, caption in (('Ebitda', ebitda, '5. EBITDA'),
                                 ('Ebitda25', quarter, '6. EBITDA (25%)')):
        result['fields'].append({'group': '', 'field': name, 'label': caption,
                                 'value': _number(str(value), 0, locale=locale)})
    evidence.extend({**_evidence(form[name], [L11B_ROOT, name]),
                     'rule': 'submitted-disable-ebitda-operand'} for name, _ in L11B_FIELDS[:3])
    for name in ('Ebitda', 'DebtToEquityRatio'):
        evidence.append({**_evidence(form[name], [L11B_ROOT, name]), 'rule': 'unused-saved-control'})
    evidence.append({**_evidence(form['Ebitda25'], [L11B_ROOT, 'Ebitda25']),
                     'rule': ('reconciled-quarter-null-default' if quarter_null
                              else 'reconciled-quarter-hydration')})
    evidence.append({**_evidence(form['BorrowingCostExpense'], [L11B_ROOT, 'BorrowingCostExpense']),
                     'rule': 'conditional-part-ii-operand'})
    monthly, averages = [], []
    for index, (key, prefix, text_keys) in enumerate((
            ('DebtBalanceAverage', 'Debt', ('IdentityNumber', 'Name', 'Relationship')),
            ('EquityBalanceAverage', 'Equity', ('TypeOfEquity',)))):
        source = form.get(key)
        if source is not None and (not isinstance(source, list) or len(source) > 10000):
            raise _UnsupportedMetadata('unsupported_corporate_l11b_month_body')
        rows = [] if source is None else source
        amount_keys = [*[f'{prefix}Month{month}' for month in range(1, 13)], 'Average']
        expected_keys = {*text_keys, *amount_keys}
        # Any visible debt row can retain a null identity selector outside the reviewed columns.
        null_selector_keys = (expected_keys | {'IsTinOrNik'}) if part_ii and index == 0 else None
        totals, body = [0] * 13, []
        table_name = 'L11-B/' + ('debt' if index == 0 else 'equity')
        for row_index, row in enumerate(rows):
            if not isinstance(row, dict):
                raise _UnsupportedMetadata('unsupported_corporate_l11b_month_row')
            row_keys = set(row)
            if row_keys != expected_keys:
                if row_keys != null_selector_keys or row['IsTinOrNik'] is not None:
                    raise _UnsupportedMetadata('unsupported_corporate_l11b_month_row')
                evidence.append({**_evidence(row['IsTinOrNik'], [L11B_ROOT, key, row_index, 'IsTinOrNik']),
                                 'rule': 'retained-null-identity-selector'})
            if any(type(row[name]) is not str for name in text_keys):
                raise _UnsupportedMetadata('unsupported_corporate_l11b_text')
            rendered = [row[name] for name in text_keys]
            for name in text_keys:
                evidence.append({**_evidence(row[name], [L11B_ROOT, key, row_index, name]),
                                 'rule': 'literal-view-model-text'})
            for column, name in enumerate(amount_keys):
                amount = (_l11b_average(row[name]) if name == 'Average'
                          else _l11b_exact(row[name]))
                totals[column] = _l11b_add(totals[column], amount)
                rendered.append(_number(row[name], 0, locale=locale))
                evidence.append({**_evidence(row[name], [L11B_ROOT, key, row_index, name]),
                    'rule': 'view-model-ordered-sum-operand',
                    'destination': {'table': table_name, 'row': row_index,
                                    'column': column + len(text_keys) + 1}})
            body.append(rendered)
        if not rows:
            empty = (_presence_evidence(source, [L11B_ROOT, key], missing=key not in form) if source is None else
                     {'path': [L11B_ROOT, key], 'type': 'array', 'value': []})
            evidence.extend({**empty, 'rule': 'empty-view-model-total',
                             'destination': {'table': table_name, 'footer': 0, 'column': column}}
                            for column in range(len(text_keys) + 1, len(text_keys) + 14))
        # Physical footer cells, not header-width padding: JUMLAH spans the
        # three creditor text columns in debt and one equity column.
        footer = ['JUMLAH', *[_number(str(total), 0, locale=locale) for total in totals]]
        metadata = l11b_tables(True)[index]
        monthly.append({'name': table_name, 'headers': metadata['headers'], 'rows': body + [footer],
                        'footer': [footer], 'footer_spans': metadata['footer_spans'],
                        'body_row_count': len(body), 'source_total': len(body), 'complete': True})
        averages.append(totals[-1])
    der_exact = False
    if part_ii:
        debt, equity = averages
        if equity == 0:
            if debt != 0 and not reviewed_der:
                raise _UnsupportedMetadata('unsupported_corporate_l11b_der_precision')
            der_exact = debt == 0
        else:
            ratio = Fraction(debt) / Fraction(equity)
            # A fractional saved Average can make the DER a non-binary
            # fraction. Keep the exact raw operands in custody and report the
            # dependency as partial instead of manufacturing a rounded ratio.
            der_exact = (debt != 0 and ratio.denominator in (1, 2, 4)
                         and abs(ratio * 100) <= _MAX_INTEGER)
        result['tables'] = monthly + result['tables']
    else:
        for entry in evidence:
            if entry['path'][:2] in ([L11B_ROOT, 'DebtBalanceAverage'], [L11B_ROOT, 'EquityBalanceAverage']):
                entry['rule'] = 'unused-hidden-view-model'
                entry.pop('destination', None)
    result['der_operands'] = averages if part_ii else None
    result['der_exact'] = der_exact
    return result


# Same decoded provider tuple as the independently reviewed L10-C slice;
# L11-B's setter, template, parent ownership and radio semantics were
# independently inspected for this tuple, not inherited from L10-C.
L11B_CONTROL_KIND = 'corporate-l11b-hydrated-controls-v3'
L11B_DER_KIND = 'corporate-l11b-hydrated-der-v4'
_L11B_CONTROL_KINDS = (L11B_CONTROL_KIND, L11B_DER_KIND)
L11B_CONTROL_BUILDS = dict(L10C_CONTROL_BUILDS)
L11B_CONTROL_QUESTION = 'Apakah Anda mempunyai utang swasta luar negeri?'


def l11b_controls_reviewed(builds):
    return isinstance(builds, dict) and builds == L11B_CONTROL_BUILDS


def _l11b_der_receipt(form, part_ii):
    """Reviewed visible DER uses left-to-right binary64 Average sums, not footer rounding.

    Keep original decimal leaves in the existing ledger/raw table. Excel's
    15 significant digit operands must preserve the two-decimal portal display.
    Unsupported boundaries remain partial; hidden and N/A are not numeric ratios.
    """
    if not part_ii:
        return {'status': 'hidden'}
    totals, display = [], []
    for key in ('DebtBalanceAverage', 'EquityBalanceAverage'):
        rows = form.get(key) or []
        exact, total = 0, 0.0
        for row in rows:
            amount = _l11b_average(row['Average'])
            exact = _l11b_add(exact, amount)
            total += float(amount)
        if not math.isfinite(total) or abs(total) > _MAX_INTEGER:
            return {'status': 'unproved'}
        if _number(str(total), 0, locale='id-ID') != _number(str(exact), 0, locale='id-ID'):
            return {'status': 'unproved'}
        excel_operand = format(total, '.15g')
        if _number(excel_operand, 0, locale='id-ID') != _number(str(total), 0, locale='id-ID'):
            return {'status': 'unproved'}
        totals.append(total)
        display.append(excel_operand)
    debt, equity = totals
    excel_debt, excel_equity = map(float, display)
    if not debt or not equity:
        return {'status': 'not_applicable', 'operands': display}
    if not excel_debt or not excel_equity:
        return {'status': 'unproved'}
    ratio, excel_ratio = debt / equity, excel_debt / excel_equity
    if (not math.isfinite(ratio) or not math.isfinite(excel_ratio) or abs(ratio * 100) > _MAX_INTEGER
            or _number(str(ratio), 2, locale='id-ID') != _number(str(excel_ratio), 2, locale='id-ID')):
        return {'status': 'unproved'}
    return {'status': 'rendered', 'operands': display,
            'display': _number(str(ratio), 2, locale='id-ID')}


def _l11b_control_fields(form, payload):
    from coretax_json import _CIT_INVALID_XML
    year, tin = payload.get('PeriodYear'), payload.get('TIN')
    answer = form['IsDocumentListForm']
    if (type(year) is not _CorporateNumber or not re.fullmatch(r'[0-9]{4}', year)
            or type(tin) is not str or not tin.strip() or len(tin) > 32767
            or _CIT_INVALID_XML.search(tin) or type(answer) is not bool):
        return []
    return [
        {'group': 'HEADER', 'field': 'TaxPeriodYear', 'label': TAX_YEAR_OR_PART_LABEL,
         'value': str(year)},
        {'group': 'HEADER', 'field': 'CollectorTin', 'label': 'NPWP', 'value': tin},
        {'group': '', 'field': 'IsDocumentListForm', 'label': L11B_CONTROL_QUESTION,
         'value': 'Ya' if answer else 'Tidak'},
    ]


def _l11b_source_contract(form, payload, event, proof):
    """Original restricted/hydrated operands and conditional table inventory."""
    seq, fields, values = event['sequence'], [], []
    hydrated = proof['kind'] in ('corporate-l11b-hydrated-v2', *_L11B_CONTROL_KINDS)
    part_ii = hydrated and proof['part_ii']

    def add(entry, *, outer=False):
        values.append({**entry, 'response_sequence': seq,
                       'container': ['Payload'] if outer else ['Payload', 'CurrentFormData']})

    def evidence(value, path, rule, destination=None):
        entry = {**_evidence(value, [L11B_ROOT, *path]), 'rule': rule}
        if destination is not None:
            entry['destination'] = destination
        add(entry)

    def empty(key):
        value = form.get(key)
        return {'path': [L11B_ROOT, key], 'type': 'missing' if key not in form else 'null' if value is None else 'array',
                'value': value}

    for key, caption in L11B_FIELDS:
        value = form[key]
        defaulted = hydrated and value is None
        fields.append({'group': '', 'field': key, 'label': caption,
                       'value': '0' if defaulted else _number(value, 0, locale='id-ID')})
        evidence(value, [key], 'submitted-null-default-zero' if defaulted else 'stable-submitted-manual-control',
                 {'form': 'L11-B', 'field': key})
    evidence(form['IsEbitdaManuallyEdited'], ['IsEbitdaManuallyEdited'], 'exclude-l1-auto-overwrite')
    costs, rows = form.get('BorrowingCosts') or [], []
    sums = [0] * 4
    for i, row in enumerate(costs):
        cells = [row['Name']]
        evidence(row['Name'], ['BorrowingCosts', i, 'Name'], 'literal-grid-value',
                 {'table': 'L11-B/costs', 'row': i, 'column': 1})
        for j, key in enumerate(L11B_COST_ROW[1:]):
            value = row[key]
            sums[j] += _l11b_amount(value)
            cells.append(_number(value, 0, locale='id-ID'))
            evidence(value, ['BorrowingCosts', i, key], 'literal-grid-value',
                     {'table': 'L11-B/costs', 'row': i, 'column': j+2})
        rows.append(cells)
    footer = ['JUMLAH', *[_number(str(total), 0, locale='id-ID') for total in sums]]
    for j, key in enumerate(L11B_COST_ROW[1:], 2):
        dest = {'table': 'L11-B/costs', 'footer': 0, 'column': j}
        if not costs:
            add({**empty('BorrowingCosts'), 'rule': 'empty-grid-total', 'destination': dest})
        for i, row in enumerate(costs):
            evidence(row[key], ['BorrowingCosts', i, key], 'checked-model-ordered-sum-operand', dest)

    def table(name, rows, foot, headers, spans):
        return {'name': name, 'headers': list(headers), 'rows': rows + [foot], 'footer': [foot],
                'footer_spans': deepcopy(spans), 'body_row_count': len(rows), 'source_total': len(rows),
                'complete': True}

    tables = [table('L11-B/costs', rows, footer, L11B_COST_HEADERS, [[1] * 5])]
    der_exact = True
    if hydrated:
        operands = [0 if form[key] is None else _l11b_exact(form[key]) for key, _ in L11B_FIELDS]
        ebitda = _l11b_add(_l11b_add(operands[0], operands[1]), operands[2])
        quarter = Decimal(ebitda) / 4
        for key, amount, caption in (('Ebitda', ebitda, '5. EBITDA'), ('Ebitda25', quarter, '6. EBITDA (25%)')):
            fields.append({'group': '', 'field': key, 'label': caption,
                           'value': _number(str(amount), 0, locale='id-ID')})
        for key, _ in L11B_FIELDS[:3]:
            evidence(form[key], [key], 'submitted-disable-ebitda-operand')
        for key in ('Ebitda', 'DebtToEquityRatio'):
            evidence(form[key], [key], 'unused-saved-control')
        evidence(form['Ebitda25'], ['Ebitda25'], 'reconciled-quarter-null-default'
                 if form['Ebitda25'] is None else 'reconciled-quarter-hydration')
        evidence(form['BorrowingCostExpense'], ['BorrowingCostExpense'], 'conditional-part-ii-operand')
        monthly, averages = [], []
        for index, (key, prefix, text_keys, name) in enumerate((
                ('DebtBalanceAverage', 'Debt', ('IdentityNumber', 'Name', 'Relationship'), 'L11-B/debt'),
                ('EquityBalanceAverage', 'Equity', ('TypeOfEquity',), 'L11-B/equity'))):
            body = form.get(key) or []
            rows, totals = [], [0] * 13
            amount_keys = [f'{prefix}Month{i}' for i in range(1, 13)] + ['Average']
            hidden = not part_ii
            for i, row in enumerate(body):
                if 'IsTinOrNik' in row:
                    evidence(row['IsTinOrNik'], [key, i, 'IsTinOrNik'],
                             'unused-hidden-view-model' if hidden else 'retained-null-identity-selector')
                cells = [row[field] for field in text_keys]
                for field in text_keys:
                    evidence(row[field], [key, i, field],
                             'unused-hidden-view-model' if hidden else 'literal-view-model-text')
                for j, field in enumerate(amount_keys):
                    value = row[field]
                    totals[j] = _l11b_add(totals[j], _l11b_average(value) if field == 'Average' else _l11b_exact(value))
                    cells.append(_number(value, 0, locale='id-ID'))
                    evidence(value, [key, i, field],
                             'unused-hidden-view-model' if hidden else 'view-model-ordered-sum-operand',
                             None if hidden else {'table': name, 'row': i, 'column': j+len(text_keys)+1})
                rows.append(cells)
            if not body:
                for col in range(len(text_keys)+1, len(text_keys)+14):
                    add({**empty(key), 'rule': 'unused-hidden-view-model' if hidden else 'empty-view-model-total',
                         **({} if hidden else {'destination': {'table': name, 'footer': 0, 'column': col}})})
            foot = ['JUMLAH', *[_number(str(total), 0, locale='id-ID') for total in totals]]
            metadata = l11b_tables(True)[index]
            monthly.append(table(name, rows, foot, metadata['headers'], metadata['footer_spans']))
            averages.append(totals[-1])
        der_exact = False
        if part_ii:
            debt, equity = averages
            if equity == 0:
                der_exact = debt == 0
            else:
                ratio = Fraction(debt) / Fraction(equity)
                der_exact = debt != 0 and ratio.denominator in (1, 2, 4) and abs(ratio * 100) <= _MAX_INTEGER
            tables = monthly + tables
        for key in ('ReturnSheetStatusCode', 'ReturnSheetModel', 'PreviousFormData', 'IsMigrated'):
            if key in payload:
                add({**_evidence(payload[key], [key]), 'rule': 'submitted-hydration-predicate'}, outer=True)
    raw_rows = []
    _corporate_rows(form, (L11B_ROOT,), raw_rows)
    tables.insert(0, _corporate_table('/' + L11B_ROOT, raw_rows))
    facts = {'projection_complete': False, 'projection_reason': 'unprojected_l11b_header_question'
             if hydrated else 'unprojected_l11b_lifecycle'}
    if proof['kind'] in _L11B_CONTROL_KINDS:
        # Independent original operand enumeration, never consume the
        # producer's projected control fields or evidence destinations.
        from coretax_json import _CIT_INVALID_XML
        year, tin, choice = payload.get('PeriodYear'), payload.get('TIN'), form['IsDocumentListForm']
        if (type(year) is _CorporateNumber and len(year) == 4 and year.isascii() and year.isdigit()
                and type(tin) is str and tin.strip() and len(tin) <= 32767
                and not _CIT_INVALID_XML.search(tin) and type(choice) is bool):
            fields.extend([
                {'group': 'HEADER', 'field': 'TaxPeriodYear', 'label': TAX_YEAR_OR_PART_LABEL,
                 'value': str(year)},
                {'group': 'HEADER', 'field': 'CollectorTin', 'label': 'NPWP', 'value': tin},
                {'group': '', 'field': 'IsDocumentListForm', 'label': L11B_CONTROL_QUESTION,
                 'value': {True: 'Ya', False: 'Tidak'}[choice]},
            ])
            for source, target in (('PeriodYear', 'TaxPeriodYear'), ('TIN', 'CollectorTin')):
                add({**_evidence(payload[source], [source]), 'rule': 'outer-baseFormData/input-text',
                     'destination': {'form': 'L11-B', 'field': target}}, outer=True)
            evidence(choice, ['IsDocumentListForm'], 'submitted-boolean-to-string-radio',
                     {'form': 'L11-B', 'field': 'IsDocumentListForm'})
            # A hidden Part II is not a non-exact visible ratio. Preserve
            # the old der_exact fact and keep a visible non-exact DER partial.
            incomplete_der = part_ii and not der_exact
            facts = {'projection_complete': not incomplete_der,
                     'projection_reason': 'unprojected_l11b_der_precision' if incomplete_der else None}
    report_facts = {'der_exact': der_exact}
    if proof['kind'] == L11B_DER_KIND:
        receipt = _l11b_der_receipt(form, part_ii)
        report_facts['der_display'] = receipt
        facts['l11b_der_display'] = receipt
        if len(fields) == 9:
            incomplete = receipt['status'] == 'unproved'
            facts.update(projection_complete=not incomplete,
                         projection_reason='unprojected_l11b_der_precision' if incomplete else None)
    contract = _closed_form_expectation(proof['kind'], event, tables=tables, fields=fields, values=values,
        section_facts=facts, report_facts=report_facts)
    contract['part_ii'] = part_ii
    return contract


def l11b_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    if not isinstance(contract, dict) or type(contract.get('part_ii')) is not bool:
        return False
    if (isinstance(report, dict) and report.get('kind') in _L11B_CONTROL_KINDS
            and not l11b_controls_reviewed(report.get('builds'))):
        return False
    if not _closed_form_complete(section, report, contract, coverage, events, binding,
            primary_sequence=primary_sequence, kinds=('corporate-l11b-v1', 'corporate-l11b-hydrated-v2', *_L11B_CONTROL_KINDS)):
        return False
    return (contract['part_ii'] is binding['projection'].get('part_ii', False)
            and [table['name'] for table in section['tables']] ==
            ['/' + L11B_ROOT] + (['L11-B/debt', 'L11-B/equity'] if contract['part_ii'] else []) + ['L11-B/costs'])


def _apply_l11b(binding, section, observed_forms, *, root, payload, record, event, contracts=None):
    proof = binding['projection']
    builds = proof.get('builds') if isinstance(proof, dict) else None
    hydrated = isinstance(proof, dict) and proof.get('kind') in ('corporate-l11b-hydrated-v2', *_L11B_CONTROL_KINDS)
    # Call-time allowlist for both profiles: the hydrated observer resolves its
    # three roles per call, so an import-time snapshot would refuse a record the
    # observer just admitted after a mid-run rotation.
    current_urls = _core._current_urls()
    pins = (_core._corporate_pins(current_urls) if hydrated
            else _core._corporate_pins(current_urls[:2]))
    providers = set(current_urls) if hydrated else set(current_urls[:2])
    if (not isinstance(proof, dict) or set(proof) != ({'kind', 'builds', 'route', 'tables', 'part_ii'}
                                                                  if hydrated else {'kind', 'builds', 'route'})
            or proof['kind'] not in ('corporate-l11b-v1', 'corporate-l11b-hydrated-v2', *_L11B_CONTROL_KINDS)
            or (proof['kind'] in _L11B_CONTROL_KINDS and not l11b_controls_reviewed(builds))
            or not isinstance(builds, dict) or set(builds) != providers
            or set(pins) != providers
            or any(type(value) is not str or not re.fullmatch(r'[0-9a-f]{64}', value)
                   for value in [*builds.values(), *pins.values()])
            or builds != pins or proof['route'] != event['frame_url']
            or binding.get('paths') != [[L11B_ROOT]]
            or binding.get('grids') or binding.get('responses') or binding.get('dependencies')):
        raise _UnsupportedMetadata('unverified_corporate_l11b_binding')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier')))
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if type(literal) is str and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    if (proof['route'] not in (route, route + '?view=true')
            or record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or 'Induk' not in [form['name'] for form in observed_forms[:observed_forms.index(binding)]]
            or 'PreviousFormData' not in payload):
        raise _UnsupportedMetadata('unverified_corporate_l11b_submitted_lifecycle')
    previous = payload['PreviousFormData']
    if previous is not None:
        if type(previous) is not str:
            raise _UnsupportedMetadata('unverified_corporate_l11b_submitted_lifecycle')
        try:
            previous = _corporate_json(previous)
        except JsonSafetyError:
            raise _UnsupportedMetadata('unverified_corporate_l11b_submitted_lifecycle') from None
        if previous is not None and not isinstance(previous, dict):
            raise _UnsupportedMetadata('unverified_corporate_l11b_submitted_lifecycle')
    if hydrated:
        source_form = root.get(L11B_ROOT)
        null_profile = isinstance(source_form, dict) and any(
            source_form.get(name) is None for name in
            (*[key for key, _ in L11B_FIELDS], 'Ebitda25'))
        # Null hydration has its own non-migrated, original submitted parent
        # prerequisite; absence or an encoded previous form grants nothing.
        if null_profile and (payload.get('IsMigrated') is not False
                             or payload.get('LastSubmittedFormData', object()) is not None):
            raise _UnsupportedMetadata('unverified_corporate_l11b_hydrated_lifecycle')
        if (event.get('component_lifetime') is None or proof['route'] != route + '?view=true'
                or previous is not None
                or any(form.get('disabled') for form in observed_forms if form['name'] == 'Induk')
                or type(proof['part_ii']) is not bool or proof['tables'] != l11b_tables(proof['part_ii'])):
            raise _UnsupportedMetadata('unverified_corporate_l11b_hydrated_lifecycle')
        result = project_l11b_hydrated(root.get(L11B_ROOT), tax_type=fields.get('TaxTypeCode'),
                                        locale='id-ID', part_ii=proof['part_ii'],
                                        reviewed_der=proof['kind'] == L11B_DER_KIND)
        result['provenance'].extend({**_evidence(payload[key], [key]), 'container': ['Payload'],
                                    'rule': 'submitted-hydration-predicate'} for key in
                                   ('ReturnSheetStatusCode', 'ReturnSheetModel', 'PreviousFormData'))
        # Preserve the original typed non-migration predicate when supplied;
        # never invent it for the older hydrated non-null profile.
        if 'IsMigrated' in payload:
            if payload['IsMigrated'] is not False:
                raise _UnsupportedMetadata('unverified_corporate_l11b_hydrated_lifecycle')
            result['provenance'].append({**_evidence(payload['IsMigrated'], ['IsMigrated']),
                                         'container': ['Payload'],
                                         'rule': 'submitted-hydration-predicate'})
    else:
        result = project_l11b(root.get(L11B_ROOT), tax_type=fields.get('TaxTypeCode'), locale='id-ID')
    section['fields'] = result['fields']
    # Retain ALL original raw leaves, including omitted averages and metadata.
    section['tables'].extend(result['tables'])
    section['projection_complete'] = False
    section['projection_reason'] = ('unprojected_l11b_header_question' if hydrated
                                    else 'unprojected_l11b_lifecycle')
    if proof['kind'] in _L11B_CONTROL_KINDS:
        controls = _l11b_control_fields(root[L11B_ROOT], payload)
        if controls:
            section['fields'].extend(controls)
            incomplete_der = proof['part_ii'] and not result['der_exact']
            section.update(projection_complete=not incomplete_der,
                           projection_reason='unprojected_l11b_der_precision' if incomplete_der else None)
            for source, target in (('PeriodYear', 'TaxPeriodYear'), ('TIN', 'CollectorTin')):
                result['provenance'].append({**_evidence(payload[source], [source]),
                    'container': ['Payload'], 'rule': 'outer-baseFormData/input-text',
                    'destination': {'form': 'L11-B', 'field': target}})
            result['provenance'].append({**_evidence(root[L11B_ROOT]['IsDocumentListForm'],
                    [L11B_ROOT, 'IsDocumentListForm']), 'rule': 'submitted-boolean-to-string-radio',
                    'destination': {'form': 'L11-B', 'field': 'IsDocumentListForm'}})
    receipt = None
    if proof['kind'] == L11B_DER_KIND:
        receipt = _l11b_der_receipt(root[L11B_ROOT], proof['part_ii'])
        section['l11b_der_display'] = receipt
        if controls:
            incomplete = receipt['status'] == 'unproved'
            section.update(projection_complete=not incomplete,
                           projection_reason='unprojected_l11b_der_precision' if incomplete else None)
    for entry in result['provenance']:
        entry['response_sequence'] = event['sequence']
        entry.setdefault('container', ['Payload', 'CurrentFormData'])
    if contracts is not None:
        contracts['L11-B'] = _l11b_source_contract(root[L11B_ROOT], payload, event, proof)
    return {'form': 'L11-B', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance'],
            # A fractional saved Average makes the DER a non-binary fraction.
            # The exact raw operands stay in custody; the ratio stays partial.
            'der_exact': result.get('der_exact', True),
            **({'der_display': receipt} if receipt is not None else {})}
