"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re

import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _closed_form_complete,
    _closed_form_expectation,
)
from coretax_json import _CorporateNumber, _UnsupportedMetadata
from coretax_masa_bindings import _evidence, _number

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins pin/url calls in _l7_negative_profile (the
# observer/pin tests monkeypatch projection._current_urls/_corporate_pins), and
# for core-resident bridges that have not moved yet:
#   * L7_ROOT remains a core definition because the inline L7 branch of the
#     core apply_projections dispatcher and the induk slice both consume that
#     same canonical root constant;
#   * _integer is shared by the core apply_projections L7 branch, this slice and
#     the induk slice, and _year is core-defined beside it. Both stay core
#     bridges until the l7 apply/helper extraction in the endgame PR.
# l7 has no bind_corporate_reference_catalogs call and no inline project_l7
# self-call: the core dispatcher reaches project_l7/_l7_negative_profile through
# the core wrapper functions. The endgame removes these bridges once the inline
# L7 apply branch and the shared numeric/year helpers leave the compatibility core.
L7_ROOT = _core.L7_ROOT
_integer = _core._integer
_year = _core._year

L7_OWNER_CHAIN = ['rshshr-corporate-income-tax-return', 'rshshr-citr-l7-form',
                  'rsh-citr-l7-grid1', 'p-table', 'table']
L7_BODY = 'FiscalNetProfitAndLossCompensation'
L7_SUFFIXES = ('YearMinus4', 'YearMinus3', 'YearMinus2', 'YearMinus1', 'YearCurrent', 'YearNext')


def _l7_negative_profile(binding, *, root, payload, record, event, route, table):
    """Only a distinct capability plus final capture-owned facts admit negatives."""
    proof = binding.get('raw_negative_projection')
    fields = record.get('source_fields', {})
    # Call-time allowlist: the observer resolves pins per call, so the consumer
    # must compare against the same snapshot rather than an import-time one.
    current_urls = _core._current_urls()
    pins = _core._corporate_pins(current_urls)
    urls = set(current_urls)
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    if (not isinstance(proof, dict) or proof.get('kind') != 'corporate-l7-stable-negative-v1'
            or set(pins) != urls or set(proof.get('builds', {})) != urls
            or any(type(value) is not str or not re.fullmatch(r'[a-f0-9]{64}', value)
                   for mapping in (pins, proof['builds']) for value in mapping.values())
            or proof['builds'] != pins or proof['route'] != route + '?view=true'
            or proof['route'] != event['frame_url'] or proof['locale'] != 'id-ID'
            or proof['timezone'] != 'Asia/Jakarta'
            or proof['visibility_binding'] != 'current-induk-enabled-v1'
            or proof['tables'] != [{**table, 'owner_chain': L7_OWNER_CHAIN}]
            or event.get('component_lifetime') is None or event.get('corporate_l7_lifetime') is None
            or fields.get('TaxTypeCode') != 'ICT_RCIT' or fields.get('ReturnSheetTypeCode') != 'ICT_RCITR'
            or model is None or fields.get('ReturnSheetModel') != literal
            or payload.get('ReturnSheetModel') != model
            or root.get('TaxType') != 'ICT_RCIT'
            or any(key not in payload or payload[key] is not None
                   for key in ('PreviousFormData', 'LastSubmittedFormData'))
            or 'IsCarriedForward' in payload):
        raise _UnsupportedMetadata('unverified_corporate_l7_raw_negative_lifecycle')
    return proof


def _l7_source_contract(root, payload, event, kind):
    form, main = root[L7_ROOT], root['MainFormData']
    year = _year(payload['PeriodYear'])
    body = form[L7_BODY]
    first = next(i for i, row in enumerate(body) if _year(row['TaxYear']) == year)
    negative = _integer(main['NetIncomeBeforeTax']) < 0
    seq = event['sequence']
    values, rows = [], []

    def add(value, path, rule, destination, source=None):
        entry = {**_evidence(value, path), 'rule': rule, 'destination': destination,
                 'response_sequence': seq, 'container': ['Payload'] if source == 'primary'
                 else ['Payload', 'CurrentFormData']}
        if source is not None:
            entry['source'] = source
        values.append(entry)

    keys = ['TaxYear', 'FiscalNetProfitIncome', *['FiscalLossCompensation' + suffix for suffix in L7_SUFFIXES]]
    totals = ['TotalFiscalLossCompensation' + suffix for suffix in L7_SUFFIXES]
    for i, row in enumerate(body):
        replace = i == first and _integer(row['FiscalNetProfitIncome']) == 0
        rows.append([str(i + 1), str(row['TaxYear']),
            _number(main['NetIncomeBeforeTax'] if replace else row['FiscalNetProfitIncome'], 0, locale='id-ID'),
            *[_number(row[key], 0, locale='id-ID') for key in keys[2:]]])
        for col, key in enumerate(keys, 1):
            rule = ('literal-year' if col == 1 else 'submitted-first-current-year-zero-to-main'
                    if col == 2 and replace else 'angular-number-1.0-0-id')
            add(row[key], [L7_ROOT, L7_BODY, i, key], rule, {'table': 'L7', 'row': i, 'column': col})
    footer = ['JUMLAH', *[_number(form[key], 0, locale='id-ID') for key in totals]]
    for col, key in enumerate(totals, 3):
        add(form[key], [L7_ROOT, key], 'reconciled-reported-total/angular-number-1.0-0-id',
            {'table': 'L7', 'footer': 0, 'column': col})
    add(main['NetIncomeBeforeTax'], ['MainFormData', 'NetIncomeBeforeTax'],
        'submitted-stable-negative-main/raw-profit-identity' if negative else 'submitted-nonnegative-main-invariant',
        {'table': 'L7', 'row': first, 'column': 2})
    facts = {}
    if negative:
        for source, prefix, owner, names in (
                (main, ['MainFormData'], 'current', ('TaxYear', 'IsIncomeUnder', 'IsIncomeSolely', 'IsCarriedForward')),
                (root, [], 'current', ('TaxType',)),
                (payload, [], 'primary', ('PeriodYear', 'ReturnSheetStatusCode', 'ReturnSheetModel',
                                          'PreviousFormData', 'LastSubmittedFormData'))):
            for key in names:
                add(source[key], [*prefix, key], 'retained-original-raw-negative-predicate',
                    {'table': 'L7', 'control': 'stable-raw-negative'}, owner)
        facts = {'presence_facts': [{'response_sequence': seq, 'container': ['Payload'],
            'path': ['IsCarriedForward'], 'present': False, 'rule': 'outer-carry-absent/current-induk-enable'}]}
    table = {'name': 'L7', 'headers': l7_headers(year), 'rows': rows + [footer],
             'footer': [footer], 'footer_spans': [[3, 1, 1, 1, 1, 1, 1]],
             'body_row_count': len(body), 'source_total': len(body), 'complete': True}
    return _closed_form_expectation(kind, event, tables=[table], fields=[], values=values, report_facts=facts)


def l7_headers(year):
    return ['NO.', 'LABA (RUGI) NETTO FISKAL / TAHUN/BAGIAN TAHUN PAJAK',
            'LABA (RUGI) NETTO FISKAL / NILAI (Rp)',
            *[f'KOMPENSASI KERUGIAN FISKAL / Y-{offset} / NILAI (Rp)' for offset in (4, 3, 2, 1)],
            f'KOMPENSASI KERUGIAN FISKAL / {year} / TAHUN PAJAK INI - NILAI (Rp)',
            'KOMPENSASI KERUGIAN FISKAL / Y+1 / TAHUN PAJAK BERJALAN - NILAI (Rp)']


def l7_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    return _closed_form_complete(section, report, contract, coverage, events, binding,
        primary_sequence=primary_sequence, kinds=('corporate-l7-v1', 'corporate-l7-stable-negative-v1'))


def project_l7(form, *, main_form, period_year, headers, footer_spans, tax_type, locale):
    """Caller proves submitted initialization, current source, loaded pins and route.

    Nonnegative inputs retain the legacy initialization rule. Negative inputs
    require the closed current-main subset and raw first-profit identity below;
    callers independently prove Payload absence/null predicates and continuous
    capture-owned lifetime. This pure calculation grants no native admission.
    Preserve reported totals only after proving equality with the six ordered
    JS reductions. Exact integral operands and partial sums avoid float guesses.
    """
    year = _year(period_year)
    if (type(period_year) is not _CorporateNumber or str(year) != period_year
            or tax_type not in ('ICT_RCIT', 'ICT_ROGCIT') or locale != 'id-ID'
            or headers != l7_headers(year) or footer_spans != [[3, 1, 1, 1, 1, 1, 1]]):
        raise _UnsupportedMetadata('unverified_corporate_l7_structure')
    total_keys = ['TotalFiscalLossCompensation' + suffix for suffix in L7_SUFFIXES]
    row_keys = ['TaxYear', 'FiscalNetProfitIncome'] + ['FiscalLossCompensation' + suffix for suffix in L7_SUFFIXES]
    if (not isinstance(form, dict) or set(form) != {L7_BODY, *total_keys}
            or not isinstance(form[L7_BODY], list) or not form[L7_BODY]
            or any(not isinstance(row, dict) or set(row) != set(row_keys) for row in form[L7_BODY])
            or not isinstance(main_form, dict) or 'NetIncomeBeforeTax' not in main_form):
        raise _UnsupportedMetadata('unsupported_corporate_l7_source_shape')
    main_value = main_form['NetIncomeBeforeTax']
    main_number = _integer(main_value)
    negative = main_number < 0
    if negative and (tax_type != 'ICT_RCIT'
            or any(key not in main_form for key in ('IsIncomeUnder', 'IsIncomeSolely', 'IsCarriedForward', 'TaxYear'))
            or main_form['IsIncomeSolely'] is not None
            or _integer(main_form['IsIncomeUnder']) != 0
            or _integer(main_form['IsCarriedForward']) != 1
            or type(main_form['TaxYear']) is not _CorporateNumber
            or _year(main_form['TaxYear']) != year):
        raise _UnsupportedMetadata('unverified_corporate_l7_main_lifecycle')
    years = [_year(row['TaxYear']) for row in form[L7_BODY]]
    if year not in years:
        # Pinned child dereferences find(currentYear) when main first changes.
        raise _UnsupportedMetadata('unverified_corporate_l7_current_year_row')
    first_current = years.index(year)
    if negative and _integer(form[L7_BODY][first_current]['FiscalNetProfitIncome']) != main_number:
        raise _UnsupportedMetadata('unverified_corporate_l7_raw_profit_identity')
    totals, rows, provenance = [0] * 6, [], []
    for index, source in enumerate(form[L7_BODY]):
        values = [_integer(source[key]) for key in row_keys[1:]]
        for column, value in enumerate(values[1:]):
            totals[column] += value
            if abs(totals[column]) > _MAX_INTEGER:
                raise _UnsupportedMetadata('unsafe_corporate_l7_ordered_total')
        profit = main_value if index == first_current and values[0] == 0 else source['FiscalNetProfitIncome']
        rendered = [str(index + 1), str(source['TaxYear']),
                    _number(profit, 0, locale=locale),
                    *[_number(source[key], 0, locale=locale) for key in row_keys[2:]]]
        rows.append(rendered)
        for column, key in enumerate(row_keys, 1):
            entry = _evidence(source[key], [L7_ROOT, L7_BODY, index, key])
            entry.update(destination={'table': 'L7', 'row': index, 'column': column},
                         rule='literal-year' if key == 'TaxYear' else 'angular-number-1.0-0-id')
            if index == first_current and key == 'FiscalNetProfitIncome' and values[0] == 0:
                entry['rule'] = 'submitted-first-current-year-zero-to-main'
            provenance.append(entry)
    footer = ['JUMLAH']
    for column, key in enumerate(total_keys):
        if _integer(form[key]) != totals[column]:
            raise _UnsupportedMetadata('unreconciled_corporate_l7_reported_total')
        footer.append(_number(form[key], 0, locale=locale))
        entry = _evidence(form[key], [L7_ROOT, key])
        entry.update(destination={'table': 'L7', 'footer': 0, 'column': column + 3},
                     rule='reconciled-reported-total/angular-number-1.0-0-id')
        provenance.append(entry)
    main_entry = _evidence(main_value, ['MainFormData', 'NetIncomeBeforeTax'])
    main_entry.update(rule=('submitted-stable-negative-main/raw-profit-identity' if negative
                            else 'submitted-nonnegative-main-invariant'),
                      destination={'table': 'L7', 'row': first_current, 'column': 2})
    provenance.append(main_entry)
    count = len(rows)
    return {'table': {'name': 'L7', 'headers': list(headers), 'rows': rows + [footer],
                     'footer': [footer], 'footer_spans': [[3, 1, 1, 1, 1, 1, 1]],
                     'body_row_count': count, 'source_total': count, 'complete': True},
            'provenance': provenance}
