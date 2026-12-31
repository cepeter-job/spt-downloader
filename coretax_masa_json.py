"""Native Masa response safety; never grants eligibility from requests alone."""
from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
from urllib.parse import urlparse
import hashlib
import json
import re

from coretax_json import (
    JsonSafetyError,
    PPH21_REFERENCE_URLS, UNIFIKASI_REFERENCE_URL,
    adapt_inventory_page,
    _object_pairs,
    _reject_constant,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_json,
    _corporate_grid_prefix_match,
    _corporate_integer,
    _corporate_packet,
    _corporate_request_key,
    _corporate_privacy,
    _corporate_selected,
    _corporate_url,
    _envelope_declared_total,
)

_PREFILL_PATHS = frozenset({
    '/returnsheet/api/prefillreturnsheet/nvat',
    '/returnsheet/api/prefillreturnsheet/withholding-tax',
    '/returnsheet/api/prefillreturnsheet/article-2126',
})
_GRID_PREFIXES = ('/returnsheet/api/loadndvat/', '/returnsheet/api/loadwtr/',
                  '/returnsheet/api/loadarticle2126/')


def _observed_grid_page(page):
    if not isinstance(page, dict):
        return None
    request = page.get('request_json')
    sequences = page.get('sequences')
    if (not isinstance(request, dict) or not isinstance(sequences, list)
            or not sequences
            or any(type(sequence) is not int or sequence <= 0
                   for sequence in sequences)):
        return None
    return request, set(sequences)


def _observed_grid_table(table):
    if not isinstance(table, dict):
        return None
    endpoint = table.get('endpoint')
    pages = table.get('pages')
    if not isinstance(endpoint, str) or not isinstance(pages, list) or not pages:
        return None
    bound = []
    for page in pages:
        parsed = _observed_grid_page(page)
        if parsed is None:
            return None
        bound.append(parsed)
    return endpoint, {
        'source_total': table.get('source_total'),
        'pages': bound,
        'sequences': {
            sequence for _, sequences in bound for sequence in sequences
        },
    }


def _observed_grid_inventory(observed_forms, endpoints):
    """Map each bound grid endpoint to its canonical pages and source total."""
    inventory = {}
    if not isinstance(observed_forms, list):
        return inventory
    for form in observed_forms:
        tables = form.get('tables') if isinstance(form, dict) else None
        if not isinstance(tables, list):
            continue
        for table in tables:
            parsed = _observed_grid_table(table)
            if parsed is None:
                continue
            endpoint, info = parsed
            if urlparse(endpoint).path in endpoints and endpoint not in inventory:
                inventory[endpoint] = info
    return inventory


def _probe_request_base(request):
    return {key: value for key, value in request.items() if key not in ('First', 'Rows')}


def _probe_rejection_candidate(ctx, info):
    endpoint = ctx.get('url')
    source_total = info.get('source_total')
    request = ctx.get('request_json')
    sequence = ctx.get('sequence')
    if (not isinstance(endpoint, str)
            or type(source_total) is not int or source_total <= 10
            or not isinstance(request, dict)
            or type(sequence) is not int
            or sequence in info.get('sequences', set())
            or type(request.get('First')) is not int or request['First'] != 0
            or type(request.get('Rows')) is not int or request['Rows'] != 100):
        return None
    seed_pages = [
        (page_request, sequences)
        for page_request, sequences in info['pages']
        if (type(page_request.get('First')) is int and page_request['First'] == 0
            and type(page_request.get('Rows')) is int and page_request['Rows'] == 10)
    ]
    if len(seed_pages) != 1:
        return None
    seed_request, seed_sequences = seed_pages[0]
    if len(seed_sequences) != 1:
        return None
    tail_sequences = {
        tail for _, sequences in info['pages']
        for tail in sequences if tail not in seed_sequences
    }
    if not tail_sequences:
        return None
    seed_sequence = next(iter(seed_sequences))
    if not seed_sequence < sequence < min(tail_sequences):
        return None
    if (_corporate_request_key(_probe_request_base(request))
            != _corporate_request_key(_probe_request_base(seed_request))):
        return None
    return request


