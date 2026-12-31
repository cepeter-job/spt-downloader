"""Owned Accounting navigation and opt-in read-only grid API transport."""
from coretax_contract_literals import TAXPAYER_AGGREGATE_FIELD
import hashlib
import os
import re
import time
from urllib.parse import urlsplit
from playwright.sync_api import Error as PlaywrightError, TimeoutError as PlaywrightTimeoutError

from coretax_mpn import (ORIGIN, MpnUnsupported, MpnSafetyError, decode_mpn,
                         dom_numbers_match, parent_numeric_binding, taxpayer_id, captured_catalogs,
                         source_display_date as _date, validate_page_total,
                         normalized_mpn_query, period_code_year, DEBIT_NONZERO_INVENTORY, DEBIT_SCOPES,
                         mpn_filter_matches, mpn_scope_filters, mpn_parent_matches_scope, mpn_preparation_date_query,
                         mpn_reviewed_filter_shape, mpn_parent_filters_match,
                         DIRECT_POST_ORIGIN, DIRECT_BOOTSTRAP_ORIGIN, MAX_BODY, SCOPED_POST_ORIGIN,
                         TERMINAL_PROBE_ORIGIN,
                         rounded_terminal_total, validate_terminal_probe, mpn_experimental_anchor_matches,
                         mpn_list_first_detail_query, CURRENT_SOURCE_PINS,
                         MPN_PROBE_PAGE_SIZE, PROBE_ORIGIN, SCOPED_BOOTSTRAP_ORIGIN,
                         MPN_PAGE_SIZES, MPN_LIST_PAGE_SIZES,
                         MPN_DIRECT_LIST_PAGE_SIZES, MPN_DIRECT_DEFAULT_PAGE_SIZE,
                         mpn_scoped_bootstrap_query, mpn_scoped_bootstrap_matches,
                         mpn_direct_bootstrap_query, mpn_direct_bootstrap_matches)
from coretax_mpn_browser import AccountingObserver, _digest, LIST_PATH, DETAIL_PATH
from coretax_portal_request import CORETAX_BROWSER_REQUEST, CORETAX_SESSION_PREFIX
from spt_desktop import diagnostics

# Prior reviewed Accounting bundle retained for compatible acquisition and held evidence.
SOURCE_PINS = {
    '/accounting/id-ID/main.fedea3c4d025195e.js': '7a76f131ac13b124087c4c968154d0f73c26a92069dc8d6dd59791f908d4bdf1',
    '/accounting/id-ID/vendor.5900c4ddec796b87.js': 'b876e4421e8d8caa81b98928f23e672e5da7069fa7ab30ab14318b5f3726af5c',
}
REFERENCE_PATH = ('/referencedata/api/currentreferencedata/id-ID/'
                  'ACCOUNTING_TYPE,ACCOUNTING_TYPE_DETAIL,REVENUE_CHART_OF_ACCOUNTS_6_DIGITS_SEGMENT,PERIOD')


def _reference_route_kind(url):
    # Classification only. Neither query variants nor neighboring paths are
    # permitted sources; they must NEVER be admitted to source_pending.
    if type(url) is not str or url == ORIGIN + REFERENCE_PATH:
        return 'not_observed'
    parts, expected = urlsplit(url), urlsplit(ORIGIN)
    if (parts.scheme != expected.scheme or parts.netloc != expected.netloc
            or not parts.path.startswith('/referencedata/api/currentreferencedata/id-ID/')):
        return 'not_observed'
    return 'query_variant' if parts.path == REFERENCE_PATH else 'path_variant'


def _reference_type_shape(url):
    prefix = '/referencedata/api/currentreferencedata/id-ID/'
    parts = urlsplit(url)
    if (parts.scheme != 'https' or parts.netloc != urlsplit(ORIGIN).netloc
            or not parts.path.startswith(prefix) or len(parts.path) > 4096):
        return None
    codes = parts.path[len(prefix):].split(',')
    if not 1 <= len(codes) <= 64 or not all(re.fullmatch(r'[A-Z][A-Z0-9_]{0,95}', code) for code in codes):
        return None
    reviewed = REFERENCE_PATH.rsplit('/', 1)[-1].split(',')
    expected = set(reviewed)
    mask = sum(1 << index for index, code in enumerate(reviewed) if code in codes)
    return {'mpn_catalog_type_mask': mask, 'mpn_catalog_type_count': len(codes),
            'mpn_catalog_known_count': len(expected.intersection(codes)),
            'mpn_catalog_unknown_count': sum(code not in expected for code in codes),
            'mpn_catalog_period_present': 'yes' if 'PERIOD' in codes else 'no'}


def _direct_list_page_size(direct_api, scoped_only):
    """Resolve and validate the reviewed direct list page size."""
    if not direct_api:
        return None
    default_size = (str(MPN_PROBE_PAGE_SIZE) if scoped_only
                    else str(MPN_DIRECT_DEFAULT_PAGE_SIZE))
    size = os.environ.get('SPT_MPN_DIRECT_PAGE_SIZE', default_size)
    if (size not in MPN_DIRECT_LIST_PAGE_SIZES
            or (scoped_only and size != str(MPN_PROBE_PAGE_SIZE))):
        raise MpnUnsupported('MPN direct page size configuration is unsupported')
    return size


def _mpn_bootstrap_dispatch_valid(ui, kind, query, previous, *, scoped_bootstrap,
                                  direct_bootstrap, scoped_inventory, period_probe,
                                  terminal_probe):
    observer = ui.observer
    common = (not (scoped_inventory or period_probe or terminal_probe)
              and kind == 'list' and previous is None and ui.list_snapshot is None
              and observer.sequence == 0 and not observer.pending
              and observer.request_language is None
              and ui._inventory_scope() == DEBIT_NONZERO_INVENTORY)
    if scoped_bootstrap:
        return (not direct_bootstrap and common
                and mpn_scoped_bootstrap_matches(query, ui.taxpayer, ui.pins))
    if direct_bootstrap:
        return common and mpn_direct_bootstrap_matches(query, ui.taxpayer, ui.pins)
    return True


ZERO_DROPDOWN = 'acc-balance-sheet-light form ui-dropdown#ShowZeroValue'
CANCELLED_DROPDOWN = 'acc-balance-sheet-light form ui-dropdown#ShowCancelledTransaction'
DEBIT_DROPDOWN = 'acc-balance-sheet-light form ui-dropdown#IsDebitIsCredit'

LIST_HEADERS = ('Aksi', 'Tanggal Transaksi', 'Tanggal Posting', 'Jenis Pencatatan',
                'Detail Jenis Pencatatan', 'Mata Uang', 'Jenis Transaksi', 'Nilai Mata Uang',
                'Nilai Sisa dalam Mata Uang', 'Nilai Tukar', 'Jumlah', 'Nilai Sisa',
                'Referensi', 'KAP', 'Deskripsi KAP', 'KJS', 'Masa Pajak', 'Nomor Transaksi',
                'Tanggal Jatuh Tempo Pembayaran', 'Tanggal Utang Pajak Dapat Ditagih',
                'Tanggal Daluwarsa', 'Dibatalkan', 'NOP', 'Dapat Digunakan')
DETAIL_HEADERS = ('Tanggal Transaksi', 'Tanggal Posting', 'Nomor Transaksi',
                  'Jenis Pencatatan', 'Detail Jenis Pencatatan', 'Nilai Mata Uang',
                  'Nilai Tukar Transaksi Induk', 'Jumlah', 'Referensi')
REFERENCE_TAX_TYPES = frozenset((
    'LBT_LBT', 'ICT_OGT', 'ICT_WT', 'SDT_SDT', 'ICT_PIT', 'ICT_RCIT', 'ICT_DCIT',
    'ICT_NADFIT', 'ICT_ITA25ICDM', 'ICT_ITA25ICDQ', 'ICT_ITA25ICDA', 'VAT_VAT',
    'VAT_DVAT', 'VAT_VATTNTEVATC', 'LBT_LBTR', 'ICT_OGTR', 'SDT_SDTR', 'ICT_WTR',
    'ICT_PITR', 'ICT_RCITR', 'ICT_DCITR', 'VAT_VATR', 'VAT_DVATR',
    'VAT_VATTRNTEVATC', 'ICT_WIT', 'AUDIT'))
TABLE_JS = r'''table => {
 const text=e=>{
   const copy=e.cloneNode(true);
   for(const duplicate of copy.querySelectorAll('.p-column-title')) duplicate.remove();
   return (copy.textContent||'').replace(/\s+/g,' ').trim();
 };
 const headers=[...(table.tHead?.rows||[])].filter(row=>
   !row.querySelector('input,select,p-columnfilter')).map(row=>[...row.cells].map(text));
 const body=[...table.tBodies].flatMap(body=>[...body.rows]).filter(row=>
   !row.classList.contains('p-datatable-emptymessage') &&
   !(row.cells.length===1 && row.cells[0].colSpan>1));
 if(body.some(row=>[...row.cells].some(cell=>cell.colSpan!==1||cell.rowSpan!==1))) return null;
 return {headers,rows:body.map(row=>[...row.cells].map(text))};
}'''


def prepare_accounting_session(page, run, *, check_cancel=None):
    """Finish the observed normal session transition before capture exists.

    No source/grid bytes, credentials, callback query or browser storage are read.
    The caller constructs its observer only after this listener has been removed.
    """
    if getattr(page.context, '_spt_financial_route_policy', None) != 'service_workers_blocked':
        raise MpnUnsupported('MPN requires the reviewed owned browser context')
    selected = ORIGIN + '/accounting/id-ID/balancesheet/' + taxpayer_id(run)
    refused = False
    # Record only whether the original reference GET happened during the
    # navigation that precedes AccountingUI's source-binding listeners.
    # No response bytes/cache are read; seeing this request is NOT admission.
    preparation_catalog_seen = False
    preparation_reference_variant = False
    preparation_variant_kind = 'not_observed'
    preparation_shape = {}
    deadline = time.monotonic() + 60

    def reference_request(request):
        nonlocal preparation_catalog_seen, preparation_reference_variant, preparation_variant_kind, preparation_shape
        # Inspect the frame only for a recognized reference GET; never log
        # or read any URL, query, body, response or taxpayer identifier.
        if request.method != 'GET' or request.resource_type not in ('xhr', 'fetch'):
            return
        url = request.url
        exact = url == ORIGIN + REFERENCE_PATH
        variant_kind = _reference_route_kind(url)
        if (exact or variant_kind != 'not_observed') and request.frame is page.main_frame:
            preparation_catalog_seen |= exact
            preparation_reference_variant |= variant_kind != 'not_observed'
            if variant_kind == 'path_variant' or preparation_variant_kind == 'not_observed':
                preparation_variant_kind = variant_kind
                preparation_shape = _reference_type_shape(url) or {}

    def allowed(url):
        if '#' in url:
            return False
        if url in (selected, ORIGIN + '/', ORIGIN + '/accounting/id-ID/'):
            return True
        parts = urlsplit(url)
        return (parts.scheme == 'https' and parts.netloc == urlsplit(ORIGIN).netloc
                and parts.path == '/accounting/id-ID/auth-callback' and not parts.fragment)

    def navigation(frame):
        nonlocal refused
        if frame is page.main_frame and not allowed(frame.url):
            refused = True

    def check():
        if check_cancel:
            check_cancel()
        if refused or not allowed(page.url):
            raise MpnSafetyError('MPN session preparation left its inspected routes')
        if time.monotonic() >= deadline:
            raise MpnUnsupported('MPN session preparation deadline exceeded')

    if check_cancel:
        check_cancel()
    page.on('framenavigated', navigation)
    page.on('request', reference_request)
    try:
        page.goto(selected, wait_until='domcontentloaded', timeout=60000)
        while True:
            check()
            owner = page.locator('acc-balance-sheet-light')
            count = owner.count()
            check()
            if count > 1:
                raise MpnUnsupported('MPN session owner is ambiguous')
            visible = count == 1 and owner.is_visible()
            check()
            if visible and page.url == selected:
                return
            page.wait_for_timeout(min(100, max(1, int((deadline - time.monotonic()) * 1000))))
    finally:
        page.remove_listener('request', reference_request)
        page.remove_listener('framenavigated', navigation)
        diagnostics.record('mpn.catalog_preparation', level='INFO',
                           mpn_catalog_preparation=('request_seen' if preparation_catalog_seen
                                                    else 'not_observed'),
                           mpn_catalog_route_shape=('alternate_reference_get'
                                                    if preparation_reference_variant else 'not_observed'),
                           mpn_catalog_variant_kind=preparation_variant_kind,
                           **preparation_shape)




