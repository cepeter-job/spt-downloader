"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re

from coretax_contract_literals import BALANCE_SHEET_SECTION, TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _closed_form_complete,
    _closed_form_expectation,
    coerce_ordered_sum,
)
from coretax_json import ORIGIN, _CorporateNumber, _UnsupportedMetadata
from coretax_masa_bindings import _decimal, _evidence, _number, _presence_evidence

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins seam in _apply_l1a and for the L1-D balance
# layouts still owned by the unmigrated l1d slice (moved in the l1d vertical).
_L1D_BALANCE_ROWS = _core._L1D_BALANCE_ROWS
_L1D_FIELDS = _core._L1D_FIELDS
_L1D_HEADERS = _core._L1D_HEADERS
_L1D_MASKS = _core._L1D_MASKS

# Submitted BC01 L1-A layout, independently observed on the owned Coretax panel.
L1A_KIND = 'corporate-l1a-submitted-v1'
L1A_ROOT = 'L1aFormData'
L1A_WIDTHS = (10, 3, 3)
L1A_COUNTS = (47, 33, 29)
_L1A_ORDER = ('Penjualan', 4002, 4003, 4004, 'Dikurangi :', 4011, 4012, 4013, 4020,
    'Harga Pokok Penjualan (HPP)', 5001, 5003, 5007, 5008, 5009, 5020, 4300, 4199,
    'Beban Usaha', *range(5311, 5323), 5399, 5400, 4500, 'Pendapatan Non Usaha',
    4501, 4503, 4511, 4599, 4600, 'Beban Non Usaha', 5405, 5409, 5421, 5499, 5500, 4700)
_L1A_SUBTOTALS = {4004, 4020, 5020, 4300, 5400, 4500, 4600, 5500, 4700}
_L1A_BALANCES = (
    (('Aset Lancar', (1101, 1122, 1123, 1124, 1125, 1131, 1181, 1200, 1401, 1421, 1423, 1405, 1422, 1499)),
     ('Aset Tidak Lancar', (1501, 1520, 1523, 1524, 1529, 1530, 1531, 1533, 1534, 1551, 1599,
                           1600, 1601, 1611, 1651, 1658, 1698))),
    (('Liabilitas Jangka Pendek', (2102, 2103, 2111, 2186, 2187, 2191, 2192, 2195, 2201, 2202, 2203, 2228)),
     ('Liabilitas Jangka Panjang', (2301, 2303, 2304, 2312, 2322, 2321, 2998, 2999)),
     ('Ekuitas', (3102, 3120, 3200, 3297, 3298, 3299))),
)
_L1A_BALANCE_CAPTIONS = {
    1131: 'Cadangan Kerugian Penurunan Nilai - Aset Tidak Lancar',
    1421: 'Biaya Dibayar di Muka',
    1405: 'Aset yang Dimiliki Untuk Dijual',
    1422: 'Pendapatan Diterima di Muka',
    1520: 'Properti Investasi',
    1523: 'Tanah dan Bangunan',
    1524: 'Dikurangi : Akumulasi Penyusutan-Tanah dan Bangunan',
    1529: 'Aset Tetap Lainnya',
    1530: 'Dikurangi : Akumulasi Penyusutan-Aset Tetap Lainnya',
    1531: 'Aset Biologis',
    1533: 'Aset Hak Guna',
    1534: 'Dikurangi: Akumulasi Penyusutan - Aset Hak Guna',
    2312: 'Liabilitas Sewa Jangka Pendek',
}
_L1A_SIGN_REVERSED_ASSETS = {1131, 1524, 1530, 1534, 1601, 1658}
_L1A_TREE_FIELDS = (*_L1D_FIELDS[:6], 'CorrectionCode', _L1D_FIELDS[-1])


