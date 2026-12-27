"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re
from copy import deepcopy

from coretax_contract_literals import BALANCE_SHEET_SECTION, TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _closed_form_complete,
    _closed_form_expectation,
    bind_form_codes,
)
from coretax_json import ORIGIN, _UnsupportedMetadata, _corporate_json
from coretax_masa_bindings import _evidence, _number, _presence_evidence

_CODES = bind_form_codes(
    integer_type='unsupported_corporate_l1d_numeric_type',
    integer_precision='unsupported_corporate_l1d_numeric_precision',
    sum_code='unsafe_corporate_l1d_ordered_sum')

# The compatibility core stays as _core for the late-bound
# _current_urls/_corporate_pins calls in _apply_l1d. The l1d observer
# fixture supplies pins through pin_override; the core back-edge and
# compat layer are removed in the endgame vertical.

# Static captions/control ownership from the pinned L1-D source; no source defaults.
_L1D_BALANCE_ROWS = [[('group', 'body', None, 'Aset Lancar', None),
  ('amount', 'body', '1101', 'Kas dan Setara Kas', 'AC1101'),
  ('amount', 'body', '1122', 'Piutang Usaha - Pihak Ketiga', 'AC1122'),
  ('amount', 'body', '1123', 'Piutang Usaha - Pihak yang Mempunyai Hubungan Istimewa', 'AC1123'),
  ('amount', 'body', '1124', 'Piutang Lainnya - Pihak Ketiga', 'AC1124'),
  ('amount', 'body', '1125', 'Piutang Lainnya - Pihak yang Mempunyai Hubungan Istimewa', 'AC1125'),
  ('amount', 'body', '1131', 'Cadangan Kerugian Penurunan Nilai - Aset Lancar', 'AC1131'),
  ('amount', 'body', '1181', 'Aset Kontrak', 'AC1181'),
  ('amount', 'body', '1200', 'Investasi', 'AC1200'),
  ('amount', 'body', '1401', 'Persediaan', 'AC1401'),
  ('amount', 'body', '1421', 'Beban Dibayar di Muka', 'AC1421'),
  ('amount', 'body', '1422', 'Uang Muka', 'AC1422'),
  ('amount', 'body', '1423', 'Pajak Dibayar di Muka', 'AC1423'),
  ('amount', 'body', '1499', 'Aset lancar lainnya', 'AC1499'),
  ('group', 'body', None, 'Aset Tidak Lancar', None),
  ('amount', 'body', '1501', 'Piutang Jangka Panjang', 'AC1501'),
  ('amount', 'body', '1521', 'Aset tetap dan inventaris', 'AC1521'),
  ('amount', 'body', '1522', 'Dikurangi: Akumulasi penyusutan aset tetap dan inventaris', 'AC1522'),
  ('amount',
   'body',
   '1551',
   'Investasi pada Perusahaan Asosiasi, Ventura Bersama dan Anak Perusahaan',
   'AC1551'),
  ('amount', 'body', '1599', 'Investasi Jangka Panjang Lainnya', 'AC1599'),
  ('amount', 'body', '1600', 'Aset Tak Berwujud', 'AC1600'),
  ('amount', 'body', '1601', 'Dikurangi : Akumulasi Amortisasi-Aset Tak Berwujud', 'AC1601'),
  ('amount', 'body', '1611', 'Aktiva Pajak Tangguhan', 'AC1611'),
  ('amount', 'body', '1651', 'Klaim atas pengembalian pajak', 'AC1651'),
  ('amount', 'body', '1658', 'Cadangan Kerugian Penurunan Nilai - Aset Tidak Lancar', 'AC1658'),
  ('amount', 'body', '1698', 'Aset Tidak Lancar Lainnya', 'AC1698'),
  ('footer_total', 'footer', '1700', 'Jumlah Aset', 'AC1700')],
 [('group', 'body', None, 'Liabilitas Jangka Pendek', None),
  ('amount', 'body', '2102', 'Utang Usaha - Pihak Ketiga', 'AC2102'),
  ('amount', 'body', '2103', 'Utang Usaha - Pihak yang Mempunyai Hubungan Istimewa', 'AC2103'),
  ('amount', 'body', '2111', 'Utang Bunga', 'AC2111'),
  ('amount', 'body', '2186', 'Liabilitas Kontrak', 'AC2186'),
  ('amount', 'body', '2187', 'Liabilitas Sewa Jangka Pendek', 'AC2187'),
  ('amount', 'body', '2191', 'Utang Pajak', 'AC2191'),
  ('amount', 'body', '2192', 'Utang Dividen', 'AC2192'),
  ('amount', 'body', '2195', 'Beban yang Masih Harus Dibayar', 'AC2195'),
  ('amount', 'body', '2201', 'Utang Bank Jangka Pendek', 'AC2201'),
  ('amount', 'body', '2202', 'Utang Jangka Panjang yang Jatuh Tempo dalam Satu Tahun', 'AC2202'),
  ('amount', 'body', '2203', 'Pendapatan Diterima di Muka', 'AC2203'),
  ('amount', 'body', '2228', 'Liabilitas Jangka Pendek Lainnya', 'AC2228'),
  ('group', 'body', None, 'Liabilitas Jangka Panjang', None),
  ('amount', 'body', '2301', 'Utang Bank Jangka Panjang', 'AC2301'),
  ('amount', 'body', '2303', 'Utang Jangka Panjang-Pihak Ketiga', 'AC2303'),
  ('amount',
   'body',
   '2304',
   'Utang Jangka Panjang - Pihak yang Mempunyai Hubungan Istimewa',
   'AC2304'),
  ('amount', 'body', '2312', 'Liabilitas Sewa Jangka Panjang', 'AC2312'),
  ('amount', 'body', '2321', 'Liabilitas Pajak Tangguhan', 'AC2321'),
  ('amount', 'body', '2322', 'Liabilitas Imbalan Kerja', 'AC2322'),
  ('amount', 'body', '2998', 'Liabilitas Jangka Panjang Lainnya', 'AC2998'),
  ('body_total', 'body', '2999', 'Jumlah Liabilitas', 'AC2999'),
  ('group', 'body', None, 'Ekuitas', None),
  ('amount', 'body', '3102', 'Modal Saham', 'AC3102'),
  ('amount', 'body', '3120', 'Tambahan Modal Disetor', 'AC3120'),
  ('amount', 'body', '3200', 'Laba Ditahan', 'AC3200'),
  ('amount', 'body', '3297', 'Pendapatan Komprehensif Lainnya', 'AC3297'),
  ('amount', 'body', '3298', 'Ekuitas Lainnya', 'AC3298'),
  ('body_total', 'body', '3299', 'Jumlah Ekuitas', 'AC3299'),
  ('footer_total', 'footer', '3300', 'Jumlah Liabilitas dan Ekuitas', 'AC3300')]]

