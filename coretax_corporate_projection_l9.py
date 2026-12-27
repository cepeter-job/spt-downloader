"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re
from copy import deepcopy
from datetime import datetime
from decimal import Decimal, DecimalException, localcontext
from hashlib import sha256

from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _corporate_contract_digest,
    _l3_digest_add,
    _l3_stream_digest,
)
from coretax_corporate_projection_l11c import _project_corporate_catalog
from coretax_json import (
    CORPORATE_REFERENCE_REQUESTS,
    JsonSafetyError,
    ORIGIN,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_integer,
    _corporate_request_key,
)
from coretax_masa_bindings import _decimal, _evidence, _number

# Endgame ownership: the project_l9_grid self-call in _apply_l9_details is a
# bare same-module call, so the grid/consumer tests patch this l9 module;
# _project_corporate_catalog is direct-imported from its l11c leaf owner; and
# the core apply_projections dispatcher imports _apply_l9 from this slice at
# call time instead of going through a lazy core wrapper. l9 has no
# bind_corporate_reference_catalogs call (the observer test patches the l11c
# owner for the L3 path only), so no late-bound bind seam is needed. Unlike l8
# there is no core-resident shared integer helper: l9 uses
# _corporate_integer, _decimal, _number and _MAX_INTEGER directly, so no
# `= _core.<helper>` bridge aliases remain.
#
# The compatibility core stays as _core only for the deferred shared-helper /
# dispatcher endgame: the late-bound _current_urls/_corporate_pins pin/url
# verification in _apply_l9. Those are canonical coretax_corporate_projection_base
# names eagerly re-exported on the core module (not part of the removed lazy
# bridge), and the observer/pin tests monkeypatch projection._current_urls and
# projection._corporate_pins, so the _core. access preserves that patch seam.

L9_ROOT = 'RecapitulationFiscalDepreciationAmortization'
# Approved L9 recap totals: template sheet rows 226..228 and 259..261 hold these
# six captions in column A and the amount in column H. Each one is the payload
# control the pinned owner's `getFormData()` emits for that slot.
L9_FIELDS = (
    ('TotalFiscalDepreciationTangible', 'JUMLAH PENYUSUTAN FISKAL'),
    ('TotalCommercialDepreciationTangible', 'JUMLAH PENYUSUTAN KOMERSIAL'),
    ('DiferencesDepreciationTangible', 'SELISIH PENYUSUTAN'),
    ('TotalFiscalAmortization', 'JUMLAH AMORTISASI FISKAL'),
    ('TotalCommercialAmortization', 'JUMLAH AMORTISASI KOMERSIAL'),
    ('DiferencesAmortization', 'SELISIH AMORTISASI'),
)
# The pinned owner's twelve per-group grid totals, in `TotalTable1..12` order:
# tables 1..7 are the tangible groups, 8..12 the intangible ones.
L9_TABLE_TOTALS = tuple('TotalTable' + str(index) for index in range(1, 13))
L9_KEYS = frozenset([name for name, _ in L9_FIELDS] + list(L9_TABLE_TOTALS))
# Only the two differences may be negative; every other control is a sum.
L9_SIGNED = frozenset(('DiferencesDepreciationTangible', 'DiferencesAmortization'))
L9_UNPROJECTED_REASON = 'unprojected_l9_grid_rows'
# The twelve grid requests the observer declares, in the order it appends them.
L9_GRIDS = tuple(
    ('L9/' + suffix + '/' + group, ORIGIN + '/returnsheet/api/loadcit/' + suffix)
    for suffix, groups in (
        ('l9-table-1-grid', ('Group 1', 'Group 2', 'Group 3', 'Group 4', 'Other Group')),
        ('l9-table-2-grid', ('Permanent', 'Non-permanent')),
        ('l9-table-3-grid', ('Group 1', 'Group 2', 'Group 3', 'Group 4', 'Other Group')))
    for group in groups)
L9_GRID_HEADERS = ['KODE HARTA', 'KELOMPOK/JENIS HARTA', 'BULAN/TAHUN PEROLEHAN',
    'BIAYA PEROLEHAN (Rp)', 'NILAI SISA BUKU FISKAL PADA AWAL TAHUN (Rp)',
    'METODE PENYUSUTAN/AMORTISASI / KOMERSIAL', 'METODE PENYUSUTAN/AMORTISASI / FISKAL',
    'PENYUSUTAN/AMORTISASI FISKAL TAHUN INI (Rp)', 'KETERANGAN']
L9_GRID_SPANS = [[7, 1, 1]]
L9_GRID_COLUMNS = ('GroupAssetType', 'GroupAssetType', 'MonthYearAcquisition',
    'AcquisitionPrice', 'RemainingBeginningValue', 'MethodCommercial', 'MethodFiscal',
    'FiscalYearValue', 'Notes')
L9_ROW_METADATA = frozenset(('GroupType', 'CodeOfAsset', 'RecordId', 'Index', 'Action'))
L9_REFERENCE_KINDS = ('TANGIBLE_ASSET', 'COMMERCIAL_METHOD', 'FISCAL_METHOD',
                      'GROUP_OF_BUILDINGS', 'INTANGIBLE_ASSET')

# L9 recap amounts are stored verbatim by the owner while the twelve reduction
# operands are whole-rupiah `Math.round` results, so a recap total may carry at
# most cents and may differ from its operand sum by a strictly sub-rupiah
# fractional remainder. See `project_l9`.
L9_CENTS = Decimal('0.01')
L9_SUB_UNIT = Decimal(1)