def _apply_l1a(binding, section, observed_forms, *, root, payload, record, event, contracts):
    proof = binding.get('projection')
    if (not isinstance(proof, dict)
            or set(proof) != {'kind', 'builds', 'route', 'locale', 'timezone', 'tables', 'visibility_binding'}
            or proof['kind'] != L1A_KIND or proof['builds'] != _core._corporate_pins(_core._current_urls())
            or len(proof['builds']) != 3 or proof['route'] != event.get('frame_url')
            or proof['locale'] != 'id-ID' or proof['timezone'] != 'Asia/Jakarta'
            or proof['visibility_binding'] != 'current-induk-enabled-v1'
            or binding.get('paths') != [[L1A_ROOT]]
            or any(binding.get(k) for k in ('grids', 'responses', 'dependencies'))
            or event.get('component_lifetime') is None):
        raise _UnsupportedMetadata('unverified_corporate_l1a_binding')
    fields, main = record.get('source_fields', {}), root.get('MainFormData')
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    year, tin = payload.get('PeriodYear'), payload.get('TIN')
    if (proof['route'] != route or record.get('source_status') != 'SPT Dilaporkan'
            or fields.get('TaxTypeCode') != 'ICT_RCIT' or fields.get('ReturnSheetTypeCode') != 'ICT_RCITR'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or payload.get('IsMigrated') is not False
            or 'PreviousFormData' not in payload or payload['PreviousFormData'] is not None
            or not isinstance(main, dict) or main.get('BusinessClassification') != 'BC01'
            or payload.get('BusinessClassification', 'BC01') != 'BC01'
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]
            or type(year) is not _CorporateNumber or not re.fullmatch(r'[0-9]{4}', year)
            or type(main.get('TaxYear')) is not _CorporateNumber or main['TaxYear'] != year
            or type(tin) is not str or not re.fullmatch(r'[0-9]{16}', tin)
            or main.get('Tin') != tin or not event.get('scope') or event['scope'][0] != tin):
        raise _UnsupportedMetadata('unverified_corporate_l1a_submitted_lifecycle')
    known_tables = [{**l1a_source_structure(i), 'headers': _L1D_HEADERS[i], 'footer_spans': [[1] * width],
                     'body_rows': L1A_COUNTS[i]} for i, width in enumerate(L1A_WIDTHS)]
    if proof['tables'] != known_tables:
        raise _UnsupportedMetadata('unverified_corporate_l1a_tables')
    result = project_l1a(root.get(L1A_ROOT))
    form_fields = [
        {'group': 'HEADER', 'field': 'TaxYear', 'label': 'Tahun Pajak', 'value': str(year)},
        {'group': 'HEADER', 'field': 'TaxpayerIdentificationNumber', 'label': 'Nomor Identitas WP', 'value': tin},
    ]
    for entry in result['provenance']:
        entry.update(response_sequence=event['sequence'], container=['Payload', 'CurrentFormData'])
    for key, target in (('TaxYear', 'TaxYear'), ('Tin', 'TaxpayerIdentificationNumber'),
                        ('BusinessClassification', 'classification')):
        result['provenance'].append({**_evidence(main[key], ['MainFormData', key]),
            'destination': {'form': 'L1-A', 'control': target}, 'rule': 'verified-current-induk',
            'response_sequence': event['sequence'], 'container': ['Payload', 'CurrentFormData']})
    if contracts is not None:
        contracts['L1-A'] = _closed_form_expectation(L1A_KIND, event, tables=result['tables'],
            fields=form_fields, values=result['provenance'], report_facts={'visibility_binding': proof['visibility_binding']})
    section.update(tables=result['tables'], fields=form_fields)
    return {'form': 'L1-A', 'kind': L1A_KIND, 'builds': dict(proof['builds']), 'route': proof['route'],
            'visibility_binding': proof['visibility_binding'], 'values': result['provenance']}


def _l1a_money(value):
    if value is None:
        return None
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l1a_number')
    number = _decimal(value)
    if abs(number) > _MAX_INTEGER or number != number.to_integral_value():
        raise _UnsupportedMetadata('unsupported_corporate_l1a_precision')
    return int(number)


def l1a_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    return _closed_form_complete(section, report, contract, coverage, events, binding,
        primary_sequence=primary_sequence, kinds=(L1A_KIND,))