_L1D_FIELDS = ('Amount', 'NonTaxableObject', 'SubjectToFinalTax', 'NonFinal',
               'PositiveFiscalCorrection', 'NegativeFiscalCorrection', 'FinalAmount')
L1D_OMISSION_LAYOUT = 'absent-5322-34x10-v1'
_L1D_ORDER = ['Pendapatan:', '4021', '4013', '5020', '4300', '4199', 'Beban Usaha',
    *[str(code) for code in range(5311, 5323)], '5399', '5400', '4500',
    'Pendapatan Non Usaha', '4501', '4503', '4511', '4599', '4600',
    'Beban Non Usaha', '5405', '5409', '5421', '5499', '5500', '4700']
_L1D_HEADERS = [['KODE AKUN', 'NAMA AKUN', 'NILAI KOMERSIAL', 'TIDAK TERMASUK OBJEK PAJAK',
    'DIKENAKAN PPh BERSIFAT FINAL', 'OBJEK PAJAK TIDAK FINAL', 'PENYESUAIAN FISKAL POSITIF',
    'PENYESUAIAN FISKAL NEGATIF', 'KODE PENYESUAIAN FISKAL', 'NILAI FISKAL'],
    ['KODE AKUN', 'NAMA AKUN', 'NILAI'], ['KODE AKUN', 'NAMA AKUN', 'NILAI']]
_L1D_ASSET_CALC = ['1101', '1122', '1123', '1124', '1125', '-1131', '1181', '1200', '1401',
    '1421', '1423', '1422', '1499', '1501', '1521', '-1522', '1551', '1599',
    '1600', '-1601', '1611', '1651', '-1658', '1698']
_L1D_DEBT_CALC = ['2102', '2103', '2111', '2186', '2187', '2191', '2192', '2195',
    '2201', '2202', '2203', '2228', '2301', '2303', '2304', '2312', '2322', '2321', '2998']
