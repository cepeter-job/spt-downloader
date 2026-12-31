"""Owned Accounting observers, separate from all native SPT admission rules."""
from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import time
import uuid
from urllib.parse import urlsplit
from playwright.sync_api import Error as PlaywrightError

from coretax_mpn import (ORIGIN, MpnSafetyError, MpnUnsupported, decode_mpn,
                         source_integer, _identity, MpnNumber, require_mpn,
                         project_payment, validate_mpn, MAX_BODY, MAX_EVIDENCE, MAX_RESPONSES,
                         _mpn_directories, _source_digest, REQUEST_LANGUAGES, validate_page_total,
                         period_code_year, DEBIT_NONZERO_INVENTORY, mpn_parent_filters_match,
                         mpn_parent_matches_scope, mpn_preparation_date_query,
                         DIRECT_POST_ORIGIN, DIRECT_BOOTSTRAP_ORIGIN, DIRECT_LIST_FIRST_TRANSPORT,
                         TERMINAL_PROBE_ORIGIN,
                         rounded_terminal_total, validate_terminal_probe, normalized_mpn_query,
                         mpn_experimental_anchor_matches, mpn_scoped_filters_match,
                         mpn_direct_bootstrap_query,
                         MPN_PAGE_SIZES, MPN_LIST_PAGE_SIZES, PROBE_ORIGIN, SCOPED_POST_ORIGIN,
                         SCOPED_ONLY_MODE,
                         SCOPED_BOOTSTRAP_ORIGIN, supports_blank_detail_classification)
from coretax_portal_request import dispose_owned_document

LIST_PATH = '/accounting/api/taxpayeraccounting/list'
DETAIL_PATH = '/accounting/api/taxpayeraccounting/listdetail'



class _AccountingObserverState:
    def __init__(self, page, taxpayer_id, folder, check_cancel=None):
        if not _identity(taxpayer_id):
            raise MpnSafetyError('MPN taxpayer identity is unsupported')
        self.page, self.taxpayer_id = page, taxpayer_id
        self.folder, self.check_cancel = folder, check_cancel
        self.sequence = 0
        self.pending = {}
        self.latest = {}
        self.navigation_source = None
        self.committed = False
        self.safety_failed = False
        self.failed = False
        self.failure_reason = None
        self.diagnostic_directory = None
        self.preparation_scope = None
        self.preparation_npwp = None
        self.experimental_baseline = None
        self.parent_id = None
        self.closed = False
        self._document = None
        self._binding_document = False
        self._navigation_attempt = None
        self._identity_deadline = None
        self.request_language = None
        self._action = None
        self.direct_action = None
        self.handlers = {'framenavigated': self.on_navigation, 'request': self.on_request,
                         'requestfailed': self.on_request_failed, 'response': self.on_response}
        for event, callback in self.handlers.items():
            page.on(event, callback)

    def _stop(self):
        if self.check_cancel:
            self.check_cancel()

    def _reject(self, *, safety=False, reason=None, kind=None, cardinality=None):
        if safety:
            self.safety_failed = True
        else:
            self.failed = True
            if self.failure_reason is None:
                # Callback exceptions may contain taxpayer IDs or payloads.
                # Preserve only a literal first-failure category.
                allowed = {
                    'request_shape', 'request_handler', 'request_transport',
                    'response_request', 'response_status', 'response_content_type',
                    'response_body', 'response_shape', 'response_count',
                    'response_total_invalid', 'response_offset_exceeds_total',
                    'response_row_count_mismatch', 'response_row_shape_invalid',
                    'response_identity',
                }
                self.failure_reason = reason if reason in allowed else 'other'
                from spt_desktop import diagnostics
                diagnostics.record(
                    'mpn.observer_refused', level='WARNING',
                    mpn_observer_reason=self.failure_reason,
                    mpn_paginator_kind=kind if kind in ('list', 'detail') else None,
                    **(cardinality or {}))
        self.pending.clear()
        self.latest.clear()
        self.end_action()
        if safety:
            self._navigation_attempt = None
            self._binding_document = False
            self._identity_deadline = None
            self._release_document()

    def _release_document(self):
        document, self._document = self._document, None
        dispose_owned_document(document)

    def _same_document(self):
        self._stop()
        document, attempt = self._document, self._navigation_attempt
        try:
            same = document is not None and document.evaluate('(d) => d === document') is True
        except Exception:
            same = False
        self._stop()
        return (same and attempt is not None and attempt is self._navigation_attempt
                and document is self._document and self.committed and not self.closed
                and not self.safety_failed
                and self.page.url == self.navigation_source
                and (self._identity_deadline is None or time.monotonic() < self._identity_deadline))

    def begin_navigation(self, url):
        self._stop()
        expected = ORIGIN + '/accounting/id-ID/balancesheet/' + self.taxpayer_id
        if url != expected or self.closed:
            raise MpnSafetyError('MPN navigation is outside its literal owned route')
        self.navigation_source = None
        self.end_action()
        self._navigation_attempt = object()
        self._binding_document = False
        self._identity_deadline = None
        self._release_document()
        self._stop()
        self.navigation_source = expected
        self.committed = self.safety_failed = self.failed = False
        self.failure_reason = None
        self.pending.clear()
        self.latest.clear()
        self.parent_id = None
        self.request_language = None

    def close(self):
        if self.closed:
            return
        for event, callback in self.handlers.items():
            self.page.remove_listener(event, callback)
        self.pending.clear()
        self.latest.clear()
        self.end_action()
        self.parent_id = self.navigation_source = None
        self.closed = True
        self._navigation_attempt = None
        self._binding_document = False
        self._identity_deadline = None
        self._release_document()
        self.request_language = None

