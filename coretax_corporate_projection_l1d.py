"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
from coretax_contract_literals import BALANCE_SHEET_SECTION, TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
L1D_OMISSION_LAYOUT = _core.L1D_OMISSION_LAYOUT
ORIGIN = _core.ORIGIN
_CorporateNumber = _core._CorporateNumber
_L1D_ASSET_CALC = _core._L1D_ASSET_CALC
_L1D_BALANCE_ROWS = _core._L1D_BALANCE_ROWS
_L1D_DEBT_CALC = _core._L1D_DEBT_CALC
_L1D_EQUITY_CALC = _core._L1D_EQUITY_CALC
_L1D_FIELDS = _core._L1D_FIELDS
_L1D_HEADERS = _core._L1D_HEADERS
_L1D_MASKS = _core._L1D_MASKS
_L1D_ORDER = _core._L1D_ORDER
_L1D_SUBTOTALS = _core._L1D_SUBTOTALS
_L1D_UNCHANGED = _core._L1D_UNCHANGED
_MAX_INTEGER = _core._MAX_INTEGER
_UnsupportedMetadata = _core._UnsupportedMetadata
_closed_form_complete = _core._closed_form_complete
_closed_form_expectation = _core._closed_form_expectation
_corporate_json = _core._corporate_json
_decimal = _core._decimal
_evidence = _core._evidence
_number = _core._number
_presence_evidence = _core._presence_evidence
deepcopy = _core.deepcopy
re = _core.re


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
    if value is None and nullish:
        return 0
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l1d_numeric_type')
    number = _decimal(value)
    if abs(number) > _MAX_INTEGER or number != number.to_integral_value():
        raise _UnsupportedMetadata('unsupported_corporate_l1d_numeric_precision')
    return int(number)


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


def _l1d_sum(values):
    result = 0
    for value in values:
        result += value
        if abs(result) > _MAX_INTEGER:
            raise _UnsupportedMetadata('unsafe_corporate_l1d_ordered_sum')
    return result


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