class _AccountingSessionMixin:

    def _stop(self):
        if self.check_cancel:
            self.check_cancel()
        self._failures()
        if getattr(self, 'preparation_deadline', None) is not None and time.monotonic() >= self.preparation_deadline:
            raise MpnUnsupported('MPN UI preparation deadline exceeded')
        if not getattr(self.observer, '_binding_document', False):
            for request in list(getattr(self, 'source_ready', {}).values()):
                self._source_finished(request)
        if self.check_cancel:
            self.check_cancel()
        self._failures()
        if getattr(self, 'preparation_deadline', None) is not None and time.monotonic() >= self.preparation_deadline:
            raise MpnUnsupported('MPN UI preparation deadline exceeded')

    def _failures(self):
        if getattr(self.observer, 'safety_failed', False):
            raise MpnSafetyError('MPN owned document/request identity changed')
        if self.source_safety:
            raise MpnSafetyError('MPN loaded source/catalog identity changed')
        if getattr(self.observer, 'failed', False):
            raise MpnUnsupported('MPN owned grid capture failed')
        if self.source_failed:
            raise MpnUnsupported('MPN loaded source is unsupported')

    def _owned(self):
        self._stop()
        self._state()
        # The Document RPC can dispatch source refusals. No unchecked RPC follows.
        self._stop()

    def _observer_call(self, method, *args, **kwargs):
        try:
            result = method(*args, **kwargs)
        except (MpnUnsupported, PlaywrightError):
            # Reconcile fatal source/Stop state on exceptional RPC exits too.
            self._stop()
            raise
        self._stop()
        return result

    def _state(self, **kwargs):
        return self._observer_call(self.observer._check_state, **kwargs)

    def _wait(self, *args, **kwargs):
        return self._observer_call(self.observer.wait, *args, **kwargs)

    def _reject_source(self, stage, error=None, *, safety=False, ownership_reason=None):
        # Keep fatal refusals sticky and summarize the originating callback now.
        # Retain neither exceptions/tracebacks nor request/response material.
        if safety:
            self.source_safety = True
        else:
            self.source_failed = True
        if not self.source_rejection_recorded:
            self.source_rejection_recorded = True
            diagnostics.record('mpn.source_rejected', level='WARNING', phase='mpn',
                               mpn_source_stage=stage, error=error, status='PARTIAL',
                               mpn_ownership_reason=ownership_reason if stage == 'ownership' else None)

    def _source_pin_pairs(self):
        return SOURCE_PINS, CURRENT_SOURCE_PINS

    def _source_request(self, request):
        if (self.closed or not self.observer.committed
                or self.observer.safety_failed or self.observer.failed
                or request.frame is not self.page.main_frame or request.method != 'GET'):
            return
        url = request.url
        path = url.removeprefix(ORIGIN) if url.startswith(ORIGIN + '/') else None
        pin = next((pair[path] for pair in self._source_pin_pairs() if path in pair), None)
        kind = request.resource_type
        catalog = url == ORIGIN + REFERENCE_PATH and kind in ('xhr', 'fetch')
        if kind in ('xhr', 'fetch'):
            variant_kind = _reference_route_kind(url)
            if variant_kind != 'not_observed':
                # Fixed category only; NEVER enter source_pending.
                self.reference_route_variant_seen = True
                if variant_kind == 'path_variant' or self.reference_route_variant_kind == 'not_observed':
                    self.reference_route_variant_kind = variant_kind
        # A fetch/preload of script bytes does not prove an executable provider.
        # Nonqualifying traffic must not enter the later ownership checks.
        if pin is not None and kind != 'script':
            return
        if pin is None and request.resource_type == 'script' and re.match(
                re.escape(ORIGIN) + r'/accounting/id-ID/(?:main|vendor)\.', url):
            self._reject_source('provider', safety=bool(self.pins))
            return
        if pin is None and not catalog:
            return
        if len(self.source_pending) >= 16:
            self._reject_source('pending_budget')
            return
        self.source_sequence += 1
        if catalog:
            self.reference_request_seen = True
        self.source_pending[id(request)] = (request, pin, catalog, url, kind, self.observer._navigation_attempt)

    def _source_request_failed(self, request):
        entry = self.source_pending.pop(id(request), None)
        self.source_ready.pop(id(request), None)
        if entry is not None and entry[0] is request:
            self.source_sequence += 1
            self._reject_source('request_failed')

class _AccountingSourceMixin:

    def _source_finished(self, request):
        if (not self.closed and self.observer._binding_document
                and not self.observer.safety_failed and not self.observer.failed
                and id(request) in self.source_pending):
            self.source_ready[id(request)] = request
            return
        entry = self.source_pending.pop(id(request), None)
        self.source_ready.pop(id(request), None)
        if entry is None or entry[0] is not request or self.closed:
            return
        self.source_active += 1
        try:
            self.source_sequence += 1
            _, pin, catalog, expected_url, expected_kind, attempt = entry
            url = request.url
            stage = 'ownership'
            ownership_reason = None
            try:
                if (not self.observer.committed or self.observer.safety_failed
                        or attempt is not self.observer._navigation_attempt):
                    ownership_reason = 'navigation'
                elif request.frame is not self.page.main_frame:
                    ownership_reason = 'frame'
                elif request.method != 'GET':
                    ownership_reason = 'method'
                elif self.page.url != self.url:
                    ownership_reason = 'page_route'
                elif url != expected_url:
                    ownership_reason = 'request_url'
                elif request.resource_type != expected_kind:
                    ownership_reason = 'resource_kind'
                if ownership_reason is not None:
                    raise MpnSafetyError('MPN source request ownership changed')

                def current():
                    nonlocal stage, ownership_reason
                    if (attempt is not self.observer._navigation_attempt or self.observer.safety_failed
                            or self.page.url != self.url):
                        stage, ownership_reason = 'ownership', 'navigation'
                        raise MpnSafetyError('MPN source document ownership changed')
                    # A failed grid is terminal, but does not manufacture an identity contradiction.
                    return not self.observer.failed

                if not current():
                    return
                same = self.observer._same_document()
                if not current():
                    return
                if not same:
                    ownership_reason = 'navigation'
                    raise MpnSafetyError('MPN source document ownership is unproved')
                stage = 'response'
                response = request.response()
                if not current():
                    return
                if response is None or response.url != url or response.status != 200 or response.from_service_worker:
                    raise MpnUnsupported('MPN original loaded source response unavailable')
                stage = 'body'
                raw = response.body()
                if not current():
                    return
                stage = 'body_budget'
                if len(raw) > 8 * 1024 * 1024:
                    raise MpnUnsupported('MPN loaded source byte budget exceeded')
                digest = hashlib.sha256(raw).hexdigest()
                if pin is not None:
                    stage = 'script_digest'
                    if digest != pin:
                        raise MpnUnsupported('MPN loaded script differs from reviewed source')
                    self.pins[url.removeprefix(ORIGIN)] = digest
                elif self.reference_raw is not None:
                    stage = 'catalog_snapshot'
                    if self.reference_raw != raw:
                        raise MpnSafetyError('MPN reference snapshot changed')
                else:
                    stage = 'catalog_late'
                    if self.catalog_frozen:
                        raise MpnUnsupported('MPN first reference reply arrived after catalog binding')
                    stage = 'catalog_decode'
                    self._catalog(raw)
                    self.reference_raw = raw
                    self.reference_origin = 'observed-get-v1'
            except MpnSafetyError as error:
                self._reject_source(stage, error, safety=True, ownership_reason=ownership_reason)
            except Exception as error:
                self._reject_source(stage, error, ownership_reason=ownership_reason)
        finally:
            self.source_active -= 1

    def _catalog(self, raw):
        self.catalogs, self.catalog_codes = captured_catalogs(decode_mpn(raw), include_codes=True)
        self.catalog = self.catalogs.get('PERIOD', {})

    @staticmethod
    def _literal(value):
        return '' if value is None else value if type(value) is str else None

    def _header_projection(self, header):
        code = header.get('PeriodCode')
        classifications = []
        for catalog, field in (('ACCOUNTING_TYPE', 'AccountingTypeCode'),
                               ('ACCOUNTING_TYPE_DETAIL', 'AccountingTypeDetailCode')):
            literal = header.get(field)
            label = self.catalogs.get(catalog, {}).get(literal, literal)
            inventory = getattr(self, 'catalog_codes', {}).get(catalog)
            # The ordinary pinned reference template leaves an absent detail
            # description blank; ineligible present rows prove no such absence.
            if (catalog == 'ACCOUNTING_TYPE_DETAIL' and type(literal) is str and literal
                    and inventory is not None and literal not in inventory):
                label = ''
            classifications.append(self._literal(label))
        return tuple(classifications) + (self._literal(header.get('CurrencyCode')), self._literal(header.get('RevenueCode')),
                self._literal(header.get('PaymentCode')), self.catalog.get(code, code),
                self._literal(header.get('TransactionNumber')))

    def _reference_caption(self, header):
        # Bounded defined-string branch of the loaded helper's dataColumnRender.
        # Reference is a link input, not the displayed ReferenceNumber caption.
        reference_type = header.get('ReferenceType')
        if (type(reference_type) is not str
                or not header.get('AccountingTypeCode') or not header.get('AccountingTypeDetailCode')):
            return None
        number = self._literal(header.get('ReferenceNumber'))
        caption = ('Tax Return Reference' if reference_type.replace(' Replacement', '', 1)
                   in REFERENCE_TAX_TYPES else number)
        if (header.get('AccountingTypeCode') == 'TaxNotice' and reference_type not in REFERENCE_TAX_TYPES
                or header.get('AccountingTypeCode') == 'Adjustment' and header.get('AccountingTypeDetailCode') == 'AIP'):
            caption = number
        return caption if caption else None

    def _detail_dom(self, owner, snapshot):
        try:
            _, rows = self._table(owner, DETAIL_HEADERS, len(snapshot['rows']))
        except MpnUnsupported:
            return None
        if not dom_numbers_match(rows, snapshot['rows']):
            return None
        for row, detail in zip(rows, snapshot['rows']):
            expected = (_date(detail.get('TransactionDate')), _date(detail.get('PostingDate')),
                        detail.get('TransactionNumber'),
                        self.catalogs.get('ACCOUNTING_TYPE', {}).get(detail.get('AccountingTypeCode'), detail.get('AccountingTypeCode')),
                        self.catalogs.get('ACCOUNTING_TYPE_DETAIL', {}).get(detail.get('AccountingTypeDetailCode'), detail.get('AccountingTypeDetailCode')),
                        self._literal(detail.get('ReferenceNumber')))
            if any(value is None for value in expected) or tuple(row[i] for i in (0, 1, 2, 3, 4, 8)) != expected:
                return None
        return rows

    def _inventory_scope(self):
        return getattr(self, 'run', {}).get('mpn', {}).get('inventory_scope')

    @staticmethod
    def _unfiltered_reason(snapshot, *, inventory_scope=None):
        # Categorize only the original owned request's structure, not its
        # contents. A diagnostic category must never authorize inventory.
        request = snapshot.get('request') if isinstance(snapshot, dict) else None
        filters = request.get('Filters') if isinstance(request, dict) else None
        if not isinstance(filters, list) or any(not isinstance(f, dict) for f in filters):
            return 'request_shape'
        for spec in mpn_scope_filters(inventory_scope):
            matching = [rule for rule in filters if rule.get('PropertyName') == spec[0]]
            if len(matching) != 1 or not mpn_filter_matches(matching[0], *spec):
                return 'additional_filter'
            filters = [rule for rule in filters if rule is not matching[0]]
        if len(filters) != 1:
            if any(f.get('PropertyName') in ('TransactionDate', 'PeriodCode')
                   for f in filters):
                return 'date_filter_present'
            return 'additional_filter' if filters else 'cancelled_filter_missing'
        rule = filters[0]
        if rule.get('PropertyName') != 'IsCancelled':
            return 'cancelled_filter_missing'
        if mpn_filter_matches(rule, 'IsCancelled', '0', 'equals'):
            return None
        return 'cancelled_filter_modified'

    @staticmethod
    def _unfiltered(snapshot, *, inventory_scope=None):
        return AccountingUI._unfiltered_reason(snapshot, inventory_scope=inventory_scope) is None