class _AccountingObserverRequest:
    def on_navigation(self, frame):
        if self.closed or self.navigation_source is None or frame is not self.page.main_frame:
            return
        if self.safety_failed:
            return
        if frame.url != self.navigation_source or self.page.url != self.navigation_source:
            self._reject(safety=True)
            return
        attempt = self._navigation_attempt
        if self.committed:
            if not self._binding_document:
                same = self._same_document()
                if attempt is self._navigation_attempt and not same:
                    self._reject(safety=True)
            return
        self.committed = True
        self._binding_document = True
        self._identity_deadline = time.monotonic() + 45
        document = None
        try:
            self._stop()
            try:
                document = self.page.evaluate_handle('() => document')
            except Exception:
                if attempt is self._navigation_attempt:
                    self._reject(safety=True)
                return
            if attempt is not self._navigation_attempt:
                return
            self._document = document
            same = self._same_document()
            if attempt is self._navigation_attempt:
                if same:
                    self._identity_deadline = None
                else:
                    self._reject(safety=True)
        except BaseException:
            if attempt is self._navigation_attempt:
                self._reject(safety=True)
            raise
        finally:
            if attempt is self._navigation_attempt:
                self._binding_document = False
            elif document is not None and document is not self._document:
                try:
                    document.dispose()
                except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
                    pass

    def _kind(self, request):
        if getattr(request, 'frame', None) is not self.page.main_frame:
            return None
        parsed = urlsplit(request.url)
        if parsed.path not in (LIST_PATH, DETAIL_PATH):
            return None
        if request.url not in (ORIGIN + LIST_PATH, ORIGIN + DETAIL_PATH):
            raise MpnSafetyError('MPN grid endpoint contradicts its inspected route')
        return 'list' if parsed.path == LIST_PATH else 'detail'

    def _posted(self, request, kind):
        if request.method != 'POST' or request.resource_type not in ('xhr', 'fetch'):
            raise MpnUnsupported('MPN grid request method/type is unsupported')
        raw = getattr(request, 'post_data', None)
        if type(raw) is not str:
            raise MpnUnsupported('MPN original grid request is unavailable')
        data = decode_mpn(raw.encode('utf-8'))
        key = TAXPAYER_AGGREGATE_FIELD if kind == 'list' else 'RecordId'
        if set(data) != {key, 'First', 'Rows', 'SortField', 'SortOrder', 'LanguageId', 'Filters'}:
            raise MpnUnsupported('MPN grid request shape is unsupported')
        if data[key] != (self.taxpayer_id if kind == 'list' else self.parent_id):
            raise MpnSafetyError('MPN grid request contradicts its owned identity')
        first, size = source_integer(data['First']), source_integer(data['Rows'])
        allowed_sizes = MPN_LIST_PAGE_SIZES if kind == 'list' else MPN_PAGE_SIZES
        if (size not in allowed_sizes or first % size
                or type(data['LanguageId']) is not str or data['LanguageId'] not in REQUEST_LANGUAGES
                or data['SortField'] != ('PostingDate' if kind == 'list' else 'TransactionDate')
                or type(data['SortOrder']) is not MpnNumber or str(data['SortOrder']) != '-1'
                or not isinstance(data['Filters'], list)
                or (kind == 'detail' and data['Filters'] != [])):
            raise MpnUnsupported('MPN grid pagination/language/filter shape is unsupported')
        if self.request_language is not None and data['LanguageId'] != self.request_language:
            raise MpnSafetyError('MPN owned request language changed')
        data['First'], data['Rows'] = first, size
        data['SortOrder'] = -1
        if kind == 'list':
            for rule in data['Filters']:
                if (isinstance(rule, dict) and rule.get('PropertyName') == 'Amount'
                        and rule.get('MatchMode') == 'notEquals'
                        and type(rule.get('Value')) is MpnNumber and rule['Value'] == '0'):
                    # Keep the exact reviewed numeric zero as a JSON integer during dispatch and held replay.
                    rule['Value'] = 0
        return data

    def on_request(self, request):
        if (not self.closed and self.committed and self.navigation_source is not None
                and getattr(request, 'frame', None) is self.page.main_frame
                and getattr(request, 'resource_type', None) == 'document'):
            self._reject(safety=True)
            return
        if self.closed or not self.committed or self.safety_failed or self.failed:
            return
        kind = None
        try:
            kind = self._kind(request)
            if kind is None:
                return
            if self.page.url != self.navigation_source or len(self.pending) >= 128:
                raise MpnSafetyError('MPN request document/pending custody changed')
            posted = self._posted(request, kind)
            direct = self.direct_action
            if direct is not None:
                if (direct['request'] is not None or request.resource_type != 'fetch'
                        or kind != direct['kind'] or posted != direct['posted']):
                    raise MpnSafetyError('MPN direct request differs from its owned dispatch')
                direct['request'] = request
            if self.request_language is None:
                self.request_language = posted['LanguageId']
            self.pending[id(request)] = (request, kind, posted)
            action = self._action
            if (action is not None and action['attempt'] is self._navigation_attempt
                    and action['kind'] == kind and not action['seen']):
                action['seen'] = True
                action['request'] = request
        except MpnSafetyError:
            self._reject(safety=True)
        except MpnUnsupported:
            self._reject(reason='request_shape', kind=kind)
        except Exception:
            self._reject(reason='request_handler', kind=kind)

    def on_request_failed(self, request):
        entry = self.pending.pop(id(request), None)
        if entry is not None and entry[0] is request:
            self._reject(reason='request_transport', kind=entry[1])

