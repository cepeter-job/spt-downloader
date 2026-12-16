"""Create and reconcile KKP rows through Coretax's own working-paper API.

The owned browser remains responsible for login and for binding the exact case
and working-paper component. Every call below runs inside that bound iframe,
which already holds the operator's Coretax session. The page script reads the
session's bearer token and sends it with the request; the token is never
returned to Python, logged or written to disk.

Only the reviewed routes used by Coretax's own creation form are reachable:
case general information, reference data, the case working-paper list, the
case-context update that the form performs, and the working-paper create and
confirmed single-row delete calls.
"""
import base64
from collections import Counter
from dataclasses import dataclass
from datetime import datetime
import json
import re
import time
import uuid

from . import diagnostics
from .kkp_plan import (
    BUSINESS_PROCESS, GUID, MAX_CATALOG_OPTIONS, MAX_GRID_ROWS, MONTHS, MULTI_OBJECT_TAXES, ORIGIN, OWNER, TAXES,
    KkpRefused, KkpRow, preview_digest, select_kkp_deletion, select_tax_objects, valid_catalog_label,
)

BUSINESS_PROCESS_CODE = 'AUDIT'
CREATED = 'CREATED'
WORKING_PAPER_CONTEXT = 'WORKING_PAPER_CONTEXT'
# Live codes of these tables are plain identifiers (BUSINESS_PROCESS is not:
# it contains NON-OBJECTION, and the fixed AUDIT scope does not need it).
REFERENCE_TYPES = ('RETURN_SHEET_TYPE', 'WORKING_PAPER_TYPE', 'WORKING_PAPER_TYPE_TAX_OBJECT_TYPE')
_ROUTES = {
    'case': ('POST', '/casemanagement/api/generalInformation/view'),
    'context': ('POST', '/casemanagement/api/casecontext/update'),
    'list': ('POST', '/casecomponentsworkingpaper/api/workingpaper/getByCase'),
    'create': ('POST', '/casecomponentsworkingpaper/api/workingpaper/create'),
    'delete': ('POST', '/casecomponentsworkingpaper/api/workingpaper/delete'),
    'reference': ('GET', '/referencedata/api/currentreferencedata/id-ID/' + ','.join(REFERENCE_TYPES)),
    'period': ('GET', '/referencedata/api/currentreferencedata/id-ID/PERIOD'),
}
_SESSION_STORAGE_PREFIX = 'cats-angular-clientuser:'
_CALL_MS = 30000
_MAX_RESPONSE_CHARS = 16 * 1024 * 1024
_RESULT_SECONDS = 15
_RESULT_POLL_MS = 1000
_CODE = re.compile(r'[A-Za-z0-9_]{1,80}')
_PERIOD_CODE = re.compile(r'(0[1-9]|1[0-2])(0[1-9]|1[0-2])([0-9]{4})')
_CURRENCY = re.compile(r'[A-Z]{3}')
_TIN = re.compile(r'[0-9]{15,16}')