class _AccountingReferenceMixin:

    def _freeze_catalog(self):
        if self.catalog_frozen:
            return
        deadline = time.monotonic() + 5
        while True:
            self._owned()
            if not self.source_pending and not getattr(self, 'source_active', 0):
                break
            if time.monotonic() >= deadline:
                raise MpnUnsupported('MPN original reference readiness deadline exceeded')
            self.page.wait_for_timeout(min(100, max(1, int((deadline-time.monotonic())*1000))))
        if time.monotonic() >= deadline:
            raise MpnUnsupported('MPN original reference readiness deadline exceeded')
        # Readiness is not an authorization to invent a reference fetch.
        # Differentiate observed-but-unbound from a missing original GET.
        status = ('accepted' if self.reference_raw is not None else
                  'observed_unbound' if getattr(self, 'reference_request_seen', False)
                  else 'not_observed')
        diagnostics.record('mpn.catalog_readiness', level='INFO',
                           mpn_catalog_state=status,
                           mpn_catalog_route_shape=('alternate_reference_get'
                                                    if getattr(self, 'reference_route_variant_seen', False)
                                                    else 'not_observed'),
                           mpn_catalog_variant_kind=getattr(self, 'reference_route_variant_kind', 'not_observed'))
        self.catalog_frozen = True

    def _reference_guard(self, snapshot, attempt, document, context, deadline):
        """Bound value-free ownership proof around each acquired-source RPC."""
        def local():
            if self.check_cancel:
                self.check_cancel()
            if (self.closed or self.observer.closed or not self.observer.committed
                    or attempt is None or document is None
                    or attempt is not self.observer._navigation_attempt
                    or document is not self.observer._document
                    or self.observer._binding_document or self.page.url != self.url
                    or self.page.context is not context
                    or snapshot is not self.list_snapshot
                    or not self.observer.failed and self.observer.latest.get('list') is not snapshot):
                raise MpnSafetyError('MPN reference acquisition ownership changed')
            self._stop()
            if (getattr(context, '_spt_financial_route_policy', None) != 'service_workers_blocked'
                    or self.pins not in self._source_pin_pairs() or self.source_pending
                    or getattr(self, 'source_active', 0)):
                raise MpnUnsupported('MPN reference acquisition source/context is unproved')
            experimental_anchor = (
                snapshot.get('experimental_anchor') is True and snapshot.get('diagnostic_only') is True
                and mpn_experimental_anchor_matches(snapshot['request'],
                                                    getattr(self.observer, 'experimental_baseline', None)))
            if (not (experimental_anchor or self._unfiltered(snapshot, inventory_scope=self._inventory_scope()))
                    or snapshot['request'].get(TAXPAYER_AGGREGATE_FIELD) != self.taxpayer):
                raise MpnSafetyError('MPN reference acquisition list scope changed')
            if time.monotonic() >= deadline:
                raise MpnUnsupported('MPN reference acquisition deadline exceeded')
        local()
        while True:
            remaining = deadline - time.monotonic()
            try:
                # The proof is about the retained Document. Evaluate in the
                # page directly so a root selector cannot delay that proof.
                observation = self.page.wait_for_function(
                    'd => ({same:d===document, scripts:[...document.scripts]'
                    '.filter(s=>s.isConnected).map(s=>s.src)})', arg=document,
                    timeout=min(1000, max(1, int(remaining*1000))))
                try:
                    local()
                    state = observation.json_value()
                finally:
                    observation.dispose()
                break
            except PlaywrightError as error:
                # Retry a failed observation inside the same five-second
                # transaction, reconciling ownership and Stop before retrying.
                if time.monotonic() >= deadline:
                    diagnostics.record('mpn.reference_guard_failed', level='WARNING',
                                       mpn_guard_error=('timeout' if isinstance(error, PlaywrightTimeoutError)
                                                        else 'other'))
                    raise MpnUnsupported('MPN reference acquisition Document is unreadable') from None
                local()
                self.page.wait_for_timeout(100)
        local()
        if not isinstance(state, dict) or state.get('same') is not True:
            raise MpnSafetyError('MPN reference acquisition Document changed')
        providers = {url for url in state.get('scripts', []) if type(url) is str and re.match(
            re.escape(ORIGIN) + r'/accounting/id-ID/(?:main|vendor)\.', url)}
        if providers != {ORIGIN + path for path in self.pins}:
            raise MpnSafetyError('MPN reference acquisition providers changed')

    def _acquire_reference(self, snapshot):
        """One approved fixed GET, never a fabricated passive Request event."""
        self._stop()
        if self.reference_acquisition_attempted or self.reference_raw is not None:
            raise MpnUnsupported('MPN reference acquisition is already resolved or attempted')
        self.reference_acquisition_attempted = True
        deadline = time.monotonic() + 5
        attempt, document = self.observer._navigation_attempt, self.observer._document
        context = self.page.context
        response = None
        failure = None
        def guard():
            self._reference_guard(snapshot, attempt, document, context, deadline)
        try:
            guard()
            response = context.request.get(ORIGIN + REFERENCE_PATH, max_redirects=0, max_retries=0,
                timeout=max(1, int((deadline-time.monotonic())*1000)))
            guard()
            if response.status != 200 or response.url != ORIGIN + REFERENCE_PATH:
                raise MpnUnsupported('MPN acquired reference response is unavailable')
            raw = response.body()
            guard()
            if len(raw) > 8 * 1024 * 1024:
                raise MpnUnsupported('MPN acquired reference exceeds its byte budget')
            if self.reference_raw is not None and self.reference_raw != raw:
                raise MpnSafetyError('MPN reference snapshot changed')
            self._catalog(raw)
            guard()
        except BaseException as error:
            # Transient stack-local precedence only; never retained/logged later.
            failure = error
            if isinstance(error, PlaywrightError):
                raise MpnUnsupported('MPN reference acquisition transport is unavailable') from None
            raise
        finally:
            try:
                if response is not None:
                    try:
                        response.dispose()
                    except PlaywrightError:  # nosec B110 - Cleanup is best effort; ownership is reconciled below.
                        pass
                guard()
            except KeyboardInterrupt:
                raise
            except MpnSafetyError:
                if not isinstance(failure, KeyboardInterrupt):
                    raise
            except (MpnUnsupported, PlaywrightError):
                if not isinstance(failure, (KeyboardInterrupt, MpnSafetyError)):
                    raise
        self.reference_raw = raw
        self.reference_origin = 'adapter-get-v1'
        self.source_sequence += 1

    def _prepare_header_catalog(self, header):
        """Resolve only missing reference labels before the strict final binding."""
        self._freeze_catalog()
        if self.reference_raw is not None:
            return
        snapshot = self.list_snapshot
        if self.observer.latest.get('list', {}).get('sequence') != snapshot['sequence']:
            raise MpnSafetyError('MPN parent list changed before catalog preparation')
        candidates = [i for i, row in enumerate(snapshot['rows']) if row.get('RecordId') == header['RecordId']]
        if not candidates or any(_digest(snapshot['rows'][i]) != _digest(header) for i in candidates):
            raise MpnUnsupported('MPN selected parent position is ambiguous')
        _, rendered = self._table(self.list_owner, LIST_HEADERS, len(snapshot['rows']))
        self._owned()
        expected = self._header_projection(header)
        actual = tuple(rendered[candidates[0]][column] for column in (3, 4, 5, 13, 15, 16, 17))
        differing = {i for i, (left, right) in enumerate(zip(actual, expected)) if left != right}
        references = {0: ('ACCOUNTING_TYPE', 'AccountingTypeCode'),
                      1: ('ACCOUNTING_TYPE_DETAIL', 'AccountingTypeDetailCode'),
                      5: ('PERIOD', 'PeriodCode')}
        if (differing and differing <= references.keys()
                and all(type(header.get(references[i][1])) is str and header[references[i][1]]
                        and self.catalog_codes.get(references[i][0]) is None for i in differing)):
            self._acquire_reference(snapshot)