class _AccountingObserverAction:
    def _retain_rejected_cardinality(self, raw, posted, rows, kind, reason, fields, attempt,
                                     *, preparation=False, stale=False):
        # A rejected response is diagnostic only: never make it a snapshot or
        # reference it from evidence, provenance, workbook proof or replay.
        if self.diagnostic_directory is None:
            return 'not_configured'
        key = TAXPAYER_AGGREGATE_FIELD if kind == 'list' else 'HeaderRecordId'
        owner = self.taxpayer_id if kind == 'list' else self.parent_id
        if (attempt is not self._navigation_attempt or self.safety_failed or self.failed
                or self.closed or self._binding_document or self._document is None
                or not _identity(owner)
                or any(not isinstance(row, dict) or row.get(key) != owner for row in rows)):
            return 'identity_unproved'
        receipt = {'format': 'mpn-rejected-cardinality-v1', 'kind': kind, 'reason': reason,
                   'counts': fields, 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest(),
                   'request': deepcopy(posted)}
        # Keep the first refused body only, bounded by decode_mpn's MAX_BODY.
        # Exclusive names and ordinary pinned ancestors avoid alias/overwrite.
        try:
            from spt_desktop.output_windows import DirectoryGuard
            root = Path(self.diagnostic_directory)
            with DirectoryGuard() as guard:
                guard.include(_mpn_directories(root))
                rejected = root / ('stale-preparation' if stale else
                                   'preparation-cardinality' if preparation else 'rejected-cardinality')
                if (preparation or stale) and rejected.exists():
                    return 'already_saved'
                rejected.mkdir(exist_ok=False)
                guard.include(_mpn_directories(rejected))
                with (rejected / 'response.json').open('xb') as stream:
                    stream.write(raw)
                    stream.flush()
                    os.fsync(stream.fileno())
                with (rejected / 'receipt.json').open('x', encoding='utf-8') as stream:
                    json.dump(receipt, stream, ensure_ascii=False, indent=2)
                    stream.flush()
                    os.fsync(stream.fileno())
            return 'saved'
        except (OSError, ValueError, RuntimeError, MpnSafetyError):
            return 'storage_failed'

    def _preparation_short_page(self, posted, payload, rows, total, kind, action, attempt, request):
        # Observed 2026-12-17: an owned date-filtered Search returns 7/10,
        # TotalRecords=10, Index=null. This is NOT an inventory total mode.
        # Admit only a control-flow receipt, never original page evidence.
        if not (self.preparation_scope == DEBIT_NONZERO_INVENTORY and kind == 'list'
                and self.direct_action is None and not self._binding_document
                and self._document is not None and action is not None and action is self._action
                and action['attempt'] is attempt and action['request'] is request
                and posted['First'] == 0 and posted['Rows'] == total
                and posted['Rows'] in MPN_LIST_PAGE_SIZES
                and 0 <= len(rows) < total and 'Index' in payload and payload['Index'] is None
                and mpn_preparation_date_query(posted, inventory_scope=self.preparation_scope)):
            return False
        ids = set()
        for row in rows:
            if not isinstance(row, dict) or not _identity(row.get('RecordId')):
                return False
            if (row.get(TAXPAYER_AGGREGATE_FIELD) != self.taxpayer_id
                    or row.get('TaxpayerTIN') != self.preparation_npwp):
                raise MpnSafetyError('MPN preparation taxpayer identity changed')
            if (row['RecordId'] in ids or row.get('IsCancelled') is not False
                    or not mpn_parent_matches_scope(row, self.preparation_scope)):
                return False
            ids.add(row['RecordId'])
        return True

    def begin_action(self, kind):
        """Arm one preparation click without an intervening browser RPC."""
        self._stop()
        if (kind != 'list' or self._action is not None or self.closed or not self.committed
                or self.safety_failed or self.failed or self._binding_document
                or self._document is None or self._navigation_attempt is None):
            raise MpnSafetyError('MPN preparation action ownership is unproved')
        token = object()
        self._action = {'token': token, 'attempt': self._navigation_attempt, 'kind': kind,
                        'seen': False, 'request': None, 'snapshot': None}
        return token

    def end_action(self, token=None):
        action = self._action
        if action is not None and (token is None or token is action['token']):
            self._action = None
            action['request'] = action['snapshot'] = None

    def _action_state(self, token, kind):
        action = self._action
        if (action is None or action['token'] is not token or action['kind'] != kind
                or action['attempt'] is not self._navigation_attempt):
            self._reject(safety=True)
            raise MpnSafetyError('MPN preparation action attempt changed')
        return action

    def begin_detail(self, parent_id):
        self._check_state()
        if not _identity(parent_id):
            raise MpnSafetyError('MPN selected header identity is unsupported')
        # No late reply to a previous selected parent can certify this one.
        self.pending = {key: entry for key, entry in self.pending.items() if entry[1] != 'detail'}
        self.latest.pop('detail', None)
        self.parent_id = parent_id

    def _check_state(self, *, allow_document_pending=False):
        self._stop()
        if (self.closed or self.safety_failed or not self.committed
                or self.page.url != self.navigation_source):
            self._reject(safety=True)
            raise MpnSafetyError('MPN owned document/request identity changed')
        if self.failed:
            raise MpnUnsupported('MPN owned grid capture failed')
        attempt = self._navigation_attempt
        if self._binding_document and allow_document_pending:
            if self._identity_deadline is not None and time.monotonic() < self._identity_deadline:
                return
        elif not self._binding_document and self._same_document():
            if self.failed:
                raise MpnUnsupported('MPN owned grid capture failed')
            return
        if attempt is not self._navigation_attempt:
            raise MpnSafetyError('MPN document attempt changed during validation')
        if self.failed and not self.safety_failed:
            raise MpnUnsupported('MPN owned grid capture failed')
        self._reject(safety=True)
        raise MpnSafetyError('MPN retained document identity is unproved')

    def _wait_timeout(self, kind):
        from spt_desktop import diagnostics
        pending = any(entry[1] == kind for entry in self.pending.values())
        diagnostics.record(
            'mpn.grid_wait_timeout', level='WARNING', mpn_paginator_kind=kind,
            mpn_grid_wait_state='pending_response' if pending else 'no_pending_response')
        raise MpnUnsupported('MPN fresh grid response timed out')

    def wait(self, after, kind, timeout=45, *, action=None):
        if kind not in ('list', 'detail'):
            raise ValueError('Unsupported MPN grid kind')
        deadline = time.monotonic() + timeout
        while True:
            self._check_state(allow_document_pending=True)
            snapshot = (self._action_state(action, kind)['snapshot']
                        if action is not None else self.latest.get(kind))
            if not self._binding_document and snapshot is not None and snapshot['sequence'] > after:
                self._check_state()
                if action is not None:
                    self._action_state(action, kind)
                if action is not None and time.monotonic() >= deadline:
                    self._wait_timeout(kind)
                return snapshot
            if time.monotonic() >= deadline:
                self._wait_timeout(kind)
            self.page.wait_for_timeout(100)

def _mpn_response_cardinality(observer, posted, action, request, payload, rows):
    return {
        'mpn_request_first': posted['First'],
        'mpn_request_rows': posted['Rows'],
        'mpn_actual_rows': len(rows),
        'mpn_response_action': (
            'direct' if observer.direct_action is not None
            and observer.direct_action['request'] is request else
            'preparation' if action is not None and action['request'] is request else 'passive'),
        'mpn_response_index_shape': (
            'missing' if 'Index' not in payload else
            'null' if payload['Index'] is None else 'present'),
    }


def _mpn_validate_response_identities(observer, kind, rows):
    for row in rows:
        if not _identity(row.get('RecordId')):
            raise MpnUnsupported('MPN source row identity is unavailable')
        if kind == 'list':
            if row.get(TAXPAYER_AGGREGATE_FIELD) != observer.taxpayer_id:
                raise MpnSafetyError('MPN header taxpayer identity changed')
        elif row.get('HeaderRecordId') != observer.parent_id:
            raise MpnSafetyError('MPN detail header identity changed')


def _mpn_store_response(observer, kind, posted, rows, raw, total, *, probe,
                        scoped_inventory, diagnostic_probe, terminal_role,
                        action, attempt, request):
    observer.sequence += 1
    observer.latest[kind] = {
        'sequence': observer.sequence, 'kind': kind, 'total': total,
        'first': posted['First'], 'page_size': posted['Rows'],
        'rows': rows, 'raw': raw, 'request': deepcopy(posted),
        'parent_id': observer.parent_id if kind == 'detail' else None,
    }
    if observer.direct_action is not None and observer.direct_action['request'] is request:
        observer.latest[kind]['origin'] = (
            SCOPED_BOOTSTRAP_ORIGIN if observer.direct_action.get('scoped_bootstrap')
            else DIRECT_BOOTSTRAP_ORIGIN if observer.direct_action.get('direct_bootstrap')
            else TERMINAL_PROBE_ORIGIN if probe else DIRECT_POST_ORIGIN)
    if scoped_inventory:
        observer.latest[kind]['origin'] = SCOPED_POST_ORIGIN
    if diagnostic_probe:
        observer.latest[kind]['origin'] = PROBE_ORIGIN
        observer.latest[kind]['diagnostic_only'] = True
    if terminal_role is not None:
        observer.latest[kind]['terminal_role'] = terminal_role
    if (action is not None and action is observer._action and action['attempt'] is attempt
            and action['request'] is request):
        action['snapshot'] = observer.latest[kind]