_L1D_EQUITY_CALC = ['3102', '3120', '3200', '3297', '3298']
_L1D_UNCHANGED = {'4021', '4199', '4501', '4503', '4511', '4599'}
_L1D_SUBTOTALS = {'4300', '5400', '4500', '4600', '5500', '4700'}
_L1D_MASKS = {'NonTaxableObject', 'SubjectToFinalTax',
              'PositiveFiscalCorrection', 'NegativeFiscalCorrection'}


def _apply_l1d(binding, section, observed_forms, *, root, payload, record, event, contracts=None):
    proof = binding['projection']
    if (not isinstance(proof, dict)
            or set(proof) - {'visibility_binding', 'body_layout'} != {'kind', 'builds', 'route', 'locale', 'timezone', 'tables'}
            or 'visibility_binding' in proof and proof['visibility_binding'] != 'current-induk-enabled-v1'
            or 'body_layout' in proof and (proof['body_layout'] != L1D_OMISSION_LAYOUT
                or proof.get('visibility_binding') != 'current-induk-enabled-v1')
            or proof['kind'] != 'corporate-l1d-v1'
            or proof['builds'] != _core._corporate_pins(_core._current_urls())
            or proof['route'] != event['frame_url'] or binding.get('paths') != [['L1dFormData']]
            or binding.get('grids', []) or binding.get('responses', []) or binding.get('dependencies', [])):
        raise _UnsupportedMetadata('unsupported_corporate_l1d_semantic_binding')
    # Packet decoding has already validated every present lifetime fact against
    # this attempt/record/source/frame. Absence never authorizes this branch.
    if event.get('component_lifetime') is None:
        raise _UnsupportedMetadata('missing_corporate_l1d_component_lifetime')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    # The pinned parent initially reads the outer classification, then the
    # Induk callback selects Services from original current MainFormData.
    # Only an absent outer key may use that branch, with enabled-tab proof.
    main = root.get('MainFormData')
    current_present = isinstance(main, dict) and 'BusinessClassification' in main
    current_services = (current_present and type(main['BusinessClassification']) is str
                        and main['BusinessClassification'] == 'BC04')
    outer_present = 'BusinessClassification' in payload
    services = ((type(payload['BusinessClassification']) is str
                 and payload['BusinessClassification'] == 'BC04'
                 and (not current_present or current_services)) if outer_present else
                current_services and proof.get('visibility_binding') == 'current-induk-enabled-v1')
    if (proof['route'] != route or record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model or fields.get('ReturnSheetModel') != literal
            or not services
            or type(payload.get('IsMigrated')) is not bool
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]):
        raise _UnsupportedMetadata('unverified_corporate_l1d_submitted_lifecycle')
    if 'PreviousFormData' not in payload:
        raise _UnsupportedMetadata('missing_corporate_l1d_previous_encoding')
    previous = payload['PreviousFormData']
    if previous is not None:
        if type(previous) is not str:
            raise _UnsupportedMetadata('unsupported_corporate_l1d_previous_encoding')
        previous = _corporate_json(previous)
        if previous is not None and not isinstance(previous, dict):
            raise _UnsupportedMetadata('unsupported_corporate_l1d_previous_shape')
    tables = proof['tables']
    if not isinstance(tables, list) or len(tables) != 3:
        raise _UnsupportedMetadata('unverified_corporate_l1d_table_catalog')
    for index, table in enumerate(tables):
        structure = {'form': 'L1-D', 'component': f'rsh-citr-l1d-grid{index + 1}',
                     'groups': ['A. LAPORAN LABA RUGI' if index == 0 else BALANCE_SHEET_SECTION]}
        if (not isinstance(table, dict)
                or set(table) != {'component', 'headers', 'footer_spans', 'source_structure'}
                or table['component'] != structure['component'] or table['source_structure'] != structure):
            raise _UnsupportedMetadata('unverified_corporate_l1d_grid_owner')
    result = project_l1d(root.get('L1dFormData'), migrated=payload['IsMigrated'],
        headers=[t['headers'] for t in tables], footer_spans=[t['footer_spans'] for t in tables],
        tax_type=fields.get('TaxTypeCode'), locale=proof['locale'], timezone_name=proof['timezone'],
        body_layout=proof.get('body_layout'))
    section['tables'] = result['tables']
    if not outer_present:
        entry = _evidence(main['BusinessClassification'], ['MainFormData', 'BusinessClassification'])
        entry.update(destination={'form': 'L1-D', 'control': 'classification'},
                     rule='current-induk-services-enabled-v1')
        result['provenance'].append(entry)
    for entry in result['provenance']:
        entry.update(response_sequence=event['sequence'], container=['Payload', 'CurrentFormData'])
    if contracts is not None:
        contracts['L1-D'] = _l1d_source_contract(root, payload, event, proof)
    return {'form': 'L1-D', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance'],
            **({'body_layout': proof['body_layout'], 'omitted_account_codes': result['omitted_account_codes']}
               if 'body_layout' in proof else {}),
            **({'visibility_binding': proof['visibility_binding']} if 'visibility_binding' in proof else {})}