class _AccountingControlsMixin:

    def _one(self, selector):
        self._stop()
        self._state()
        locator = self.page.locator(selector)
        if locator.count() != 1:
            raise MpnUnsupported('MPN unique inspected UI owner/control is unavailable')
        return locator

    def _ready_one(self, selector, *, deadline=None):
        deadline = deadline if deadline is not None else self.preparation_deadline or time.monotonic() + 5
        stage = getattr(self, 'diagnostic_stage', None)
        started = time.monotonic() if stage in ('detail_dialog', 'detail_title', 'detail_grid') else None
        budget_ms = max(0, min(5000, (deadline - started) * 1000)) if started is not None else None
        observed = 'unobserved'

        def record_refusal(reason):
            # Reuse only the gate's prior reads. No post-refusal browser RPC,
            # raw selector, locator, business value or exception is retained.
            if started is not None:
                diagnostics.record('mpn.detail_readiness_failed', level='WARNING',
                    mpn_ui_stage=stage, mpn_readiness_state=observed,
                    mpn_readiness_reason=reason, mpn_readiness_budget_ms=budget_ms,
                    duration_ms=(time.monotonic() - started) * 1000)

        while True:
            self._stop()
            self._state(allow_document_pending=True)
            if not self.observer._binding_document:
                locator = self.page.locator(selector) if isinstance(selector, str) else selector
                count = locator.count()
                self._stop()
                self._state()
                if count > 1:
                    observed = 'ambiguous'
                    record_refusal('ambiguous')
                    raise MpnUnsupported('MPN inspected readiness owner is ambiguous')
                visible = count == 1 and locator.is_visible()
                observed = 'visible' if visible else 'hidden' if count == 1 else 'missing'
                self._stop()
                self._state()
                if time.monotonic() >= deadline:
                    record_refusal('deadline')
                    raise MpnUnsupported('MPN inspected control readiness deadline exceeded')
                if visible:
                    return locator
            if time.monotonic() >= deadline:
                record_refusal('deadline')
                raise MpnUnsupported('MPN inspected control readiness deadline exceeded')
            self.page.wait_for_timeout(min(100, max(1, int((deadline - time.monotonic()) * 1000))))

    def _filter_probe(self, locator, deadline):
        # Fixed categories only; never retain DOM text, identifiers or hit targets.
        self._owned()
        started = time.monotonic()
        remaining = int((deadline - started) * 1000)
        if remaining <= 0:
            raise MpnUnsupported('MPN filter probe deadline exceeded')
        try:
            probe = self._observer_call(locator.evaluate, r'''el => {
                const start = performance.now();
                const r = el.getBoundingClientRect();
                const style = getComputedStyle(el);
                const x = r.left + r.width / 2, y = r.top + r.height / 2;
                let state = 'ready';
                if (el.closest('[disabled],[aria-disabled="true"],.p-disabled')) state = 'disabled';
                else if (!r.width || !r.height || style.visibility === 'hidden') state = 'hidden';
                else if (x < 0 || y < 0 || x >= innerWidth || y >= innerHeight) state = 'outside_viewport';
                else {
                    const hit = document.elementFromPoint(x, y);
                    if (!hit || !(hit === el || el.contains(hit))) {
                        state = hit && hit.closest('.p-blockui,.p-blockui-document,.p-datatable-loading-overlay,.p-component-overlay,.p-dialog-mask,.block-ui-wrapper,[aria-busy="true"]')
                            ? 'loading_overlay' : 'intercepted';
                    }
                }
                return {state, ms: performance.now() - start};
            }''', timeout=min(1000, remaining))
        except PlaywrightTimeoutError:
            return 'probe_timeout', None, None
        wall = (time.monotonic() - started) * 1000
        self._owned()
        renderer = probe['ms']
        return probe['state'], renderer, max(0, wall - renderer)

    def _filter_event(self, control, step, state, started, *, renderer=None, residual=None):
        diagnostics.record('mpn.filter_actionability',
            level='WARNING' if state in ('refused', 'probe_timeout', 'trial_timeout', 'renderer_delay_suspected') else 'INFO',
            mpn_filter_control=control, mpn_filter_step=step, mpn_filter_action_state=state,
            mpn_filter_renderer_ms=renderer, mpn_filter_residual_ms=residual,
            duration_ms=(time.monotonic() - started) * 1000)

    def _click_ready(self, locator, *, actual_timeout_ms=1000, capture_requests=False, filter_action=None):
        deadline = self.preparation_deadline or time.monotonic() + 5
        started = time.monotonic()
        previous_state = None
        trial_logged = stall_logged = False
        while True:
            self._owned()
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                raise MpnUnsupported('MPN inspected action readiness deadline exceeded')
            if filter_action is not None:
                state, renderer, residual = self._filter_probe(locator, deadline)
                if state != previous_state:
                    self._filter_event(*filter_action, state, started, renderer=renderer, residual=residual)
                    previous_state = state
                if residual is not None and residual >= 1000 and not stall_logged:
                    self._filter_event(*filter_action, 'renderer_delay_suspected', started,
                                       renderer=renderer, residual=residual)
                    stall_logged = True
                # Trial click remains authoritative, including offscreen scroll.
                # Never dispatch a real click until Playwright proves actionability.
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    raise MpnUnsupported('MPN inspected action readiness deadline exceeded')
                if state in ('disabled', 'hidden', 'probe_timeout'):
                    self._observer_call(self.page.wait_for_timeout, min(100, remaining))
                    continue
            try:
                self._observer_call(locator.click, trial=True, timeout=min(1000, remaining))
            except PlaywrightTimeoutError:
                if filter_action is not None and not trial_logged:
                    self._filter_event(*filter_action, 'trial_timeout', started)
                    trial_logged = True
                continue  # Only actionability is retried; the actual click occurs once.
            self._owned()
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                raise MpnUnsupported('MPN inspected action readiness deadline exceeded')
            # One actual click only: never retry if the browser may have dispatched it.
            action = self.observer.begin_action('list') if capture_requests else None
            try:
                self._observer_call(locator.click, timeout=min(actual_timeout_ms, remaining))
                self._owned()
                return action
            except BaseException:
                if action is not None:
                    self.observer.end_action(action)
                raise

    def _dropdown(self, selector, caption):
        options = {ZERO_DROPDOWN: ('Yes', 'No'), CANCELLED_DROPDOWN: ('No',), DEBIT_DROPDOWN: ('Debit',)}
        if caption not in options.get(selector, ()):
            raise MpnUnsupported('MPN inspected dropdown caption is unsupported')
        control = {ZERO_DROPDOWN: 'zero_value', CANCELLED_DROPDOWN: 'cancelled',
                   DEBIT_DROPDOWN: 'debit_credit'}[selector]
        started = time.monotonic()
        step = 'selection'
        try:
            owner = self._ready_one(selector)
            label = self._ready_one(owner.locator('.p-dropdown-label'))
            # The unique visible label is only an optimization. Original Search
            # predicates and parent evidence remain the authoritative scope gate.
            panel = self.page.locator('.p-dropdown-panel:visible')
            if self._observer_call(panel.count) != 0:
                raise MpnUnsupported('MPN unexpected open dropdown panel')
            if self._observer_call(label.inner_text, timeout=1000).strip() == caption:
                self._owned()
                self._filter_event(control, step, 'already_selected', started)
                return
            step = 'trigger'
            trigger = self._ready_one(owner.locator('.p-dropdown-trigger'))
            self._click_ready(trigger, actual_timeout_ms=5000, filter_action=(control, step))
            step = 'option'
            option = self._ready_one(panel.get_by_role('option', name=caption, exact=True))
            self._click_ready(option, actual_timeout_ms=5000, filter_action=(control, step))
            # Do not open the next dropdown while this panel is closing.
            step = 'close'
            deadline = self.preparation_deadline or time.monotonic() + 5
            while True:
                self._owned()
                count = self._observer_call(panel.count)
                if count > 1:
                    raise MpnUnsupported('MPN inspected dropdown close owner is ambiguous')
                remaining = int((deadline - time.monotonic()) * 1000)
                if remaining <= 0:
                    raise MpnUnsupported('MPN inspected dropdown close readiness deadline exceeded')
                if count == 0:
                    break
                self._observer_call(self.page.wait_for_timeout, min(100, remaining))
            step = 'selection'
            if self._observer_call(label.inner_text, timeout=1000).strip() != caption:
                raise MpnUnsupported('MPN selected filter label differs from requested caption')
            self._owned()
            self._filter_event(control, step, 'selected', started)
        except (MpnUnsupported, PlaywrightError):
            # No extra renderer calls on refusal; safety/Stop propagate unchanged.
            self._filter_event(control, step, 'refused', started)
            raise