def _mpn_rounded_first_page_candidate(observer, kind, posted, rows, total, payload, *,
                                      action, attempt, request, diagnostic_probe,
                                      scoped_inventory):
    direct = (observer.direct_action is not None
              and observer.direct_action.get('direct_bootstrap') is True
              and observer.direct_action['request'] is request
              and posted == mpn_direct_bootstrap_query(observer.taxpayer_id))
    observed = (action is not None and action is observer._action
                and action['attempt'] is attempt and action['request'] is request
                and observer.direct_action is None and not observer._binding_document
                and observer._document is not None)
    return all((
        not (diagnostic_probe or scoped_inventory),
        kind == 'list',
        observer.preparation_scope == DEBIT_NONZERO_INVENTORY,
        posted['First'] == 0,
        len(rows) < posted['Rows'],
        total == posted['Rows'],
        'Index' in payload and payload['Index'] is None,
        mpn_parent_filters_match(posted, inventory_scope=observer.preparation_scope),
        observed or direct,
    ))


class _AccountingObserverResponse:
    def on_response(self, response):
        request = response.request
        entry = self.pending.pop(id(request), None)
        if entry is None or entry[0] is not request or self.closed or self.safety_failed or self.failed:
            return
        _, kind, posted = entry
        attempt = self._navigation_attempt
        action = self._action
        reason = 'response_request'
        cardinality = None
        try:
            if (self.page.url != self.navigation_source or response.url != request.url
                    or self._posted(request, kind) != posted):
                raise MpnSafetyError('MPN response document/request binding changed')
            reason = 'response_status'
            if not 200 <= response.status < 300:
                raise MpnUnsupported('MPN owned grid response failed')
            reason = 'response_content_type'
            if 'json' not in response.headers.get('content-type', '').lower():
                raise MpnUnsupported('MPN owned grid response failed')
            reason = 'response_body'
            raw = response.body()
            if attempt is not self._navigation_attempt:
                return
            if self.safety_failed or self.failed:
                return
            if self.page.url != self.navigation_source:
                self._reject(safety=True)
                return
            reason = 'response_shape'
            decoded = decode_mpn(raw)
            if decoded.get('IsSuccessful') is not True:
                raise MpnUnsupported('MPN owned grid response is unsuccessful')
            payload = decoded.get('Payload')
            if not isinstance(payload, dict) or not isinstance(payload.get('Data'), list):
                raise MpnUnsupported('MPN grid payload is unsupported')
            # Bounded numeric diagnostics, never row values or arbitrary totals.
            rows = payload['Data']
            cardinality = _mpn_response_cardinality(self, posted, action, request, payload, rows)
            reason = 'response_total_invalid'
            total = source_integer(payload.get('TotalRecords'))
            cardinality['mpn_response_total'] = total
            previous = self.latest.get('list')
            diagnostic_probe = (kind == 'list' and self.direct_action is not None
                                and self.direct_action.get('period_probe') is True
                                and self.direct_action['request'] is request)
            scoped_inventory = (kind == 'list' and self.direct_action is not None
                                and self.direct_action.get('scoped_inventory') is True
                                and self.direct_action['request'] is request)
            anchor = (kind == 'list' and self.experimental_baseline is not None
                      and self.direct_action is None and action is not None and action is self._action
                      and action['attempt'] is attempt and action['request'] is request
                      and self._document is not None and not self._binding_document)
            stale = (kind == 'list' and self.preparation_scope == DEBIT_NONZERO_INVENTORY
                     and self.direct_action is None and action is not None and action is self._action
                     and action['attempt'] is attempt and action['request'] is request
                     and self._document is not None and not self._binding_document
                     and posted['First'] > 0)
            if anchor or stale:
                if anchor:
                    valid_scope = mpn_experimental_anchor_matches(posted, self.experimental_baseline)
                else:
                    valid_scope = (mpn_parent_filters_match(posted, inventory_scope=self.preparation_scope)
                                   or mpn_preparation_date_query(posted, inventory_scope=self.preparation_scope))
                if not valid_scope or len(rows) > posted['Rows']:
                    raise MpnSafetyError('MPN preparation Search scope changed')
                if not anchor and not (
                        (posted['First'] <= total
                         and len(rows) == min(posted['Rows'], total - posted['First']))
                        or (payload.get('Index', False) is None
                            and total == posted['First'] + posted['Rows']
                            and len(rows) < posted['Rows'])):
                    raise MpnUnsupported('MPN stale preparation cardinality unsupported')
                ids = set()
                for row in rows:
                    if (not isinstance(row, dict) or not _identity(row.get('RecordId'))
                            or row['RecordId'] in ids
                            or row.get(TAXPAYER_AGGREGATE_FIELD) != self.taxpayer_id
                            or row.get('TaxpayerTIN') != self.preparation_npwp
                            or row.get('IsCancelled') is not False
                            or not mpn_parent_matches_scope(row, DEBIT_NONZERO_INVENTORY)):
                        raise MpnSafetyError('MPN experimental Search identity/scope changed')
                    ids.add(row['RecordId'])
                cardinality['mpn_expected_rows'] = min(posted['Rows'], max(0, total - posted['First']))
                cardinality['mpn_rejected_retention'] = self._retain_rejected_cardinality(
                        raw, posted, rows, kind,
                        'experimental_search_anchor' if anchor else 'stale_preparation',
                        cardinality, attempt, preparation=anchor, stale=not anchor)
                if cardinality['mpn_rejected_retention'] not in (
                        ('saved',) if anchor else ('saved', 'already_saved')):
                    raise MpnUnsupported('MPN preparation Search receipt unavailable')
                from spt_desktop import diagnostics
                diagnostics.record('mpn.experimental_search_anchor' if anchor else 'mpn.stale_preparation',
                                   mpn_paginator_kind=kind, **cardinality)
                self.sequence += 1
                receipt = {'sequence': self.sequence, 'kind': 'list', 'request': deepcopy(posted),
                           'diagnostic_only': True, 'experimental_anchor': anchor,
                           'stale_preparation': not anchor, 'preparation_only': not anchor}
                self.latest[kind] = action['snapshot'] = receipt
                return
            terminal_role = None
            probe = (self.direct_action is not None and self.direct_action.get('terminal_probe') is True
                     and self.direct_action['request'] is request)
            if probe:
                if (kind != 'list' or previous is None or previous.get('terminal_role') != 'rounded-tail-v1'
                        or posted['First'] != previous['total']
                        or not mpn_parent_filters_match(posted, inventory_scope=DEBIT_NONZERO_INVENTORY)
                        or normalized_mpn_query(posted) != normalized_mpn_query(previous['request'])):
                    raise MpnSafetyError('MPN terminal probe ownership changed')
                try:
                    validate_terminal_probe(payload, posted['First'], posted['Rows'],
                                            previous['first'] + len(previous['rows']))
                except (MpnSafetyError, MpnUnsupported):
                    from spt_desktop import diagnostics
                    cardinality['mpn_expected_rows'] = 0
                    cardinality['mpn_rejected_retention'] = self._retain_rejected_cardinality(
                        raw, posted, rows, kind, 'terminal_probe_contradiction', cardinality, attempt)
                    diagnostics.record('mpn.terminal_probe_refused', level='WARNING',
                                       mpn_paginator_kind=kind, **cardinality)
                    raise
                terminal_role = 'empty-probe-v1'
            elif _mpn_rounded_first_page_candidate(
                    self, kind, posted, rows, total, payload, action=action, attempt=attempt,
                    request=request, diagnostic_probe=diagnostic_probe,
                    scoped_inventory=scoped_inventory):
                rounded_terminal_total(payload, 0, posted['Rows'], None)
                terminal_role = 'rounded-tail-v1'
            elif (not (diagnostic_probe or scoped_inventory) and kind == 'list' and self.preparation_scope == DEBIT_NONZERO_INVENTORY
                    and action is None and previous is not None and previous.get('total_mode') == 'frontier-v1'
                    and previous['first'] + previous['page_size'] == posted['First']
                    and len(previous['rows']) == previous['page_size'] == posted['Rows']
                    and posted['Rows'] in MPN_LIST_PAGE_SIZES
                    and previous['total'] == posted['First'] + 1
                    and mpn_parent_filters_match(posted, inventory_scope=self.preparation_scope)
                    and normalized_mpn_query(posted) == normalized_mpn_query(previous['request'])
                    and 0 < len(rows) < posted['Rows'] and total == posted['First'] + posted['Rows']
                    and 'Index' in payload and payload['Index'] is None):
                rounded_terminal_total(payload, posted['First'], posted['Rows'], previous['total'])
                terminal_role = 'rounded-tail-v1'
            reason = 'response_offset_exceeds_total'
            if not (diagnostic_probe or scoped_inventory) and terminal_role is None and posted['First'] > total:
                raise MpnUnsupported('MPN page count does not reconcile')
            expected = min(posted['Rows'], total - posted['First'])
            cardinality['mpn_expected_rows'] = expected
            reason = 'response_row_count_mismatch'
            if not (diagnostic_probe or scoped_inventory) and terminal_role is None and len(rows) != expected:
                if self._preparation_short_page(posted, payload, rows, total, kind, action, attempt, request):
                    from spt_desktop import diagnostics
                    cardinality['mpn_rejected_retention'] = self._retain_rejected_cardinality(
                        raw, posted, rows, kind, reason, cardinality, attempt, preparation=True)
                    diagnostics.record('mpn.preparation_short_page', level='INFO',
                                       mpn_paginator_kind=kind, **cardinality)
                    self.sequence += 1
                    self.latest.pop('list', None)
                    action['snapshot'] = {'sequence': self.sequence, 'kind': 'list',
                                          'preparation_only': True, 'request': deepcopy(posted)}
                    return
                raise MpnUnsupported('MPN page count does not reconcile')
            reason = 'response_row_shape_invalid'
            if not all(isinstance(row, dict) for row in rows):
                raise MpnUnsupported('MPN page count does not reconcile')
            reason = 'response_identity'
            _mpn_validate_response_identities(self, kind, rows)
            _mpn_store_response(self, kind, posted, rows, raw, total, probe=probe,
                                scoped_inventory=scoped_inventory,
                                diagnostic_probe=diagnostic_probe,
                                terminal_role=terminal_role, action=action,
                                attempt=attempt, request=request)
        except MpnSafetyError:
            self._reject(safety=True)
        except Exception:
            if cardinality is not None and reason in (
                    'response_total_invalid', 'response_offset_exceeds_total', 'response_row_count_mismatch'):
                cardinality['mpn_rejected_retention'] = self._retain_rejected_cardinality(
                    raw, posted, rows, kind, reason, cardinality, attempt)
            self._reject(reason=reason, kind=kind, cardinality=cardinality)
        finally:
            if action is not None and action['request'] is request:
                action['request'] = None

