"""Drive only the inspected Coretax working-paper UI in an authenticated case."""
from collections import Counter
from dataclasses import replace
from itertools import groupby
import re
import time

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout

from . import diagnostics
from .auth import CORETAX_ORIGIN, HOME_PATH, SEARCH_URL, _origin, authenticated
from .credentials import LOGIN_ORIGIN
from .kkp_plan import (
    BUSINESS_PROCESS, GUID, MAX_CATALOG_OPTIONS, MAX_GRID_ROWS, MULTI_OBJECT_TAXES, ORIGIN, OWNER, TAXES,
    WORKING_PAPER_PATH, GridRow, KkpRefused, KkpRow, execute_batch, preview_batch, preview_digest,
    record_inventory_difference, require_inventory, select_tax_objects, valid_catalog_label,
)

_FRAME_ROUTE = re.compile(re.escape(ORIGIN + WORKING_PAPER_PATH) + '(' + GUID + ')'
                          + r'\?componentId=' + GUID)
_CREATE_PATH = '/case-components-working-paper/id-ID/working-paper/create-working-paper/'
_HEADERS = ['', 'Proses Bisnis', 'Pemilik Kertas Kerja', 'Jenis Surat Pemberitahuan Pajak',
            'Masa Pajak', 'Jenis Kertas Kerja Pemeriksaan', 'Jenis Objek Pajak']
_DEFAULT_FILTERS = ['', 'Semua', '', 'Semua', 'Semua', 'Semua', 'Semua']
_FIELDS = ('TaxReturnType', 'TaxPeriod', 'WorkingPaperType', 'TaxObjectType', 'WorkingPaperOwner')
_VISIBLE_DROPDOWN_PANEL = '.p-dropdown-panel:visible'
_OPEN_BUTTON_NAME = 'Buat Kertas Kerja'
_OPEN_BUTTON_TEXT = re.compile(r'^\s*Buat\s+Kertas\s+Kerja\s*$')
OPEN_BUTTON_REFUSALS = frozenset({
    'open_button_ambiguous', 'open_button_grid_missing', 'open_button_missing',
    'open_button_signature', 'open_button_unavailable', 'open_button_click_timeout',
})
_OPEN_BUTTON_READY_SECONDS = 45
_IDENTITY_READY_SECONDS = 5
# Read-only grid samples. Live Coretax pages twice exhausted a 10-second
# budget with two consecutive 5-second read timeouts on a healthy list.
_GRID_READY_SECONDS = 30
_NEXT_SETTLE_SECONDS = 1.5
# After Membuat, the original list can briefly show an empty or partial body
# while Coretax reloads it. Such a sample is not result evidence.
_RESULT_TRANSIENT_SECONDS = 10
_RESULT_SECONDS = 25
# Dependent object options can load after their panel first opened.
_DEPENDENT_OPTION_SECONDS = 8
_RENDERED_FIELDS = ('TaxReturnType', 'WorkingPaperType', 'TaxObjectType', 'WorkingPaperOwner')
_GRID_RELOAD_REASONS = ('grid_incomplete', 'grid_next_unsettled')
_READ_IDENTITY = """form => {
    const names = form.querySelectorAll('input#TaxPayerName');
    const tins = form.querySelectorAll('input#TaxPayerTIN');
    if (names.length !== 1 || tins.length !== 1) return null;
    const [name] = names, [tin] = tins;
    return name.disabled && tin.disabled && name.value.trim() && tin.value.trim()
        ? [name.value, tin.value] : null;
}"""
_FRAME_BINDING = """(frame, expected) => {
    const url = new URL(expected);
    const hosts = [...frame.ownerDocument.querySelectorAll(
        'csm-case-pinned-components iframe.connector-iframe[componentrecordid]'
    )].filter(host => {
        const target = new URL(host.src);
        return target.origin === url.origin && target.pathname === url.pathname;
    });
    return frame.isConnected && hosts.length === 1 && hosts[0] === frame
        && frame.src === expected
        && frame.getAttribute('componentrecordid') === url.searchParams.get('componentId');
}"""
_GRID = r"""owner => {
    const text = element => element.innerText.trim().replace(/\s+/g, ' ');
    const table = owner.querySelector('table');
    const position = owner.querySelector('.p-paginator-current');
    if (!table || !position || !table.tHead?.rows.length || table.tBodies.length !== 1
        || owner.querySelector('.p-datatable-loading-overlay')) return null;
    return {headers: Array.from(table.tHead.rows[0].cells, text),
            filters: Array.from(table.tHead.rows[1]?.cells ?? [], text),
            filtered: Array.from(table.tHead.querySelectorAll('input'))
                .some(input => input.type === 'text' && input.getAttribute('role') !== 'combobox'
                    && input.value !== ''),
            position: text(position),
            rows: Array.from(table.tBodies[0].rows, row => ({
                identifier: row.id, cells: Array.from(row.cells, text)
            }))};
}"""