class _AccountingPreparationMixin:

    def _clear_initial_transaction_date(self, snapshot, grid):
        request = snapshot.get('request') if isinstance(snapshot, dict) else None
        if not mpn_preparation_date_query(request, inventory_scope=self._inventory_scope()):
            return False
        self._owned()
        calendar = grid.locator('p-calendar#filterTransactionDate')
        count = self._observer_call(calendar.count)
        if count == 0:
            return False  # Keep the existing legacy period-control path.
        owned_calendar = self.list_owner.locator('table thead p-calendar#filterTransactionDate')
        if (count != 1 or self._observer_call(self.list_owner.locator('table').count) != 1
                or self._observer_call(owned_calendar.count) != 1
                or self._observer_call(calendar.locator('input').count) != 1
                or self._observer_call(calendar.locator('input#TransactionDate').count) != 1):
            raise MpnUnsupported('MPN transaction-date calendar owner is unproved')
        container = calendar.locator('xpath=parent::div')
        if self._observer_call(container.count) != 1:
            raise MpnUnsupported('MPN transaction-date container is unproved')

        def metadata(method, *args):
            self._stop()
            remaining_ms = int((self.preparation_deadline - time.monotonic()) * 1000)
            if remaining_ms <= 0:
                raise MpnUnsupported('MPN transaction-date metadata deadline exceeded')
            return self._observer_call(method, *args, timeout=min(1000, remaining_ms))

        classes = metadata(container.get_attribute, 'class') or ''
        if (not {'input-date-container', 'p-inputgroup'}.issubset(classes.split())
                or self._observer_call(container.locator('xpath=parent::ui-input-date').count) != 1):
            raise MpnUnsupported('MPN transaction-date container is unproved')
        clear = container.locator(':scope > button[aria-label="Clear date"]')
        if (self._observer_call(clear.count) != 1
                or metadata(clear.get_attribute, 'type') != 'button'
                or 'p-button-secondary' not in (metadata(clear.get_attribute, 'class') or '').split()
                or self._observer_call(clear.locator('.pi').count) != 1
                or self._observer_call(clear.locator('.pi-times').count) != 1
                or not self._observer_call(clear.is_visible)
                or not metadata(clear.is_enabled)):
            raise MpnUnsupported('MPN transaction-date clear action is unproved')
        self._owned()
        marker = self.observer.sequence
        # A passed trial can precede browser scheduling above one second.
        # Match Search's bounded dispatch budget; never repeat the real click.
        action = self._click_ready(clear, actual_timeout_ms=5000, capture_requests=True)
        # The pinned control can emit the old grid query before the next
        # Search reconciles its form. Drain that owned response first; it
        # never supplies inventory or satisfies the second Search marker.
        try:
            self._wait(marker, 'list', action=action,
                       timeout=max(.001, self.preparation_deadline - time.monotonic()))
        finally:
            self.observer.end_action(action)
        self._owned()
        return True

    def _reset_initial_pagination(self, snapshot):
        # Never edit browser storage or synthesize DOM rows. Only one positively
        # owned first-page action; its original response must prove offset zero.
        request = snapshot['request']
        if (not snapshot.get('stale_preparation') or request['First'] <= 0
                or not mpn_parent_filters_match(request, inventory_scope=self._inventory_scope())):
            raise MpnSafetyError('MPN pagination reset anchor is unproved')
        self.diagnostic_stage = 'pagination_reset'
        self._owned()
        paginator = self.list_owner.locator('.p-paginator')
        if paginator.count() != 1:
            raise MpnUnsupported('MPN unique pagination reset owner unavailable')
        first = paginator.locator('button.p-paginator-first')
        if first.count() > 1:
            raise MpnUnsupported('MPN first-page control ambiguous')
        if first.count() == 0:
            first = paginator.locator('button.p-paginator-page').filter(has_text=re.compile(r'^\s*1\s*$'))
        if (first.count() != 1 or not first.is_visible() or not first.is_enabled()
                or first.get_attribute('aria-disabled') == 'true'
                or 'p-disabled' in (first.get_attribute('class') or '').split()):
            raise MpnUnsupported('MPN actionable first-page control unavailable')
        marker = self.observer.sequence
        action = self._click_ready(first, actual_timeout_ms=5000, capture_requests=True)
        try:
            result = self._wait(marker, 'list', action=action,
                                timeout=max(.001, self.preparation_deadline - time.monotonic()))
        finally:
            self.observer.end_action(action)
        self._owned()
        if (result.get('preparation_only') or result.get('diagnostic_only')
                or result['request']['First'] != 0
                or not self._unfiltered(result, inventory_scope=self._inventory_scope())
                or normalized_mpn_query(result['request']) != normalized_mpn_query(request)):
            raise MpnSafetyError('MPN first-page reset response is unproved')
        diagnostics.record('mpn.pagination_reset_verified', mpn_paginator_kind='list',
                           mpn_request_first=0, mpn_request_rows=result['request']['Rows'])

    def _wait_page_size_label(self, paginator, snapshot, size):
        # The original response may be accepted before the renderer remounts
        # the dropdown. Re-read the owned label; never repeat the selection.
        deadline = self.preparation_deadline
        while time.monotonic() < deadline:
            self._owned()
            if self.observer.latest.get('list') is not snapshot or self.observer.pending:
                raise MpnSafetyError('MPN grid changed while confirming page size')
            label = self._ready_one(paginator.locator('.p-dropdown-label'), deadline=deadline)
            remaining = max(1, int((deadline - time.monotonic()) * 1000))
            try:
                observed = self._observer_call(label.inner_text, timeout=min(1000, remaining)).strip()
            except PlaywrightTimeoutError:
                observed = None
            self._owned()
            if self.observer.latest.get('list') is not snapshot or self.observer.pending:
                raise MpnSafetyError('MPN grid changed while confirming page size')
            remaining = int((deadline - time.monotonic()) * 1000)
            if remaining <= 0:
                break
            if observed == str(size):
                return
            self._observer_call(self.page.wait_for_timeout, min(100, remaining))
        raise MpnUnsupported('MPN page-size label readiness deadline exceeded')

    def _select_initial_page_size(self, snapshot, size):
        # Keep the actual DOM list bootstrap and observed detail contract.
        # Only the owned pager may change size; no rewriting a source request.
        original = snapshot['request']
        self.diagnostic_stage = 'page_size'
        self._owned()
        paginator = self._ready_one(self.list_owner.locator('.p-paginator'))
        self._wait_page_size_label(paginator, snapshot, original['Rows'])
        panel = self.page.locator('.p-dropdown-panel:visible')
        if panel.count():
            raise MpnUnsupported('MPN unexpected page-size panel')
        trigger = self._ready_one(paginator.locator('.p-dropdown-trigger'))
        self._click_ready(trigger, actual_timeout_ms=5000)
        option = self._ready_one(panel.get_by_role('option', name=str(size), exact=True))
        marker = self.observer.sequence
        action = self._click_ready(option, actual_timeout_ms=5000, capture_requests=True)
        try:
            result = self._wait(marker, 'list', action=action,
                                timeout=max(.001, self.preparation_deadline-time.monotonic()))
        finally:
            self.observer.end_action(action)
        while panel.count():
            self._owned()
            if panel.count() != 1 or time.monotonic() >= self.preparation_deadline:
                raise MpnUnsupported('MPN page-size panel did not close')
            self.page.wait_for_timeout(100)
        if (result.get('preparation_only') or result.get('diagnostic_only')
                or result['request']['First'] != 0
                or result['request']['Rows'] != size
                or not self._unfiltered(result, inventory_scope=self._inventory_scope())
                or normalized_mpn_query(result['request']) != normalized_mpn_query({**original,'Rows':size})):
            raise MpnSafetyError('MPN page-size selection response is unproved')
        self._wait_page_size_label(paginator, result, size)
        self._owned()
        diagnostics.record('mpn.direct_page_size_verified', mpn_paginator_kind='list',
                           mpn_request_first=0, mpn_request_rows=size)
        return result

class _AccountingOpenMixin:

    def _scoped_bootstrap_ready(self, scoped_only):
        return (scoped_only and self.direct_api
                and self.direct_list_size == str(MPN_PROBE_PAGE_SIZE)
                and self.pins == CURRENT_SOURCE_PINS
                and self.observer.sequence == 0 and not self.observer.pending)

    def _direct_bootstrap_ready(self, scoped_only):
        return (not scoped_only and self.direct_api
                and self.direct_list_size == str(MPN_DIRECT_DEFAULT_PAGE_SIZE)
                and self.pins == CURRENT_SOURCE_PINS
                and self.observer.sequence == 0 and not self.observer.pending
                and self.observer.request_language is None)

    def _bootstrap_open(self, scoped_only):
        if self._scoped_bootstrap_ready(scoped_only):
            self.diagnostic_stage = 'scoped_bootstrap'
            self._freeze_catalog()
            self.list_snapshot = self._direct_page(
                'list', mpn_scoped_bootstrap_query(self.taxpayer), None, scoped_bootstrap=True)
        elif self._direct_bootstrap_ready(scoped_only):
            self.diagnostic_stage = 'direct_bootstrap'
            self._freeze_catalog()
            self.list_snapshot = self._direct_page(
                'list', mpn_direct_bootstrap_query(self.taxpayer), None, direct_bootstrap=True)
        else:
            return False
        self._stop()
        self.preparation_deadline = None
        self.diagnostic_stage = 'ready'
        return True

    def open(self, *, scoped_only=False):
        self.diagnostic_stage = 'navigation'
        self._stop()
        if getattr(self.page.context, '_spt_financial_route_policy', None) != 'service_workers_blocked':
            raise MpnUnsupported('MPN requires the reviewed owned browser context')
        self.observer.begin_navigation(self.url)
        self.page.goto(self.url, wait_until='domcontentloaded', timeout=60000)
        self.preparation_deadline = time.monotonic() + 45
        # Angular may mount its route owner after DOMContentLoaded. Short
        # value-free probes keep Stop and the original deadline authoritative.
        self.diagnostic_stage = 'owner'
        self._ready_one('acc-balance-sheet-light')
        self.diagnostic_stage = 'environment'
        environment = self.page.evaluate('''() => ({language:navigator.language,
            timezone:Intl.DateTimeFormat().resolvedOptions().timeZone,
            scripts:[...document.scripts].filter(e=>e.isConnected).map(e=>e.src)})''')
        self._stop()
        self._state()
        if environment.get('language') != 'id-ID' or environment.get('timezone') != 'Asia/Jakarta':
            raise MpnUnsupported('MPN display environment is unsupported')
        self.diagnostic_stage = 'source'
        if (self.pins not in self._source_pin_pairs()
                or set(url for url in environment.get('scripts', []) if re.match(
                    re.escape(ORIGIN) + r'/accounting/id-ID/(?:main|vendor)\.', url))
                    != {ORIGIN + path for path in self.pins}):
            raise MpnUnsupported('MPN reviewed loaded script providers are unavailable')
        if self._bootstrap_open(scoped_only):
            return
        self.diagnostic_stage = 'dropdowns'
        scope = self._inventory_scope()
        self._dropdown(ZERO_DROPDOWN, 'No' if scope == DEBIT_NONZERO_INVENTORY else 'Yes')
        self._dropdown(CANCELLED_DROPDOWN, 'No')
        if scope in DEBIT_SCOPES:
            label = self._ready_one('acc-balance-sheet-light form label[for="IsDebitIsCredit"]')
            if self._observer_call(label.inner_text, timeout=1000).strip() != 'Menampilkan Debit/Kredit':
                raise MpnUnsupported('MPN inspected Debit filter changed')
            self._dropdown(DEBIT_DROPDOWN, 'Debit')
        self.diagnostic_stage = 'search'
        search = self._ready_one('acc-balance-sheet-light form button#submit')
        if search.inner_text(timeout=1000).strip() != 'Cari':
            raise MpnUnsupported('MPN inspected search control changed')
        # The first submit may still add its initial default date interval.
        date_cleared = reset_done = False
        stale_binding = None
        for search_index in range(4):
            self.diagnostic_stage = 'search'
            self._stop()
            marker = self.observer.sequence
            # A successful actionability probe may precede >1s browser scheduling.
            # Bound the sole real Search click by the original 45s preparation deadline.
            action = self._click_ready(search, actual_timeout_ms=5000, capture_requests=True)
            try:
                snapshot = self._wait(marker, 'list', action=action,
                                      timeout=max(.001, self.preparation_deadline - time.monotonic()))
            finally:
                self.observer.end_action(action)
            self._stop()
            if getattr(self.observer, 'experimental_baseline', None) is not None:
                if (not snapshot.get('experimental_anchor') or not snapshot.get('diagnostic_only')
                        or not mpn_experimental_anchor_matches(snapshot['request'], self.observer.experimental_baseline)
                        or self.observer.latest.get('list') is not snapshot):
                    raise MpnSafetyError('MPN experimental Search anchor is unproved')
                # This grid can retain stale DOM pagination. Its response is
                # diagnostic only; no DOM rows or original inventory admitted.
                # Wait for the owned grid owner exactly like the production
                # branch so the renderer finishes the anchor response before
                # any later owned RPC (reference acquisition) starts.
                self.list_owner = self._ready_one('acc-balance-sheet-light-grid ui-grid p-table')
                self.list_snapshot = snapshot
                break
            self.list_owner = self._ready_one('acc-balance-sheet-light-grid ui-grid p-table')
            request = snapshot['request']
            if snapshot.get('stale_preparation'):
                if reset_done:
                    raise MpnUnsupported('MPN Search retained stale offset after reset')
                if stale_binding is None:
                    stale_binding = {**request, 'First': 0,
                                     'Filters': [rule for rule in request['Filters']
                                                 if rule['PropertyName'] != 'TransactionDate']}
                elif (not mpn_experimental_anchor_matches(request, stale_binding)
                      or request['Rows'] != stale_binding['Rows']):
                    raise MpnSafetyError('MPN stale Search query changed')
                if self._unfiltered(snapshot, inventory_scope=self._inventory_scope()):
                    self._reset_initial_pagination(snapshot)
                    reset_done = True
                    continue
            if (not snapshot.get('preparation_only') and not snapshot.get('diagnostic_only')
                    and self._unfiltered(snapshot, inventory_scope=self._inventory_scope())):
                if request['First'] != 0:
                    raise MpnSafetyError('MPN initial Search offset is not zero')
                if stale_binding is not None and normalized_mpn_query(request) != normalized_mpn_query(stale_binding):
                    raise MpnSafetyError('MPN reset Search query changed')
                requested = getattr(self, 'direct_list_size', None)
                if requested is not None and request['Rows'] != int(requested):
                    snapshot = self._select_initial_page_size(snapshot, int(requested))
                self.list_snapshot = snapshot
                break
            self.diagnostic_stage = 'period_clear'
            refusal = self._unfiltered_reason(snapshot, inventory_scope=self._inventory_scope())
            # The reviewed list owner is p-table inside its single ui-grid.
            # A PrimeNG header filter can be a sibling of p-table; searching
            # only the table silently misses an eligible owned clear control.
            grid = self.list_owner.locator('xpath=ancestor::ui-grid[1]')
            if grid.count() != 1 or grid.locator('p-table').count() != 1:
                raise MpnUnsupported('MPN period clear grid owner is unproved')
            if not date_cleared and search_index == 0 and self._clear_initial_transaction_date(snapshot, grid):
                date_cleared = True
                continue
            if snapshot.get('preparation_only'):
                raise MpnUnsupported('MPN date-filtered short preparation page cannot certify inventory')
            # A unique clear icon inside two identical widget IDs does not
            # prove which period filter owns that action. Do not click either.
            widget_count = grid.locator('#filterPeriodCode').count()
            widget_state = ('ambiguous' if widget_count > 1
                            else 'present' if widget_count == 1 else 'absent')
            clear = grid.locator('#filterPeriodCode .p-dropdown-clear-icon')
            count = clear.count()
            self._stop()
            # Never record filter values, names, dates or UI captions. These
            # fixed categories only identify why original source was refused.
            clear_state = ('ambiguous' if count > 1 else 'absent' if count == 0
                           else 'present' if clear.is_visible() else 'hidden')
            diagnostics.record('mpn.unfiltered_refused', level='WARNING',
                               mpn_filter_reason=refusal, mpn_clear_state=clear_state,
                               mpn_period_widget_state=widget_state)
            if widget_count > 1 or count > 1:
                raise MpnUnsupported('MPN period clear owner/control is ambiguous')
            if clear_state == 'present':
                self._click_ready(clear)
            if search_index >= 1:
                break
        if self.list_snapshot is None:
            raise MpnUnsupported('MPN unfiltered non-cancelled inventory is unproved')
        # Retain the already verified initial page size. Its optional picker is
        # unnecessary for complete owned pagination and can still be animating.
        self._stop()
        self.preparation_deadline = None
        self.diagnostic_stage = 'ready'