# One fixed request shape, evaluated in the bound working-paper iframe. It
# mirrors Coretax's own HTTP interceptors: bearer token from the session
# storage of this same origin, the selected-language header, the request URL
# header, and the X-DGT-CODE checksum computed over the exact JSON body.
_CALL = r"""async (request) => {
    const scriptStarted = performance.now();
    const profile = {};
    // These observations are advisory only; never replace a reviewed request outcome.
    const observeVisibility = suffix => {
        try {
            profile['visibility' + suffix] = document.visibilityState;
            profile['focus' + suffix] = document.hasFocus();
        } catch {}
    };
    observeVisibility('Start');
    const finish = result => {
        observeVisibility('End');
        return {...result, profile: {...profile, scriptMs: performance.now() - scriptStarted}};
    };
    if (location.origin !== request.origin) return finish({error: 'origin'});
    const keys = Object.keys(sessionStorage).filter(key => key.startsWith(request.tokenPrefix));
    if (keys.length !== 1) return finish({error: 'token'});
    let user;
    try { user = JSON.parse(sessionStorage.getItem(keys[0])); } catch { return finish({error: 'token'}); }
    const type = user?.token_type, token = user?.access_token;
    if (typeof type !== 'string' || !/^[A-Za-z]{1,20}$/.test(type) || typeof token !== 'string'
            || !token || token.length > 65536 || /\s/.test(token)) return finish({error: 'token'});
    if (typeof user.expires_at === 'number' && user.expires_at * 1000 < Date.now() + 60000)
        return finish({error: 'token_expired'});
    const headers = {'Accept': 'application/json, text/plain, */*', 'Authorization': type + ' ' + token,
                     'request_from': location.href};
    const language = document.cookie.split('; ').find(item => item.startsWith('selectedLanguage='));
    if (language) headers.languageId = language.slice('selectedLanguage='.length);
    let body;
    if (request.method === 'POST') {
        body = JSON.stringify(request.body);
        const key = 'Test', hash = new Int32Array(1);
        for (let i = 0; i < body.length; i++) hash[0] ^= 31 * (key.charCodeAt(i % key.length) + body.charCodeAt(i));
        const bytes = new Uint8Array(4);
        new DataView(bytes.buffer).setInt32(0, hash[0], true);
        headers['Content-Type'] = 'application/json';
        headers['X-DGT-CODE'] = btoa(String.fromCharCode(...bytes));
    }
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), request.timeoutMs);
    let response, text;
    const fetchStarted = performance.now();
    try {
        response = await fetch(request.path, {method: request.method, headers, body, credentials: 'include',
                                              redirect: 'error', cache: 'no-store', signal: controller.signal});
        profile.headersMs = performance.now() - fetchStarted;
        const bodyStarted = performance.now();
        text = await response.text();
        const bodyFinished = performance.now();
        profile.bodyMs = bodyFinished - bodyStarted;
        profile.fetchMs = bodyFinished - fetchStarted;
        profile.responseChars = text.length;
        // Match only a unique completed resource entry from this fetch window.
        // Timing can be unavailable or ambiguous; never infer a zero or log the URL.
        try {
            const url = new URL(request.path, location.href).href;
            const entries = performance.getEntriesByName(url, 'resource').filter(entry =>
                entry.initiatorType === 'fetch' && entry.startTime >= fetchStarted
                && entry.startTime <= bodyFinished);
            profile.resourceState = entries.length === 0 ? 'missing'
                : entries.length > 1 ? 'ambiguous' : 'incomplete';
            if (entries.length === 1) {
                const entry = entries[0];
                if (entry.requestStart > 0 && entry.responseStart >= entry.requestStart
                        && entry.responseEnd >= entry.responseStart && entry.responseEnd <= bodyFinished) {
                    profile.resourceState = 'matched';
                    profile.resourceDurationMs = entry.duration;
                    profile.resourceTtfbMs = entry.responseStart - entry.requestStart;
                    profile.resourceBodyMs = entry.responseEnd - entry.responseStart;
                    profile.bodyAwaitResidualMs = bodyFinished - entry.responseEnd;
                    profile.resourceEncodedBytes = entry.encodedBodySize;
                    profile.resourceDecodedBytes = entry.decodedBodySize;
                }
            }
        } catch {
            profile.resourceState = 'unavailable';
        }
    } catch {
        profile.fetchMs = performance.now() - fetchStarted;
        return finish({error: controller.signal.aborted ? 'timeout' : 'transport', sent: true});
    } finally {
        clearTimeout(timer);
    }
    if (text.length > request.maxChars) return finish({error: 'too_large', status: response.status});
    let json = null;
    const decodeStarted = performance.now();
    try { json = JSON.parse(text); } catch {}
    const decodeMs = performance.now() - decodeStarted;
    if (json && request.periodCodes && Array.isArray(json.Payload)) {
        // The full PERIOD catalog is large. Return only the requested codes.
        for (const group of json.Payload) {
            if (group && Array.isArray(group.Details))
                group.Details = group.Details.filter(item => request.periodCodes.includes(item?.Code));
        }
    }
    return finish({status: response.status, json, decodeMs});
}"""


def dgt_code(body):
    """Return Coretax's X-DGT-CODE checksum for a JSON request body string."""
    key = 'Test'
    value = 0
    for index, character in enumerate(body):
        value ^= 31 * (ord(key[index % len(key)]) + ord(character))
        value = (value + 2 ** 31) % 2 ** 32 - 2 ** 31
    return base64.b64encode(value.to_bytes(4, 'little', signed=True)).decode('ascii')


def _caption(value):
    return ' '.join(value.split())


@dataclass(frozen=True)
class ReferenceEntry:
    code: str
    caption: str
    valid_to: object
    parameters: dict


@dataclass(frozen=True)
class TaxCatalog:
    code: str
    currency: str
    worksheets: dict  # worksheet caption -> (worksheet code, {object caption: object code})


@dataclass(frozen=True)
class CaseInfo:
    taxpayer_id: str
    taxpayer_name: str
    taxpayer_tin: str
    has_working_paper_context: bool
    deletion_refusal: str | None = 'delete_scope'

    @property
    def taxpayer(self):
        return self.taxpayer_id, self.taxpayer_tin, self.taxpayer_name


@dataclass(frozen=True)
class DeletionState:
    status: str | None
    ews_status: str | None
    owner_status: str | None
    snapshot_digest: str


@dataclass(frozen=True)
class ApiRow:
    """One working paper of the bound case, by exact source codes."""

    owner_record_id: str
    base_record_id: str
    tax: str
    period: str
    worksheet: str
    tax_object: str
    owner: str
    business_process: str
    taxpayer: tuple
    deletion_state: DeletionState | None = None

    @property
    def key(self):
        return self.owner, self.tax, self.period, self.worksheet, self.tax_object


@dataclass(frozen=True)
class PlannedRow:
    row: KkpRow
    tax: str
    period: str
    worksheet: str
    tax_object: str
    currency: str

    @property
    def key(self):
        return OWNER, self.tax, self.period, self.worksheet, self.tax_object


def _live(entry, now):
    if entry.valid_to is None:
        return True
    if not isinstance(entry.valid_to, str):
        return False
    try:
        valid_to = datetime.fromisoformat(entry.valid_to.removesuffix('Z').split('+')[0])
    except ValueError:
        return False
    return valid_to > now