def l1a_source_structure(index):
    return {'form': 'L1-A', 'component': f'rsh-citr-l1a-grid{index + 1}',
            'groups': ['A. LAPORAN LABA RUGI' if index == 0 else BALANCE_SHEET_SECTION]}


def project_l1a(form):
    '''Render the observed BC01 three-table grid from the original current DTO.'''
    roots = ('L1aTreeData', 'L1aTreeTotalRow', 'L1aAssets', 'L1aLiabilitiesAndEquity')
    if not isinstance(form, dict) or set(form) != set(roots):
        raise _UnsupportedMetadata('unsupported_corporate_l1a_shape')
    indexes, evidence = {}, []
    account_codes = {code for code in _L1A_ORDER if type(code) is int}
    captions = {int(code): caption for layout in _L1D_BALANCE_ROWS for _, _, code, caption, _ in layout if code}
    captions.update(_L1A_BALANCE_CAPTIONS)

    def entry(value, path, destination, rule='literal-source', *, missing=False):
        item = _presence_evidence(value, [L1A_ROOT, *path], missing=missing)
        evidence.append({**item, 'destination': destination, 'rule': rule})

    def ordered_sum(values):
        return coerce_ordered_sum(values, code='unsafe_corporate_l1a_ordered_sum')

    def verify_node(data, *, footer=False):
        # Submitted BC01 returns can carry canonical account identifiers as
        # JSON strings. Keep the original token type in provenance.
        if (not isinstance(data, dict)
                or set(data) - {*_L1A_TREE_FIELDS, 'AccountCode', 'Description', 'RowOptions'}
                or type(data.get('AccountCode')) not in (str, _CorporateNumber)
                or not re.fullmatch(r'[1-9][0-9]{3}', data['AccountCode'])
                or type(data.get('Description')) is not str or not data['Description'].strip()):
            raise _UnsupportedMetadata('unsupported_corporate_l1a_account')
        code = int(data['AccountCode'])
        if (footer and code != 4800 or not footer and code not in account_codes
                or data.get('RowOptions') != {'IsShowAdd': False, 'IsShowEdit': not footer and code not in _L1A_SUBTOTALS,
                                             'IsShowDelete': False}
                or any(type(v) is not bool for v in data['RowOptions'].values())):
            raise _UnsupportedMetadata('unsupported_corporate_l1a_options')
        correction = data.get('CorrectionCode')
        if (correction is not None and (not isinstance(correction, list) or len(correction) > 100
                or any(type(value) is not str for value in correction))
                or code in _L1A_SUBTOTALS | {4800} and correction):
            raise _UnsupportedMetadata('unsupported_corporate_l1a_correction')
        for field in _L1D_FIELDS:
            amount = _l1a_money(data.get(field))
            if amount is None and (footer or field in ('NonFinal', 'FinalAmount')):
                raise _UnsupportedMetadata('missing_corporate_l1a_required_amount')
        return code

    def walk(items, path, depth=0):
        if not isinstance(items, list) or depth > 10 or len(items) > len(account_codes):
            raise _UnsupportedMetadata('unsupported_corporate_l1a_tree')
        for i, item in enumerate(items):
            if not isinstance(item, dict) or set(item) - {'Data', 'Children', 'Expanded'}:
                raise _UnsupportedMetadata('unsupported_corporate_l1a_node')
            code = verify_node(item.get('Data'))
            if code in indexes:
                raise _UnsupportedMetadata('duplicate_corporate_l1a_account')
            indexes[code] = item['Data'], [*path, i, 'Data']
            if item.get('Children') is not None:
                walk(item['Children'], [*path, i, 'Children'], depth + 1)

    walk(form[roots[0]], [roots[0]])
    if set(indexes) != account_codes:
        raise _UnsupportedMetadata('missing_corporate_l1a_account')
    total = form[roots[1]]
    verify_node(total, footer=True)
    for field in _L1D_FIELDS:
        if _l1a_money(total[field]) != ordered_sum(
                _l1a_money(indexes[code][0].get(field)) or 0 for code in (4500, 4700)):
            raise _UnsupportedMetadata('unreconciled_corporate_l1a_income_total')

    def tree_row(data, path, row_index=None):
        code = int(data['AccountCode'])
        destination = {'table': 'L1-A/tree', **({'footer': 0} if row_index is None else {'row': row_index})}
        row = [str(code), data['Description']]
        for col, field in enumerate(('AccountCode', 'Description')):
            entry(data[field], [*path, field], {**destination, 'column': col})
        entry(data['RowOptions']['IsShowEdit'], [*path, 'RowOptions', 'IsShowEdit'],
              destination, 'subtotal-display-mask')
        for col, field in enumerate(_L1A_TREE_FIELDS, 2):
            value, target = data.get(field), {**destination, 'column': col}
            masked = code in _L1A_SUBTOTALS and field in _L1D_MASKS
            if field == 'CorrectionCode' and isinstance(value, list) and value:
                for index, item in enumerate(value):
                    entry(item, [*path, field, index], target, 'ordered-correction-code')
                row.append('; '.join(value))
                continue
            if field == 'CorrectionCode' and value == []:
                evidence.append({'path': [L1A_ROOT, *path, field], 'type': 'empty-array', 'value': [],
                                 'destination': target, 'rule': 'empty-correction-code'})
            else:
                entry(value, [*path, field], target, 'subtotal-display-mask' if masked else 'reviewed-literal',
                      missing=field not in data)
            row.append('' if field == 'CorrectionCode' or masked or value is None else _number(value, 0, locale='id-ID'))
        return row

    def table(index, rows, footer):
        return {'name': ('L1-A/tree', 'L1-A/assets', 'L1-A/liabilities-equity')[index],
                'headers': list(_L1D_HEADERS[index]), 'rows': [*rows, footer], 'footer': [footer],
                'footer_spans': [[1] * L1A_WIDTHS[index]], 'body_row_count': len(rows),
                'source_total': len(rows), 'complete': True, 'source_structure': l1a_source_structure(index)}

    body = [tree_row(*indexes[code], index) if type(code) is int else ['', code, *([''] * 8)]
            for index, code in enumerate(_L1A_ORDER)]
    tables = [table(0, body, tree_row(total, [roots[1]]))]
    for i, layout in enumerate(_L1A_BALANCES, 1):
        bucket = roots[i + 1]
        data = form[bucket]
        codes = tuple(code for _, group in layout for code in group)
        footer_code = 1700 if i == 1 else 3300
        if not isinstance(data, dict) or set(data) - {f'AC{code}' for code in (*codes, footer_code)}:
            raise _UnsupportedMetadata('unsupported_corporate_l1a_balance')
        amounts = {code: _l1a_money(data.get(f'AC{code}')) for code in (*codes, footer_code)}
        if i == 1:
            sums = ((1700, codes, _L1A_SIGN_REVERSED_ASSETS),)
        else:
            sums = ((2999, tuple(c for c in codes if c < 2999), set()),
                    (3299, tuple(c for c in codes if 3000 <= c < 3299), set()),
                    (3300, (2999, 3299), set()))
        for code, operands, signs in sums:
            if amounts[code] != ordered_sum((amounts[c] or 0) * (-1 if c in signs else 1) for c in operands):
                raise _UnsupportedMetadata('unreconciled_corporate_l1a_balance_total')
        rows = []

        def balance_row(code, *, footer=False):
            key = f'AC{code}'
            name = 'L1-A/assets' if i == 1 else 'L1-A/liabilities-equity'
            where = {'footer': 0} if footer else {'row': len(rows)}
            entry(data.get(key), [bucket, key], {'table': name, **where, 'column': 2},
                  'rupiah-input', missing=key not in data)
            amount = 'Rp.' if amounts[code] is None else 'Rp. | ' + _number(data[key], 0, locale='id-ID')
            return [str(code), captions[code], amount]

        for label, group in layout:
            rows.append(['', label, ''])
            for code in group:
                rows.append(balance_row(code))
        tables.append(table(i, rows, balance_row(footer_code, footer=True)))
    return {'tables': tables, 'provenance': evidence}