class _AccountingDispatchMixin:
    _PAGINATOR_FIELDS = ((TAXPAYER_AGGREGATE_FIELD, 'taxpayer'),
                         ('RecordId', 'record_id'), ('Rows', 'rows'),
                         ('SortField', 'sort_field'), ('SortOrder', 'sort_order'),
                         ('LanguageId', 'language'), ('Filters', 'filters'))

    @staticmethod
    def _paginator_field(binding, current):
        # First differing binding field in fixed order; category only,
        # never the compared values. Both sides use query identity, so
        # explicit filter defaults alone never name a field.
        current = (normalized_mpn_query(current)
                   if isinstance(current, dict) else {})
        for key, field in AccountingUI._PAGINATOR_FIELDS:
            if binding.get(key) != current.get(key):
                return field
        return 'other'

    @staticmethod
    def _paginator_filter_shape(initial, current):
        # Optional-key presence change of a single filter rule only.
        if not (isinstance(initial, list) and len(initial) == 1
                and isinstance(initial[0], dict) and isinstance(current, list)
                and len(current) == 1 and isinstance(current[0], dict)):
            return 'none'
        optional = ('CaseSensitive', 'AsString')
        added = {key for key in optional
                 if key in current[0] and key not in initial[0]}
        removed = {key for key in optional
                   if key in initial[0] and key not in current[0]}
        if added and removed:
            return 'mixed'
        if added == set(optional):
            return 'both_added'
        if added == {'CaseSensitive'}:
            return 'case_sensitive_added'
        if added == {'AsString'}:
            return 'as_string_added'
        if removed == set(optional):
            return 'both_removed'
        if removed == {'CaseSensitive'}:
            return 'case_sensitive_removed'
        if removed == {'AsString'}:
            return 'as_string_removed'
        return 'none'

    def _table(self, owner, headers, count):
        deadline = time.monotonic() + 5
        while True:
            self._stop()
            tables = owner.locator('table')
            if tables.count() != 1 or not tables.is_visible():
                raise MpnUnsupported('MPN visible table ownership is unsupported')
            result = tables.evaluate(TABLE_JS, timeout=1000)
            if (not isinstance(result, dict) or result.get('headers') != [list(headers)]
                    or any(len(row) != len(headers) for row in result.get('rows', []))):
                raise MpnUnsupported('MPN observed table columns changed')
            if len(result.get('rows', [])) == count:
                return tables, result['rows']
            if time.monotonic() >= deadline:
                raise MpnUnsupported('MPN rendered row count did not reconcile')
            self.page.wait_for_timeout(100)

    def _direct_page(self, kind, query, previous, *, terminal_probe=False, period_probe=False,
                     scoped_inventory=False, scoped_bootstrap=False, direct_bootstrap=False):
        """Read one positively bound Accounting page from the retained document."""
        self._owned()
        observer = self.observer
        if ((scoped_bootstrap or direct_bootstrap)
                and not _mpn_bootstrap_dispatch_valid(
                    self, kind, query, previous, scoped_bootstrap=scoped_bootstrap,
                    direct_bootstrap=direct_bootstrap, scoped_inventory=scoped_inventory,
                    period_probe=period_probe, terminal_probe=terminal_probe)):
            raise MpnSafetyError('MPN bootstrap dispatch is unproved')
        if scoped_inventory and (
                period_probe or terminal_probe or kind != 'list' or self.scoped_inventory_query is None
                or type(query.get('First')) is not int or query['First'] < 0
                or query['First'] % MPN_PROBE_PAGE_SIZE
                or query != {**self.scoped_inventory_query, 'First': query['First']}):
            raise MpnSafetyError('MPN scoped inventory dispatch is unproved')
        if period_probe and (terminal_probe or kind != 'list' or not self.period_probe_enabled
                             or self.period_probe_query is None
                             or type(query.get('First')) is not int or query['First'] < 0
                             or query['First'] % MPN_PROBE_PAGE_SIZE
                             or query != {**self.period_probe_query, 'First': query['First']}):
            raise MpnSafetyError('MPN experimental period probe query is unproved')
        if previous is not None and previous.get('experimental_anchor') and not (
                period_probe and query['First'] == 0 and previous.get('diagnostic_only')
                and mpn_experimental_anchor_matches(previous['request'], observer.experimental_baseline)):
            raise MpnSafetyError('MPN experimental reset lacks its verified first query')
        if (observer.latest.get('list') is not self.list_snapshot
                or observer.latest.get(kind) is not previous):
            raise MpnSafetyError('MPN grid changed before direct dispatch')
        if (self.pins not in self._source_pin_pairs() or not self.catalog_frozen
                or self.source_pending or getattr(self, 'source_active', 0)
                or observer.pending or observer.direct_action is not None
                or getattr(self.page.context, '_spt_financial_route_policy', None) != 'service_workers_blocked'):
            raise MpnUnsupported('MPN direct source readiness is unproved')
        script = (
            'async (owned, spec) => {'
            'const current = () => owned === document && location.href === spec.ledger;'
            'if (!current()) return null;'
            'const reply = await (' + CORETAX_BROWSER_REQUEST + ')(spec);'
            'return current() ? reply : null;'
            '}'
        )
        marker, source_marker = observer.sequence, self.source_sequence
        document = observer._document
        observer.direct_action = {'kind': kind, 'posted': query, 'request': None,
                                  'terminal_probe': terminal_probe, 'period_probe': period_probe,
                                  'scoped_inventory': scoped_inventory, 'scoped_bootstrap': scoped_bootstrap,
                                  'direct_bootstrap': direct_bootstrap}
        deadline = time.monotonic() + 15
        try:
            try:
                reply = self._observer_call(document.evaluate, script, {
                    'origin': ORIGIN, 'ledger': self.url,
                    'path': LIST_PATH if kind == 'list' else DETAIL_PATH,
                    'method': 'POST', 'tokenPrefix': CORETAX_SESSION_PREFIX,
                    'body': query, 'rawResponse': True, 'maxChars': MAX_BODY, 'timeoutMs': 15000,
                })
            except PlaywrightError:
                self._owned()
                raise MpnUnsupported('MPN direct grid transport failed') from None
            self._owned()
            if (not isinstance(reply, dict) or type(reply.get('raw')) is not str
                    or time.monotonic() >= deadline):
                raise MpnUnsupported('MPN direct grid response is unavailable')
            result = self._wait(marker, kind, timeout=max(.001, deadline - time.monotonic()))
            if (self.source_pending or getattr(self, 'source_active', 0)
                    or self.source_sequence != source_marker or observer.pending
                    or time.monotonic() >= deadline):
                raise MpnUnsupported('MPN direct grid response did not settle inside its dispatch')
            expected_origin = (SCOPED_BOOTSTRAP_ORIGIN if scoped_bootstrap else
                               DIRECT_BOOTSTRAP_ORIGIN if direct_bootstrap else
                               PROBE_ORIGIN if period_probe else
                               SCOPED_POST_ORIGIN if scoped_inventory else
                               TERMINAL_PROBE_ORIGIN if terminal_probe else DIRECT_POST_ORIGIN)
            if (observer.sequence != marker + 1 or result.get('origin') != expected_origin
                    or result['request'] != query or result['raw'] != reply['raw'].encode('utf-8')):
                raise MpnSafetyError('MPN direct grid response differs from its owned dispatch')
            return result
        finally:
            observer.direct_action = None

    def list_pages(self, max_pages):
        for snapshot in self._pages('list', self.list_owner, self.list_snapshot, max_pages):
            if snapshot.get('origin') not in (DIRECT_POST_ORIGIN, DIRECT_BOOTSTRAP_ORIGIN,
                                              TERMINAL_PROBE_ORIGIN):
                self._table(self.list_owner, LIST_HEADERS, len(snapshot['rows']))
            yield snapshot