def parse_reference(payload, types):
    """Index reference groups by type, refusing missing, repeated or malformed data."""
    if not isinstance(payload, list):
        raise KkpRefused('catalog')
    groups = {}
    for group in payload:
        if not isinstance(group, dict):
            raise KkpRefused('catalog')
        kind, details = group.get('ReferenceDataType'), group.get('Details')
        if kind not in types or kind in groups or not isinstance(details, list):
            raise KkpRefused('catalog')
        entries = []
        for item in details:
            if not isinstance(item, dict):
                raise KkpRefused('catalog')
            code, caption, raw = item.get('Code'), item.get('CodeDescription'), item.get('ParameterData')
            if not isinstance(code, str) or not _CODE.fullmatch(code) or not isinstance(caption, str):
                raise KkpRefused('catalog')
            if raw in (None, ''):
                parameters = {}
            else:
                try:
                    parameters = json.loads(raw) if isinstance(raw, str) else None
                except ValueError:
                    parameters = None
                if not isinstance(parameters, dict):
                    raise KkpRefused('catalog')
            entries.append(ReferenceEntry(code, _caption(caption), item.get('ValidTo'), parameters))
        groups[kind] = tuple(entries)
    if set(groups) != set(types):
        raise KkpRefused('catalog')
    return groups


def build_catalog(reference, kinds, now=None):
    """Build worksheet/object captions and codes exactly as the creation form filters them."""
    now = now or datetime.now()
    result = {}
    for kind in kinds:
        types = [entry for entry in reference['RETURN_SHEET_TYPE'] if entry.caption == TAXES[kind]]
        if len(types) != 1:
            raise KkpRefused('catalog')
        tax = types[0]
        currency = tax.parameters.get('DefaultCurrencyCode')
        if not isinstance(currency, str) or not _CURRENCY.fullmatch(currency):
            raise KkpRefused('catalog')
        worksheets = {}
        for worksheet in reference['WORKING_PAPER_TYPE']:
            allowed = worksheet.parameters.get('TaxReturnTypeCodeList')
            if not _live(worksheet, now) or not isinstance(allowed, list) or tax.code not in allowed:
                continue
            objects = {}
            for item in reference['WORKING_PAPER_TYPE_TAX_OBJECT_TYPE']:
                returns = item.parameters.get('TaxReturnTypes')
                if (not _live(item, now) or item.parameters.get('WorkingPaperTypeCode') != worksheet.code
                        or not isinstance(returns, list) or tax.code not in returns):
                    continue
                if not valid_catalog_label(item.caption) or item.caption in objects:
                    raise KkpRefused('catalog')
                objects[item.caption] = item.code
            if not objects:
                continue
            if not valid_catalog_label(worksheet.caption) or worksheet.caption in worksheets:
                raise KkpRefused('catalog')
            if len(objects) > MAX_CATALOG_OPTIONS:
                raise KkpRefused('catalog')
            worksheets[worksheet.caption] = (worksheet.code, objects)
        if not 1 <= len(worksheets) <= MAX_CATALOG_OPTIONS:
            raise KkpRefused('catalog')
        result[kind] = TaxCatalog(tax.code, currency, worksheets)
    return result


def catalog_entries(catalog):
    """Return the caption-only form stored by the Settings catalog cache."""
    return {kind: {worksheet: list(objects) for worksheet, (_, objects) in tax.worksheets.items()}
            for kind, tax in catalog.items()}


def period_code(first, last):
    first_year, first_month = divmod(first, 12)
    last_year, last_month = divmod(last, 12)
    if first_year != last_year or first_month > last_month:
        raise KkpRefused('period')
    return f'{first_month + 1:02d}{last_month + 1:02d}{first_year}'


def _case_deletion_refusal(closed, approved, working_paper):
    if closed is True:
        return 'delete_case_closed'
    if closed is not False:
        return 'delete_scope'
    if approved is True or approved == 'true':
        return 'delete_ews_approved'
    if approved is not None and approved is not False and approved != 'false':
        return 'delete_scope'
    if not isinstance(working_paper, dict) or not working_paper:
        return 'delete_context_missing'
    return None