class WorkingPaperPage:
    def __init__(self, page, url, check_cancel, *, expected_frame=None, _recover_session_landing=False):
        self.page = page
        self.url = url
        self.check_cancel = check_cancel
        self.identity = None
        self._prepared_row = None
        self.dispatch_attempted = False
        self._audit_selected_at = None
        self._clicked_at = None
        self._load_case(expected_frame, _recover_session_landing)

    @staticmethod
    def _record_load_step(step, started):
        diagnostics.record('kkp.load_timing', operation='kkp', kkp_load_step=step,
                           duration_ms=(time.monotonic() - started) * 1000)
        return time.monotonic()

    def _load_case(self, expected_frame, recover_session_landing=False):
        page, url = self.page, self.url
        self.check_cancel()
        started = time.monotonic()
        page.goto(url, wait_until='domcontentloaded', timeout=30000)
        started = self._record_load_step('navigation', started)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            if recover_session_landing and page.url in (CORETAX_ORIGIN + HOME_PATH, SEARCH_URL):
                recover_session_landing = False
                self._return_from_session_landing()
                deadline = time.monotonic() + 30
                continue
            if expected_frame is not None and page.url != self.url:
                self._record_verifier_route(page.url)
            self.guard_route()
            case_id = url.rsplit('/', 1)[-1]
            frames = []
            for frame in page.frames:
                match = _FRAME_ROUTE.fullmatch(frame.url)
                if frame.parent_frame == page.main_frame and match:
                    if match[1] != case_id:
                        raise KkpRefused('case_binding')
                    frames.append(frame)
            if len(frames) > 1:
                raise KkpRefused('frame')
            if frames:
                self.frame = frames[0]
                self.frame_url = self.frame.url
                self.form_url = self.frame_url.replace(WORKING_PAPER_PATH, _CREATE_PATH, 1)
                if expected_frame is not None and self.frame_url != expected_frame:
                    raise KkpRefused('frame_changed')
                self.frame_element = self.frame.frame_element()
                self.form = self.frame.locator('cswp-wp-creation')
                self.table = self.frame.locator('p-table.ct-ovw-custom-table')
                started = self._record_load_step('frame', started)
                self._wait_open_button(_OPEN_BUTTON_READY_SECONDS)
                started = self._record_load_step('open_button', started)
                self.frame.wait_for_load_state('networkidle', timeout=15000)
                self._record_load_step('network_idle', started)
                self.guard()
                return
            page.wait_for_timeout(150)
        raise KkpRefused('frame')

    @classmethod
    def open_verifier(cls, page, url, check_cancel, *, expected_frame):
        """Bind the fresh read-only tab to the same exact case and component."""
        if not expected_frame:
            raise KkpRefused('frame_changed')
        return cls(page, url, check_cancel, expected_frame=expected_frame, _recover_session_landing=True)

    def open_verifier_tab(self):
        self.guard(creation=self.frame.url == self.form_url)
        with self.page.expect_popup(timeout=5000) as popup:
            self.page.evaluate("""url => {
                if (location.href === url) window.open('about:blank', '_blank');
            }""", self.url)
        tab = popup.value
        self.check_cancel()
        if tab.opener() != self.page or tab.context != self.page.context or tab.url != 'about:blank':
            raise KkpRefused('route_changed')
        tab.evaluate("() => { window.opener = null; }")
        return tab

    def _record_verifier_route(self, url):
        kind = {
            self.url: 'case', CORETAX_ORIGIN + HOME_PATH: 'home', SEARCH_URL: 'search',
        }.get(url)
        if kind is None:
            kind = {CORETAX_ORIGIN: 'coretax_other', LOGIN_ORIGIN: 'satu'}.get(_origin(url), 'other')
        diagnostics.record('kkp.verifier_route', operation='kkp', kkp_route_kind=kind)

    def _return_from_session_landing(self):
        # Recover only the inspected home/search landing and an already ready session.
        self.check_cancel()
        if self.page.url == CORETAX_ORIGIN + HOME_PATH:
            self.page.goto(SEARCH_URL, wait_until='domcontentloaded', timeout=10000)
        self._wait_for_authenticated_search()
        self.page.goto(self.url, wait_until='domcontentloaded', timeout=30000)

    def _wait_for_authenticated_search(self):
        page = self.page
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.check_cancel()
            if page.url != SEARCH_URL:
                break
            if authenticated(page):
                self.check_cancel()
                if page.url == SEARCH_URL:
                    return
            page.wait_for_timeout(150)
        self.check_cancel()
        self._record_verifier_route(page.url)
        raise KkpRefused('route_changed')

    def guard_route(self):
        self.check_cancel()
        if self.page.url != self.url:
            raise KkpRefused('route_changed')

    def guard(self, *, creation=False):
        self.guard_route()
        expected_url = self.form_url if creation else self.frame_url
        if (self.frame.is_detached() or self.frame.url != expected_url
                or not self.frame_element.evaluate(_FRAME_BINDING, self.frame_url)):
            raise KkpRefused('frame_changed')

    def _open_button_parts(self):
        by_id = self.frame.locator('button[id="createWorkingPaper"]')
        by_name = self.frame.get_by_role('button', name=_OPEN_BUTTON_NAME, exact=True, include_hidden=True)
        # The inspected list action is a native non-submit button. Require
        # its exact caption beside the visible working-paper grid if Coretax
        # supplies a different automation ID or accessible name.
        body = self.frame.locator('body').filter(has=self.table.filter(visible=True))
        by_caption = body.locator('button[type="button"]:not(form button, [form], [formaction])').filter(
            has_text=_OPEN_BUTTON_TEXT, visible=True)
        return by_id, by_name, by_caption

    def _open_button(self):
        by_id, by_name, by_caption = self._open_button_parts()
        return by_id.and_(by_name).or_(by_caption)

    def _wait_open_button(self, seconds):
        by_id, by_name, by_caption = self._open_button_parts()
        button = by_id.and_(by_name).or_(by_caption)
        ready = button.and_(self.frame.locator('button:enabled:not([aria-disabled="true"]):visible'))
        deadline = time.monotonic() + seconds
        while True:
            self.guard()
            matches = button.count()
            if matches > 1:
                raise KkpRefused('open_button_ambiguous')
            if matches == 1 and ready.count() == 1:
                return
            if time.monotonic() >= deadline:
                if matches:
                    raise KkpRefused('open_button_unavailable')
                if by_id.count() or by_name.count():
                    raise KkpRefused('open_button_signature')
                if self.table.filter(visible=True).count() != 1:
                    raise KkpRefused('open_button_grid_missing')
                raise KkpRefused('open_button_missing')
            self.page.wait_for_timeout(150)

    def open_form(self):
        self.guard()
        if self.table.filter(visible=True).count() != 1:
            raise KkpRefused('grid')
        button = self._open_button()
        try:
            button.click(trial=True, timeout=15000)
        except BrowserTimeout as error:
            self.guard()
            raise KkpRefused('open_button_unavailable') from error
        self.guard()
        try:
            button.click(timeout=5000)
        except BrowserTimeout as error:
            self.check_cancel()
            raise KkpRefused('open_button_click_timeout') from error
        self.form.wait_for(state='visible', timeout=5000)
        # Coretax navigates inside the original iframe. Its host src remains
        # the list URL even while the child document is on the creation route.
        # The form can render before Coretax supplies the taxpayer values.
        deadline = time.monotonic() + _IDENTITY_READY_SECONDS
        while time.monotonic() < deadline:
            self.guard(creation=True)
            identity = self.form.evaluate(_READ_IDENTITY, timeout=5000)
            if identity is not None:
                if self.identity is not None and identity != self.identity:
                    raise KkpRefused('taxpayer')
                self.identity = identity
                return
            self.page.wait_for_timeout(100)
        raise KkpRefused('taxpayer')

    def cancel_form(self):
        self.guard(creation=True)
        cancel = self.form.get_by_role('button', name='Batal', exact=True)
        if not cancel.evaluate("button => button.tagName === 'BUTTON' && !button.form", timeout=5000):
            raise KkpRefused('cancel')
        self.check_cancel()
        cancel.click(timeout=5000)
        self.form.wait_for(state='hidden', timeout=5000)
        self._wait_open_button(5)

    def dropdown(self, field):
        return self.form.locator(f'p-dropdown#{field}')

    def _options(self, field, query=None):
        self.guard(creation=True)
        control = self.dropdown(field)
        panel = control.locator(_VISIBLE_DROPDOWN_PANEL)
        if not panel.is_visible():
            self.check_cancel()
            control.locator('.p-dropdown-trigger').click(timeout=5000)
        panel.wait_for(state='visible', timeout=5000)
        if query is not None:
            search = panel.locator('input.p-dropdown-filter:visible')
            if search.count():
                self.check_cancel()
                search.fill(query, timeout=5000)
        return panel.locator('li[role="option"]:visible')

    def _wait_dropdown_closed(self, control):
        # Coretax can keep two visible panels under the same control during
        # its exit animation. Closing is a zero-match condition.
        panels = control.locator(_VISIBLE_DROPDOWN_PANEL)
        deadline = time.monotonic() + 5
        while True:
            self.guard(creation=True)
            if panels.count() == 0:
                return
            if time.monotonic() >= deadline:
                raise KkpRefused('dropdown_close')
            self.page.wait_for_timeout(100)

    def _close_dropdown(self, field):
        self.guard(creation=True)
        control = self.dropdown(field)
        control.locator('.p-dropdown-trigger').click(timeout=5000)
        self._wait_dropdown_closed(control)

    def catalog(self, field):
        options = self._options(field)
        options.first.wait_for(state='visible', timeout=5000)
        values = [text.strip() for text in options.all_inner_texts()]
        self._close_dropdown(field)
        if (not 1 <= len(values) <= MAX_CATALOG_OPTIONS or len(set(values)) != len(values)
                or not all(valid_catalog_label(value) for value in values)):
            raise KkpRefused('catalog')
        return values

    def select_period(self, period):
        captions = {period, period.replace('Mei', 'Mai')}
        span, year = period.rsplit(' ', 1)
        if not any(character.isdigit() for character in span):
            captions.update((f'{year} {span}', f'{year} {span.replace("Mei", "Mai")}'))
        # The period list is bounded in its initial view. Match the observed label
        # exactly, with an alternate year-first spelling for single months.
        options = self._options('TaxPeriod', period[-4:])
        options.first.wait_for(state='visible', timeout=5000)
        matches = [text.strip() for text in options.all_inner_texts() if text.strip() in captions]
        if len(matches) != 1:
            raise KkpRefused('period_option')
        self.select('TaxPeriod', matches[0])
        return matches[0]

    def _visible_option_labels(self, options, visible_options):
        if visible_options is None:
            return
        self.guard(creation=True)
        try:
            visible_options[:] = options.evaluate_all(
                "items => items.slice(0, 20).map(item => item.innerText.trim())")
        except BrowserError:
            # Diagnostics only: an unreadable option list leaves the logged
            # labels empty and must not change the guarded selection below.
            pass

    def _select_rendered_option(self, options, field, caption, seconds):
        expected = {'caption': caption, 'field': field, 'caseUrl': self.url, 'formUrl': self.form_url,
                    'frameUrl': self.frame_url, 'normalize': field == 'TaxReturnType' and caption == TAXES['pph21']}
        deadline = time.monotonic() + seconds
        waiting_for_action = False
        while True:
            self.guard(creation=True)
            state = options.evaluate_all(r"""(items, expected) => {
                const host = window.frameElement;
                if (!host?.isConnected || host.src !== expected.frameUrl
                    || location.href !== expected.formUrl || parent.location.href !== expected.caseUrl)
                    return 'unbound';
                const matches = items.filter(item => {
                    const text = item.innerText.trim();
                    return (expected.normalize ? text.replace(/\s+/g, ' ') : text) === expected.caption;
                });
                if (matches.length !== 1) return matches.length ? 'ambiguous' : 'missing';
                const [option] = matches;
                const panel = option.closest('.p-dropdown-panel');
                const dropdown = panel?.closest('p-dropdown');
                if (dropdown?.id !== expected.field || !dropdown.closest('cswp-wp-creation')
                    || !option.isConnected) return 'unbound';
                if (option.closest('[disabled], [aria-disabled="true"]')) return 'unavailable';
                option.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
                const box = option.getBoundingClientRect();
                const x = box.left + box.width / 2;
                const y = box.top + box.height / 2;
                const frameBox = host.getBoundingClientRect();
                if (!option.contains(document.elementFromPoint(x, y))
                    || host.ownerDocument.elementFromPoint(
                        frameBox.left + host.clientLeft + x, frameBox.top + host.clientTop + y) !== host)
                    return 'unavailable';
                // Resolve and select the option in the same renderer task.
                // This path can only select an option in the reviewed dropdown.
                option.click();
                return 'selected';
            }""", expected)
            if state == 'selected':
                return True
            if state == 'unbound':
                raise KkpRefused('frame_changed')
            if state == 'ambiguous':
                raise KkpRefused('dropdown_option_ambiguous')
            if state == 'unavailable' and not waiting_for_action:
                waiting_for_action = True
                deadline = time.monotonic() + 5
            if time.monotonic() >= deadline:
                if state == 'unavailable':
                    raise KkpRefused('dropdown_option_click_timeout')
                return False
            self.page.wait_for_timeout(100)

    def _click_rendered_dropdown_option(self, options, field, caption, visible_options):
        self._visible_option_labels(options, visible_options)
        if self._select_rendered_option(options, field, caption, 1.5):
            return
        # The suffix remains searchable when the option's source text contains extra spaces.
        query = 'PPh Pasal 21/26' if field == 'TaxReturnType' and caption == TAXES['pph21'] else caption
        seconds = 5
        if field == 'TaxObjectType':
            # The object list depends on the committed worksheet and can arrive
            # after this panel opened. Reopen it once so it renders the current
            # list, then filter. This remains a read-only selection retry.
            control = self.dropdown(field)
            if control.locator(_VISIBLE_DROPDOWN_PANEL).count():
                self._close_dropdown(field)
            self._visible_option_labels(self._options(field), visible_options)
            seconds = _DEPENDENT_OPTION_SECONDS
        if not self._select_rendered_option(self._options(field, query), field, caption, seconds):
            raise KkpRefused('dropdown_option_missing')

    def _click_dropdown_option(self, field, caption, visible_options):
        options = self._options(field)
        if field in _RENDERED_FIELDS:
            self._click_rendered_dropdown_option(options, field, caption, visible_options)
            return
        expected = options.and_(self.frame.get_by_role('option', name=caption, exact=True))
        use_filter = False
        try:
            # The panel can open before its dependent option list renders.
            expected.first.wait_for(state='visible', timeout=1500)
        except BrowserTimeout:
            use_filter = True
        self._visible_option_labels(options, visible_options)
        if use_filter:
            self._options(field, caption)
        self.guard(creation=True)
        try:
            expected.click(timeout=5000)
        except BrowserTimeout as error:
            self.guard(creation=True)
            reason = 'dropdown_option_missing' if expected.count() == 0 else 'dropdown_option_click_timeout'
            raise KkpRefused(reason) from error

    @staticmethod
    def _dropdown_label_matches(field, observed, caption):
        if field == 'TaxReturnType' and caption == TAXES['pph21']:
            return ' '.join(observed.split()) == caption
        return observed == caption

    def _settled_dropdown_label(self, control, field, caption):
        self._wait_dropdown_closed(control)
        label = control.locator('.p-dropdown-label')
        deadline = time.monotonic() + 5
        while True:
            self.guard(creation=True)
            observed = label.inner_text(timeout=5000).strip()
            if self._dropdown_label_matches(field, observed, caption) or time.monotonic() >= deadline:
                return observed
            self.page.wait_for_timeout(100)

    def select(self, field, caption, *, retry_unchanged=False):
        control = self.dropdown(field)
        visible_options = [] if field in _RENDERED_FIELDS else None
        observed = None
        original = None
        if retry_unchanged:
            self.guard(creation=True)
            original = control.locator('.p-dropdown-label').inner_text(timeout=5000).strip()
        try:
            self._click_dropdown_option(field, caption, visible_options)
            observed = self._settled_dropdown_label(control, field, caption)
            if retry_unchanged and observed == original and not self._dropdown_label_matches(field, observed, caption):
                # The control closed while retaining its original selection.
                self._click_dropdown_option(field, caption, visible_options)
                observed = self._settled_dropdown_label(control, field, caption)
            if not self._dropdown_label_matches(field, observed, caption):
                raise KkpRefused('selected_label')
        finally:
            if visible_options is not None:
                diagnostics.record('kkp.dropdown', operation='kkp', kkp_dropdown=field,
                                   kkp_requested_label=caption, kkp_visible_options=visible_options,
                                   kkp_displayed_label=observed)

    def _grid_page(self, expected_first=None, *, budget=None):
        deadline = time.monotonic() + (_GRID_READY_SECONDS if budget is None else budget)
        previous = None
        grid_state = 'loading'
        grid_counts = {}
        read_timeouts = 0
        while time.monotonic() < deadline:
            self.guard()
            remaining = max(1, int((deadline - time.monotonic()) * 1000))
            try:
                snapshot = self.table.evaluate(_GRID, timeout=min(5000, remaining))
            except BrowserTimeout:
                self.guard()
                previous = None
                read_timeouts += 1
                grid_state = 'read_timeout'
                self.page.wait_for_timeout(150)
                continue
            if snapshot:
                position = re.fullmatch(r'Menampilkan ([0-9]+) sampai ([0-9]+) dari ([0-9]+) entri',
                                        snapshot['position'])
                if (snapshot['headers'] != _HEADERS or snapshot['filters'] != _DEFAULT_FILTERS
                        or snapshot['filtered'] or position is None):
                    raise KkpRefused('grid')
                first, last, total = (int(value) for value in position.groups())
                rows = snapshot['rows']
                grid_counts = {'kkp_grid_first': first, 'kkp_grid_last': last,
                               'kkp_grid_total': total, 'kkp_grid_rows': len(rows)}
                if expected_first is None or first == expected_first or (expected_first == 1 and total == 0):
                    settled = snapshot == previous
                    previous = snapshot
                    if total == 0:
                        empty_body = not rows or [row['cells'] for row in rows] == [
                            ['Tidak ada data untuk ditampilkan.']]
                        grid_state = 'unsettled' if empty_body else 'body_count'
                        if first != 0 or last != 0:
                            grid_state = 'page_bounds'
                        elif settled and empty_body:
                            return 0, 0, 0, []
                    elif not 1 <= first <= last <= total <= MAX_GRID_ROWS:
                        grid_state = 'page_bounds'
                    elif len(rows) != last - first + 1:
                        grid_state = 'body_count'
                    elif not all(len(row['cells']) == len(_HEADERS) for row in rows):
                        grid_state = 'body_shape'
                    elif settled:
                        return first, last, total, [GridRow(row['identifier'], tuple(row['cells']))
                                                    for row in rows]
                    else:
                        grid_state = 'unsettled'
                else:
                    previous = None
                    grid_state = 'page_position'
            else:
                previous = None
                grid_state = 'loading'
            self.page.wait_for_timeout(200)
        if budget is None:
            diagnostics.record('kkp.grid_readiness', level='WARNING', operation='kkp',
                               kkp_grid_state=grid_state, kkp_grid_expected_first=expected_first,
                               kkp_grid_read_timeouts=read_timeouts, **grid_counts)
        raise KkpRefused('grid_incomplete')

    def snapshot(self):
        started = time.monotonic()
        rows, pages = self._scan_grid()
        scan_path = 'single_page'
        if len(pages) > 1:
            if self._paginator_at_edge(first=False):
                repeated = self._scan_grid_backward(pages, rows.total())
                scan_path = 'forward_reverse'
            else:
                repeated, repeated_pages = self._scan_grid(restart=True)
                if repeated_pages != pages:
                    raise KkpRefused('grid_changed')
                scan_path = 'forward_twice'
            if repeated != rows:
                raise KkpRefused('grid_changed')
        diagnostics.record('kkp.grid_timing', operation='kkp', duration_ms=(time.monotonic() - started) * 1000,
                           kkp_grid_pages=len(pages), count=rows.total(), kkp_grid_scan_path=scan_path)
        return rows

    def _scan_grid(self, *, restart=False):
        self.guard()
        try:
            self.table.wait_for(state='visible', timeout=5000)
        except BrowserTimeout as error:
            # A list that is not visible yet is an incomplete read-only sample,
            # not an unclassified failure. Callers decide whether to reload.
            self.guard()
            diagnostics.record('kkp.grid_readiness', level='WARNING', operation='kkp',
                               kkp_grid_state='table_hidden')
            raise KkpRefused('grid_incomplete') from error
        if restart:
            first_control = self.table.locator('button.p-paginator-first:visible')
            restart = first_control.count() == 1 and first_control.is_enabled()
        if restart:
            self._paginate('first')
        first, last, total, page_rows = self._grid_page(1 if restart else None)
        if first > 1:
            self._paginate('first')
            first, last, total, page_rows = self._grid_page(1)
        original_total = total
        pages = [(first, last)]
        rows = Counter(page_rows)
        while last < original_total:
            first, last, total, page_rows = self._next_grid_page((first, last, total, page_rows))
            rows.update(page_rows)
            pages.append((first, last))
        if sum(rows.values()) != original_total:
            raise KkpRefused('grid_incomplete')
        return rows, pages

    def _next_grid_page(self, current):
        first, last, total, _ = current
        expected_first = last + 1
        diagnostic = {'operation': 'kkp', 'kkp_grid_first': first, 'kkp_grid_last': last,
                      'kkp_grid_total': total, 'kkp_grid_expected_first': expected_first}

        def checked(page):
            if page[2] != total:
                raise KkpRefused('grid_changed')
            return page

        try:
            self._click_next(first, last, total)
        except BrowserTimeout:
            self.guard()
            # The click could have reached Coretax even when Playwright timed out.
            try:
                advanced = checked(self._grid_page(expected_first, budget=_NEXT_SETTLE_SECONDS))
            except KkpRefused as error:
                if error.reason != 'grid_incomplete':
                    raise
            else:
                diagnostics.record('kkp.pagination_recovery', kkp_pagination_recovery='already_advanced',
                                   **diagnostic)
                return advanced
            try:
                observed = checked(self._grid_page(budget=_NEXT_SETTLE_SECONDS))
            except KkpRefused as error:
                if error.reason != 'grid_incomplete':
                    raise
                raise KkpRefused('grid_next_unsettled') from error
            if observed[0] == expected_first:
                diagnostics.record('kkp.pagination_recovery', kkp_pagination_recovery='already_advanced',
                                   **diagnostic)
                return observed
            if observed[:3] == current[:3] and observed != current:
                raise KkpRefused('grid_changed')
            if observed != current:
                raise KkpRefused('grid_next_unsettled')
            diagnostics.record('kkp.pagination_recovery', kkp_pagination_recovery='retry_next', **diagnostic)
            try:
                self._click_next(first, last, total)
            except BrowserTimeout:
                self.guard()
                # Still read the target below. A second timeout never permits a third click.
        try:
            return checked(self._grid_page(expected_first))
        except KkpRefused as error:
            if error.reason != 'grid_incomplete':
                raise
            raise KkpRefused('grid_next_unsettled') from error

    def _click_next(self, first, last, total):
        self.guard()
        caption = f'Menampilkan {first} sampai {last} dari {total} entri'
        caption_pattern = r'\s+'.join(re.escape(word) for word in caption.split())
        position = self.frame.locator('.p-paginator-current:visible').filter(
            has_text=re.compile(rf'^\s*{caption_pattern}\s*$'))
        control = self.table.filter(has=position).locator('button.p-paginator-next:visible')
        if control.count() > 1:
            raise KkpRefused('grid')
        # Locator actionability requires an attached, visible, enabled Next.
        # The source position remains part of the locator if it re-resolves.
        control.click(timeout=5000)

    def snapshot_with_reload(self, recovery):
        """Read the list, reloading the same case/component once if incomplete.

        Only call this while the list route is shown. The reload is read-only:
        it never repeats a click on Buat Kertas Kerja or Membuat.
        """
        try:
            return self.snapshot()
        except KkpRefused as error:
            if error.reason not in _GRID_RELOAD_REASONS:
                raise
            self.guard()
            diagnostics.record('kkp.pagination_recovery', operation='kkp',
                               kkp_pagination_recovery=recovery)
            self._load_case(self.frame_url)
            return self.snapshot()

    def verifier_snapshot(self):
        return self.snapshot_with_reload('verifier_reload')

    def _paginator_at_edge(self, *, first):
        self.guard()
        previous = self.table.locator('button.p-paginator-prev:visible')
        following = self.table.locator('button.p-paginator-next:visible')
        return (previous.count() == following.count() == 1
                and previous.is_enabled() == (not first) and following.is_enabled() == first)

    def _scan_grid_backward(self, pages, total):
        # Re-read even the current last page. Its previous samples belong
        # to the forward scan, so they cannot also prove the reverse scan.
        rows = Counter()
        for index, (first, last) in enumerate(reversed(pages)):
            if index:
                self._paginate('prev')
            actual_first, actual_last, actual_total, page_rows = self._grid_page(first)
            if (actual_first, actual_last, actual_total) != (first, last, total):
                raise KkpRefused('grid_changed')
            rows.update(page_rows)
        if not self._paginator_at_edge(first=True) or rows.total() != total:
            raise KkpRefused('grid_changed')
        return rows

    def _paginate(self, direction):
        self.guard()
        self.table.locator(f'button.p-paginator-{direction}').click(timeout=5000)

    def read_catalog(self, job):
        if not job.catalog_refresh:
            raise KkpRefused('input')
        entries = {}
        for tax_kind, periods in groupby(job.periods(), key=lambda item: item[0]):
            self.open_form()
            self.select('TaxReturnType', TAXES[tax_kind], retry_unchanged=True)
            _, first = next(periods)
            self.select_period(first)
            worksheets = {}
            for worksheet in self.catalog('WorkingPaperType'):
                self.select('WorkingPaperType', worksheet, retry_unchanged=True)
                worksheets[worksheet] = self.catalog('TaxObjectType')
            self.cancel_form()
            entries[tax_kind] = worksheets
        return entries

    def _select_saved_option(self, field, caption):
        try:
            self.select(field, caption, retry_unchanged=field == 'WorkingPaperType')
        except KkpRefused as error:
            if error.reason != 'dropdown_option_missing':
                raise
            raise KkpRefused('catalog_stale') from error

    def prepare(self, job, choose):
        rows = []
        choices = {choice.tax_kind: choice for choice in job.choices}
        for tax_kind, periods in groupby(job.periods(), key=lambda item: item[0]):
            tax = TAXES[tax_kind]
            captions = [period for _, period in periods]
            if tax_kind in choices:
                choice = choices[tax_kind]
                worksheet, objects = choice.worksheet, choice.tax_objects
            else:
                self.open_form()
                self.select('TaxReturnType', tax, retry_unchanged=True)
                self.select_period(captions[0])
                worksheet = choose('worksheet', tax, self.catalog('WorkingPaperType'))
                self.select('WorkingPaperType', worksheet)
                options = self.catalog('TaxObjectType')
                if tax_kind in MULTI_OBJECT_TAXES:
                    objects = choose('tax_objects', tax, options)
                else:
                    objects = (choose('tax_object', tax, options),)
                self.cancel_form()
            rows.extend(KkpRow(tax, period, worksheet, obj) for period in captions for obj in objects)
        return rows

    def _open_filled_form(self, row):
        self.open_form()
        self.select('TaxReturnType', row.tax, retry_unchanged=True)
        period = self.select_period(row.period)
        self._select_saved_option('WorkingPaperType', row.worksheet)
        self._select_saved_option('TaxObjectType', row.tax_object)
        self.select('WorkingPaperOwner', OWNER, retry_unchanged=True)
        self._audit_selected_at = time.monotonic()
        return replace(row, period=period)

    def stage_preview(self, pending):
        if pending is not None:
            self._prepared_row = (pending, self._open_filled_form(pending))
        elif self.identity is None:
            self.open_form()
            self.cancel_form()

    def refresh_preview_inventory(self):
        # Discard the prepared form and rebind the exact same document. The
        # previously verified taxpayer identity still governs the next form.
        if self._prepared_row is not None:
            self.cancel_form()
            self._prepared_row = None
        self._load_case(self.frame_url)
        return self.snapshot()

    def execution_snapshot(self, read_latest):
        if self._prepared_row is None:
            return self.snapshot()
        # The primary tab holds the already-filled first form.
        self.guard(creation=True)
        return read_latest()

    def create(self, row, baseline, read_latest):
        if self._prepared_row is None:
            filled = self._open_filled_form(row)
        else:
            pending, filled = self._prepared_row
            if pending != row:
                raise KkpRefused('form_changed')
            self._prepared_row = None
        self.form.locator('button[id="createWorkingPaper"]').and_(
            self.form.get_by_role('button', name='Membuat', exact=True)
        ).scroll_into_view_if_needed(timeout=5000)
        # Refresh the same case/component in a separate owned, read-only tab
        # while the original tab still holds the prepared form.
        with diagnostics.measure('kkp_pre_dispatch_inventory', operation='kkp'):
            require_inventory(baseline, read_latest(), 'before_create')
        self.guard(creation=True)
        self.check_cancel()
        # This is the only write. An exception can mean Coretax received the
        # action. There is no retry, submit-key or endpoint fallback.
        previously_dispatched = self.dispatch_attempted
        self.dispatch_attempted = True
        call_started = time.monotonic()
        wall_start = time.time()
        clicked = self.form.evaluate("""(owner, expected) => {
            const host = window.frameElement;
            if (location.href !== expected.formUrl || parent.location.href !== expected.caseUrl
                || !host || !host.isConnected || host.src !== expected.frame
                || host.getAttribute('componentrecordid') !== new URL(expected.frame).searchParams.get('componentId'))
                return false;
            const buttons = owner.querySelectorAll('button[id="createWorkingPaper"]');
            const button = buttons[0];
            const names = owner.querySelectorAll('input#TaxPayerName');
            const tins = owner.querySelectorAll('input#TaxPayerTIN');
            const [name] = names, [tin] = tins;
            const comments = owner.querySelector('textarea#Comments');
            if (!owner.isConnected || buttons.length !== 1
                || !button.checkVisibility({opacityProperty: true, visibilityProperty: true}))
                return false;
            const rect = button.getBoundingClientRect();
            const frameRect = host.getBoundingClientRect();
            const x = rect.left + rect.width / 2;
            const y = rect.top + rect.height / 2;
            const hit = document.elementFromPoint(x, y);
            const parentHit = host.ownerDocument.elementFromPoint(
                frameRect.left + host.clientLeft + x, frameRect.top + host.clientTop + y);
            const ready = button.contains(hit) && parentHit === host && button.isConnected
                && button.type === 'submit' && !button.form && !button.disabled
                && button.getAttribute('aria-disabled') !== 'true' && button.getClientRects().length === 1
                && !button.hasAttribute('formaction')
                && button.innerText.trim() === 'Membuat'
                && names.length === 1 && tins.length === 1 && name.disabled && tin.disabled
                && name.value === expected.identity[0]
                && tin.value === expected.identity[1] && comments?.value === ''
                && expected.fields.every((id, i) => {
                    const labels = owner.querySelectorAll('p-dropdown#' + id + ' .p-dropdown-label');
                    if (labels.length !== 1) return false;
                    const shown = labels[0].innerText.trim();
                    return (id === 'TaxReturnType' && expected.pph21 ? shown.replace(/\\s+/g, ' ') : shown)
                        === expected.labels[i];
                });
            if (!ready) return false;
            // Verify the final values and dispatch in one renderer task.
            const clickedAt = Date.now();
            button.click();
            return clickedAt;
        }""", {'identity': self.identity, 'labels': (*filled.key[1:], OWNER), 'fields': _FIELDS,
               'pph21': filled.tax == TAXES['pph21'],
               'frame': self.frame_url, 'formUrl': self.form_url, 'caseUrl': self.url}, timeout=5000)
        if not clicked:
            self.dispatch_attempted = previously_dispatched
            raise KkpRefused('form_changed')
        # Translate the renderer's timestamp on this host to the monotonic
        # interval of its call. A wall-clock adjustment cannot escape it.
        call_finished = time.monotonic()
        click_offset = clicked / 1000 - wall_start
        self._clicked_at = min(call_finished, max(call_started, call_started + click_offset))
        if self._audit_selected_at is not None:
            diagnostics.record('kkp.row_timing', operation='kkp', kkp_row_timing_step='audit_to_click',
                               duration_ms=(self._clicked_at - self._audit_selected_at) * 1000)
        with diagnostics.measure('kkp_post_dispatch_inventory', operation='kkp'):
            return self._observe_created_result(baseline, read_latest)

    def record_verified_dispatch(self):
        if self._clicked_at is not None:
            diagnostics.record('kkp.row_timing', operation='kkp', kkp_row_timing_step='click_to_verified',
                               duration_ms=(time.monotonic() - self._clicked_at) * 1000)
            self._clicked_at = None

    def _observe_created_result(self, baseline, read_latest):
        self._open_button().wait_for(state='visible', timeout=15000)
        self.guard()
        if self.form.is_visible():
            raise KkpRefused('result')
        deadline = time.monotonic() + _RESULT_SECONDS
        refreshed = False
        transient_since = None
        transient_recorded = False

        def refresh():
            nonlocal refreshed
            self.guard()
            # The form already closed. Rebuild the list document once,
            # leaving the click and both full-inventory checks intact.
            refreshed = True
            diagnostics.record('kkp.result_read_refresh', level='WARNING', operation='kkp')
            self._load_case(self.frame_url)

        while time.monotonic() < deadline:
            try:
                observed = self.snapshot()
            except KkpRefused as error:
                if refreshed or error.reason not in _GRID_RELOAD_REASONS:
                    raise
                refresh()
                observed = self.snapshot()
            if observed != baseline:
                if observed >= baseline:
                    # Every earlier row is still present. Only now compare with
                    # the read-only tab; verify_created still requires one new row.
                    require_inventory(observed, read_latest(), 'result_verification', reason='result')
                    return observed
                # Coretax can briefly render an empty or partial list while it
                # reloads after the form closes. Missing rows are not a result:
                # keep reading within the same deadline, then reload once.
                now = time.monotonic()
                if transient_since is None:
                    transient_since = now
                    if not transient_recorded:
                        transient_recorded = True
                        record_inventory_difference(baseline, observed, 'result_transient')
                elif not refreshed and now - transient_since >= _RESULT_TRANSIENT_SECONDS:
                    refresh()
                    transient_since = None
                    continue
            else:
                transient_since = None
            self.page.wait_for_timeout(200)
        raise KkpRefused('result')