def _apply_l9(binding, section, observed_forms, *, root, payload, record, event,
              reference_packets, auxiliary_packets, contracts=None):
    proof = binding['projection']
    builds = proof.get('builds') if isinstance(proof, dict) else None
    grids = binding.get('grids')
    details = isinstance(proof, dict) and proof.get('kind') == 'corporate-l9-details-v1'
    # Resolved at call time: a redeploy the overlay follows mid-run must not
    # leave the consumer comparing the proof against an import-time snapshot.
    cit_url, main_url, vendor_url = _core._current_urls()
    approved = (_core._corporate_pins((cit_url, main_url, vendor_url)) if details
                else {cit_url: _core._corporate_pins((cit_url,)).get(cit_url)})
    urls = {cit_url, main_url, vendor_url} if details else {cit_url}
    from coretax_l9_pagination import MODE
    group_mode = details and proof.get('group_pagination') == MODE
    keys = {'kind', 'builds', 'route', 'locale'} | ({'timezone', 'tables', 'references'} if details else set())
    if group_mode:
        keys.add('group_pagination')
    if (not isinstance(proof, dict) or set(proof) != keys
            or proof['kind'] not in ('corporate-l9-v1', 'corporate-l9-details-v1')
            or not isinstance(builds, dict) or set(builds) != urls or set(approved) != urls
            or any(type(value) is not str or not re.fullmatch(r'[a-f0-9]{64}', value)
                   for mapping in (approved, builds) for value in mapping.values())
            or builds != approved or proof['locale'] != 'id-ID'
            or proof['route'] != event['frame_url']
            or binding.get('paths') != [[L9_ROOT]]
            or binding.get('responses') or not group_mode and binding.get('dependencies')
            or not isinstance(grids, list) or len(grids) != len(L9_GRIDS)
            or [(grid.get('name'), grid.get('endpoint')) if isinstance(grid, dict) else None
                for grid in grids] != list(L9_GRIDS)
            or any(not isinstance(grid.get('pages'), list) or not grid['pages'] for grid in grids)):
        raise _UnsupportedMetadata('unverified_corporate_l9_binding')
    fields = record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    if (proof['route'] != route or event.get('component_lifetime') is None
            or record.get('source_status') != 'SPT Dilaporkan'
            or model is None
            or fields.get('ReturnSheetModel') != literal
            or fields.get('ReturnSheetTypeCode') != 'ICT_RCITR' or root.get('TaxType') != 'ICT_RCIT'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED'
            or payload.get('ReturnSheetModel') != model
            or any(key not in payload or payload[key] is not None
                   for key in ('PreviousFormData', 'LastSubmittedFormData'))
            or 'Induk' not in [f['name'] for f in observed_forms[:observed_forms.index(binding)]]):
        raise _UnsupportedMetadata('unverified_corporate_l9_submitted_lifecycle')
    main = root.get('MainFormData')
    flag = main.get('IsMigrated') if isinstance(main, dict) else None
    flag_path = ['MainFormData', 'IsMigrated']
    if flag is None:
        # The source contract places the authoritative migrated flag on the
        # outer payload; an absent main copy is inert when the outer flag is
        # explicitly non-migrated.
        flag = payload.get('IsMigrated')
        flag_path = ['IsMigrated']
    if not (flag is False or (type(flag) is _CorporateNumber and _decimal(flag) == 0)):
        raise _UnsupportedMetadata('unsupported_corporate_l9_migrated_flag')
    result = project_l9(root.get(L9_ROOT), tax_type=fields.get('TaxTypeCode'),
                        locale=proof['locale'], migrated=False)
    result['provenance'].append({'path': flag_path,
        'type': 'boolean' if flag is False else 'number', 'value': False if flag is False else str(flag),
        'rule': 'retained-original-nonmigrated-initialization',
        'destination': {'form': 'L9', 'control': 'IsMigrated'}})
    section['fields'] = result['fields']
    # Preserve all original root/grid leaves. Six fields cannot launder twelve
    # unprojected inventories: the capture gate still requires whole-record DOM.
    section['unprojected_grids'] = [name for name, _ in L9_GRIDS]
    section['projection_complete'] = False
    section['projection_reason'] = L9_UNPROJECTED_REASON
    for entry in result['provenance']:
        # Only the selected outer initialization control belongs directly to
        # Payload; all recap/reduction operands remain in CurrentFormData.
        container = (['Payload'] if entry['path'] == ['IsMigrated']
                     else ['Payload', 'CurrentFormData'])
        entry.update(response_sequence=event['sequence'], container=container)
    if details:
        _apply_l9_details(binding, section, result['provenance'], root=root, record=record, event=event,
            reference_packets=reference_packets, auxiliary_packets=auxiliary_packets,
            contracts=contracts, flag=flag, flag_path=flag_path)
    return {'form': 'L9', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance']}


def _apply_l9_details(binding, section, evidence, *, root, record, event,
                       reference_packets, auxiliary_packets, contracts=None, flag=None, flag_path=None):
    """Consume only shared-admitted original catalogs and exact original grids."""
    from coretax_l9_pagination import MODE, SIZES, valid_query, same_group_query, page_shape
    proof, tables, references = binding['projection'], binding['projection']['tables'], binding['projection']['references']
    group_mode = proof.get('group_pagination') == MODE
    if (proof['timezone'] != 'Asia/Jakarta' or event.get('clock_interval') is None
            or not isinstance(tables, list) or len(tables) != 12
            or not isinstance(references, list) or len(references) != len(L9_REFERENCE_KINDS)):
        raise _UnsupportedMetadata('unverified_corporate_l9_details_binding')
    for index, table in enumerate(tables):
        expected = l9_grid_structure(index)
        alternatives = [expected]
        if index in (4, 11):
            alternatives.append({**expected, 'groups': [expected['groups'][0], 'LAINNYA']})
        if (not isinstance(table, dict)
                or set(table) != {'component', 'source_structure', 'headers', 'footer_spans'}
                or table['component'] != expected['component'] or table['source_structure'] not in alternatives
                or table['headers'] != L9_GRID_HEADERS or table['footer_spans'] != L9_GRID_SPANS):
            raise _UnsupportedMetadata('unverified_corporate_l9_details_table')
    catalogs, sources, labels = {}, {}, {}
    for reference in references:
        if (not isinstance(reference, dict) or set(reference) != {'endpoint', 'method', 'sequences'}
                or reference['method'] != 'GET' or not isinstance(reference['sequences'], list)
                or not reference['sequences']):
            raise _UnsupportedMetadata('unverified_corporate_l9_reference_binding')
        # The separately owned passive registry is the only transport authority.
        # This consumer neither synthesizes an endpoint nor adds registrations.
        requested = CORPORATE_REFERENCE_REQUESTS.get(reference['endpoint'])
        if (not isinstance(requested, tuple) or len(requested) != 1
                or requested[0] not in L9_REFERENCE_KINDS or requested[0] in catalogs):
            raise _UnsupportedMetadata('unverified_corporate_l9_reference_binding')
        kind, sequences = requested[0], reference['sequences']
        if (any(type(number) is not int or number <= 0 for number in sequences)
                or len(set(sequences)) != len(sequences)):
            raise JsonSafetyError('Corporate L9 reference sequences are invalid or repeated')
        actual = {number for number, packet in reference_packets.items()
                  if packet['event']['url'] == reference['endpoint']}
        if set(sequences) != actual or any(not reference_packets[number]['successful'] for number in actual):
            raise _UnsupportedMetadata('missing_or_failed_corporate_l9_catalog')
        source = reference_packets[min(sequences)]
        if source['event'].get('clock_interval') != event['clock_interval']:
            raise _UnsupportedMetadata('unverified_corporate_l9_reference_clock')
        catalogs[kind] = _project_corporate_catalog(source['payload'], kind=kind,
            requested_types=requested, clock_interval=source['event']['clock_interval'])
        sources[kind], labels[kind] = source['event'], catalogs[kind]['lookups']
    if set(catalogs) != set(L9_REFERENCE_KINDS):
        raise _UnsupportedMetadata('missing_corporate_l9_catalog_types')
    requests, pages, page_sources, expected_keys = [], [], [], set()
    for declaration in binding['grids']:
        group = declaration['name'].rsplit('/', 1)[1]
        grid_pages, grid_sources = [], []
        seed = declaration['pages'][0].get('request_json')
        size = seed.get('Rows') if isinstance(seed, dict) else None
        if type(size) is not int or size not in (SIZES if group_mode else (10,)):
            raise _UnsupportedMetadata('unsupported_corporate_l9_details_request')
        group_total = None
        for page in declaration['pages']:
            request = page.get('request_json') if isinstance(page, dict) else None
            if (not isinstance(request, dict) or set(request) != {'ReturnSheetRecordId', 'GroupType',
                    'First', 'Rows', 'SortField', 'SortOrder', 'Filters', 'LanguageId'}
                    or request['ReturnSheetRecordId'] != record['record_id'] or request['GroupType'] != group
                    or type(request['First']) is not int or request['First'] < 0
                    or type(request['Rows']) is not int or request['Rows'] != size
                    or group_mode and not valid_query(request, record['record_id'], group)
                    or request['SortField'] != '' or type(request['SortOrder']) is not int or request['SortOrder'] != 1
                    or request['Filters'] != [] or request['LanguageId'] != 'id-ID'
                    or page.get('offset') != request['First']):
                raise _UnsupportedMetadata('unsupported_corporate_l9_details_request')
            key = (declaration['endpoint'], _corporate_request_key(request))
            if key in expected_keys:
                raise _UnsupportedMetadata('repeated_corporate_l9_details_request')
            expected_keys.add(key)
            packet = auxiliary_packets.get(key)
            if packet is None:
                raise _UnsupportedMetadata('missing_corporate_l9_original_grid')
            if group_mode:
                group_total, stale = page_shape(request, packet['payload'], expected_total=group_total)
                if stale:
                    raise _UnsupportedMetadata('l9_initialization_in_canonical_pages')
            grid_pages.append({'offset': request['First'], 'rows': request['Rows'], 'payload': packet['payload']})
            grid_sources.append(packet['event'])
        requests.append(declaration['name'])
        pages.append(grid_pages)
        page_sources.append(grid_sources)
    receipts = []
    deps = binding.get('dependencies', [])
    if not isinstance(deps, list) or len(deps) > len(L9_GRIDS) or deps and not group_mode:
        raise _UnsupportedMetadata('invalid_l9_initialization_dependencies')
    used_groups = set()
    for dep in deps:
        if not isinstance(dep, dict) or set(dep) != {'endpoint', 'request_json'}:
            raise _UnsupportedMetadata('invalid_l9_initialization_dependency')
        query = dep['request_json']
        if not isinstance(query, dict) or not isinstance(query.get('GroupType'), str):
            raise _UnsupportedMetadata('invalid_l9_initialization_query')
        name = 'L9/' + dep['endpoint'].rsplit('/', 1)[1] + '/' + query['GroupType']
        index = next((i for i, pair in enumerate(L9_GRIDS) if pair == (name, dep['endpoint'])), None)
        if index is None or name in used_groups:
            raise _UnsupportedMetadata('invalid_l9_initialization_group')
        used_groups.add(name)
        seed = binding['grids'][index]['pages'][0]['request_json']
        if seed['First'] != 0 or not same_group_query(query, seed):
            raise _UnsupportedMetadata('invalid_l9_initialization_query')
        key = (dep['endpoint'], _corporate_request_key(query))
        packet = auxiliary_packets.get(key)
        if key in expected_keys or packet is None:
            raise _UnsupportedMetadata('missing_l9_initialization_packet')
        total = _corporate_integer(pages[index][0]['payload']['TotalRecords'])
        _, stale = page_shape(query, packet['payload'], expected_total=total)
        source = packet['event']
        if (not stale or source['sequence'] >= page_sources[index][0]['sequence']
                or source['status'] != 200):
            raise _UnsupportedMetadata('unverified_l9_initialization_packet')
        expected_keys.add(key)
        receipts.append({'sequence': source['sequence'], 'query_digest': _corporate_contract_digest(query),
            'sha256': source['sha256'], 'total': total,
            'state': 'null' if packet['payload']['Data'] is None else 'array'})
    if expected_keys != {key for key in auxiliary_packets if key[0] in {url for _, url in L9_GRIDS}}:
        raise _UnsupportedMetadata('unbound_corporate_l9_original_grid')
    original = deepcopy(section['tables'])
    if len(original) != 13 or [t['name'] for t in original[1:]] != requests:
        raise _UnsupportedMetadata('unverified_corporate_l9_original_inventory')
    semantic, unresolved, reasons = [], [], {}
    for index, (name, _) in enumerate(L9_GRIDS):
        try:
            result = project_l9_grid(index=index, pages=pages[index], total=root[L9_ROOT][L9_TABLE_TOTALS[index]],
                headers=tables[index]['headers'], footer_spans=tables[index]['footer_spans'],
                tax_type=record['source_fields'].get('TaxTypeCode'), locale=proof['locale'],
                timezone_name=proof['timezone'], labels=labels,
                page_size=pages[index][0]['rows'])
        except _UnsupportedMetadata as error:
            # Each refused grid remains visible to the whole-record native gate;
            # the other eleven may be projected but cannot launder its source.
            unresolved.append(name)
            reasons[name] = str(error)
            semantic.append(deepcopy(original[index + 1]))
            continue
        result['table']['source_structure'] = deepcopy(tables[index]['source_structure'])
        semantic.append(result['table'])
        for entry in result['provenance']:
            source = page_sources[index][entry['page_index']] if entry['source'] == 'grid' else event
            entry.update(response_sequence=source['sequence'], response_sha256=source['sha256'],
                attempt=source['attempt'], container=['Payload'] if entry['source'] == 'grid'
                else ['Payload', 'CurrentFormData'])
            evidence.append(entry)
            kind = entry.get('reference')
            if kind is not None:
                selected = deepcopy(catalogs[kind]['selected'][entry['value']])
                selected.update(response_sequence=sources[kind]['sequence'],
                    response_sha256=sources[kind]['sha256'], attempt=sources[kind]['attempt'],
                    container=['Payload'], destination=deepcopy(entry['destination']))
                evidence.append(selected)
    for kind, catalog in catalogs.items():
        evidence.extend({**deepcopy(entry), 'response_sequence': sources[kind]['sequence'],
            'response_sha256': sources[kind]['sha256'], 'attempt': sources[kind]['attempt'],
            'container': ['Payload'], 'destination': {'form': 'L9', 'reference': kind}}
            for entry in catalog['provenance'])
    # Custody is an explicit independent section member, not a fake semantic
    # table or a dropped raw source. Generic template matching sees only grids.
    section.update(tables=semantic, custody_tables=original, unprojected_grids=unresolved,
        unprojected_grid_reasons=reasons, projection_complete=not unresolved)
    if not unresolved:
        if contracts is not None:
            contracts['L9'] = _l9_source_contract(root[L9_ROOT], flag=flag, flag_path=flag_path,
                pages=pages, page_sources=page_sources, event=event, catalogs=catalogs, sources=sources, labels=labels)
            if receipts:
                contracts['L9']['pagination_initialization'] = receipts
        section.pop('projection_reason', None)
    else:
        section['projection_reason'] = 'unprojected_l9_detail_grids'


def _l9_amount(value):
    """Exact cents-bounded recap operand, or refuse.

    The pinned owner stores the six recap controls verbatim but applies
    `Math.round` to `TotalTable1..12`, so a recap total may carry cents while
    every reduction operand is whole rupiah. Cents are the widest fraction the
    approved template's own amount grammar accepts (`(?:,[0-9]{1,2})?`), so
    anything finer is refused rather than rounded.
    """
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l9_amount_type')
    try:
        number = _decimal(value)
    except (DecimalException, _UnsupportedMetadata):
        raise _UnsupportedMetadata('unsupported_corporate_l9_amount_precision') from None
    # Signed-zero display has not been proved; never canonicalize it to 0.
    if (abs(number) > _MAX_INTEGER or number.is_zero() and number.is_signed()
            or number != number.quantize(L9_CENTS)):
        raise _UnsupportedMetadata('unsupported_corporate_l9_amount_precision')
    return number


def _l9_fraction(number):
    """Fraction digits actually carried by `number` (0..2), never rounded."""
    with localcontext() as context:
        context.prec = 40
        exponent = number.normalize().as_tuple().exponent
    return max(0, -exponent)


def _l9_grid_number(value):
    # The pinned numeric body uses DecimalPipe 1.0-0, not edit validators.
    # Bound decimal coefficients and require the parsed browser number's short
    # decimal to be identical before applying the reviewed half-up renderer.
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l9_grid_number_type')
    try:
        number = _decimal(value)
        if (number < 0 or abs(number) > _MAX_INTEGER or len(number.as_tuple().digits) > 15
                or number.is_signed() and number.is_zero()
                or number != _decimal(str(float(number)))):
            raise _UnsupportedMetadata('unsupported_corporate_l9_grid_number_precision')
        text = _number(value, 0, locale='id-ID')
        if len(text.replace('.', '')) > 15:
            raise _UnsupportedMetadata('unsupported_corporate_l9_grid_number_precision')
        return text
    except (DecimalException, ValueError, OverflowError, _UnsupportedMetadata):
        raise _UnsupportedMetadata('unsupported_corporate_l9_grid_number_precision') from None


def _l9_month(value):
    if value is None:
        return ''
    if type(value) is not str:
        raise _UnsupportedMetadata('unsupported_corporate_l9_month')
    if not re.fullmatch(r'[0-9]{4}-[0-9]{2}-[0-9]{2}(?:T00:00:00(?:[.]000)?(?:Z|[+]07:00)?)?', value):
        raise _UnsupportedMetadata('unsupported_corporate_l9_month')
    try:
        date = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if date.year == 1 and date.month == date.day == 1:
            return ''  # Exact normalized sentinel, not an arbitrary substring.
        if not 1970 <= date.year <= 2100:
            raise ValueError
        return f'{date.month:02d}-{date.year:04d}'
    except ValueError:
        raise _UnsupportedMetadata('unsupported_corporate_l9_month') from None


def _l9_source_contract(form, *, flag, flag_path, pages, page_sources, event, catalogs, sources, labels):
    """Enumerate the reviewed recap and twelve detail grids from original operands."""
    ledger = sha256()
    count = 0
    primary = event['sequence']

    def add(entry):
        nonlocal count
        _l3_digest_add(ledger, entry)
        count += 1

    def recap(entry):
        add({**entry, 'response_sequence': primary, 'container': ['Payload', 'CurrentFormData']})

    def grid_entry(entry, source):
        add({**entry, 'response_sequence': source['sequence'], 'response_sha256': source['sha256'],
            'attempt': source['attempt'], 'container': ['Payload'] if entry['source'] == 'grid'
            else ['Payload', 'CurrentFormData']})

    fields = []
    for name, caption in L9_FIELDS:
        fraction = _l9_fraction(_l9_amount(form[name]))
        fields.append({'group': '', 'field': name, 'label': caption,
                       'value': _number(form[name], fraction, locale='id-ID')})
        recap({**_evidence(form[name], [L9_ROOT, name]),
            'rule': 'nonmigrated-reconciled-recap/angular-integer-id' if fraction == 0
                    else 'nonmigrated-reconciled-recap/angular-cents-id',
            'destination': {'form': 'L9', 'field': name}})
    for name in L9_TABLE_TOTALS:
        recap({**_evidence(form[name], [L9_ROOT, name]), 'rule': 'retained-original-recap-reduction-operand',
               'destination': {'form': 'L9', 'control': name}})
    # The selected flag may be on the outer Payload, not CurrentFormData.
    # Derive its complete address from the verified original selection.
    add({'path': flag_path, 'type': 'boolean' if flag is False else 'number',
         'value': False if flag is False else str(flag), 'rule': 'retained-original-nonmigrated-initialization',
         'destination': {'form': 'L9', 'control': 'IsMigrated'}, 'response_sequence': primary,
         'container': ['Payload'] if flag_path == ['IsMigrated'] else ['Payload', 'CurrentFormData']})

    groups = []
    for index, (name, _) in enumerate(L9_GRIDS):
        cursor, page_contracts = 0, []
        label_columns = {1: 'TANGIBLE_ASSET' if index < 5 else
                            'GROUP_OF_BUILDINGS' if index < 7 else 'INTANGIBLE_ASSET',
                         5: 'COMMERCIAL_METHOD', 6: 'FISCAL_METHOD'}
        for pi, (page, source) in enumerate(zip(pages[index], page_sources[index], strict=True)):
            original = page['payload']
            data = original['Data'] or []
            for key in ('TotalRecords', 'Index'):
                grid_entry({**_evidence(original[key], [key]), 'source': 'grid',
                    'page_index': pi, 'rule': 'retained-original-grid-envelope',
                    'destination': {'table': name, 'control': key}}, source)
            if not data:
                grid_entry({'path': ['Data'], 'type': 'null' if original['Data'] is None else 'array',
                    'value': None if original['Data'] is None else '[]', 'source': 'grid',
                    'page_index': pi, 'rule': 'retained-original-empty-grid-container',
                    'destination': {'table': name, 'control': 'Data'}}, source)
            body = sha256()
            for local, row in enumerate(data):
                absolute = cursor + local
                for key in row:
                    if key in L9_ROW_METADATA:
                        grid_entry({**_evidence(row[key], ['Data', local, key]),
                            'source': 'grid', 'page_index': pi, 'source_row': absolute,
                            'rule': 'retained-original-grid-metadata',
                            'destination': {'table': name, 'control': key}}, source)
                rendered = []
                for column, key in enumerate(L9_GRID_COLUMNS):
                    value = row[key]
                    dest = {'table': name, 'row': absolute, 'column': column}
                    entry = {**_evidence(value, ['Data', local, key]), 'source': 'grid',
                        'page_index': pi, 'source_row': absolute, 'destination': dest}
                    kind = label_columns.get(column)
                    if kind is not None:
                        text, entry['rule'], entry['reference'] = labels[kind][value], 'bound-reference-label', kind
                    elif column in (3, 4, 7):
                        text, entry['rule'] = _l9_grid_number(value), 'angular-decimal-1.0-0-id'
                    elif column == 2:
                        text, entry['rule'] = _l9_month(value), 'dayjs-MM-YYYY-jakarta'
                    else:
                        text, entry['rule'] = '' if value is None else value, 'literal-grid-text'
                    rendered.append(text)
                    grid_entry(entry, source)
                    if kind is not None:
                        ref = sources[kind]
                        add({**catalogs[kind]['selected'][value], 'response_sequence': ref['sequence'],
                             'response_sha256': ref['sha256'], 'attempt': ref['attempt'],
                             'container': ['Payload'], 'destination': dest})
                _l3_digest_add(body, rendered)
            page_contracts.append({'sequence': source['sequence'], 'offset': cursor, 'rows': len(data),
                'total': _corporate_integer(original['TotalRecords']),
                'state': 'null' if original['Data'] is None else 'array',
                'query_digest': _corporate_contract_digest(source['request_json']),
                'body_digest': body.hexdigest()})
            cursor += len(data)
        total = form[L9_TABLE_TOTALS[index]]
        footer = [['TOTAL', _l9_grid_number(total), '']]
        grid_entry({**_evidence(total, [L9_ROOT, L9_TABLE_TOTALS[index]]), 'source': 'current',
            'rule': 'initial-nonmigrated-stored-custom-footer/angular-decimal-1.0-0-id',
            'destination': {'table': name, 'footer': 0, 'column': 1}}, event)
        groups.append({'name': name, 'rows': cursor, 'pages': page_contracts,
                       'footer_digest': _corporate_contract_digest(footer)})
    for kind, catalog in catalogs.items():
        ref = sources[kind]
        for entry in catalog['provenance']:
            add({**entry, 'response_sequence': ref['sequence'], 'response_sha256': ref['sha256'],
                'attempt': ref['attempt'], 'container': ['Payload'],
                'destination': {'form': 'L9', 'reference': kind}})
    return {'version': 1, 'kind': 'corporate-l9-details-v1', 'primary_sequence': primary,
            'groups': groups, 'fields_digest': _corporate_contract_digest(fields),
            'ledger_count': count, 'ledger_digest': ledger.hexdigest()}


def l9_grid_structure(index):
    """Reviewed owner/group coordinates, not a source-order inference."""
    if type(index) is not int or not 0 <= index < 12:
        raise _UnsupportedMetadata('unsupported_corporate_l9_grid_role')
    if 5 <= index < 7:
        return {'form': 'L9', 'component': 'rshshr-citr-l9-form-grid2',
                'groups': ['BANGUNAN', 'PERMANEN' if index == 5 else 'TIDAK PERMANEN']}
    position = index if index < 5 else index - 7
    inner = 'KELOMPOK ' + str(position + 1) if position < 4 else 'KELOMPOK LAINNYA'
    return {'form': 'L9', 'component': 'rshshr-citr-l9-form-grid' + ('1' if index < 5 else '3'),
            'groups': ['HARTA BERWUJUD' if index < 5 else 'HARTA TIDAK BERWUJUD', inner]}


def l9_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    """Recap alone cannot certify any of the twelve required detail inventories."""
    if (not isinstance(section, dict) or section.get('name') != 'L9'
            or section.get('projection_complete') is not True or section.get('unprojected_grids') != []
            or section.get('unprojected_grid_reasons') != {}
            or not isinstance(report, dict) or report.get('form') != 'L9'
            or report.get('kind') != 'corporate-l9-details-v1'
            or not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] != 1
            or contract.get('kind') != report['kind'] or type(primary_sequence) is not int or primary_sequence <= 0
            or type(contract.get('primary_sequence')) is not int or contract['primary_sequence'] != primary_sequence
            or not isinstance(coverage, dict) or coverage.get('complete') is not True
            or not isinstance(events, list) or not isinstance(binding, dict)):
        return False
    groups, tables, fields, values = (contract.get('groups'), section.get('tables'),
                                      section.get('fields'), report.get('values'))
    if (not isinstance(groups, list) or len(groups) != len(L9_GRIDS)
            or not isinstance(tables, list) or len(tables) != len(L9_GRIDS)
            or not isinstance(fields, list) or len(fields) != len(L9_FIELDS)
            or not isinstance(values, list)):
        return False
    try:
        from coretax_l9_pagination import MODE, SIZES, same_group_query
        proof_mode = binding.get('projection', {}).get('group_pagination')
        if proof_mode not in (None, MODE):
            return False
        if (_corporate_contract_digest(fields) != contract.get('fields_digest')
                or binding.get('projection', {}).get('kind') != report['kind']):
            return False
        event_map = {}
        for item in events:
            if not isinstance(item, dict) or type(item.get('sequence')) is not int or item['sequence'] in event_map:
                return False
            event_map[item['sequence']] = item
        if primary_sequence not in event_map:
            return False
        declared, proofs = binding['grids'], binding['projection']['tables']
        if len(declared) != len(groups) or len(proofs) != len(groups):
            return False
        seen, by_name = {primary_sequence}, {}
        for index, (name, endpoint) in enumerate(L9_GRIDS):
            group, table, grid, proof = groups[index], tables[index], declared[index], proofs[index]
            count, rows, footer, pages = group['rows'], table['rows'], table['footer'], group['pages']
            if (group['name'] != name or table['name'] != name or grid['name'] != name or grid['endpoint'] != endpoint
                    or table.get('headers') != L9_GRID_HEADERS or table.get('footer_spans') != L9_GRID_SPANS
                    or table.get('source_structure') != proof['source_structure']
                    or table.get('complete') is not True or type(count) is not int or not 0 <= count <= 10000
                    or any(type(table.get(k)) is not int or table[k] != count for k in ('source_total', 'body_row_count'))
                    or not isinstance(rows, list) or not isinstance(footer, list) or len(footer) != 1
                    or len(rows) != count + 1 or _corporate_contract_digest(rows[count:]) != _corporate_contract_digest(footer)
                    or _corporate_contract_digest(footer) != group['footer_digest']
                    or not isinstance(pages, list) or not 1 <= len(pages) <= 1000
                    or len(grid['pages']) != len(pages)):
                return False
            matched = [g for g in coverage['grids'] if isinstance(g, dict) and g.get('name') == name]
            if (len(matched) != 1 or matched[0].get('complete') is not True
                    or any(type(matched[0].get(k)) is not int or matched[0][k] != count for k in ('total', 'received'))):
                return False
            seed = grid['pages'][0]['request_json']
            size = seed.get('Rows')
            if type(size) is not int or size not in (SIZES if proof_mode == MODE else (10,)):
                return False
            cursor = 0
            for page, declaration in zip(pages, grid['pages'], strict=True):
                seq, n, offset, total = (page[k] for k in ('sequence', 'rows', 'offset', 'total'))
                query = declaration['request_json']
                source = event_map.get(seq, {})
                if (any(type(v) is not int for v in (seq, n, offset, total))
                        or seq <= 0 or seq in seen or offset != cursor or total != count
                        or not 0 <= n == min(size, count - cursor)
                        or n == 0 and (count != 0 or len(pages) != 1)
                        or page['state'] not in ('null', 'array') or page['state'] == 'null' and n != 0
                        or type(query.get('First')) is not int or query['First'] != cursor
                        or type(declaration.get('offset')) is not int or declaration['offset'] != cursor
                        or type(query.get('Rows')) is not int or query['Rows'] != size
                        or proof_mode == MODE and not same_group_query(query, seed)
                        or query.get('GroupType') != name.rsplit('/', 1)[1]
                        or source.get('url') != endpoint or source.get('method') != 'POST'
                        or type(source.get('status')) is not int or not 200 <= source['status'] < 300
                        or _corporate_contract_digest(query) != page['query_digest']
                        or _corporate_contract_digest(source.get('request_json')) != page['query_digest']
                        or _l3_stream_digest(rows[cursor:cursor+n]) != page['body_digest']):
                    return False
                seen.add(seq)
                cursor += n
            if cursor != count:
                return False
            by_name[name] = pages

        # Initialization dependencies are not coverage pages. Bind every
        # retained empty packet to its original event and canonical group.
        dependencies = binding.get('dependencies', [])
        receipts = contract.get('pagination_initialization', [])
        if (not isinstance(dependencies, list) or not isinstance(receipts, list)
                or len(dependencies) != len(receipts) or len(receipts) > len(L9_GRIDS)
                or proof_mode != MODE and (dependencies or 'pagination_initialization' in contract)):
            return False
        used_groups = set()
        for dep, receipt in zip(dependencies, receipts, strict=True):
            query = dep['request_json']
            name = 'L9/' + dep['endpoint'].rsplit('/', 1)[1] + '/' + query['GroupType']
            index = next((i for i, pair in enumerate(L9_GRIDS) if pair == (name, dep['endpoint'])), None)
            if index is None or name in used_groups:
                return False
            used_groups.add(name)
            group = groups[index]
            seed = declared[index]['pages'][0]['request_json']
            if (not same_group_query(query, seed) or query['First'] <= 0
                    or query['First'] < group['rows'] or receipt['total'] != group['rows']
                    or receipt['state'] not in ('array', 'null')
                    or receipt['state'] == 'null' and group['rows'] != 0
                    or set(receipt) != {'sequence', 'query_digest', 'sha256', 'total', 'state'}
                    or receipt['query_digest'] != _corporate_contract_digest(query)):
                return False
            seq = receipt['sequence']
            source = event_map.get(seq, {})
            if (type(seq) is not int or seq <= 0 or seq in seen or seq >= group['pages'][0]['sequence']
                    or source.get('url') != dep['endpoint'] or source.get('method') != 'POST'
                    or source.get('status') != 200 or source.get('sha256') != receipt['sha256']
                    or _corporate_contract_digest(source.get('request_json')) != receipt['query_digest']):
                return False
            seen.add(seq)

        # Bind direct row/envelope entries to the selected original occurrence,
        # not another response with an identical query. The digest also fixes
        # every path, type, destination, reference, footer and ordering.
        envelope_controls = {(name, pi): set() for name, pages in by_name.items() for pi in range(len(pages))}
        migration_controls = 0
        for entry in values:
            seq = entry.get('response_sequence')
            if type(seq) is not int or seq not in event_map:
                return False
            if entry.get('rule') == 'retained-original-nonmigrated-initialization':
                migration_controls += 1
                path, container = entry.get('path'), entry.get('container')
                if (seq != primary_sequence
                        or entry.get('destination') != {'form': 'L9', 'control': 'IsMigrated'}
                        or not ((path == ['IsMigrated'] and container == ['Payload'])
                                or (path == ['MainFormData', 'IsMigrated']
                                    and container == ['Payload', 'CurrentFormData']))):
                    return False
            if entry.get('source') == 'grid':
                name, pi = entry['destination']['table'], entry['page_index']
                pages = by_name[name]
                if type(pi) is not int or not 0 <= pi < len(pages) or pages[pi]['sequence'] != seq:
                    return False
                if entry.get('rule') in ('retained-original-grid-envelope', 'retained-original-empty-grid-container'):
                    envelope_controls[name, pi].add(entry['path'][0])
                    if entry['path'] == ['Data'] and entry['type'] != pages[pi]['state']:
                        return False
            elif entry.get('source') == 'current' or seq == primary_sequence:
                if seq != primary_sequence:
                    return False
            if 'response_sha256' in entry and entry['response_sha256'] != event_map[seq].get('sha256'):
                return False
            if 'attempt' in entry and entry['attempt'] != event_map[seq].get('attempt'):
                return False
        for name, pages in by_name.items():
            for pi, page in enumerate(pages):
                expected = {'TotalRecords', 'Index'} if page['rows'] else {'TotalRecords', 'Index', 'Data'}
                if envelope_controls[name, pi] != expected:
                    return False
        return (migration_controls == 1
                and type(contract.get('ledger_count')) is int and contract['ledger_count'] == len(values)
                and _l3_stream_digest(values) == contract.get('ledger_digest'))
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        return False