def _masa_extra_probe(ctx, observed):
    endpoint = ctx.get('url')
    info = observed.get(endpoint) if isinstance(endpoint, str) else None
    if info is None or _probe_rejection_candidate(ctx, info) is None:
        return None
    return endpoint, info


def _check_extra_probe_total(envelope, probe):
    source_total = probe[1]['source_total']
    declared = _envelope_declared_total(envelope)
    if declared is not None and declared != source_total:
        raise JsonSafetyError('Direct Masa grid probe total contradicts bound seed')


def _masa_probe_rejection_admitted(ctx, probe, exempted):
    """Return True only for one proven HTTP 200 rejected grid probe."""
    if probe is None or ctx.get('status') != 200:
        return False
    endpoint = probe[0]
    if endpoint in exempted:
        return False
    exempted.add(endpoint)
    return True


def _check_masa_grid_response(path, tax, ctx, envelope, successful, observed,
                              exempted, reasons):
    source_tax = ('PPN' if path.startswith('/returnsheet/api/loadndvat/') else
                  'PPh Pasal 21/26' if path.startswith('/returnsheet/api/loadarticle2126/')
                  else 'PPh Unifikasi')
    if tax in ('PPN', 'PPh Unifikasi', 'PPh Pasal 21/26') and source_tax != tax:
        raise JsonSafetyError('Masa grid source family contradicts selected tax')
    extra_probe = _masa_extra_probe(ctx, observed)
    if extra_probe is not None:
        _check_extra_probe_total(envelope, extra_probe)
    if not successful and not _masa_probe_rejection_admitted(
            ctx, extra_probe, exempted):
        reasons.append('failed_masa_grid_response')


def _adopted_zero_page(info):
    zeros = [
        (request, sequences)
        for request, sequences in info.get('pages', [])
        if type(request.get('First')) is int and request['First'] == 0
        and type(request.get('Rows')) is int and request['Rows'] == 100
    ]
    if len(zeros) != 1 or not zeros[0][1]:
        return None
    return zeros[0]


def _matching_unbound_seeds(packets, endpoint, zero_request, zero_sequences, bound):
    base = _corporate_request_key(_probe_request_base(zero_request))
    earliest = min(zero_sequences)
    matches = []
    for sequence, packet in packets.items():
        event = packet.get('event') or {}
        request = event.get('request_json')
        if (event.get('url') != endpoint or sequence in bound
                or packet.get('successful') is not True
                or not isinstance(request, dict)
                or type(request.get('First')) is not int or request['First'] != 0
                or type(request.get('Rows')) is not int or request['Rows'] != 10
                or sequence >= earliest
                or _corporate_request_key(_probe_request_base(request)) != base):
            continue
        matches.append(packet)
    return matches


def _payload_total(payload):
    if not isinstance(payload, dict) or 'TotalRecords' not in payload:
        return None
    try:
        return _corporate_integer(payload['TotalRecords'])
    except JsonSafetyError:
        return None


def _verify_adopted_seed(seed_packet, zero_payload, source_total):
    if type(source_total) is not int:
        return False
    seed_total = _payload_total(seed_packet.get('payload'))
    zero_total = _payload_total(zero_payload)
    if ((seed_total is not None and seed_total != source_total)
            or (zero_total is not None and zero_total != source_total)):
        raise JsonSafetyError('Direct Masa adopted seed total contradicts bound grid')
    if seed_total != source_total or zero_total != source_total:
        return False
    seed_data = seed_packet['payload'].get('Data')
    zero_data = zero_payload.get('Data') if isinstance(zero_payload, dict) else None
    return (isinstance(seed_data, list) and len(seed_data) == 10
            and _corporate_grid_prefix_match(zero_data, seed_data))


def _check_adopted_grid_seeds(packets, observed, reasons):
    for endpoint, info in observed.items():
        parsed = _adopted_zero_page(info)
        if parsed is None:
            continue
        zero_request, zero_sequences = parsed
        seeds = _matching_unbound_seeds(
            packets, endpoint, zero_request, zero_sequences, info['sequences'])
        if not seeds:
            continue
        zero_payload = packets.get(min(zero_sequences), {}).get('payload')
        if len(seeds) != 1 or not _verify_adopted_seed(
                seeds[0], zero_payload, info.get('source_total')):
            reasons.append('unbound_masa_source_response')