def parse_case(payload):
    """Resolve the case taxpayer the creation form would use, refusing unreviewed branches."""
    if not isinstance(payload, dict):
        raise KkpRefused('api_shape')
    if payload.get('BusinessProcessCode') != BUSINESS_PROCESS_CODE:
        raise KkpRefused('case_process')
    taxpayer_id, name, tin = (payload.get(key) for key in (
        'MainTaxpayerIdentifier', 'MainTaxpayerName', 'MainTaxpayerTin'))
    if (not isinstance(taxpayer_id, str) or not re.fullmatch(GUID, taxpayer_id)
            or not isinstance(name, str) or not name.strip() or len(name) > 350
            or not isinstance(tin, str) or not _TIN.fullmatch(tin)):
        raise KkpRefused('case_taxpayer')
    client = {}
    raw = payload.get('Context')
    if raw is not None:
        try:
            context = json.loads(raw) if isinstance(raw, str) else None
            items = context.get('Items') if isinstance(context, dict) else None
            if not isinstance(items, list):
                raise ValueError
            values = [item.get('Value') for item in items
                      if isinstance(item, dict) and item.get('Key') in ('Client', 'PORTAL_CLIENT')]
            if len(values) > 1:
                raise ValueError
            if values:
                client = json.loads(values[0]) if isinstance(values[0], str) else None
                if not isinstance(client, dict):
                    raise ValueError
        except ValueError as error:
            raise KkpRefused('api_shape') from error
    if client.get('TIN'):
        # The form then resolves another taxpayer by TIN. That branch is not reviewed.
        raise KkpRefused('case_taxpayer')
    try:
        working_paper = json.loads(client[WORKING_PAPER_CONTEXT]) if client.get(WORKING_PAPER_CONTEXT) else None
    except (TypeError, ValueError):
        working_paper = None
    deletion_refusal = _case_deletion_refusal(payload.get('Closed'), client.get('WP_APPROVED_ON_EWS'), working_paper)
    return CaseInfo(taxpayer_id, name, tin, bool(working_paper), deletion_refusal)


def parse_rows(payload, case_id, *, for_delete=False):
    """Return the complete case inventory, bound to the exact case."""
    if not isinstance(payload, list) or len(payload) > MAX_GRID_ROWS:
        raise KkpRefused('grid_limit' if isinstance(payload, list) else 'api_shape')
    rows = Counter()
    owners = set()
    fingerprint_ms = 0.0
    for item in payload:
        base = item.get('BaseData') if isinstance(item, dict) else None
        owner = item.get('OwnerData') if isinstance(item, dict) else None
        if not isinstance(base, dict) or not isinstance(owner, dict):
            raise KkpRefused('api_shape')
        values = (owner.get('RecordId'), base.get('RecordId'), base.get('TaxReturnType'), base.get('TaxPeriod'),
                  base.get('WorkingPaperType'), base.get('TaxObjectType'), owner.get('WorkingPaperOwner'),
                  owner.get('BusinessProcess'))
        taxpayer = (base.get('TaxpayerAggregateIdentifier'), base.get('TaxpayerTin'), base.get('TaxpayerName'))
        if not all(isinstance(value, str) for value in (*values, *taxpayer)):
            raise KkpRefused('api_shape')
        if owner.get('CaseAggregateIdentifier') != case_id:
            raise KkpRefused('case_binding')
        if values[0] in owners:
            raise KkpRefused('api_shape')
        owners.add(values[0])
        deletion_state = None
        if for_delete:
            statuses = (base.get('WorkingPaperStatus'), base.get('EwsStatusFlag'),
                        owner.get('WorkingPaperOwnerStatus'))
            if any(value is not None and not isinstance(value, str) for value in statuses):
                raise KkpRefused('api_shape')
            started = time.perf_counter()
            digest = preview_digest(item)
            fingerprint_ms += (time.perf_counter() - started) * 1000
            deletion_state = DeletionState(*statuses, digest)
        rows[ApiRow(*values, taxpayer, deletion_state)] += 1
    if for_delete:
        diagnostics.record('kkp.profile', operation='kkp', kkp_api_route='list',
                           kkp_profile_step='fingerprint', count=len(payload), duration_ms=fingerprint_ms)
    return rows


def build_payload(planned, case, case_id, base_id, owner_id):
    """Build the exact body that Coretax's creation form sends for one row."""
    return {
        'BaseData': {
            'RecordId': base_id, 'WorkingPaperType': planned.worksheet, 'TaxObjectType': planned.tax_object,
            'TaxPeriod': planned.period, 'TaxReturnType': planned.tax, 'TaxObjectNumber': None,
            'Currency': planned.currency, 'TaxpayerAggregateIdentifier': case.taxpayer_id,
            'TaxpayerName': case.taxpayer_name, 'TaxpayerTin': case.taxpayer_tin,
            'WorkingPaperStatus': CREATED, 'WorkingPaperData': json.dumps({}),
        },
        'OwnerData': {
            'RecordId': owner_id, 'BaseDataRecordId': base_id, 'Totals': {}, 'Sanctions': [],
            'BusinessProcess': BUSINESS_PROCESS_CODE, 'WorkingPaperOwner': OWNER, 'Comments': None,
            'TaxAssessmentDocumentId': '', 'WorkingPaperOwnerStatus': CREATED, 'CaseAggregateIdentifier': case_id,
        },
        'CaseAggregateIdentifier': case_id,
    }