def run_confirmed_batch(portal, job, request, check_cancel, on_verified, read_latest):
    if job.catalog_refresh:
        raise KkpRefused('input')

    def choose(field, tax, values):
        if len(values) == 1:
            return values if field == 'tax_objects' else values[0]
        packet = {'step': field, 'tax': tax, 'options': values}
        reply = request(packet)
        if field == 'tax_objects':
            return select_tax_objects(packet, reply)
        if set(reply) != {'option'} or reply['option'] not in values:
            raise KkpRefused('selection')
        return reply['option']

    def present(baseline):
        preview = preview_batch(rows, baseline)
        pending = next((row for row, item in zip(rows, preview, strict=True) if not item['exists']), None)
        check_cancel()
        portal.stage_preview(pending)
        tin = re.sub(r'[^0-9]', '', portal.identity[1])
        if len(tin) < 4:
            raise KkpRefused('taxpayer')
        packet = {'step': 'confirm', 'rows': preview, 'tin_suffix': tin[-4:],
                  'process': BUSINESS_PROCESS}
        fingerprint = preview_digest(packet)
        with diagnostics.measure('kkp_confirmation', operation='kkp'):
            reply = request(packet)
        if set(reply) != {'confirm', 'digest'} or reply['digest'] != fingerprint:
            raise KkpRefused('consent')
        return pending, reply['confirm']

    advanced = False

    def verified(count):
        nonlocal advanced
        advanced = True
        portal.record_verified_dispatch()
        on_verified(count, len(rows))

    def run(baseline, confirmed):
        execute_batch(rows, baseline, confirmed, lambda: portal.execution_snapshot(read_latest),
                      lambda row, previous: portal.create(row, previous, read_latest), check_cancel, verified)

    # Both reads precede any form, consent and Membuat dispatch. An incomplete
    # list may reload the same case once; a confirmed change still blocks.
    original = portal.snapshot_with_reload('primary_reload')
    rows = portal.prepare(job, choose)
    baseline = portal.snapshot_with_reload('primary_reload')
    if baseline != original:
        record_inventory_difference(original, baseline, 'before_preview')
        require_inventory(baseline, portal.snapshot(), 'preview_refresh')
    observed = read_latest()
    if observed != baseline:
        record_inventory_difference(baseline, observed, 'preview_verification')
        baseline = portal.refresh_preview_inventory()
        require_inventory(baseline, read_latest(), 'preview_refresh')
    pending, confirmed = present(baseline)
    try:
        run(baseline, confirmed)
    except KkpRefused as error:
        # Only the first comparison can recover. It runs before any create
        # call or any completed row, so no dispatch can have taken place.
        if (advanced or pending is None or error.reason != 'inventory_changed'
                or error.inventory_stage != 'verification'):
            raise
        check_cancel()
        refreshed = portal.refresh_preview_inventory()
        require_inventory(refreshed, read_latest(), 'verification_refresh')
        _, confirmed = present(refreshed)
        run(refreshed, confirmed)