def check_masa_request_identities(observations, record, scope):
    """Reject observed contradictions before build/form eligibility is tested.

    The existing selected-record helper validates literal scope and URL identity;
    it does not impose corporate tax codes or corporate primary payload shapes.
    Check both Masa families: an unexpected family must not hide another return.
    """
    selected = _corporate_selected(record, scope)
    for event in observations:
        if not isinstance(event, dict):
            raise JsonSafetyError('Masa request observation is invalid')
        _corporate_privacy(event)
        url = event.get('url')
        if not _corporate_url(url):
            raise JsonSafetyError('Masa request origin is unauthorized')
        path = urlparse(url).path
        if path in _PREFILL_PATHS:
            identity_key = 'RecordId'
        elif path.startswith(_GRID_PREFIXES):
            identity_key = 'ReturnSheetRecordId'
        else:
            continue
        request = event.get('request_json')
        if not isinstance(request, dict) or identity_key not in request:
            # Absence is not proof of identity. The adapter separately requires
            # full bindings; continue so a later contradiction cannot be hidden.
            continue
        if type(request[identity_key]) is not str or request[identity_key] != selected['record_id']:
            raise JsonSafetyError('Observed Masa request contradicts selected return')


_MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
           'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')


def bind_ppn_listing_identity(response, *, record, scope):
    """Bind PPN identity without unrelated mixed-list display catalogs."""
    return _bind_masa_listing_identity(response, record=record, scope=scope, tax='PPN')


def bind_pph21_listing_identity(response, *, record, scope):
    """Bind literal PPh21 listing identity from the original response bytes."""
    return _bind_masa_listing_identity(response, record=record, scope=scope, tax='PPh Pasal 21/26')


def bind_unifikasi_listing_identity(response, *, record, scope):
    return _bind_masa_listing_identity(response, record=record, scope=scope, tax='PPh Unifikasi')


def bind_corporate_listing_identity(response, *, record, scope):
    """Bind the verified Rupiah annual listing, without granting form eligibility."""
    return _bind_masa_listing_identity(response, record=record, scope=scope, tax='PPh Badan')