class AccountingObserver(_AccountingObserverState, _AccountingObserverRequest,
                        _AccountingObserverAction, _AccountingObserverResponse):
    """Bind original response bytes to current committed request objects.

One latest snapshot per grid and at most one preparation-action snapshot are retained.
Pending requests are bounded and
released on response/failure/close. Failures are fixed categories, never saved
exceptions, tracebacks, URLs, request bodies or authentication material.
"""



def open_accounting_ui(page, run, folder, *, check_cancel=None, direct_api=False, scoped_only=False):
    # Lazy to keep source qualification/observer imports independent of UI code.
    from coretax_mpn_ui import AccountingUI as owned_ui, prepare_accounting_session
    prepare_accounting_session(page, run, check_cancel=check_cancel)
    return owned_ui(page, run, folder, check_cancel=check_cancel, direct_api=direct_api,
                    scoped_only=scoped_only)


def _digest(value):
    return _source_digest(value)


def _accept_snapshot(snapshot, kind, first, total=None, *, total_mode='fixed-v1'):
    if (not isinstance(snapshot, dict) or snapshot.get('kind') != kind
            or snapshot.get('preparation_only') or snapshot.get('diagnostic_only')):
        raise MpnUnsupported('MPN owned page snapshot is unavailable')
    decoded = decode_mpn(snapshot.get('raw'))
    payload = decoded.get('Payload')
    if decoded.get('IsSuccessful') is not True or not isinstance(payload, dict):
        raise MpnUnsupported('MPN original page envelope is unsuccessful')
    size = snapshot.get('page_size')
    rounded = snapshot.get('terminal_role') == 'rounded-tail-v1'
    if rounded and (kind != 'list' or total_mode != 'frontier-v1'):
        raise MpnSafetyError('MPN rounded tail requires list frontier')
    if not rounded and snapshot.get('terminal_role') is not None:
        raise MpnSafetyError('MPN terminal probe is not a data page')
    allowed_sizes = MPN_LIST_PAGE_SIZES if kind == 'list' else MPN_PAGE_SIZES
    actual_total = (rounded_terminal_total(payload, first, size, total) if rounded else
                    validate_page_total(payload, first, size, total, mode=total_mode,
                                        sizes=allowed_sizes))
    rows = payload.get('Data')
    if (type(size) is not int or size not in allowed_sizes or snapshot.get('first') != first
            or actual_total != snapshot.get('total') or snapshot.get('total_mode', 'fixed-v1') != total_mode
            or not isinstance(rows, list) or not rounded and len(rows) != min(size, max(0, actual_total - first))
            or not all(isinstance(row, dict) for row in rows)
            or _digest(rows) != _digest(snapshot.get('rows'))):
        raise MpnSafetyError('MPN page snapshot/count changed during capture')
    return rows, actual_total


def collect_mpn(page, run, folder, *, detail_source='dom', max_pages=1000,
                on_progress=None, check_cancel=None, direct_api=False, scoped_only=False):
    if scoped_only and not direct_api:
        raise ValueError('MPN scoped-only mode requires explicit direct API')
    if check_cancel:
        check_cancel()
    from spt_desktop.output_windows import DirectoryGuard
    root = Path(folder).absolute()
    with DirectoryGuard() as guard:
        guard.include(_mpn_directories(root))
        return _collect_mpn_owned(page, run, root, detail_source=detail_source,
            max_pages=max_pages, on_progress=on_progress, check_cancel=check_cancel, guard=guard,
            direct_api=direct_api, scoped_only=scoped_only)


