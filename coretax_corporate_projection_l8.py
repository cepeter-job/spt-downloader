"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re
from copy import deepcopy

from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _closed_form_complete,
    _closed_form_expectation,
)
from coretax_json import ORIGIN, _CorporateNumber, _UnsupportedMetadata
from coretax_masa_bindings import _evidence, _number

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins pin/url verification in _apply_l8 (the
# observer/pin tests monkeypatch projection._current_urls and
# projection._corporate_pins), and for a core-resident shared helper:
#   * _l8_integer is core-defined and shared by this slice and the induk
#     slice (induk aliases _core._l8_integer for underpayment and L7 carry
#     checks), so it stays a core bridge until the endgame shared-helper
#     extraction.
# The l8 apply already lives in this slice: the core apply_projections
# dispatcher reaches _apply_l8 through the core wrapper, and project_l8 is a
# local same-module call. l8 has no bind_corporate_reference_catalogs call and
# no inline _core.project_l8 self-call. The endgame removes the _l8_integer
# bridge once shared numeric helpers leave the compatibility core.
_l8_integer = _core._l8_integer

L8_ROOT = 'CalculationFacilitiesIncomeTaxRateReduction'
L8_HEADERS = ['NO.', 'DESKRIPSI', 'AMOUNT (Rupiah)']
_L8_GROUP = ('PERHITUNGAN FASILITAS PENGURANGAN TARIF PPh BAGI WAJIB PAJAK BADAN DALAM NEGERI '
             'BERDASARKAN PASAL 31E AYAT (1) UNDANG-UNDANG PPh')
_L8_KEYS = (
    'GrossTurnOver',
    'TaxableIncomeShareOfGrossCirculationGrantedFacility',
    'TaxableIncomeShareOfGrossCirculationNotGrantedFacility',
    'IncomeTaxPayableFromTaxableIncomeShareOfGrossCirculationGrantedFacility',
    'IncomeTaxPayableFromTaxableIncomeShareOfGrossCirculationNotGrantedFacility',
    'TotalIncomeTax',
)
_L8_CAPTIONS = (
    'Jumlah Peredaran Bruto',
    'Penghasilan Kena Pajak',
    'Penghasilan Kena Pajak dari bagian peredaran bruto yang memperoleh fasilitas',
    'Penghasilan Kena Pajak dari bagian peredaran bruto yang tidak memperoleh fasilitas',
    'Pajak Terutang',
    'PPh Terutang atas Penghasilan Kena Pajak dari bagian peredararan bruto yang memperoleh fasilitas',
    'PPh Terutang atas Penghasilan Kena Pajak dari bagian peredararan bruto yang tidak memperoleh fasilitas',
)
_L8_SPANS = ((1, 2), (1, 1, 1), (1, 2), (1, 1, 1), (1, 1, 1), (1, 2), (1, 1, 1), (1, 1, 1))


def _apply_l8(binding, section, observed_forms, *, root, payload, record, event, contracts=None):
    proof = binding['projection']
    if (not isinstance(proof, dict)
            or set(proof) != {'kind', 'builds', 'route', 'locale', 'timezone', 'tables'}
            or proof['kind'] != 'corporate-l8-v1'
            or proof['builds'] != _core._corporate_pins(_core._current_urls())
            or proof['route'] != event['frame_url'] or proof['locale'] != 'id-ID'
            or proof['timezone'] != 'Asia/Jakarta' or binding.get('paths') != [[L8_ROOT]]
            or binding.get('grids', []) or binding.get('responses', []) or binding.get('dependencies', [])
            or event.get('component_lifetime') is None or event.get('corporate_l8_lifetime') is None):
        raise _UnsupportedMetadata('unverified_corporate_l8_semantic_binding')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    main = root.get('MainFormData')
    if (proof['route'] != route or record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]
            or not isinstance(main, dict) or main.get('TaxRate') != 'TX03'
            or ('TaxRate' in payload and payload['TaxRate'] != main.get('TaxRate'))
            or any(key not in payload or payload[key] is not None
                   for key in ('PreviousFormData', 'LastSubmittedFormData'))
            or any(root.get(key) is not None for key in ('CalculationOfFiscalLossCompensation',
                   'L13AListOfTaxFacilityInInvestment', 'L13BListOfAdditionalGrossIncomeDeduction'))):
        raise _UnsupportedMetadata('unverified_corporate_l8_fresh_submitted_lifecycle')
    flags = ('IsCarriedForward', 'IsNetIncomeReduction', 'IsInvestmentOtherIncome',
             'IsGrossIncomeVocational', 'IsGrossIncomeResearch')
    # Source contract: visibility flags live on MainFormData. The outer payload
    # copy is optional; when present it must agree with the main owner.
    if any(type(main.get(key)) is not _CorporateNumber or main[key] != '0' for key in flags):
        raise _UnsupportedMetadata('unverified_corporate_l8_visibility_flags')
    if any(key in payload and (type(payload[key]) is not _CorporateNumber
                               or payload[key] != main[key]) for key in flags):
        raise _UnsupportedMetadata('unverified_corporate_l8_visibility_flags')
    for source, start, end in ((main, 'AccountingPeriodStart', 'AccountingPeriodEnd'),
                                (payload, 'PeriodMonthStart', 'PeriodMonthEnd')):
        if (type(source.get(start)) is not _CorporateNumber or source[start] != '1'
                or type(source.get(end)) is not _CorporateNumber or source[end] != '12'):
            raise _UnsupportedMetadata('unverified_corporate_l8_original_annual_bounds')
    zeros = ('TotalNetIncomeReduction', 'TotalGrossIncomeVocational',
             'TotalCarriedForward', 'TotalGrossIncomeResearch')
    net = _l8_integer(main.get('NetIncomeBeforeTax'))
    # A loss-making return clamps the taxable base to zero: the 31E facility
    # branch is inert and fiscal net income keeps the reported loss. A
    # non-negative return keeps the reviewed thousand-mask fixed point.
    taxable = 0 if net < 0 else net - net % 1000
    if (any(_l8_integer(main.get(key)) != 0 for key in zeros)
            or _l8_integer(main.get('FiscalNetIncomeAfterTax')) != net
            or _l8_integer(main.get('TaxableIncome')) != taxable):
        raise _UnsupportedMetadata('unreconciled_corporate_l8_original_main_fixed_points')
    tables = proof['tables']
    structure = {'form': 'L8', 'component': 'rsh-citr-l8-form-grid1', 'groups': [_L8_GROUP]}
    if (not isinstance(tables, list) or len(tables) != 1 or not isinstance(tables[0], dict)
            or set(tables[0]) != {'component', 'headers', 'footer_spans', 'source_structure'}
            or tables[0]['component'] != structure['component'] or tables[0]['source_structure'] != structure):
        raise _UnsupportedMetadata('unverified_corporate_l8_grid_owner')
    result = project_l8(root.get(L8_ROOT), main_form=main, period_year=payload.get('PeriodYear'),
        headers=tables[0]['headers'], footer_spans=tables[0]['footer_spans'],
        tax_type=fields.get('TaxTypeCode'), locale=proof['locale'])
    # Keep every original fixed-point operand/control, including overwritten
    # outer/main annual and rate inputs. Never replace captured values by net.
    retained = {(entry['source'], tuple(entry['path'])) for entry in result['provenance']}
    for source, values, prefix, keys in (
            ('current', main, ['MainFormData'], ('NetIncomeBeforeTax', 'FiscalNetIncomeAfterTax',
                'TaxableIncome', *zeros, *flags, 'AccountingPeriodStart', 'AccountingPeriodEnd', 'TaxRate')),
            ('primary', payload, [], (*flags, 'PeriodMonthStart', 'PeriodMonthEnd', 'TaxRate',
                'PreviousFormData', 'LastSubmittedFormData'))):
        for key in keys:
            if key not in values:
                continue
            path = prefix + [key]
            if (source, tuple(path)) in retained:
                continue
            entry = _evidence(values[key], path)
            entry.update(source=source, destination={'table': 'L8', 'control': 'original-fixed-point'},
                         rule='retained-original-submitted-fixed-point')
            result['provenance'].append(entry)
    section['tables'] = [result['table']]
    for entry in result['provenance']:
        entry.update(response_sequence=event['sequence'],
                     container=['Payload'] if entry['source'] == 'primary' else ['Payload', 'CurrentFormData'])
    if contracts is not None:
        contracts['L8'] = _l8_source_contract(root, payload, event)
    return {'form': 'L8', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance']}


def _l8_source_contract(root, payload, event):
    form, main = root[L8_ROOT], root['MainFormData']
    seq, values = event['sequence'], []
    amounts = [_number(form[key], 0, locale='id-ID') for key in _L8_KEYS]
    body = [['1.', _L8_CAPTIONS[0]], ['', _L8_CAPTIONS[0], amounts[0]],
            ['2.', _L8_CAPTIONS[1]], ['', _L8_CAPTIONS[2], amounts[1]], ['', _L8_CAPTIONS[3], amounts[2]],
            ['3.', _L8_CAPTIONS[4]], ['', _L8_CAPTIONS[5], amounts[3]], ['', _L8_CAPTIONS[6], amounts[4]]]
    footer = ['', 'Jumlah PPh Terutang', amounts[-1]]
    destinations = [{'table': 'L8', 'row': row, 'column': 2} for row in (1, 3, 4, 6, 7)]
    destinations.append({'table': 'L8', 'footer': 0, 'column': 2})

    def add(value, path, rule, *, source='current', **facts):
        values.append({**_evidence(value, path), 'source': source, 'rule': rule, **facts,
                       'response_sequence': seq, 'container': ['Payload'] if source == 'primary'
                       else ['Payload', 'CurrentFormData']})

    for i, key in enumerate(_L8_KEYS):
        add(form[key], [L8_ROOT, key], 'reconciled-captured/input-number-integer-id',
            destination=destinations[i], **({'also_supports': [destinations[-1]]} if i in (3, 4) else {}))
    for key in ('TaxableIncome', 'TotalGrossIncomeResearch'):
        add(main[key], ['MainFormData', key], 'reconciled-original-main-input', destinations=destinations[1:])
    add(main['TaxYear'], ['MainFormData', 'TaxYear'], 'matched-original-rate-and-header-years',
        destination={'table': 'L8', 'control': 'rate-year'})
    add(payload['PeriodYear'], ['PeriodYear'], 'matched-original-rate-and-header-years',
        source='primary', destination={'table': 'L8', 'control': 'header-year'})
    if 'ExchangeRateValue' in form:
        add(form['ExchangeRateValue'], [L8_ROOT, 'ExchangeRateValue'], 'retained-unused-rupiah-source-control',
            destination={'table': 'L8', 'control': 'unused-rupiah-exchange-rate'})
    flags = ('IsCarriedForward', 'IsNetIncomeReduction', 'IsInvestmentOtherIncome',
             'IsGrossIncomeVocational', 'IsGrossIncomeResearch')
    for source, original, prefix, keys in (
            ('current', main, ['MainFormData'], ('NetIncomeBeforeTax', 'FiscalNetIncomeAfterTax',
                'TotalNetIncomeReduction', 'TotalGrossIncomeVocational', 'TotalCarriedForward',
                *flags, 'AccountingPeriodStart', 'AccountingPeriodEnd', 'TaxRate')),
            ('primary', payload, [], (*flags, 'PeriodMonthStart', 'PeriodMonthEnd', 'TaxRate',
                                      'PreviousFormData', 'LastSubmittedFormData'))):
        for key in keys:
            if key in original:
                add(original[key], prefix + [key], 'retained-original-submitted-fixed-point',
                    source=source, destination={'table': 'L8', 'control': 'original-fixed-point'})
    table = {'name': 'L8', 'group': _L8_GROUP, 'headers': list(L8_HEADERS),
             'rows': body + [footer], 'footer': [footer], 'footer_spans': [[1, 1, 1]],
             'body_spans': [list(spans) for spans in _L8_SPANS],
             'body_rowspans': [[1] * len(row) for row in body],
             'source_structure': {'form': 'L8', 'component': 'rsh-citr-l8-form-grid1', 'groups': [_L8_GROUP]},
             'pages': 1, 'body_row_count': 8, 'source_total': 8, 'complete': True}
    return _closed_form_expectation('corporate-l8-v1', event, tables=[table], fields=[], values=values)


def l8_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    return _closed_form_complete(section, report, contract, coverage, events, binding,
        primary_sequence=primary_sequence, kinds=('corporate-l8-v1',))


def project_l8(form, *, main_form, period_year, headers, footer_spans, tax_type, locale):
    """Pure projection, never native admission or proof of stable main inputs.

    Caller proves loaded sources, current data, final original main operands and
    effective grid rate 1 throughout the relevant Rupiah lifecycle. The parent's
    optional captured exchange control cannot prove the grid rate. Preserve
    reported values only when initialization and recalculation agree; the
    reviewed integer bound makes the supported 11% multiplication exact.
    """
    if (tax_type != 'ICT_RCIT' or locale != 'id-ID' or headers != L8_HEADERS
            or footer_spans != [[1, 1, 1]]
            or any(type(span) is not int for span in footer_spans[0])):
        raise _UnsupportedMetadata('unverified_corporate_l8_structure')
    required = set(_L8_KEYS)
    if (not isinstance(form, dict) or set(form) not in (required, required | {'ExchangeRateValue'})
            or not isinstance(main_form, dict)
            or not {'TaxYear', 'TaxableIncome', 'TotalGrossIncomeResearch'} <= set(main_form)
            or ('ExchangeRateValue' in form and form['ExchangeRateValue'] is not None
                and type(form['ExchangeRateValue']) is not _CorporateNumber)):
        raise _UnsupportedMetadata('unsupported_corporate_l8_source_shape')
    if (type(period_year) is not _CorporateNumber or not re.fullmatch(r'[0-9]{4}', period_year)
            or not 2020 <= int(period_year) <= 2100
            or type(main_form['TaxYear']) is not _CorporateNumber or main_form['TaxYear'] != period_year):
        raise _UnsupportedMetadata('unverified_corporate_l8_rate_year')
    values = [_l8_integer(form[key]) for key in _L8_KEYS]
    taxable = _l8_integer(main_form['TaxableIncome'])
    research = _l8_integer(main_form['TotalGrossIncomeResearch'])
    if research != 0 or values[0] < 0:
        raise _UnsupportedMetadata('unverified_corporate_l8_branch')
    if taxable > 0:
        # 31E-eligible branch: reviewed turnover bound, thousand mask, 11%.
        if values[0] > 4800000000:
            raise _UnsupportedMetadata('unverified_corporate_l8_branch')
        masked = taxable - taxable % 1000
        tax = (masked // 100) * 11
    else:
        # No taxable base (loss or nil): the facility rows are inert zeros and
        # the captured turnover is reported exactly, never rounded.
        masked = tax = 0
    if values[1:5] != [masked, 0, tax, 0]:
        raise _UnsupportedMetadata('unreconciled_corporate_l8_reported_values')
    if values[5] != values[3] + values[4] or values[5] != tax:
        raise _UnsupportedMetadata('unreconciled_corporate_l8_reported_total')

    rendered = [_number(form[key], 0, locale=locale) for key in _L8_KEYS]
    body = [
        ['1.', _L8_CAPTIONS[0]], ['', _L8_CAPTIONS[0], rendered[0]],
        ['2.', _L8_CAPTIONS[1]], ['', _L8_CAPTIONS[2], rendered[1]], ['', _L8_CAPTIONS[3], rendered[2]],
        ['3.', _L8_CAPTIONS[4]], ['', _L8_CAPTIONS[5], rendered[3]], ['', _L8_CAPTIONS[6], rendered[4]],
    ]
    footer = ['', 'Jumlah PPh Terutang', rendered[5]]
    destinations = [{'table': 'L8', 'row': row, 'column': 2} for row in (1, 3, 4, 6, 7)]
    destinations.append({'table': 'L8', 'footer': 0, 'column': 2})
    provenance = []
    for index, key in enumerate(_L8_KEYS):
        entry = _evidence(form[key], [L8_ROOT, key])
        entry.update(source='current', destination=deepcopy(destinations[index]),
                     rule='reconciled-captured/input-number-integer-id')
        if index in (3, 4):
            entry['also_supports'] = [deepcopy(destinations[-1])]
        provenance.append(entry)
    for key in ('TaxableIncome', 'TotalGrossIncomeResearch'):
        entry = _evidence(main_form[key], ['MainFormData', key])
        entry.update(source='current', destinations=deepcopy(destinations[1:]),
                     rule='reconciled-original-main-input')
        provenance.append(entry)
    for value, path, source, control in (
            (main_form['TaxYear'], ['MainFormData', 'TaxYear'], 'current', 'rate-year'),
            (period_year, ['PeriodYear'], 'primary', 'header-year')):
        entry = _evidence(value, path)
        entry.update(source=source, destination={'table': 'L8', 'control': control},
                     rule='matched-original-rate-and-header-years')
        provenance.append(entry)
    if 'ExchangeRateValue' in form:
        entry = _evidence(form['ExchangeRateValue'], [L8_ROOT, 'ExchangeRateValue'])
        entry.update(source='current', destination={'table': 'L8', 'control': 'unused-rupiah-exchange-rate'},
                     rule='retained-unused-rupiah-source-control')
        provenance.append(entry)
    return {'table': {'name': 'L8', 'group': _L8_GROUP, 'headers': list(headers),
                     'rows': body + [footer], 'footer': [footer], 'footer_spans': [[1, 1, 1]],
                     'body_spans': [list(spans) for spans in _L8_SPANS],
                     'body_rowspans': [[1] * len(row) for row in body],
                     'source_structure': {'form': 'L8', 'component': 'rsh-citr-l8-form-grid1',
                                          'groups': [_L8_GROUP]},
                     'pages': 1, 'body_row_count': 8, 'source_total': 8, 'complete': True},
            'provenance': provenance}