def _bind_masa_listing_identity(response, *, record, scope, tax):
    # Share custody checks, not display aliases or inferred tax classifications.
    prefix, tax_code, sheet_code = {
        'PPN': ('ppn', 'VAT_VAT', 'VAT_VATR'),
        'PPh Pasal 21/26': ('pph21', 'ICT_WIT', 'ICT_WITR'),
        'PPh Unifikasi': ('unifikasi', 'ICT_WT', 'ICT_WTR'),
        'PPh Badan': ('corporate', 'ICT_RCIT', 'ICT_RCITR'),
    }[tax]
    unavailable = {'eligible': False, 'reason': 'missing_native_' + prefix + '_listing_identity'}
    if record.get('meta', {}).get('Jenis Pajak') != tax:
        return unavailable
    if record.get('scope') != list(scope):
        raise JsonSafetyError(tax + ' listing scope contradicts selected return')
    if not isinstance(response, dict) or not isinstance(response.get('binding'), dict):
        return unavailable
    body = response.get('body')
    if not isinstance(body, bytes) or not body or len(body) > 32 * 1024 * 1024:
        return unavailable
    source = record.get('list_url', '')
    context = {**response['binding'], 'taxpayer_id': urlparse(source).path.rstrip('/').split('/')[-1],
               'source_url': source, 'source_status': record.get('source_status'),
               'page': record.get('list_page'), 'sequence': response.get('sequence'),
               'after_sequence': response.get('after_sequence'), 'year': scope[1],
               'year_basis': scope[2]}
    # This performs custody/count/identity checks even when display is ineligible.
    checked = adapt_inventory_page(body, context=context)
    if checked.get('reason') == 'unsupported_request_filter':
        return unavailable
    try:
        envelope = json.loads(body.decode('utf-8-sig'), object_pairs_hook=_object_pairs,
                              parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError):
        return unavailable
    if not isinstance(envelope, dict) or envelope.get('IsSuccessful') is not True:
        return unavailable
    payload = envelope.get('Payload')
    if not isinstance(payload, dict) or not isinstance(payload.get('Data'), list):
        return unavailable
    rows = payload['Data']
    if rows != response.get('rows') or payload.get('TotalRecords') != response.get('total'):
        raise JsonSafetyError(tax + ' listing observations differ from original response bytes')
    candidates = [row for row in rows if row.get('RecordId') == record.get('record_id')]
    if len(candidates) != 1:
        raise JsonSafetyError('Selected ' + tax + ' identity is absent or repeated in verified list page')
    row = candidates[0]
    expected = {TAXPAYER_AGGREGATE_FIELD: context['taxpayer_id'],
                'TaxTypeCode': tax_code, 'ReturnSheetTypeCode': sheet_code,
                'ReturnSheetStatusCode': 'SUBMITTED',
                'ReturnSheetModel': record.get('meta', {}).get('Model SPT')}
    for key, value in expected.items():
        if key in row and row[key] != value:
            raise JsonSafetyError(tax + ' listing identity contradicts selected ' + key)
    keys = set(expected) | {'RecordId', 'AggregateIdentifier', 'TaxPeriodCode'}
    if any(type(row.get(key)) is not str or not row[key] or row[key] != row[key].strip() for key in keys):
        return unavailable
    fields = {key: row[key] for key in keys}
    reasons = []
    if tax == 'PPh Badan':
        period = fields['TaxPeriodCode']
        if not re.fullmatch(r'0112[0-9]{4}', period):
            return unavailable
        year = int(period[4:])
        if scope[2] == 'period' and year != scope[1]:
            raise JsonSafetyError('Corporate listing period contradicts selected scope')
        if record['meta'].get('Masa Pajak') not in (period, f'Januari - Desember {year}'):
            raise JsonSafetyError('Corporate listing period contradicts selected display')
    else:
        _selected_period(record, {'native_fields': fields}, scope, reasons)
    if reasons:
        return unavailable
    model = fields['ReturnSheetModel']
    if model != 'Normal' and not re.fullmatch(r'Amendment [0-9]{3}', model):
        return unavailable
    identity = {'record_id': fields['RecordId'], 'aggregate_id': fields['AggregateIdentifier'],
                'taxpayer_id': fields[TAXPAYER_AGGREGATE_FIELD], 'source_url': source,
                'source_status': context['source_status'], 'page': context['page'],
                'sequence': context['sequence'], 'body_sha256': hashlib.sha256(body).hexdigest()}
    for key, value in record.get('source_identity', {}).items():
        if key in ('record_id', 'aggregate_id', 'taxpayer_id', 'source_url') and value != identity[key]:
            raise JsonSafetyError('Previously bound ' + tax + ' listing identity changed')
    for key, value in record.get('source_fields', {}).items():
        if key in fields and value != fields[key]:
            raise JsonSafetyError('Previously bound ' + tax + ' listing field changed')
    return {'eligible': True, 'source_fields': fields, 'source_identity': identity}


def _selected_period(record, selected, scope, reasons):
    code = selected['native_fields'].get('TaxPeriodCode')
    if code is None:
        reasons.append('missing_native_masa_period_binding')
        return None
    if type(code) is not str or not re.fullmatch(r'[0-9]{8}', code):
        raise JsonSafetyError('Selected Masa period is not a literal native code')
    first, last, year = int(code[:2]), int(code[2:4]), int(code[4:])
    if not 1 <= first <= last <= 12:
        raise JsonSafetyError('Selected Masa period month bounds are invalid')
    if scope[2] == 'period' and year != scope[1]:
        raise JsonSafetyError('Selected Masa period contradicts scope year')
    # Inventories preserve the literal source code; older captures may retain
    # its reviewed caption. Neither spelling may repair a different code.
    label = record.get('meta', {}).get('Masa Pajak')
    if isinstance(label, str) and re.fullmatch(r'[0-9]{8}', label) and label != code:
        raise JsonSafetyError('Selected Masa period label contradicts native code')
    if first == last and label not in (code, f'{_MONTHS[first - 1]} {year}'):
        raise JsonSafetyError('Selected Masa period label contradicts native code')
    if first != last:
        reasons.append('unsupported_masa_period_range')
    return code