def project_l9(form, *, tax_type, locale, migrated):
    """Six recap controls only, never permission to discard twelve detail grids.

    Non-migrated setFormData calls all twelve patchFooterGrid callbacks. Require
    that the captured values already equal that initialization's fixed point.
    Migrated initialization patches only the tangible difference, not both stored
    differences, so that unproved branch stays unsupported. Null is not silently
    zero-filled.

    Amounts are exact cents-bounded decimals, never floats and never rounded.
    The twelve reduction operands must be whole rupiah because the owner's
    `getFormData` applies `Math.round` to `TotalTable1..12` only, while the six
    recap controls keep their stored cents. A recap total may therefore differ
    from its whole-rupiah operand sum by a strictly sub-rupiah fractional
    remainder; that remainder is the only admissible discrepancy, so a total
    that is off by a full rupiah or more still refuses as unreconciled. The two
    difference controls are exact subtractions of two stored recap totals and
    must match to the cent.
    """
    if (tax_type != 'ICT_RCIT' or locale != 'id-ID' or migrated is not False
            or not isinstance(form, dict)):
        raise _UnsupportedMetadata('unsupported_corporate_l9_structure')
    if set(form) != L9_KEYS:
        raise _UnsupportedMetadata('unsupported_corporate_l9_source_shape')
    amounts = {}
    for name in (*L9_TABLE_TOTALS, *(field for field, _ in L9_FIELDS)):
        number = _l9_amount(form[name])
        # `Math.round` in the owner's getFormData makes every operand integral.
        if name in L9_TABLE_TOTALS and number != number.to_integral_value():
            raise _UnsupportedMetadata('unsupported_corporate_l9_amount_precision')
        if name not in L9_SIGNED and number < 0:
            raise _UnsupportedMetadata('unsupported_corporate_l9_negative_amount')
        amounts[name] = number
    # Whole-rupiah operands bound every ordered partial sum, and the sub-rupiah
    # remainder keeps the reported total within one rupiah of that exact sum.
    for total, operands, reason in (
            ('TotalFiscalDepreciationTangible', L9_TABLE_TOTALS[:7],
             'unreconciled_corporate_l9_fiscal_depreciation'),
            ('TotalFiscalAmortization', L9_TABLE_TOTALS[7:],
             'unreconciled_corporate_l9_fiscal_amortization')):
        residual = amounts[total] - sum((amounts[name] for name in operands), Decimal(0))
        if abs(residual) >= L9_SUB_UNIT:
            raise _UnsupportedMetadata(reason)
    if amounts['DiferencesDepreciationTangible'] != (
            amounts['TotalFiscalDepreciationTangible'] - amounts['TotalCommercialDepreciationTangible']):
        raise _UnsupportedMetadata('unreconciled_corporate_l9_depreciation_difference')
    if amounts['DiferencesAmortization'] != (
            amounts['TotalFiscalAmortization'] - amounts['TotalCommercialAmortization']):
        raise _UnsupportedMetadata('unreconciled_corporate_l9_amortization_difference')
    fields, provenance = [], []
    for name, caption in L9_FIELDS:
        fraction = _l9_fraction(amounts[name])
        fields.append({'group': '', 'field': name, 'label': caption,
                       'value': _number(form[name], fraction, locale=locale)})
        entry = _evidence(form[name], [L9_ROOT, name])
        entry.update(rule=('nonmigrated-reconciled-recap/angular-integer-id' if fraction == 0
                           else 'nonmigrated-reconciled-recap/angular-cents-id'),
                     destination={'form': 'L9', 'field': name})
        provenance.append(entry)
    for name in L9_TABLE_TOTALS:
        entry = _evidence(form[name], [L9_ROOT, name])
        entry.update(rule='retained-original-recap-reduction-operand',
                     destination={'form': 'L9', 'control': name})
        provenance.append(entry)
    return {'fields': fields, 'provenance': provenance}