class KkpApi:
    """Reviewed working-paper calls inside the bound, authenticated iframe."""

    def __init__(self, portal, check_cancel, case_id):
        if not re.fullmatch(GUID, case_id):
            raise KkpRefused('route')
        self.portal = portal
        self.check_cancel = check_cancel
        self.case_id = case_id
        self.dispatch_attempted = False

    def _guard(self, route, step):
        started = time.perf_counter()
        timings = {}
        try:
            result = self.portal.guard()
            if isinstance(result, dict):
                timings = {key: result[key] for key in (
                    'kkp_guard_route_ms', 'kkp_guard_frame_ms', 'kkp_guard_rpc_ms',
                    'kkp_guard_renderer_ms', 'kkp_guard_residual_ms') if key in result}
        finally:
            diagnostics.record('kkp.profile', operation='kkp', kkp_api_route=route,
                               kkp_profile_step=step, duration_ms=(time.perf_counter() - started) * 1000,
                               **timings)

    def _call(self, route, body=None, *, period_codes=None):
        method, path = _ROUTES[route]
        self.check_cancel()
        self._guard(route, 'guard_before')
        started = time.perf_counter()
        result = self.portal.frame.evaluate(_CALL, {
            'origin': ORIGIN, 'tokenPrefix': _SESSION_STORAGE_PREFIX, 'method': method, 'path': path, 'body': body,
            'timeoutMs': _CALL_MS, 'maxChars': _MAX_RESPONSE_CHARS, 'periodCodes': period_codes,
        })
        eval_ms = (time.perf_counter() - started) * 1000
        timings = {'kkp_eval_ms': eval_ms}
        profile = result.get('profile') if isinstance(result, dict) else None
        if isinstance(profile, dict):
            for source, target in (
                ('scriptMs', 'kkp_script_ms'), ('headersMs', 'kkp_fetch_headers_ms'),
                ('bodyMs', 'kkp_fetch_body_ms'), ('fetchMs', 'kkp_fetch_ms'),
                ('resourceDurationMs', 'kkp_resource_duration_ms'), ('resourceTtfbMs', 'kkp_resource_ttfb_ms'),
                ('resourceBodyMs', 'kkp_resource_body_ms'), ('bodyAwaitResidualMs', 'kkp_body_await_residual_ms'),
            ):
                value = profile.get(source)
                if type(value) in (int, float) and 0 <= value <= 604_800_000:
                    timings[target] = value
            for source, target, allowed in (
                ('visibilityStart', 'kkp_visibility_start', ('visible', 'hidden')),
                ('visibilityEnd', 'kkp_visibility_end', ('visible', 'hidden')),
                ('resourceState', 'kkp_resource_state', ('matched', 'missing', 'ambiguous', 'incomplete', 'unavailable')),
            ):
                value = profile.get(source)
                if type(value) is str and value in allowed:
                    timings[target] = value
            for source, target in (('focusStart', 'kkp_focus_start'), ('focusEnd', 'kkp_focus_end')):
                value = profile.get(source)
                if type(value) is bool:
                    timings[target] = value
            for source, target in (
                ('responseChars', 'kkp_response_chars'), ('resourceEncodedBytes', 'kkp_resource_encoded_bytes'),
                ('resourceDecodedBytes', 'kkp_resource_decoded_bytes'),
            ):
                value = profile.get(source)
                if type(value) is int and 0 <= value <= 1 << 30:
                    timings[target] = value
            if 'kkp_script_ms' in timings:
                timings['kkp_eval_residual_ms'] = max(0.0, eval_ms - timings['kkp_script_ms'])
        if not isinstance(result, dict):
            outcome, status, document = 'malformed', None, None
        elif 'error' in result:
            outcome, status, document = result['error'], result.get('status'), None
        else:
            status, document = result.get('status'), result.get('json')
            if status != 200:
                outcome = 'http_error'
            elif not isinstance(document, dict):
                outcome = 'malformed'
            elif document.get('IsSuccessful') is True:
                outcome = 'ok'
            elif document.get('IsSuccessful') is False:
                outcome = 'rejected'
            else:
                outcome = 'malformed'
        diagnostics.record('kkp.api_call', operation='kkp', kkp_api_route=route, kkp_api_outcome=outcome,
                           kkp_api_status=status if type(status) is int else None,
                           duration_ms=(time.perf_counter() - started) * 1000, **timings)
        if isinstance(result, dict):
            decode_ms = result.get('decodeMs')
            if type(decode_ms) in (int, float) and 0 <= decode_ms <= 604_800_000:
                diagnostics.record('kkp.profile', operation='kkp', kkp_api_route=route,
                                   kkp_profile_step='json_decode', duration_ms=decode_ms)
        self.check_cancel()
        self._guard(route, 'guard_after')
        return outcome, status, document

    def _payload(self, route, body=None, *, retry_list_timeout=False, **options):
        outcome, _, document = self._call(route, body, **options)
        if route == 'list' and retry_list_timeout and outcome == 'timeout':
            outcome, _, document = self._call(route, body, **options)
        if outcome in ('token', 'token_expired'):
            raise KkpRefused('api_token')
        if outcome == 'rejected':
            raise KkpRefused('api_rejected')
        if outcome != 'ok':
            raise KkpRefused('api_unavailable')
        return document.get('Payload')

    def read_case(self):
        return parse_case(self._payload('case', {'AggregateIdentifier': self.case_id, 'LanguageId': 'id-ID'}))

    def read_reference(self):
        return parse_reference(self._payload('reference'), REFERENCE_TYPES)

    def read_periods(self, codes):
        return parse_reference(self._payload('period', period_codes=sorted(codes)), ('PERIOD',))['PERIOD']

    def list_rows(self, *, retry_timeout=False, for_delete=False):
        payload = self._payload('list', {'CaseAggregateIdentifier': self.case_id},
                                retry_list_timeout=retry_timeout)
        started = time.perf_counter()
        try:
            return parse_rows(payload, self.case_id, for_delete=for_delete)
        finally:
            diagnostics.record('kkp.profile', operation='kkp', kkp_api_route='list',
                               kkp_profile_step='list_parse', duration_ms=(time.perf_counter() - started) * 1000,
                               count=len(payload) if isinstance(payload, list) else None)

    def save_working_paper_context(self):
        # Coretax's form saves this default before its first working paper.
        value = json.dumps({'DocumentsGenerated': False}, separators=(',', ':'))
        self._payload('context', {'AggregateIdentifier': self.case_id, 'Context': {
            'Items': [{'Key': WORKING_PAPER_CONTEXT, 'Value': value}]}})

    def create(self, payload):
        """Send one create request. Return 'ok', 'rejected' or 'uncertain'; never retry."""
        return self._write_once('create', payload)

    def delete(self, row):
        """Use the selected original OwnerData.RecordId, never BaseData.RecordId."""
        if not re.fullmatch(GUID, row.owner_record_id) or not _is_deletable(row):
            raise KkpRefused('delete_scope')
        return self._write_once('delete', {'OwnerDataRecordId': row.owner_record_id})

    def _write_once(self, route, payload):
        previously_dispatched = self.dispatch_attempted
        self.dispatch_attempted = True
        outcome, status, _ = self._call(route, payload)
        if outcome in ('token', 'token_expired', 'origin'):
            # The page refused before sending this request.
            self.dispatch_attempted = previously_dispatched
            raise KkpRefused('api_token' if outcome != 'origin' else 'api_unavailable')
        if outcome == 'ok':
            return 'ok'
        # Only an explicit refusal proves nothing was created. A gateway or
        # server error, timeout or unreadable answer remains uncertain.
        if outcome == 'rejected' or (outcome == 'http_error' and type(status) is int and 400 <= status < 500):
            return 'rejected'
        return 'uncertain'

    def wait(self, milliseconds):
        self.check_cancel()
        self.portal.page.wait_for_timeout(milliseconds)
        self.check_cancel()