def _l1d_integer(value, *, nullish=False):
    # Reviewed external interface: only the nullish switch is admitted; the
    # bound helper's refuse_signed_zero knob stays internal to the leaf.
    return _CODES.integer(value, nullish=nullish)


def _l1d_source_contract(root, payload, event, proof):
    """Review every account slot, source path, mask, footer and omission."""
    form = root['L1dFormData']
    seq, values, nodes = event['sequence'], [], {}

    def add(value, path, destination, rule='literal-source', *, missing=False):
        values.append({**_presence_evidence(value, ['L1dFormData', *path], missing=missing), 'destination': destination, 'rule': rule,
                       'response_sequence': seq, 'container': ['Payload', 'CurrentFormData']})

    def index_tree(rows, prefix):
        for i, node in enumerate(rows):
            data = node['Data']
            nodes[data['AccountCode']] = (data, [*prefix, i, 'Data'])
            if node.get('Children') is not None:
                index_tree(node['Children'], [*prefix, i, 'Children'])

    index_tree(form['L1dTreeData'], ['L1dTreeData'])
    omitted = ['5322'] if 'body_layout' in proof else []
    body = []
    for code in _L1D_ORDER:
        if code in omitted:
            continue
        if not code.isdecimal():
            body.append(['', code, *([''] * 8)])
            continue
        data, path = nodes[code]
        dest = {'table': 'L1-D/tree', 'row': len(body)}
        cells = [code, data['Description']]
        add(code, [*path, 'AccountCode'], {**dest, 'column': 0})
        add(data['Description'], [*path, 'Description'], {**dest, 'column': 1})
        masks = data.get('BlockFields') or {}
        if code in _L1D_UNCHANGED:
            for field in sorted(_L1D_MASKS):
                value = masks.get(field)
                values.append({'path': ['L1dFormData', *path, 'BlockFields', field],
                    'type': 'missing' if field not in masks else 'null' if value is None else 'boolean',
                    'value': value, 'destination': dict(dest), 'rule': 'captured-mask-truthiness',
                    'response_sequence': seq, 'container': ['Payload', 'CurrentFormData']})
        for col, field in enumerate(_L1D_FIELDS[:6], 2):
            masked = field in _L1D_MASKS and (
                field in ('NonTaxableObject', 'SubjectToFinalTax') and code not in _L1D_UNCHANGED
                or code in _L1D_SUBTOTALS or code in _L1D_UNCHANGED and masks.get(field) is True)
            amount = data.get(field)
            cells.append('' if masked or amount is None else _number(amount, 0, locale='id-ID'))
            add(amount, [*path, field], {**dest, 'column': col},
                'source-mask' if masked else 'angular-number-1.0-0-id', missing=field not in data)
        correction = data.get('CorrectionCode')
        cells.append('; '.join(correction) if isinstance(correction, list) else correction or '')
        if isinstance(correction, list):
            for i, value in enumerate(correction):
                add(value, [*path, 'CorrectionCode', i], {**dest, 'column': 8})
        else:
            add(correction, [*path, 'CorrectionCode'], {**dest, 'column': 8},
                missing='CorrectionCode' not in data)
        amount = data.get('FinalAmount')
        cells.append('' if amount is None else _number(amount, 0, locale='id-ID'))
        add(amount, [*path, 'FinalAmount'], {**dest, 'column': 9}, missing='FinalAmount' not in data)
        body.append(cells)
    footer = ['4800', 'Laba (Rugi) Sebelum Pajak']
    for field in _L1D_FIELDS:
        value = form['L1dTreeTotalRow'][field]
        footer.append(_number(value, 0, locale='id-ID'))
        add(value, ['L1dTreeTotalRow', field], {'table': 'L1-D/tree', 'footer': 0},
            'migrated-reported-total' if payload['IsMigrated'] else 'reconciled-reported-total')
    footer.insert(8, '')

    def table(i, rows, foot):
        return {'name': ('L1-D/tree', 'L1-D/assets', 'L1-D/liabilities-equity')[i],
                'headers': list(_L1D_HEADERS[i]), 'rows': rows + [foot], 'footer': [foot],
                'footer_spans': [[1] * (10 if i == 0 else 3)], 'body_row_count': len(rows),
                'source_total': len(rows), 'complete': True, 'source_structure': {'form': 'L1-D',
                    'component': f'rsh-citr-l1d-grid{i+1}',
                    'groups': ['A. LAPORAN LABA RUGI' if i == 0 else BALANCE_SHEET_SECTION]}}

    tables = [table(0, body, footer)]
    for i, key in enumerate(('L1dAssets', 'L1dLiabilitiesAndEquity'), 1):
        data, rows, foot = form[key], [], None
        totals = {'AC1700'} if i == 1 else {'AC2999', 'AC3299', 'AC3300'}
        for _, location, code, caption, control in _L1D_BALANCE_ROWS[i - 1]:
            value = data.get(control) if control is not None else None
            cells = [code or '', caption, '' if value is None else _number(value, 0, locale='id-ID')]
            if control is not None:
                destination = {'table': f'L1-D/grid{i+1}', 'footer': 0} if location == 'footer' else {
                    'table': f'L1-D/grid{i+1}', 'row': len(rows), 'column': 2}
                add(value, [key, control], destination, 'reconciled-reported-total' if control in totals
                    else 'angular-number-1.0-0-id', missing=control not in data)
            if location == 'footer':
                foot = cells
            else:
                rows.append(cells)
        tables.append(table(i, rows, foot))
    if 'BusinessClassification' not in payload:
        values.append({**_evidence(root['MainFormData']['BusinessClassification'],
                                   ['MainFormData', 'BusinessClassification']),
            'destination': {'form': 'L1-D', 'control': 'classification'}, 'rule': 'current-induk-services-enabled-v1',
            'response_sequence': seq, 'container': ['Payload', 'CurrentFormData']})
    facts = {}
    if 'body_layout' in proof:
        facts.update(body_layout=proof['body_layout'], omitted_account_codes=omitted)
    if 'visibility_binding' in proof:
        facts['visibility_binding'] = proof['visibility_binding']
    return _closed_form_expectation('corporate-l1d-v1', event, tables=tables, fields=[], values=values,
                                    report_facts=facts)