def _identity_field(source, name, expected, reasons, *, scalar_type=str):
    if name not in source:
        reasons.append('missing_masa_identity_' + name)
        return
    if expected is None:
        reasons.append('unbound_masa_identity_' + name)
        return
    value = source[name]
    if type(value) is not scalar_type or value != expected:
        # Never include source values in exception text.
        raise JsonSafetyError('Masa source identity contradicts selection: ' + name)


def _check_period_evidence(code, record, scope, reasons):
    """Validate source period evidence even when the listing binding is absent."""
    if type(code) is not str or not re.fullmatch(r'[0-9]{8}', code):
        raise JsonSafetyError('Masa source period is not a literal native code')
    first, last, year = int(code[:2]), int(code[2:4]), int(code[4:])
    if not 1 <= first <= last <= 12:
        raise JsonSafetyError('Masa source period month bounds are invalid')
    if scope[2] == 'period' and year != scope[1]:
        raise JsonSafetyError('Masa source period contradicts scope year')
    label = record.get('meta', {}).get('Masa Pajak')
    if isinstance(label, str) and re.fullmatch(r'[0-9]{8}', label):
        if label != code:
            raise JsonSafetyError('Masa source period contradicts selected literal period')
        return code
    known_label = isinstance(label, str) and any(
        re.fullmatch(re.escape(month) + r' [0-9]{4}', label) for month in _MONTHS)
    if known_label and (first != last or label != f'{_MONTHS[first - 1]} {year}'):
        raise JsonSafetyError('Masa source period contradicts selected display period')
    if not known_label:
        reasons.append('unverified_masa_display_period')
    return code


def _check_primary(payload, record, selected, scope, period, tax, reasons):
    if not isinstance(payload, dict):
        reasons.append('unsupported_masa_primary_payload')
        return None
    _identity_field(payload, 'TIN', scope[0], reasons)
    _identity_field(payload, 'TaxpayerIdentifier', selected['frame_taxpayer'], reasons)
    outer_period = None
    if 'PeriodCode' in payload:
        outer_period = _check_period_evidence(payload['PeriodCode'], record, scope, reasons)
    _identity_field(payload, 'PeriodCode', period, reasons)
    # This cross-check reference is not a substitute for the missing listing
    # binding: its missing/unbound reasons still prevent native eligibility.
    checked_period = period if period is not None else outer_period
    literal_model = record.get('meta', {}).get('Model SPT')
    native_model = selected['native_fields'].get('ReturnSheetModel')
    if native_model is not None and native_model != literal_model:
        raise JsonSafetyError('Masa literal listing model contradicts selected return')
    model = 'NORMAL' if literal_model == 'Normal' else None
    if (tax in ('PPN', 'PPh Unifikasi') and isinstance(literal_model, str)
            and re.fullmatch(r'Amendment [0-9]{3}', literal_model)
            and native_model == literal_model):
        model = 'AMENDMENT'
        _identity_field(payload, 'ReturnSheetStatusCode', 'SUBMITTED', reasons)
    _identity_field(payload, 'ReturnSheetModel', model, reasons)
    if model is None:
        reasons.append('unsupported_masa_model_binding')
    if checked_period is not None:
        year, first, last = checked_period[4:], str(int(checked_period[:2])), str(int(checked_period[2:4]))
        if tax == 'PPN':
            _identity_field(payload, 'PeriodYear', year, reasons, scalar_type=_CorporateNumber)
            _identity_field(payload, 'PeriodMonth', first, reasons, scalar_type=_CorporateNumber)
        else:
            _identity_field(payload, 'PeriodYear', year, reasons)
            _identity_field(payload, 'PeriodStartMonth', first, reasons)
            _identity_field(payload, 'PeriodEndMonth', last, reasons)
    if tax == 'PPN':
        _identity_field(payload, 'ReturnSheetType', 'VAT_VATR', reasons)
        # Normal projections also exclude the draft-only attachment overrides.
        # A submitted listing alone cannot repair contradictory primary bytes.
        _identity_field(payload, 'ReturnSheetStatusCode', 'SUBMITTED', reasons)
    elif tax == 'PPh Unifikasi':
        # Live withholding-tax primary carries no ReturnSheetType (verified
        # 2026-11-07); family is proven by the prefill endpoint plus TIN,
        # period and submitted-status checks above and the listing binding.
        # Submitted is the reviewed lifecycle: draft can depend on login claims.
        _identity_field(payload, 'ReturnSheetStatusCode', 'SUBMITTED', reasons)
    if payload.get('IsFound') is not True:
        reasons.append('masa_primary_not_found')
    raw_form = payload.get('FormData')
    if type(raw_form) is not str:
        reasons.append('missing_masa_form_data')
        return None
    form = _corporate_json(raw_form)
    _corporate_privacy(form)
    if not isinstance(form, dict):
        reasons.append('unsupported_masa_form_shape')
        return None
    _identity_field(form, 'ReturnSheetRecordIdentifier', selected['record_id'], reasons)
    _identity_field(form, 'ReturnSheetAggregateIdentifier', selected['aggregate_id'], reasons)
    if 'TaxPeriodCode' in form:
        _check_period_evidence(form['TaxPeriodCode'], record, scope, reasons)
    _identity_field(form, 'TaxPeriodCode', checked_period, reasons)
    _identity_field(form, 'TIN' if tax == 'PPN' else 'TaxIdentificationNumber', scope[0], reasons)
    if tax == 'PPN':
        _identity_field(form, 'TaxType', 'VAT_VAT', reasons)
        _identity_field(form, 'ReturnSheetModel', model, reasons)
    return form