def _choose(request, field, tax, values):
    if len(values) == 1:
        return values if field == 'tax_objects' else values[0]
    packet = {'step': field, 'tax': tax, 'options': values}
    reply = request(packet)
    if field == 'tax_objects':
        return select_tax_objects(packet, reply)
    if set(reply) != {'option'} or reply['option'] not in values:
        raise KkpRefused('selection')
    return reply['option']


def plan_rows(job, catalog, request):
    """Resolve the requested captions to exact source codes, asking for missing choices."""
    choices = {choice.tax_kind: choice for choice in job.choices}
    selected = {}
    for kind in job.taxes:
        tax = catalog[kind]
        if kind in choices:
            worksheet, objects = choices[kind].worksheet, choices[kind].tax_objects
            if worksheet not in tax.worksheets or not set(objects) <= set(tax.worksheets[worksheet][1]):
                raise KkpRefused('catalog_stale')
        else:
            worksheet = _choose(request, 'worksheet', TAXES[kind], list(tax.worksheets))
            options = list(tax.worksheets[worksheet][1])
            if kind in MULTI_OBJECT_TAXES:
                objects = tuple(_choose(request, 'tax_objects', TAXES[kind], options))
            else:
                objects = (_choose(request, 'tax_object', TAXES[kind], options),)
        selected[kind] = worksheet, objects
    planned = []
    for (kind, first, last), (_, caption) in zip(job.spans(), job.periods(), strict=True):
        tax = catalog[kind]
        worksheet, objects = selected[kind]
        worksheet_code, object_codes = tax.worksheets[worksheet]
        code = period_code(first, last)
        for tax_object in objects:
            planned.append(PlannedRow(KkpRow(TAXES[kind], caption, worksheet, tax_object), tax.code, code,
                                      worksheet_code, object_codes[tax_object], tax.currency))
    return planned


def check_periods(planned, periods, now=None):
    now = now or datetime.now()
    by_code = {}
    for entry in periods:
        if entry.code in by_code:
            raise KkpRefused('period')
        by_code[entry.code] = entry
    for item in planned:
        entry = by_code.get(item.period)
        if (entry is None or not _live(entry, now) or not _PERIOD_CODE.fullmatch(item.period)
                or entry.caption != item.row.period):
            raise KkpRefused('period')


def preview_rows(planned, existing, case):
    """Mark each planned row as existing by exact codes, refusing ambiguity."""
    keys = [item.key for item in planned]
    if len(set(keys)) != len(keys):
        raise KkpRefused('duplicate')
    if any(row.taxpayer != case.taxpayer for row in existing):
        raise KkpRefused('taxpayer')
    preview = []
    for item in planned:
        matches = [row for row in existing.elements() if row.key == item.key]
        if len(matches) > 1:
            raise KkpRefused('duplicate')
        if any(row.business_process != BUSINESS_PROCESS_CODE for row in matches):
            raise KkpRefused('grid_process')
        preview.append({'tax': item.row.tax, 'period': item.row.period, 'worksheet': item.row.worksheet,
                        'tax_object': item.row.tax_object, 'exists': bool(matches)})
    if existing.total() + sum(not item['exists'] for item in preview) > MAX_GRID_ROWS:
        raise KkpRefused('grid_limit')
    return preview