def _mpn_prepare_capture(run, folder, *, detail_source, scoped_only, direct_api, guard):
    spt_complete = run.get('complete') is True
    run['complete'] = False
    value = require_mpn(run, detail_source)
    value.update(status='PENDING', inventory_complete=False, details_complete=False,
                 headers=0, details=0, rows=[], audit=[], evidence=[], provenance=[],
                 coverage={'excluded': 0, 'unresolved': 0, 'duplicates': 0},
                 attempt=uuid.uuid4().hex, source_pins={}, bindings=[], inventory_scope=DEBIT_NONZERO_INVENTORY)
    value.pop('year_scope_mode', None)
    value.pop('year_scope_proof', None)
    value.pop('blank_detail_classification', None)
    if scoped_only:
        value['year_scope_mode'] = SCOPED_ONLY_MODE
    if direct_api:
        value['capture_transport'] = DIRECT_LIST_FIRST_TRANSPORT
    else:
        value.pop('capture_transport', None)
    folder = Path(folder)
    folder.mkdir(parents=True, exist_ok=True)
    private = folder / 'mpn' / value['attempt']
    # Exclusive attempt; never replace/delete a preceding private capture.
    if any(child.name.casefold() == 'mpn' and child.name != 'mpn' for child in folder.iterdir()):
        raise MpnSafetyError('MPN private capture root has a case alias')
    private.parent.mkdir(exist_ok=True)
    guard.include(_mpn_directories(private.parent))
    private.mkdir(exist_ok=False)
    guard.include(_mpn_directories(private))
    return spt_complete, value, folder, private, 0, 0, time.monotonic()


def _mpn_evidence(snapshot, kind, *, stop, private, value, budget):
    stop()
    if snapshot.get('diagnostic_only') or snapshot.get('origin') == PROBE_ORIGIN:
        raise MpnSafetyError('MPN experimental period probe cannot enter evidence')
    raw = snapshot['raw']
    decode_mpn(raw)
    if len(value['evidence']) >= MAX_RESPONSES or budget + len(raw) > MAX_EVIDENCE:
        raise MpnUnsupported('MPN capture evidence budget reached')
    ordinal = len(value['evidence']) + 1
    name = f'{ordinal:06d}-{kind}.json'
    with (private / name).open('xb') as stream:
        stream.write(raw)
        stream.flush()
        os.fsync(stream.fileno())
    item = {'path': f"mpn/{value['attempt']}/{name}", 'bytes': len(raw),
            'sha256': hashlib.sha256(raw).hexdigest()}
    value['evidence'].append(item)
    binding = {'path': item['path'], 'kind': kind}
    if kind == 'catalog':
        binding['origin'] = snapshot.get('origin', 'observed-get-v1')
    else:
        binding.update(request=deepcopy(snapshot['request']), parent_id=snapshot.get('parent_id'))
        if snapshot.get('origin') in (DIRECT_POST_ORIGIN, DIRECT_BOOTSTRAP_ORIGIN,
                                      TERMINAL_PROBE_ORIGIN, SCOPED_POST_ORIGIN):
            binding['origin'] = snapshot['origin']
        if 'terminal_role' in snapshot:
            binding['terminal_role'] = snapshot['terminal_role']
        if 'total_mode' in snapshot:
            binding['total_mode'] = snapshot['total_mode']
    value['bindings'].append(binding)
    budget += len(raw)
    return item, budget


def _mpn_duplicate_detail(detail_id, identifier, fingerprint, seen_details, provenance,
                          occurrence, value):
    if seen_details[detail_id] != (identifier, fingerprint):
        raise MpnSafetyError('MPN repeated detail identity/content changed')
    if detail_id in provenance:
        provenance[detail_id]['occurrences'].append(occurrence)
    value['coverage']['duplicates'] += 1


def _mpn_collect_detail_pages(ui, header, *, max_pages, identifier, scoped_only,
                              scoped_context, prefetched, evidence, retain_catalog, stop):
    detail_rows, detail_events, dom_pages = [], [], []
    detail_first, detail_total, detail_page_count, detail_mode = 0, None, 0, None
    if scoped_only and prefetched is not None:
        if identifier != scoped_context['year_rows'][0]['RecordId']:
            raise MpnSafetyError('MPN scoped-only prefetched detail parent changed')
        detail_iter, prefetched = prefetched, None
    else:
        detail_iter = ui.detail_pages(header, max_pages)
    for detail_snapshot, dom in detail_iter:
        stop()
        retain_catalog()
        detail_page_count += 1
        if detail_page_count > max_pages:
            raise MpnUnsupported('MPN detail page cap reached')
        if detail_snapshot.get('parent_id') != identifier:
            raise MpnSafetyError('MPN detail snapshot parent changed')
        if detail_mode is None:
            detail_mode = detail_snapshot.get('total_mode', 'fixed-v1')
        rows, detail_total = _accept_snapshot(detail_snapshot, 'detail', detail_first, detail_total,
                                              total_mode=detail_mode)
        item = evidence(detail_snapshot, 'detail')
        detail_rows.extend(rows)
        detail_events.extend((item, index) for index in range(len(rows)))
        dom_pages.append(dom)
        detail_first += len(rows)
    if detail_total is None or detail_first != detail_total:
        raise MpnUnsupported('MPN complete detail inventory is unavailable')
    return detail_rows, detail_events, dom_pages, detail_first, detail_total, prefetched


def _mpn_dom_projection(detail_source, dom_pages, detail_rows):
    # UI returns only a complete, fully source-bound DOM projection;
    # any unqualified page replaces this entire parent's DOM attempt.
    use_dom = detail_source == 'dom' and all(isinstance(rows, list) for rows in dom_pages)
    flat_dom = [row for rows in dom_pages for row in rows] if use_dom else None
    from coretax_mpn import dom_numbers_match
    use_dom = bool(use_dom and dom_numbers_match(flat_dom, detail_rows))
    if use_dom:
        identities = {}
        for rendered, detail in zip(flat_dom, detail_rows):
            identities.setdefault(tuple(rendered), set()).add(detail.get('RecordId'))
        use_dom = all(len(ids) == 1 for ids in identities.values())
    return use_dom, flat_dom