_l1d_sum = _CODES.ordered_sum


def l1d_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    return _closed_form_complete(section, report, contract, coverage, events, binding,
        primary_sequence=primary_sequence, kinds=('corporate-l1d-v1',))


def project_l1d(form, *, migrated, headers, footer_spans, tax_type, locale, timezone_name,
                body_layout=None):
    """Pure source transformation; caller must separately prove fresh lifetime.

    This helper cannot authorize a native record. It copies reported totals
    only after exact consumer reconciliation, preserving original source paths.
    """
    if (type(migrated) is not bool or tax_type != 'ICT_RCIT' or locale != 'id-ID'
            or timezone_name != 'Asia/Jakarta' or headers != _L1D_HEADERS
            or footer_spans != [[[1] * 10], [[1, 1, 1]], [[1, 1, 1]]]
            or body_layout is not None and body_layout != L1D_OMISSION_LAYOUT):
        raise _UnsupportedMetadata('unverified_corporate_l1d_structure')
    roots = {'L1dTreeData', 'L1dTreeTotalRow', 'L1dAssets', 'L1dLiabilitiesAndEquity'}
    if (not isinstance(form, dict) or set(form) != roots
            or not isinstance(form['L1dTreeData'], list) or not form['L1dTreeData']):
        raise _UnsupportedMetadata('unsupported_corporate_l1d_source_shape')
    codes = {value for value in _L1D_ORDER if value.isdecimal()}
    nodes, provenance = {}, []
    data_fields = {*_L1D_FIELDS, 'AccountCode', 'Description', 'CorrectionCode'}
    metadata_fields = {'BlockFields', 'RowOptions', 'StyleOptions'}

    def evidence(value, path, destination, rule='literal-source', *, missing=False):
        item = _presence_evidence(value, ['L1dFormData', *path], missing=missing)
        provenance.append({**item, 'destination': destination, 'rule': rule})

    def walk(rows, path, depth=0):
        if depth > 32 or not isinstance(rows, list):
            raise _UnsupportedMetadata('unsupported_corporate_l1d_tree')
        for index, node in enumerate(rows):
            if (not isinstance(node, dict) or set(node) - {'Data', 'Expanded', 'Children'}
                    or not isinstance(node.get('Data'), dict)):
                raise _UnsupportedMetadata('unsupported_corporate_l1d_tree_node')
            data = node['Data']
            if (set(data) - data_fields - metadata_fields
                    or type(data.get('AccountCode')) is not str or data['AccountCode'] not in codes
                    or data['AccountCode'] in nodes or type(data.get('Description')) is not str):
                raise _UnsupportedMetadata('ambiguous_corporate_l1d_account')
            code = data['AccountCode']
            if code in _L1D_UNCHANGED:
                style = data.get('StyleOptions')
                if style is not None and (not isinstance(style, dict)
                        or set(style) - {'Style', 'DescriptionStyle'}
                        or any(value not in ('', None) for value in style.values())):
                    raise _UnsupportedMetadata('unverified_corporate_l1d_effective_style')
            for field in _L1D_FIELDS:
                _l1d_integer(data.get(field), nullish=True)
            masks = data.get('BlockFields')
            if (masks is not None and not isinstance(masks, dict)
                    or code in _L1D_UNCHANGED and isinstance(masks, dict)
                    and any(masks.get(key) is not None and type(masks[key]) is not bool
                            for key in _L1D_MASKS)):
                raise _UnsupportedMetadata('unsupported_corporate_l1d_mask')
            correction = data.get('CorrectionCode')
            if not (correction is None or type(correction) is str or
                    isinstance(correction, list) and len(correction) <= 10000
                    and all(type(value) is str for value in correction)):
                raise _UnsupportedMetadata('unsupported_corporate_l1d_correction_code')
            nodes[code] = (data, [*path, index, 'Data'])
            if len(nodes) > 10000:
                raise _UnsupportedMetadata('corporate_l1d_tree_budget')
            children = node.get('Children')
            if children is not None:
                walk(children, [*path, index, 'Children'], depth + 1)

    walk(form['L1dTreeData'], ['L1dTreeData'])
    # The pinned lookup returns undefined for absent 5322. With the owned
    # 34x10 proof, pTableBody renders no row; never manufacture a node or zero.
    omitted_codes = ['5322'] if body_layout is not None else []
    if set(nodes) != codes - set(omitted_codes):
        raise _UnsupportedMetadata('missing_corporate_l1d_account')
    body = []
    for code in _L1D_ORDER:
        if code in omitted_codes:
            continue
        if code not in codes:
            body.append(['', code, *([''] * 8)])
            continue
        data, path = nodes[code]
        row, destination = [code, data['Description']], {'table': 'L1-D/tree', 'row': len(body)}
        evidence(code, [*path, 'AccountCode'], {**destination, 'column': 0})
        evidence(data['Description'], [*path, 'Description'], {**destination, 'column': 1})
        masks = data.get('BlockFields') or {}
        if code in _L1D_UNCHANGED:
            for field in sorted(_L1D_MASKS):
                value = masks.get(field)
                provenance.append({'path': ['L1dFormData', *path, 'BlockFields', field],
                    'type': 'missing' if field not in masks else
                            'null' if value is None else 'boolean',
                    'value': value, 'destination': dict(destination), 'rule': 'captured-mask-truthiness'})
        for column, field in enumerate(_L1D_FIELDS[:6], 2):
            masked = field in _L1D_MASKS and (
                field in ('NonTaxableObject', 'SubjectToFinalTax') and code not in _L1D_UNCHANGED
                or code in _L1D_SUBTOTALS
                or code in _L1D_UNCHANGED and masks.get(field) is True)
            row.append('' if masked or data.get(field) is None else _number(data.get(field), 0, locale=locale))
            evidence(data.get(field), [*path, field], {**destination, 'column': column},
                     'source-mask' if masked else 'angular-number-1.0-0-id', missing=field not in data)
        correction = data.get('CorrectionCode')
        row.append('; '.join(correction) if isinstance(correction, list) else correction or '')
        if isinstance(correction, list):
            for index, value in enumerate(correction):
                evidence(value, [*path, 'CorrectionCode', index], {**destination, 'column': 8})
        else:
            evidence(correction, [*path, 'CorrectionCode'], {**destination, 'column': 8},
                         missing='CorrectionCode' not in data)
        final_amount = data.get('FinalAmount')
        row.append('' if final_amount is None else _number(final_amount, 0, locale=locale))
        evidence(final_amount, [*path, 'FinalAmount'], {**destination, 'column': 9},
                     missing='FinalAmount' not in data)
        body.append(row)
    reported = form['L1dTreeTotalRow']
    if (not isinstance(reported, dict) or not set(_L1D_FIELDS) <= set(reported)
            or set(reported) - data_fields - metadata_fields):
        raise _UnsupportedMetadata('unsupported_corporate_l1d_tree_totals')
    footer = ['4800', 'Laba (Rugi) Sebelum Pajak']
    for field in _L1D_FIELDS:
        value = _l1d_integer(reported[field])
        if not migrated and value != _l1d_sum(
                [_l1d_integer(nodes[code][0].get(field), nullish=True) for code in ('4500', '4700')]):
            raise _UnsupportedMetadata('unreconciled_corporate_l1d_tree_total')
        footer.append(_number(reported[field], 0, locale=locale))
        evidence(reported[field], ['L1dTreeTotalRow', field], {'table': 'L1-D/tree', 'footer': 0},
                 'migrated-reported-total' if migrated else 'reconciled-reported-total')
    footer.insert(8, '')

    def table(index, rows, foot):
        return {'name': ['L1-D/tree', 'L1-D/assets', 'L1-D/liabilities-equity'][index],
            'headers': list(headers[index]), 'rows': rows + [foot], 'footer': [foot],
            'footer_spans': deepcopy(footer_spans[index]), 'body_row_count': len(rows),
            'source_total': len(rows), 'complete': True, 'source_structure': {'form': 'L1-D',
                'component': f'rsh-citr-l1d-grid{index + 1}',
                'groups': ['A. LAPORAN LABA RUGI' if index == 0 else BALANCE_SHEET_SECTION]}}

    tables = [table(0, body, footer)]
    for index, root in enumerate(('L1dAssets', 'L1dLiabilitiesAndEquity'), 1):
        data = form[root]
        descriptors = _L1D_BALANCE_ROWS[index - 1]
        expected = {entry[4] for entry in descriptors if entry[4] is not None}
        if not isinstance(data, dict) or set(data) - expected:
            raise _UnsupportedMetadata('unsupported_corporate_l1d_balance_source')
        values = {key: _l1d_integer(data.get(key), nullish=True) for key in expected}
        calculations = [('AC1700', _L1D_ASSET_CALC)] if index == 1 else [
            ('AC2999', _L1D_DEBT_CALC), ('AC3299', _L1D_EQUITY_CALC),
            ('AC3300', ['2999', '3299'])]
        for total, operands in calculations:
            computed = _l1d_sum([(-1 if code.startswith('-') else 1) * values['AC' + code.lstrip('-')]
                                 for code in operands])
            if _l1d_integer(data.get(total)) != computed:
                raise _UnsupportedMetadata('unreconciled_corporate_l1d_balance_total')
        rows, foot = [], None
        for _, location, code, caption, key in descriptors:
            row = [code or '', caption, '' if key is None or data.get(key) is None
                   else _number(data.get(key), 0, locale=locale)]
            if key is not None:
                evidence(data.get(key), [root, key], {'table': f'L1-D/grid{index + 1}',
                    'footer': 0} if location == 'footer' else {'table': f'L1-D/grid{index + 1}',
                    'row': len(rows), 'column': 2}, 'reconciled-reported-total' if key in
                    {total for total, _ in calculations} else 'angular-number-1.0-0-id', missing=key not in data)
            if location == 'footer':
                foot = row
            else:
                rows.append(row)
        tables.append(table(index, rows, foot))
    return {'tables': tables, 'provenance': provenance,
            **({'omitted_account_codes': omitted_codes} if body_layout is not None else {})}