def _require_rows(expected, observed, stage, *, reason='inventory_changed'):
    if observed != expected:
        diagnostics.record('kkp.inventory_difference', level='WARNING', operation='kkp',
                           kkp_inventory_stage=stage, kkp_expected_rows=expected.total(),
                           kkp_observed_rows=observed.total(), kkp_missing_rows=(expected - observed).total(),
                           kkp_extra_rows=(observed - expected).total(), kkp_identifier_only_rows=0,
                           kkp_different_columns='')
        raise KkpRefused(reason, inventory_stage=stage)


def create_and_verify(api, item, baseline, case):
    """Send one create and reconcile the complete case inventory. Never retry."""
    base_id, owner_id = str(uuid.uuid4()), str(uuid.uuid4())
    outcome = api.create(build_payload(item, case, api.case_id, base_id, owner_id))
    deadline = time.monotonic() + _RESULT_SECONDS
    while True:
        observed = api.list_rows()
        added, removed = observed - baseline, baseline - observed
        if removed or added.total() > 1:
            _require_rows(baseline, observed, 'result_verification', reason='result')
        if added:
            row = next(iter(added))
            if outcome != 'ok' or row.key != item.key or row.taxpayer != case.taxpayer \
                    or row.business_process != BUSINESS_PROCESS_CODE:
                _require_rows(baseline, observed, 'result_verification', reason='result')
            diagnostics.record('kkp.api_result', operation='kkp',
                               kkp_api_owner_id='preserved' if row.owner_record_id == owner_id else 'replaced')
            return observed
        if outcome == 'rejected':
            # Coretax answered with a refusal and the inventory is unchanged.
            raise KkpRefused('create_rejected')
        if time.monotonic() >= deadline:
            raise KkpRefused('result')
        api.wait(_RESULT_POLL_MS)


def _require_case(api, expected):
    current = api.read_case()  # parse_case also revalidates AUDIT and the client context.
    if current.taxpayer != expected.taxpayer:
        raise KkpRefused('case_taxpayer')
    return current


def execute_api_batch(api, planned, baseline, case, confirmed, check_cancel, on_verified, *, on_create=None):
    if confirmed is not True:
        raise KkpRefused('consent')
    context_initialized = False
    last_created = 0
    for index, item in enumerate(planned, 1):
        with diagnostics.detail_context(ordinal=index):
            check_cancel()
            if any(row.key == item.key for row in baseline):
                continue
            current = _require_case(api, case)
            with diagnostics.measure('kkp_pre_row_inventory', operation='kkp'):
                _require_rows(baseline, api.list_rows(retry_timeout=current.has_working_paper_context), 'verification')
            check_cancel()
            if not current.has_working_paper_context:
                if context_initialized:
                    raise KkpRefused('api_shape')
                api.save_working_paper_context()
                context_initialized = True
                check_cancel()
                if not _require_case(api, case).has_working_paper_context:
                    raise KkpRefused('api_shape')
                with diagnostics.measure('kkp_pre_row_inventory', operation='kkp'):
                    _require_rows(baseline, api.list_rows(retry_timeout=True), 'verification')
                check_cancel()
            # The complete pre-create read also verified the skipped rows before this one.
            if index > last_created + 1:
                on_verified(index - 1)
                check_cancel()
            with diagnostics.measure('kkp_post_dispatch_inventory', operation='kkp'):
                if on_create is not None:
                    on_create(index)
                baseline = create_and_verify(api, item, baseline, case)
            last_created = index
            on_verified(index)
    if planned and not last_created:
        check_cancel()
        with diagnostics.measure('kkp_existing_inventory', operation='kkp'):
            _require_rows(baseline, api.list_rows(), 'verification')
    # A successful post-create read already covered any trailing existing rows.
    if last_created < len(planned):
        check_cancel()
        on_verified(len(planned))


def run_api_batch(api, job, request, check_cancel, on_verified, *, on_create=None):
    """Preview and create the confirmed batch through the reviewed API routes."""
    if job.catalog_refresh:
        raise KkpRefused('input')
    case = api.read_case()
    catalog = build_catalog(api.read_reference(), job.taxes)
    planned = plan_rows(job, catalog, request)
    check_periods(planned, api.read_periods({item.period for item in planned}))
    baseline = api.list_rows()
    preview = preview_rows(planned, baseline, case)
    check_cancel()
    plan_digest = preview_digest({'url': job.url, 'taxpayer': case.taxpayer,
                                  'rows': [(item.key, item.currency) for item in planned]})
    if job.retry is not None:
        required = job.retry.required_existing
        if (job.retry.plan_digest != plan_digest or required > len(preview)
                or any(not row['exists'] for row in preview[:required])):
            raise KkpRefused('retry_unverified')
    packet = {'step': 'confirm', 'rows': preview, 'tin_suffix': case.taxpayer_tin[-4:],
              'process': BUSINESS_PROCESS, 'plan_digest': plan_digest}
    fingerprint = preview_digest(packet)
    with diagnostics.measure('kkp_confirmation', operation='kkp'):
        reply = request(packet)
    if set(reply) != {'confirm', 'digest'} or reply['digest'] != fingerprint:
        raise KkpRefused('consent')
    execute_api_batch(api, planned, baseline, case, reply['confirm'], check_cancel,
                      lambda index: on_verified(index, len(planned)), on_create=on_create)