def _mpn_qualify_details(detail_rows, detail_events, *, header, identifier, header_index,
                         list_item, use_dom, flat_dom, run, ui, allow_blank_classification,
                         value, provenance, seen_details, canonical_bytes, stop):
    for index, (detail, (item, source_index)) in enumerate(zip(detail_rows, detail_events)):
        stop()
        detail_id = detail.get('RecordId')
        if not _identity(detail_id) or detail.get('HeaderRecordId') != identifier:
            raise MpnSafetyError('MPN detail identity contradicts its inspected parent')
        fingerprint = _digest(detail)
        occurrence = {'header_sha256': list_item['sha256'], 'header_index': header_index,
                      'detail_sha256': item['sha256'], 'detail_index': source_index}
        if detail_id in seen_details:
            _mpn_duplicate_detail(detail_id, identifier, fingerprint, seen_details,
                                  provenance, occurrence, value)
            continue
        seen_details[detail_id] = (identifier, fingerprint)
        try:
            row = project_payment(
                header, detail, year=run['year'], catalog=ui.catalog,
                allow_blank_classification=allow_blank_classification)
        except MpnUnsupported:
            value['coverage']['unresolved'] += 1
            value['audit'].append({'message': 'Detail MPN tidak dapat dipastikan dalam lingkup masa/tahun; lihat checkpoint privat.'})
            continue
        if row is not None:
            row_bytes = len(json.dumps(row, ensure_ascii=False).encode('utf-8'))
            if len(value['rows']) >= 10000 or canonical_bytes + row_bytes > MAX_BODY // 2:
                raise MpnUnsupported('MPN canonical row budget reached')
            canonical_bytes += row_bytes
            if use_dom:
                # Numeric lexemes/identifiers always come from original
                # JSON. Only verified display date/classification text
                # uses the DOM projection; raw JSON stays in evidence.
                row.update(source='dom', transaction_date=flat_dom[index][0],
                           posting_date=flat_dom[index][1],
                           accounting_type=flat_dom[index][3], accounting_detail=flat_dom[index][4])
            if not row['accounting_type'] and not row['accounting_detail']:
                value['blank_detail_classification'] = True
            value['rows'].append(row)
            entry = {'record_id': detail_id, 'occurrences': [occurrence]}
            value['provenance'].append(entry)
            provenance[detail_id] = entry
        else:
            value['coverage']['excluded'] += 1
    return canonical_bytes


def _mpn_register_owned_header(header, seen_headers, value, run):
    identifier = header.get('RecordId')
    if (not _identity(identifier) or header.get(TAXPAYER_AGGREGATE_FIELD) != value['taxpayer_id']
            or header.get('TaxpayerTIN') != run['npwp']):
        raise MpnSafetyError('MPN parent taxpayer/scope identity changed')
    if header.get('IsCancelled') is not False:
        raise MpnSafetyError('MPN parent violates the non-cancelled inventory')
    digest = _digest(header)
    if identifier in seen_headers:
        if seen_headers[identifier] != digest:
            raise MpnSafetyError('MPN repeated parent content changed')
        return identifier, 'duplicate'
    seen_headers[identifier] = digest
    value['headers'] += 1
    # Year scope is the header PeriodCode: an out-of-year
    # parent keeps its list evidence but its detail dialog
    # is never opened. Custody re-proves the same header
    # year before it can accept completeness. A malformed
    # code is treated as in-scope and captured.
    year_of_code = period_code_year(header.get('PeriodCode'))
    if year_of_code is not None and year_of_code != run['year']:
        return identifier, 'out_of_year'
    return identifier, 'in_scope'


def _mpn_checkpoint_progress(value, total, last_checkpoint, checkpoint, on_progress):
    if value['headers'] % 25 == 0 or time.monotonic() - last_checkpoint >= 5:
        checkpoint()
        last_checkpoint = time.monotonic()
    if on_progress:
        on_progress(value['headers'], total, len(value['rows']))
    return last_checkpoint


def _mpn_open_options(direct_api, scoped_only):
    if not direct_api:
        return {}
    return {'direct_api': True, **({'scoped_only': True} if scoped_only else {})}


def _mpn_record_capture_failure(*, value, capture_stage, ui, error, message,
                                checkpoint, clear_unproved_year_inventory,
                                retain_after_failure, diagnostics):
    clear_unproved_year_inventory()
    if ui is not None:
        retain_after_failure()
    diagnostics.record('mpn.capture_failed', level='WARNING', status='PARTIAL',
                       mpn_capture_stage=capture_stage,
                       mpn_ui_stage=getattr(ui, 'diagnostic_stage', None), error=error)
    value['status'] = 'PARTIAL'
    value['audit'].append({'message': message})
    checkpoint()