class _AccountingPagesMixin:

    def _pages(self, kind, owner, initial, max_pages):
        if not isinstance(initial, dict) or initial.get('preparation_only') or initial.get('diagnostic_only'):
            raise MpnUnsupported('MPN preparation receipt cannot enter pagination')
        snapshot = initial
        binding = normalized_mpn_query(snapshot['request'])
        payload = decode_mpn(initial['raw'])['Payload']
        mode = ('frontier-v1' if initial.get('terminal_role') == 'rounded-tail-v1'
                or (payload.get('Index', False) is None
                    and initial['total'] == initial['page_size'] + 1
                    and len(initial['rows']) == initial['page_size']) else 'fixed-v1')
        expected_first, total = 0, None
        for page_index in range(max_pages):
            self._stop()
            self._state()
            if snapshot['first'] != expected_first:
                reason = 'first_mismatch'
            elif kind == 'list' and not self._unfiltered(snapshot, inventory_scope=self._inventory_scope()):
                reason = 'filter_changed'
            elif normalized_mpn_query(snapshot['request']) != binding:
                reason = 'binding_changed'
            else:
                reason = None
            if reason is not None:
                fields = (mpn_reviewed_filter_shape(snapshot['request']) if kind == 'list' else {})
                if reason == 'binding_changed':
                    fields['mpn_paginator_field'] = self._paginator_field(
                        binding, snapshot['request'])
                    fields['mpn_paginator_filter_shape'] = (
                        self._paginator_filter_shape(
                            initial['request'].get('Filters'),
                            snapshot['request'].get('Filters')))
                diagnostics.record('mpn.paginator_refused', level='WARNING',
                                   mpn_paginator_kind=kind,
                                   mpn_paginator_reason=reason,
                                   pages=page_index + 1, **fields)
                raise MpnSafetyError('MPN paginator query/total/offset changed')
            payload = decode_mpn(snapshot['raw'])['Payload']
            rounded = snapshot.get('terminal_role') == 'rounded-tail-v1'
            if rounded and (kind != 'list' or mode != 'frontier-v1'):
                raise MpnSafetyError('MPN rounded terminal mode changed')
            sizes = MPN_LIST_PAGE_SIZES if kind == 'list' else MPN_PAGE_SIZES
            total = (rounded_terminal_total(payload, expected_first, snapshot['page_size'], total)
                     if rounded else validate_page_total(payload, expected_first, snapshot['page_size'],
                                                         total, mode=mode, sizes=sizes))
            if kind == 'list':
                diagnostics.record('mpn.inventory_page_cardinality', mpn_paginator_kind=kind,
                    mpn_request_first=expected_first, mpn_request_rows=snapshot['page_size'],
                    mpn_response_total=total, mpn_actual_rows=len(snapshot['rows']),
                    mpn_expected_rows=min(snapshot['page_size'], total - expected_first),
                    mpn_response_index_shape=('missing' if 'Index' not in payload else
                                              'null' if payload['Index'] is None else 'present'),
                    mpn_inventory_total_mode=mode, pages=page_index + 1,
                    **mpn_reviewed_filter_shape(snapshot['request']))
            if snapshot['total'] != total:
                raise MpnSafetyError('MPN paginator total differs from its original response')
            snapshot['total_mode'] = mode
            if kind == 'list':
                self.list_snapshot = snapshot
            yield snapshot
            self._stop()
            if self.observer.latest.get(kind, {}).get('sequence') != snapshot['sequence']:
                raise MpnSafetyError('MPN grid refreshed outside its owned paginator action')
            expected_first += len(snapshot['rows'])
            if rounded:
                if page_index + 1 == max_pages:
                    raise MpnUnsupported('MPN terminal probe page cap reached')
                # Legacy also uses exactly one read-only probe, not direct
                # inventory acquisition; no disabled DOM control is forced.
                self._freeze_catalog()
                query = {**initial['request'], 'First': total}
                probe = self._direct_page('list', query, snapshot, terminal_probe=True)
                if probe.get('terminal_role') != 'empty-probe-v1':
                    raise MpnSafetyError('MPN terminal probe role changed')
                validate_terminal_probe(decode_mpn(probe['raw'])['Payload'], total,
                                        snapshot['page_size'], expected_first)
                probe['total_mode'] = mode
                diagnostics.record('mpn.terminal_probe_verified', mpn_paginator_kind='list',
                                   mpn_request_first=total, mpn_request_rows=snapshot['page_size'],
                                   mpn_response_total=probe['total'], mpn_actual_rows=0,
                                   mpn_expected_rows=0, pages=page_index + 2)
                yield probe
                return
            direct = snapshot.get('origin') == DIRECT_POST_ORIGIN
            direct_list = kind == 'list' and getattr(self, 'direct_api', False)
            next_button = None if direct or direct_list else owner.locator('.p-paginator-next:not([disabled]):not(.p-disabled)')
            if expected_first == total:
                if next_button is not None and next_button.count():
                    raise MpnSafetyError('MPN paginator exceeds its captured total')
                return
            if next_button is not None and (next_button.count() != 1 or not next_button.is_visible()):
                raise MpnUnsupported('MPN next page control is unavailable')
            if page_index + 1 == max_pages:
                raise MpnUnsupported('MPN owned paginator page cap reached')
            if direct or direct_list:
                if direct_list:
                    self._freeze_catalog()
                query = {**initial['request'], 'First': expected_first}
                snapshot = self._direct_page(kind, query, snapshot)
                continue
            marker = self.observer.sequence
            self._owned()
            if kind == 'list':
                # Visibility is not actionability. Allow the same bounded
                # dispatch time as Search, without replaying an uncertain click.
                self._observer_call(next_button.click, timeout=5000)
            else:
                next_button.click(timeout=1000)
            snapshot = self._wait(marker, kind)
        raise MpnUnsupported('MPN owned paginator page cap reached')