def _check_pph21_primary(payload, record, selected, scope, period, reasons):
    """Check article-2126's actual keys before any presentation fallback."""
    if not isinstance(payload, dict):
        reasons.append('unsupported_masa_primary_payload')
        return None
    literal_model = record.get('meta', {}).get('Model SPT')
    native = selected['native_fields']
    if native.get('ReturnSheetModel') is not None and native['ReturnSheetModel'] != literal_model:
        raise JsonSafetyError('Masa literal listing model contradicts selected return')
    model = 'NORMAL' if literal_model == 'Normal' else None
    if (isinstance(literal_model, str) and re.fullmatch(r'Amendment [0-9]{3}', literal_model)
            and native.get('ReturnSheetModel') == literal_model):
        model = 'AMENDMENT'
    _identity_field(payload, 'TIN', scope[0], reasons)
    _identity_field(payload, 'ReturnSheetModel', model, reasons)
    if 'TaxpayerIdentifier' in payload:
        _identity_field(payload, 'TaxpayerIdentifier', selected['frame_taxpayer'], reasons)
    if model is None:
        reasons.append('unsupported_masa_model_binding')

    # Metadata can disprove primary identity without supplying the missing
    # listing binding. Keep its ineligibility reason and never promote it.
    checked_period = period
    label = record.get('meta', {}).get('Masa Pajak')
    if checked_period is None and isinstance(label, str) and re.fullmatch(r'[0-9]{8}', label):
        checked_period = _check_period_evidence(label, record, scope, reasons)

    def check_period(source, month_key, year_key):
        for key, expected in ((month_key, str(int(checked_period[:2])) if checked_period else None),
                              (year_key, checked_period[4:] if checked_period else str(scope[1]) if scope[2] == 'period' else None)):
            if key not in source or expected is None:
                reasons.append('missing_pph21_period_binding_' + key)
            elif type(source[key]) not in (str, _CorporateNumber) or source[key] != expected:
                raise JsonSafetyError('PPh21 period contradicts selected return: ' + key)

    check_period(payload, 'PeriodMonth', 'PeriodYear')
    _identity_field(payload, 'ReturnSheetStatusCode', native.get('ReturnSheetStatusCode'), reasons)
    if payload.get('ReturnSheetStatusCode') != 'SUBMITTED':
        reasons.append('unverified_pph21_non_submitted_lifecycle')
    if type(payload.get('IsMigrated')) is not bool:
        reasons.append('unbound_pph21_migration_branch')
    raw = payload.get('FormData')
    if type(raw) is not str:
        reasons.append('missing_masa_form_data')
        return None
    form = _corporate_json(raw)
    _corporate_privacy(form)
    if not isinstance(form, dict):
        reasons.append('unsupported_masa_form_shape')
        return None
    _identity_field(form, 'RecordId', selected['record_id'], reasons)
    _identity_field(form, 'ReturnSheetAggregateIdentifier', selected['aggregate_id'], reasons)
    _identity_field(form, 'TIN', scope[0], reasons)
    _identity_field(form, 'TaxType', native.get('TaxTypeCode'), reasons)
    _identity_field(form, 'Status', model, reasons)
    check_period(form, 'TaxPeriodMonth', 'TaxPeriodYear')
    return form