def _collect_mpn_owned(page, run, folder, *, detail_source, max_pages,
                       on_progress, check_cancel, guard, direct_api=False, scoped_only=False):
    """Capture owned non-cancelled Debit parents, then qualify complete details.

The preceding SPT component's completion is separate from the required MPN gate.
No partial DOM page is combined with another source. Raw pages stay private.
"""
    def stop():
        if check_cancel:
            check_cancel()
    stop()
    if type(max_pages) is not int or not 1 <= max_pages <= 100000:
        raise ValueError('MPN page cap must be a positive bounded integer')
    (spt_complete, value, folder, private, budget,
     canonical_bytes, last_checkpoint) = _mpn_prepare_capture(
        run, folder, detail_source=detail_source, scoped_only=scoped_only,
        direct_api=direct_api, guard=guard)

    def clear_unproved_year_inventory():
        if value['status'] != 'COMPLETE' and scoped_only:
            value['inventory_complete'] = False

    def checkpoint():
        from coretax_browser import _atomic_checkpoint
        stop()
        validate_mpn(run)
        _atomic_checkpoint(private / 'manifest.json', {
            'format': 'spt-downloader-mpn-private', 'version': 1, 'mpn': value})
        _atomic_checkpoint(folder / 'run.json', run)

    def evidence(snapshot, kind):
        nonlocal budget
        item, budget = _mpn_evidence(snapshot, kind, stop=stop, private=private,
                                     value=value, budget=budget)
        return item

    from spt_desktop import diagnostics
    seen_headers, seen_details, provenance = {}, {}, {}
    capture_stage = 'session'
    ui = None
    catalog_saved = False
    def retain_catalog():
        nonlocal catalog_saved
        if not catalog_saved and getattr(ui, 'reference_raw', None) is not None:
            evidence({'raw': ui.reference_raw,
                      'origin': getattr(ui, 'reference_origin', None) or 'observed-get-v1'}, 'catalog')
            catalog_saved = True
    def retain_after_failure():
        try:
            retain_catalog()
        except MpnUnsupported:  # nosec B110 - Preserve original failure and checkpoint after an evidence cap.
            # Evidence caps cannot replace the original refusal or skip PARTIAL.
            # Stop and safety refusals still propagate.
            pass
    try:
        api_options = _mpn_open_options(direct_api, scoped_only)
        with open_accounting_ui(page, run, folder, check_cancel=check_cancel, **api_options) as ui:
            capture_stage = 'open'
            if scoped_only:
                ui.open(scoped_only=True)
            else:
                ui.open()
            capture_stage = 'parent_inventory'
            value['source_pins'] = deepcopy(ui.pins)
            allow_blank_classification = supports_blank_detail_classification(value)
            retain_catalog()
            scoped_context, prefetched = None, None
            if scoped_only:
                from coretax_mpn_period_probe import prepare_scoped_only, scoped_inventory_pages
                capture_stage = 'year_scope'
                try:
                    scoped_context, proof, prefetched = prepare_scoped_only(ui, private, max_pages, guard)
                except OSError:
                    raise MpnUnsupported('MPN scoped-only evidence storage failed') from None
                retain_catalog()
                value['year_scope_proof'] = proof
                pages_iter = scoped_inventory_pages(ui, scoped_context, max_pages)
                capture_stage = 'parent_inventory'
            else:
                pages_iter = ui.list_pages(max_pages)

            def list_filters(request):
                if scoped_context is not None:
                    return mpn_scoped_filters_match(request, scoped_context['plan']['codes'])
                return mpn_parent_filters_match(request, inventory_scope=value['inventory_scope'])

            first, total, pages, total_mode = 0, None, 0, None
            tail_pending = terminal_proved = False
            initial_query = None
            for snapshot in pages_iter:
                stop()
                retain_catalog()
                pages += 1
                if pages > max_pages:
                    raise MpnUnsupported('MPN parent page cap reached')
                role = snapshot.get('terminal_role')
                if role == 'empty-probe-v1':
                    if (not tail_pending or terminal_proved or snapshot.get('origin') != (SCOPED_POST_ORIGIN if scoped_only else TERMINAL_PROBE_ORIGIN)
                            or snapshot.get('kind') != 'list' or snapshot.get('total_mode') != 'frontier-v1'
                            or not list_filters(snapshot['request'])
                            or snapshot['request'] != {**initial_query, 'First': total}
                            or snapshot['first'] != total or snapshot['page_size'] != initial_query['Rows']
                            or snapshot['rows'] != [] or snapshot.get('parent_id') is not None):
                        raise MpnSafetyError('MPN terminal probe capture binding changed')
                    decoded = decode_mpn(snapshot['raw'])
                    if decoded.get('IsSuccessful') is not True:
                        raise MpnSafetyError('MPN terminal probe response failed')
                    validate_terminal_probe(decoded['Payload'], total, snapshot['page_size'], first)
                    if snapshot.get('total') != source_integer(decoded['Payload']['TotalRecords']):
                        raise MpnSafetyError('MPN terminal probe literal total changed')
                    evidence(snapshot, 'list')
                    terminal_proved = True
                    total = first
                    continue
                if tail_pending or terminal_proved:
                    raise MpnSafetyError('MPN extra inventory after rounded tail')
                if total_mode is None:
                    total_mode = snapshot.get('total_mode', 'fixed-v1')
                    initial_query = deepcopy(snapshot['request'])
                headers, total = _accept_snapshot(snapshot, 'list', first, total, total_mode=total_mode)
                scope = value['inventory_scope']
                if (not list_filters(snapshot['request'])
                        or not all(mpn_parent_matches_scope(header, scope) for header in headers)):
                    raise MpnSafetyError('MPN parent snapshot does not prove nonzero Debit scope')
                if role == 'rounded-tail-v1':
                    ids = [header.get('RecordId') for header in headers]
                    if (len(seen_headers) != first
                            or any(not _identity(i) or i in seen_headers for i in ids)
                            or len(set(ids)) != len(ids)
                            or any(h.get(TAXPAYER_AGGREGATE_FIELD) != value['taxpayer_id']
                                   or h.get('TaxpayerTIN') != run['npwp']
                                   or h.get('IsCancelled') is not False for h in headers)):
                        raise MpnSafetyError('MPN rounded terminal parent identity/uniqueness changed')
                    tail_pending = True
                list_item = evidence(snapshot, 'list')
                for header_index, header in enumerate(headers):
                    stop()
                    identifier, status = _mpn_register_owned_header(
                        header, seen_headers, value, run)
                    if status == 'duplicate':
                        continue
                    if status == 'out_of_year':
                        capture_stage = 'parent_inventory'
                        last_checkpoint = _mpn_checkpoint_progress(
                            value, total, last_checkpoint, checkpoint, on_progress)
                        continue
                    capture_stage = 'parent_detail'
                    (detail_rows, detail_events, dom_pages, detail_first,
                     detail_total, prefetched) = _mpn_collect_detail_pages(
                        ui, header, max_pages=max_pages, identifier=identifier,
                        scoped_only=scoped_only, scoped_context=scoped_context,
                        prefetched=prefetched, evidence=evidence,
                        retain_catalog=retain_catalog, stop=stop)
                    value['details'] += detail_first
                    use_dom, flat_dom = _mpn_dom_projection(detail_source, dom_pages, detail_rows)
                    canonical_bytes = _mpn_qualify_details(
                        detail_rows, detail_events, header=header, identifier=identifier,
                        header_index=header_index, list_item=list_item, use_dom=use_dom,
                        flat_dom=flat_dom, run=run, ui=ui,
                        allow_blank_classification=allow_blank_classification, value=value,
                        provenance=provenance, seen_details=seen_details,
                        canonical_bytes=canonical_bytes, stop=stop)
                    capture_stage = 'parent_inventory'
                    last_checkpoint = _mpn_checkpoint_progress(
                        value, total, last_checkpoint, checkpoint, on_progress)
                first += len(headers)
            # An owned zero-row response yields total=0. No yielded page is
            # absent evidence, never proof that the taxpayer has no MPN data.
            if total is None or first != total or tail_pending and not terminal_proved:
                raise MpnUnsupported('MPN complete parent inventory is unavailable')
            value['inventory_complete'] = True
            value['details_complete'] = True
            retain_catalog()
            capture_stage = 'final_drain'
            ui.finish()
            if value['audit']:
                value['status'] = 'PARTIAL'
            elif not scoped_only:
                value['status'] = 'COMPLETE'
        if scoped_only and not value['audit']:
            capture_stage = 'year_scope'
            from coretax_mpn import mpn_custody
            candidate = {**run, 'complete': True, 'mpn': {**value, 'status': 'COMPLETE'}}
            with mpn_custody(candidate, folder, check_cancel=check_cancel):
                pass
            stop()
            value['status'] = 'COMPLETE'
            diagnostics.record('mpn.scoped_only_verified', pages=pages, mpn_actual_rows=value['headers'])
    except MpnSafetyError as error:
        _mpn_record_capture_failure(
            value=value, capture_stage=capture_stage, ui=ui, error=error,
            message='Identitas atau snapshot MPN berubah; pengambilan ditolak.',
            checkpoint=checkpoint, clear_unproved_year_inventory=clear_unproved_year_inventory,
            retain_after_failure=retain_after_failure, diagnostics=diagnostics)
        raise
    except (MpnUnsupported, PlaywrightError) as error:
        _mpn_record_capture_failure(
            value=value, capture_stage=capture_stage, ui=ui, error=error,
            message='Pengambilan MPN belum lengkap; lihat checkpoint privat dan coba kembali.',
            checkpoint=checkpoint, clear_unproved_year_inventory=clear_unproved_year_inventory,
            retain_after_failure=retain_after_failure, diagnostics=diagnostics)
    except KeyboardInterrupt:
        value['status'] = 'PARTIAL'
        clear_unproved_year_inventory()
        raise
    stop()
    clear_unproved_year_inventory()
    run['complete'] = spt_complete and value['status'] == 'COMPLETE'
    checkpoint()
    return run