class _AccountingDetailMixin:

    def _bind_header(self, header):
        self._stop()
        if not getattr(self, 'catalog_frozen', False):
            self._freeze_catalog()
        snapshot = self.list_snapshot
        if self.observer.latest.get('list', {}).get('sequence') != snapshot['sequence']:
            raise MpnSafetyError('MPN parent list changed before the detail action')
        candidates = [index for index, row in enumerate(snapshot['rows']) if row.get('RecordId') == header['RecordId']]
        if not candidates or any(_digest(snapshot['rows'][index]) != _digest(header) for index in candidates):
            raise MpnUnsupported('MPN selected parent position is ambiguous')
        index = candidates[0]
        _, rendered = self._table(self.list_owner, LIST_HEADERS, len(snapshot['rows']))
        self._owned()
        if self.observer.latest.get('list', {}).get('sequence') != snapshot['sequence']:
            raise MpnSafetyError('MPN parent list changed while binding the rendered row')
        expected = self._header_projection(header)
        if any(value is None for value in expected) or not expected[-1]:
            raise MpnUnsupported('MPN parent visible identity is not independently unique')
        matching = [row for row in snapshot['rows'] if self._header_projection(row) == expected]
        if {row['RecordId'] for row in matching} != {header['RecordId']}:
            for peer in matching:
                if (any(peer.get(field) != header.get(field)
                        for field in (TAXPAYER_AGGREGATE_FIELD, 'TaxpayerTIN'))
                        or peer.get('IsCancelled') is not False):
                    raise MpnSafetyError('MPN participating parent source identity contradicts its owner')
            captions = [(row['RecordId'], self._reference_caption(row)) for row in matching]
            caption = self._reference_caption(header)
            if any(value is None for _, value in captions) or caption is None:
                raise MpnUnsupported('MPN repeated parent captions lack a unique original reference binding')
            if rendered[index][12] != caption:
                raise MpnSafetyError('MPN selected parent reference caption differs from its original source')
            if {identifier for identifier, value in captions if value == caption} != {header['RecordId']}:
                numeric, unsupported = [], False
                for position, peer in enumerate(snapshot['rows']):
                    if self._header_projection(peer) != expected or self._reference_caption(peer) != caption:
                        continue
                    observed = rendered[position]
                    if (tuple(observed[column] for column in (3, 4, 5, 13, 15, 16, 17)) != expected
                            or observed[12] != caption):
                        raise MpnSafetyError('MPN repeated parent visible identity differs from its source')
                    values = parent_numeric_binding(observed, peer)
                    if values is None:
                        unsupported = True
                    else:
                        numeric.append((peer['RecordId'], values))
                if unsupported:
                    raise MpnUnsupported('MPN repeated parent numeric identity is unproved')
                selected = next(values for identifier, values in numeric if identifier == header['RecordId'])
                if {identifier for identifier, values in numeric if values == selected} != {header['RecordId']}:
                    raise MpnUnsupported('MPN repeated parent numeric identity is not independently unique')
        actual = tuple(rendered[index][column] for column in (3, 4, 5, 13, 15, 16, 17))
        if actual != expected:
            # Only fixed column categories and a bounded mismatch count; no
            # actual/expected values or new authorization to click detail.
            fields = ('accounting_type', 'accounting_detail', 'currency',
                      'revenue_code', 'payment_code', 'tax_period', 'transaction_number')
            differing = [position for position in range(len(fields))
                         if actual[position] != expected[position]]
            field = fields[differing[0]]
            # Reference availability explains whether displayed labels can
            # be independently interpreted; it never proves a source match.
            reference_types = {'accounting_type': 'ACCOUNTING_TYPE',
                               'accounting_detail': 'ACCOUNTING_TYPE_DETAIL',
                               'tax_period': 'PERIOD'}
            reference_fields = [reference_types[fields[position]] for position in differing
                                if fields[position] in reference_types]
            missing_references = sum(
                getattr(self, 'catalog_codes', {}).get(name) is None
                for name in reference_fields)
            reference_state = ('no_reference_mismatch' if not reference_fields
                               else 'references_observed' if not missing_references
                               else 'all_reference_missing' if missing_references == len(reference_fields)
                               else 'some_reference_missing')
            provenance = None
            if field == 'accounting_type':
                code = header.get('AccountingTypeCode')
                labels = getattr(self, 'catalogs', {}).get('ACCOUNTING_TYPE', {})
                inventory = getattr(self, 'catalog_codes', {}).get('ACCOUNTING_TYPE')
                provenance = ('source_code_missing' if type(code) is not str or not code
                              else 'catalog_missing' if inventory is None
                              else 'code_not_in_catalog' if code not in inventory
                              else 'catalog_label' if code in labels
                              else 'raw_code_fallback')
            diagnostics.record('mpn.parent_binding_mismatch', level='WARNING',
                               mpn_parent_field=field,
                               mpn_parent_secondary_field=(fields[differing[1]]
                                                           if len(differing) > 1 else 'none'),
                               mpn_parent_tertiary_field=(fields[differing[2]]
                                                          if len(differing) > 2 else 'none'),
                               mpn_parent_mismatch_count=len(differing),
                               mpn_accounting_type_projection=provenance,
                               mpn_mismatch_reference_state=reference_state)
            if (actual[0] != expected[0] and actual[1:] == expected[1:]
                    and getattr(self, 'catalog_codes', {}).get('ACCOUNTING_TYPE') is None):
                # Without an accepted original code inventory, a displayed
                # localized label cannot prove a source contradiction. Refuse
                # the action as unsupported; never guess a mapping or click.
                raise MpnUnsupported('MPN accounting type original reference is unproved')
            raise MpnSafetyError('MPN selected parent rendered/source identity differs')
        row = self.list_owner.locator('tbody tr').nth(index)
        button = row.locator('td').nth(0).locator(
            'button[title="Detail Transaksi"]:has(.pi-list), '
            'button#ViewButton[type="button"]:has(.pi-list)')
        if button.count() != 1 or not button.is_visible() or not button.is_enabled():
            raise MpnUnsupported('MPN inspected read-only Detail Transaksi action is unavailable')
        if (button.get_attribute('id') not in (None, '', 'ViewButton')
                or button.get_attribute('title') not in (None, '', 'Detail Transaksi')
                or button.get_attribute('aria-label') not in (None, '', 'Detail Transaksi')):
            raise MpnUnsupported('MPN inspected detail action captions contradict its source name')
        return button

    def detail_pages(self, header, max_pages):
        direct_query = getattr(self, '_direct_detail_query', None)
        snapshot = self.list_snapshot
        if (direct_query is None and getattr(self, 'direct_api', False) and snapshot is not None
                and snapshot.get('origin') in (DIRECT_POST_ORIGIN, SCOPED_POST_ORIGIN,
                                               DIRECT_BOOTSTRAP_ORIGIN)):
            # A direct list page has no rendered row to open. Only the pinned
            # Accounting source may use the separately verified detail shape.
            if self.pins != CURRENT_SOURCE_PINS:
                raise MpnUnsupported('MPN list-first detail bootstrap provider is unproved')
            direct_query = mpn_list_first_detail_query(header['RecordId'], snapshot['request']['LanguageId'])
        if direct_query is not None:
            self._owned()
            parent_id = header['RecordId']
            if (snapshot is None or self.observer.latest.get('list') is not snapshot
                    or header.get(TAXPAYER_AGGREGATE_FIELD) != self.taxpayer
                    or header.get('TaxpayerTIN') != self.run['npwp'] or header.get('IsCancelled') is not False
                    or not mpn_parent_matches_scope(header, self._inventory_scope())
                    or period_code_year(header.get('PeriodCode')) not in (None, self.run['year'])
                    or not any(row['RecordId'] == parent_id and _digest(row) == _digest(header)
                               for row in snapshot['rows'])):
                raise MpnSafetyError('MPN direct detail parent lacks owned list evidence')
            if self.observer.pending:
                raise MpnUnsupported('MPN direct detail has unsettled grid traffic')
            if getattr(self, '_direct_detail_query', None) is None and self.reference_raw is None:
                # The observed-dialog path prepares reference labels before
                # projection. On a list-first API page there is no rendered
                # detail bootstrap: get the same reviewed catalog once, bound
                # to this exact owned list page, before any detail can qualify.
                self._acquire_reference(snapshot)
            self._observer_call(self.observer.begin_detail, parent_id)
            initial = self._direct_page('detail', {**direct_query, 'RecordId': parent_id}, None)
            for page in self._pages('detail', None, initial, max_pages):
                yield page, None
            return
        self._prepare_header_catalog(header)
        button = self._bind_header(header)
        host = self._one('p-dialog#isShowDetail')
        if self.page.locator('[role="dialog"]:visible').count():
            raise MpnUnsupported('MPN detail action has a pre-existing visible dialog')
        self._observer_call(self.observer.begin_detail, header['RecordId'])
        marker = self.observer.sequence
        self._owned()
        self._observer_call(button.click, timeout=5000, no_wait_after=True)
        initial = self._wait(marker, 'detail')
        deadline = time.monotonic() + 5
        self.diagnostic_stage = 'detail_dialog'
        dialog = self._ready_one('p-dialog#isShowDetail [role="dialog"]:visible, '
            'body > .p-dialog-mask.p-component-overlay > .p-dialog.p-component[role="dialog"]:visible', deadline=deadline)
        self.diagnostic_stage = 'detail_title'
        title = self._ready_one(dialog.locator('.p-dialog-title'), deadline=deadline)
        if title.count() != 1 or title.inner_text(timeout=1000).strip() != 'Detail Transaksi':
            raise MpnUnsupported('MPN inspected detail dialog changed')
        if self.page.locator('[role="dialog"]:visible').count() != 1:
            raise MpnUnsupported('MPN detail dialog ownership is ambiguous')
        if dialog.locator('xpath=ancestor::p-dialog[@id="isShowDetail"]').count() == 0:
            title_id = title.get_attribute('id')
            if (host.get_attribute('header') != 'Detail Transaksi' or not title_id
                    or dialog.get_attribute('aria-labelledby') != title_id):
                raise MpnUnsupported('MPN body-mounted detail dialog lacks its inspected title binding')
        self.diagnostic_stage = 'detail_grid'
        owners = self._ready_one(dialog.locator('ui-grid p-table'), deadline=deadline)
        self.diagnostic_stage = 'ready'
        try:
            for snapshot in self._pages('detail', owners, initial, max_pages):
                self._stop()
                dom = self._detail_dom(owners, snapshot) if self.run['mpn']['detail_source'] == 'dom' else None
                yield snapshot, dom
        finally:
            self._stop()
            close = dialog.locator('button.p-dialog-header-close')
            if close.count() != 1 or not close.is_visible():
                raise MpnUnsupported('MPN inspected dialog close control is unavailable')
            self._owned()
            self._observer_call(close.click, timeout=5000, no_wait_after=True)
            self._observer_call(dialog.wait_for, state='hidden', timeout=5000)
        if getattr(self, 'direct_api', False):
            self._direct_detail_query = initial['request']


class AccountingUI(_AccountingSessionMixin, _AccountingSourceMixin, _AccountingReferenceMixin, _AccountingControlsMixin, _AccountingPreparationMixin, _AccountingOpenMixin, _AccountingDispatchMixin, _AccountingPagesMixin, _AccountingDetailMixin):

    def __init__(self, page, run, folder, *, check_cancel=None, direct_api=False, scoped_only=False):
        self.page, self.run, self.folder = page, run, folder
        self.check_cancel = check_cancel
        self.taxpayer = taxpayer_id(run)
        self.url = ORIGIN + '/accounting/id-ID/balancesheet/' + self.taxpayer
        self.period_probe_enabled = False
        self.period_probe_query = None
        self.scoped_inventory_query = None
        # The wire can report 25 rows; direct list requests 100 by default with
        # reviewed 10/50 rollback values. Scoped-only proof remains 50 rows.
        self.direct_list_size = _direct_list_page_size(direct_api, scoped_only)
        self.observer = AccountingObserver(page, self.taxpayer, folder, check_cancel)
        self.observer.preparation_scope = self._inventory_scope()
        self.observer.preparation_npwp = run.get('npwp')
        attempt = run.get('mpn', {}).get('attempt')
        if isinstance(attempt, str) and re.fullmatch(r'[0-9a-f]{32}', attempt):
            from pathlib import Path
            self.observer.diagnostic_directory = Path(folder) / 'mpn' / attempt
        self.pins, self.catalogs, self.catalog = {}, {}, {}
        self.catalog_codes = {}
        self.source_failed = False
        self.source_safety = False
        self.source_rejection_recorded = False
        self.source_pending = {}
        self.source_ready = {}
        self.source_active = 0
        self.source_sequence = 0
        self.catalog_frozen = False
        self.closed = False
        self.reference_raw = None
        self.reference_origin = None
        self.reference_acquisition_attempted = False
        self.reference_request_seen = False
        self.reference_route_variant_seen = False
        self.reference_route_variant_kind = 'not_observed'
        self.list_snapshot = None
        self.list_owner = None
        self.preparation_deadline = None
        self.direct_api = direct_api
        self._direct_detail_query = None

    def __enter__(self):
        self.page.on('request', self._source_request)
        self.page.on('requestfailed', self._source_request_failed)
        self.page.on('requestfinished', self._source_finished)
        return self

    def __exit__(self, *args):
        self.closed = True
        self.page.remove_listener('request', self._source_request)
        self.page.remove_listener('requestfailed', self._source_request_failed)
        self.page.remove_listener('requestfinished', self._source_finished)
        self.source_pending.clear()
        self.source_ready.clear()
        self.observer.close()

    def finish(self):
        pending = bool(self.observer.pending or self.source_pending or getattr(self, 'source_active', 0))
        self.catalog_frozen = True
        self._stop()
        self._state()
        sequence = self.observer.sequence
        source_sequence = self.source_sequence
        # An already pending reply cannot become COMPLETE by arriving in drain.
        if pending or self.observer.pending or self.source_pending or getattr(self, 'source_active', 0):
            raise MpnUnsupported('MPN has pending owned replies at final sampling')
        deadline = time.monotonic() + .5
        while time.monotonic() < deadline:
            self._stop()
            self.page.wait_for_timeout(100)
            self._state()
            if (self.observer.pending or self.observer.sequence != sequence
                    or self.source_pending or getattr(self, 'source_active', 0)
                    or self.source_sequence != source_sequence):
                raise MpnUnsupported('MPN received a late owned reply during final drain')
        providers = self.page.evaluate('''() => [...document.scripts].filter(e=>e.isConnected).map(e=>e.src)''')
        self._owned()
        if (pending or self.observer.pending or self.source_pending or getattr(self, 'source_active', 0)
                or self.observer.sequence != sequence or self.source_sequence != source_sequence):
            raise MpnUnsupported('MPN received late owned traffic during final provider validation')
        actual = {url for url in providers if re.match(
            re.escape(ORIGIN) + r'/accounting/id-ID/(?:main|vendor)\.', url)}
        if actual != {ORIGIN + path for path in self.pins}:
            raise MpnSafetyError('MPN script providers changed during capture')