def adapt_masa_detail(bodies, *, record, scope, observed_forms):
    """Check the whole captured attempt before deciding rendering eligibility.

    Packet custody primitives do not impose a corporate schema. In contrast,
    the corporate primary decoder must not be used for these FormData payloads.
    Semantic form projections are deliberately gated separately from safety.
    """
    selected = _corporate_selected(record, scope)
    tax = record.get('meta', {}).get('Jenis Pajak')
    reasons = []
    period = _selected_period(record, selected, scope, reasons)
    if tax not in ('PPN', 'PPh Unifikasi', 'PPh Pasal 21/26'):
        reasons.append('unsupported_masa_tax_kind')
    if not selected['aggregate_id'] or not selected['taxpayer_id']:
        reasons.append('missing_native_masa_identity_binding')
    provenance = {'events': []}
    coverage = {'complete': False, 'source_root_count': 0, 'evidence_row_count': 0, 'grids': []}
    from coretax_masa_bindings import FORMS
    from coretax_masa_projection import project_masa_forms

    sequences, snapshots, packets, clocks = set(), {}, {}, set()
    primary_seen = False
    grid_paths = {
        '/returnsheet/api/' + ('loadndvat/' if kind == 'PPN' else 'loadwtr/') + suffix + '-grid'
        for kind, forms in FORMS.items() for _, roles in forms.values() for _, suffix in roles
    }
    grid_paths.add('/returnsheet/api/loadndvat/lc-grid/footer')
    from coretax_pph21_json_bindings import GRID_COLUMNS, BRANCH_SUMMARY_ENDPOINT
    grid_paths.add(urlparse(BRANCH_SUMMARY_ENDPOINT).path)
    grid_paths.update('/returnsheet/api/loadarticle2126/' + suffix + '-grid' for suffix in GRID_COLUMNS)
    probe_paths = {
        '/returnsheet/api/' + ('loadndvat/' if kind == 'PPN' else 'loadwtr/') + suffix + '-grid'
        for kind, forms in FORMS.items() if kind in ('PPN', 'PPh Unifikasi')
        for _, roles in forms.values() for _, suffix in roles
    }
    probe_paths.update(
        '/returnsheet/api/loadarticle2126/' + suffix + '-grid'
        for suffix in GRID_COLUMNS
    )
    observed_grids = _observed_grid_inventory(observed_forms, probe_paths)
    exempted_probe_endpoints = set()
    attempt, total_bytes = None, 0
    for item in bodies:
        envelope, ctx, attempt, event = _corporate_packet(
            item, selected, scope, attempt, sequences, allow_pph21_reference=tax == 'PPh Pasal 21/26',
            allow_unifikasi_reference=tax == 'PPh Unifikasi')
        clocks.add(_corporate_request_key(event.get('clock_interval')))
        if len(clocks) != 1:
            raise JsonSafetyError('Masa capture clock evidence is missing or mixed within one attempt')
        total_bytes += ctx['bytes']
        if len(sequences) > 1024 or total_bytes > 128 * 1024 * 1024:
            raise JsonSafetyError('Masa source response budget exceeded')
        provenance['events'].append(event)
        check_masa_request_identities([ctx], record, scope)
        path = urlparse(ctx['url']).path
        payload = envelope.get('Payload') if isinstance(envelope, dict) else None
        successful = (200 <= ctx['status'] < 300 and isinstance(envelope, dict)
                      and envelope.get('IsSuccessful') is True)
        form = None
        reference = (ctx['url'] in PPH21_REFERENCE_URLS or ctx['url'] == UNIFIKASI_REFERENCE_URL)
        # Respons grid/footer berulang juga harus memakai snapshot yang sama.
        # Periksa semua paket meski metadata observasi belum mendukung ekspor JSON.
        if path in _PREFILL_PATHS or path.startswith(_GRID_PREFIXES) or reference:
            key = (ctx['url'], _corporate_request_key(ctx.get('request_json')))
            old_hash = snapshots.get(key)
            if old_hash is not None and old_hash != ctx['sha256']:
                raise JsonSafetyError('Masa source snapshot changed within one attempt')
            snapshots[key] = ctx['sha256']
        if path in _PREFILL_PATHS or path.startswith(_GRID_PREFIXES):
            identity_key = 'RecordId' if path in _PREFILL_PATHS else 'ReturnSheetRecordId'
            request = ctx.get('request_json')
            if not isinstance(request, dict) or identity_key not in request:
                reasons.append('missing_masa_request_identity_binding')
        if path in _PREFILL_PATHS:
            primary_seen = True
            source_tax = ('PPN' if path.endswith('/nvat') else
                          'PPh Pasal 21/26' if path.endswith('/article-2126') else 'PPh Unifikasi')
            if tax in ('PPN', 'PPh Unifikasi', 'PPh Pasal 21/26') and source_tax != tax:
                raise JsonSafetyError('Masa primary source family contradicts selected tax')
            if not successful:
                reasons.append('failed_masa_primary_response')
            form = (_check_pph21_primary(payload, record, selected, scope, period, reasons)
                    if source_tax == 'PPh Pasal 21/26' else
                    _check_primary(payload, record, selected, scope, period, source_tax, reasons))
        elif reference:
            if not successful:
                reasons.append('failed_unifikasi_reference_response' if tax == 'PPh Unifikasi'
                               else 'failed_pph21_reference_response')
        elif path in grid_paths:
            _check_masa_grid_response(
                path, tax, ctx, envelope, successful, observed_grids,
                exempted_probe_endpoints, reasons)
        else:
            reasons.append('unbound_masa_source_response')
        packets[ctx['sequence']] = {'event': event, 'payload': payload, 'form': form, 'successful': successful}
        del item
    _check_adopted_grid_seeds(packets, observed_grids, reasons)
    if not primary_seen:
        reasons.append('missing_masa_primary_response')
    try:
        if tax == 'PPh Pasal 21/26':
            from coretax_pph21_projection import project_pph21_forms
            projected = project_pph21_forms(packets, record=record, observed_forms=observed_forms)
        else:
            projected = project_masa_forms(packets, record=record, observed_forms=observed_forms)
    except _UnsupportedMetadata as exc:
        reasons.append(str(exc))
    else:
        if not reasons:
            provenance['bindings'] = projected['bindings']
            if projected.get('reference_catalog_receipt') is not None:
                provenance['reference_catalog_receipt'] = projected['reference_catalog_receipt']
            coverage.update({key: projected[key] for key in ('source_root_count', 'evidence_row_count', 'grids')})
            if tax in ('PPN', 'PPh Pasal 21/26'):
                coverage['omitted_fields'] = projected['omitted_fields']
            coverage['complete'] = True
            return {'eligible': True, 'reason': '', 'sections': projected['sections'],
                    'coverage': coverage, 'provenance': provenance}
    return {'eligible': False, 'reason': ','.join(dict.fromkeys(reasons)), 'sections': [],
            'coverage': coverage, 'provenance': provenance}