def project_l9_grid(*, index, pages, total, headers, footer_spans, tax_type,
                    locale, timezone_name, labels, page_size=10):
    """Project one original, complete grid; callers own catalogs and lifecycle."""
    structure = l9_grid_structure(index)
    if (headers != L9_GRID_HEADERS or footer_spans != L9_GRID_SPANS or tax_type != 'ICT_RCIT'
            or locale != 'id-ID' or timezone_name != 'Asia/Jakarta' or not isinstance(labels, dict)):
        raise _UnsupportedMetadata('unverified_corporate_l9_grid_structure')
    if (not isinstance(pages, list) or not 1 <= len(pages) <= 1000
            or type(page_size) is not int or page_size not in (10, 50)):
        raise _UnsupportedMetadata('unsupported_corporate_l9_grid_pages')
    rows, provenance, cursor, source_total = [], [], 0, None
    group = L9_GRIDS[index][0].rsplit('/', 1)[1]
    label_columns = {1: 'TANGIBLE_ASSET' if index < 5 else
                        'GROUP_OF_BUILDINGS' if index < 7 else 'INTANGIBLE_ASSET',
                     5: 'COMMERCIAL_METHOD', 6: 'FISCAL_METHOD'}
    required = set(L9_GRID_COLUMNS)
    for page_index, page in enumerate(pages):
        if page_index and cursor == source_total:
            raise _UnsupportedMetadata('unsupported_corporate_l9_repeated_terminal_page')
        if (not isinstance(page, dict) or set(page) != {'offset', 'rows', 'payload'}
                or type(page['offset']) is not int or page['offset'] != cursor
                or type(page['rows']) is not int or page['rows'] != page_size):
            raise _UnsupportedMetadata('unsupported_corporate_l9_grid_pages')
        payload = page['payload']
        if (not isinstance(payload, dict) or set(payload) != {'Data', 'TotalRecords', 'Index'}
                or payload['Index'] is not None):
            raise _UnsupportedMetadata('unsupported_corporate_l9_grid_payload')
        count = _corporate_integer(payload['TotalRecords'])
        if source_total is not None and source_total != count:
            raise JsonSafetyError('Corporate L9 page totals changed')
        source_total = count
        data = [] if payload['Data'] is None and count == 0 else payload['Data']
        if (not isinstance(data, list) or len(data) > page['rows'] or count > 10000
                or cursor + len(data) > count or (not data and count != 0)):
            raise _UnsupportedMetadata('unsupported_corporate_l9_grid_rows')
        for name in ('TotalRecords', 'Index'):
            provenance.append({**_evidence(payload[name], [name]), 'source': 'grid',
                'page_index': page_index, 'rule': 'retained-original-grid-envelope',
                'destination': {'table': L9_GRIDS[index][0], 'control': name}})
        if not data:
            provenance.append({'path': ['Data'], 'type': 'null' if payload['Data'] is None else 'array',
                'value': None if payload['Data'] is None else '[]', 'source': 'grid',
                'page_index': page_index, 'rule': 'retained-original-empty-grid-container',
                'destination': {'table': L9_GRIDS[index][0], 'control': 'Data'}})
        for local_index, row in enumerate(data):
            if not isinstance(row, dict) or set(row) not in (required, required | L9_ROW_METADATA):
                raise _UnsupportedMetadata('unsupported_corporate_l9_grid_row_shape')
            if set(row) != required:
                if (row['GroupType'] != group or type(row['GroupType']) is not str
                        or row['CodeOfAsset'] is not None or row['Action'] is not None
                        or type(row['RecordId']) is not str or not row['RecordId']
                        or type(row['Index']) is not _CorporateNumber
                        or not re.fullmatch(r'0|[1-9][0-9]*', row['Index'])
                        or len(row['Index']) > 15):
                    raise _UnsupportedMetadata('unsupported_corporate_l9_grid_metadata')
                for key in row:
                    if key in L9_ROW_METADATA:
                        provenance.append({**_evidence(row[key], ['Data', local_index, key]),
                            'source': 'grid', 'page_index': page_index, 'source_row': cursor + local_index,
                            'rule': 'retained-original-grid-metadata',
                            'destination': {'table': L9_GRIDS[index][0], 'control': key}})
            rendered = []
            for column, key in enumerate(L9_GRID_COLUMNS):
                value = row[key]
                entry = {**_evidence(value, ['Data', local_index, key]), 'source': 'grid',
                    'page_index': page_index, 'source_row': cursor + local_index,
                    'destination': {'table': L9_GRIDS[index][0], 'row': cursor + local_index, 'column': column}}
                if column in label_columns:
                    kind = label_columns[column]
                    if (type(value) is not str or not value or not isinstance(labels.get(kind), dict)
                            or type(labels[kind].get(value)) is not str or not labels[kind][value].strip()):
                        raise _UnsupportedMetadata('missing_corporate_l9_grid_reference_label')
                    text, entry['rule'], entry['reference'] = labels[kind][value], 'bound-reference-label', kind
                elif column in (3, 4, 7):
                    text, entry['rule'] = _l9_grid_number(value), 'angular-decimal-1.0-0-id'
                elif column == 2:
                    text, entry['rule'] = _l9_month(value), 'dayjs-MM-YYYY-jakarta'
                else:
                    if value is not None and type(value) is not str:
                        raise _UnsupportedMetadata('unsupported_corporate_l9_grid_text')
                    text, entry['rule'] = '' if value is None else value, 'literal-grid-text'
                rendered.append(text)
                provenance.append(entry)
            rows.append(rendered)
        cursor += len(data)
        if cursor < count and len(data) != page['rows']:
            raise _UnsupportedMetadata('incomplete_corporate_l9_grid_pages')
    if cursor != source_total:
        raise _UnsupportedMetadata('incomplete_corporate_l9_grid_pages')
    footer_text = _l9_grid_number(total)
    if _decimal(total) != _decimal(total).to_integral_value():
        raise _UnsupportedMetadata('unsupported_corporate_l9_stored_footer')
    # Initial submitted read renders the stored customFooter. Do not sum body
    # display cells, and never acquire edit/refresh footer endpoints here.
    footer = [['TOTAL', footer_text, '']]
    provenance.append({**_evidence(total, [L9_ROOT, L9_TABLE_TOTALS[index]]), 'source': 'current',
        'rule': 'initial-nonmigrated-stored-custom-footer/angular-decimal-1.0-0-id',
        'destination': {'table': L9_GRIDS[index][0], 'footer': 0, 'column': 1}})
    return {'table': {'name': L9_GRIDS[index][0], 'headers': list(headers), 'rows': rows + footer,
        'footer': footer, 'footer_spans': deepcopy(footer_spans), 'body_row_count': cursor,
        'source_total': source_total, 'complete': True, 'source_structure': structure},
        'provenance': provenance}