def _is_deletable(row):
    # Limit the new action to unequivocally local, unapproved Audit drafts.
    state = row.deletion_state
    return (row.owner == OWNER and row.business_process == BUSINESS_PROCESS_CODE
            and state is not None and state.status == CREATED
            and state.ews_status in (None, '') and state.owner_status in (None, CREATED))


def _delete_preview(rows, references):
    labels = {}
    for kind in REFERENCE_TYPES:
        entries = references[kind]
        counts = Counter(entry.code for entry in entries)
        labels[kind] = {entry.code: entry.caption for entry in entries if counts[entry.code] == 1}
    preview = []
    for row in rows:
        start, end, year = _PERIOD_CODE.fullmatch(row.period).groups()
        first, last = MONTHS[int(start) - 1], MONTHS[int(end) - 1]
        period = f'{first} {year}' if start == end else f'{first} - {last} {year}'
        preview.append(dict(tax=labels['RETURN_SHEET_TYPE'].get(row.tax, row.tax), period=period,
                            worksheet=labels['WORKING_PAPER_TYPE'].get(row.worksheet, row.worksheet),
                            tax_object=labels['WORKING_PAPER_TYPE_TAX_OBJECT_TYPE'].get(row.tax_object, row.tax_object),
                            owner_suffix=row.owner_record_id[-8:]))
    return preview


def _verify_deletion(api, row, baseline):
    """Return the post-delete inventory only after exact, acknowledged reconciliation."""
    expected = baseline - Counter({row: 1})
    outcome = api.delete(row)
    deadline = time.monotonic() + _RESULT_SECONDS
    while True:
        observed = api.list_rows(for_delete=True)
        if observed != baseline:
            _require_rows(expected, observed, 'delete_verification', reason='result')
            if outcome != 'ok':
                raise KkpRefused('delete_unacknowledged')
            return observed
        if outcome == 'rejected':
            raise KkpRefused('delete_rejected')
        if time.monotonic() >= deadline:
            raise KkpRefused('result')
        api.wait(_RESULT_POLL_MS)


def run_api_deletion(api, request, check_cancel, on_verified=None):
    """Confirm exact selected drafts and reconcile each removal before the next."""
    case = api.read_case()
    if case.deletion_refusal is not None:
        raise KkpRefused(case.deletion_refusal)
    baseline = api.list_rows(for_delete=True)
    if any(row.taxpayer != case.taxpayer for row in baseline):
        raise KkpRefused('taxpayer')
    counts = Counter(row.key for row in baseline.elements())
    candidates = sorted((row for row in baseline if _is_deletable(row) and counts[row.key] == 1
                         and re.fullmatch(GUID, row.owner_record_id) and re.fullmatch(GUID, row.base_record_id)
                         and all(_CODE.fullmatch(code) for code in (row.tax, row.worksheet, row.tax_object))
                         and _PERIOD_CODE.fullmatch(row.period)), key=lambda row: (row.tax, row.period, row.key))
    diagnostics.record('kkp.delete_candidates', operation='kkp', total=sum(baseline.values()),
                       eligible=len(candidates), count=sum(n for row, n in baseline.items() if _is_deletable(row)),
                       rejected=sum(baseline.values()) - len(candidates))
    if not candidates:
        raise KkpRefused('delete_empty')
    packet = {'step': 'delete', 'tin_suffix': case.taxpayer_tin[-4:],
              'rows': _delete_preview(candidates, api.read_reference())}
    check_cancel()
    with diagnostics.measure('kkp_confirmation', operation='kkp'):
        indices = select_kkp_deletion(packet, request(packet))
    for ordinal, index in enumerate(indices, 1):
        check_cancel()
        chosen = candidates[index]
        current = _require_case(api, case)
        if current.deletion_refusal is not None:
            raise KkpRefused(current.deletion_refusal)
        with diagnostics.measure('kkp_pre_dispatch_inventory', operation='kkp'):
            _require_rows(baseline, api.list_rows(retry_timeout=True, for_delete=True), 'verification')
        check_cancel()
        with diagnostics.measure('kkp_post_dispatch_inventory', operation='kkp'):
            baseline = _verify_deletion(api, chosen, baseline)
        if on_verified is not None:
            on_verified(ordinal, len(indices))
    return len(indices)


def read_api_catalog(api, job):
    """Read worksheet/object captions for the Settings catalog, without any write."""
    if not job.catalog_refresh:
        raise KkpRefused('input')
    return catalog_entries(build_catalog(api.read_reference(), job.taxes))


def case_id_from_url(url):
    match = re.fullmatch(re.escape(ORIGIN) + r'/case-management/id-ID/case-pinned-components/(' + GUID + ')', url)
    if not match:
        raise KkpRefused('route')
    return match[1]
