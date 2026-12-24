"""Bind the authenticated Coretax case and its working-paper iframe for the KKP API.

The owned browser loads the exact operator-provided case route, binds the one
reviewed closing-conference iframe of that case and component, then waits for
the create action or, in deletion mode, the owned overview grid. All KKP
reads and writes run through ``kkp_api`` inside that iframe.
"""
import re
import time

from . import diagnostics
from .kkp_plan import GUID, ORIGIN, WORKING_PAPER_PATH, KkpRefused, KkpWriteNotSent

_FRAME_ROUTE = re.compile(re.escape(ORIGIN + WORKING_PAPER_PATH) + '(' + GUID + ')'
                          + r'\?componentId=' + GUID)
_OPEN_BUTTON_NAME = 'Buat Kertas Kerja'
_OPEN_BUTTON_TEXT = re.compile(r'^\s*Buat\s+Kertas\s+Kerja\s*$')
OPEN_BUTTON_REFUSALS = frozenset({
    'open_button_ambiguous', 'open_button_grid_missing', 'open_button_missing',
    'open_button_signature', 'open_button_unavailable',
})
_OPEN_BUTTON_READY_SECONDS = 45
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


class _BoundEvaluationMixin:
    def _evaluate_bound(self, script, request, *, write):
        try:
            self._read_local_guard()
        except KkpRefused as error:
            if write and error.reason in ('route_changed', 'frame_changed'):
                raise KkpWriteNotSent(error.reason) from error
            raise
        # Keep the original ElementHandle, not a selector that could reacquire a
        # replacement. Capture the child document and compare it again after fetch.
        # The fixed shared script uses the child window's browser primitives;
        # no dynamic eval, injected script element, or session token transfer.
        combined = r"""async (frame, args) => {
            const binding = (__BINDING__);
            const parent = frame.ownerDocument.defaultView;
            const reason = () => {
                try {
                    if (!parent || parent.location.href !== args.caseUrl)
                        return 'route_changed';
                    if (!binding(frame, args.frameUrl) || !frame.contentWindow
                            || frame.contentWindow.location.href !== args.frameUrl)
                        return 'frame_changed';
                    return null;
                } catch { return 'frame_changed'; }
            };
            const before = reason();
            if (before) return {reason: before, stage: 'before'};
            const child = frame.contentWindow, originalDocument = child.document;
            let blockedBefore = null;
            let attempted = false;
            const result = await (async () => {
                const {location, sessionStorage, document, performance, AbortController,
                    URL, JSON, Date, Object, Array, Int32Array, Uint8Array, DataView,
                    TextDecoder} = child;
                const originalFetch = child.fetch.bind(child);
                // In the write pilot, check again at the actual fetch boundary.
                // The fixed request script has exactly one fetch; a second
                // attempted call is never dispatched, even if it is changed later.
                const fetch = args.write ? (...params) => {
                    if (attempted) throw new Error('duplicate dispatch');
                    blockedBefore = reason();
                    try {
                        if (!blockedBefore && (frame.contentWindow !== child
                                || child.document !== originalDocument))
                            blockedBefore = 'frame_changed';
                    } catch { blockedBefore = 'frame_changed'; }
                    if (blockedBefore) throw new Error('binding refused');
                    attempted = true;
                    return originalFetch(...params);
                } : originalFetch;
                const setTimeout = child.setTimeout.bind(child);
                const clearTimeout = child.clearTimeout.bind(child);
                const btoa = child.btoa.bind(child);
                return await (__REQUEST__)(args.request);
            })();
            if (blockedBefore && !attempted) return {reason: blockedBefore, stage: 'before'};
            const after = reason();
            if (after) return {reason: after, stage: 'after'};
            if (frame.contentWindow !== child || child.document !== originalDocument)
                return {reason: 'frame_changed', stage: 'after'};
            return {result};
        }"""
        combined = combined.replace('__BINDING__', _FRAME_BINDING).replace('__REQUEST__', script)
        result = self.frame_element.evaluate(combined, {
            'caseUrl': self.url, 'frameUrl': self.frame_url, 'request': request, 'write': write,
        })
        # Stop remains authoritative. Only an exact pre-dispatch refusal envelope
        # proves no write; exceptions or malformed results remain uncertain.
        before_refusal = (write and isinstance(result, dict) and set(result) == {'reason', 'stage'}
                          and result['stage'] == 'before' and result['reason'] in ('route_changed', 'frame_changed'))
        try:
            self._read_local_guard()
        except KkpRefused as error:
            if before_refusal and error.reason in ('route_changed', 'frame_changed'):
                raise KkpWriteNotSent(error.reason) from error
            raise
        if before_refusal:
            raise KkpWriteNotSent(result['reason'])
        if not isinstance(result, dict) or set(result) != {'result'}:
            reason = result.get('reason') if isinstance(result, dict) else None
            raise KkpRefused('route_changed' if reason == 'route_changed' else 'frame_changed')
        return result['result']


class WorkingPaperPage(_BoundEvaluationMixin):
    """The exact case page and working-paper iframe that host every KKP API call."""

    def __init__(self, page, url, check_cancel, *, deletion=False):
        self.page = page
        self.url = url
        self.check_cancel = check_cancel
        self._load_case(deletion)

    @staticmethod
    def _record_load_step(step, started):
        diagnostics.record('kkp.load_timing', operation='kkp', kkp_load_step=step,
                           duration_ms=(time.monotonic() - started) * 1000)
        return time.monotonic()

    def _load_case(self, deletion):
        page, url = self.page, self.url
        self.check_cancel()
        started = time.monotonic()
        page.goto(url, wait_until='domcontentloaded', timeout=30000)
        started = self._record_load_step('navigation', started)
        case_id = url.rsplit('/', 1)[-1]
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.guard_route()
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
                self.frame_element = self.frame.frame_element()
                self.table = self.frame.locator('p-table.ct-ovw-custom-table')
                started = self._record_load_step('frame', started)
                if deletion:
                    self._wait_delete_grid(_OPEN_BUTTON_READY_SECONDS)
                    started = self._record_load_step('delete_grid', started)
                else:
                    self._wait_open_button(_OPEN_BUTTON_READY_SECONDS)
                    started = self._record_load_step('open_button', started)
                self.frame.wait_for_load_state('networkidle', timeout=15000)
                self._record_load_step('network_idle', started)
                self.guard()
                return
            page.wait_for_timeout(150)
        raise KkpRefused('frame')

    def guard_route(self):
        self.check_cancel()
        if self.page.url != self.url:
            raise KkpRefused('route_changed')

    def guard(self):
        """Require the same case route and the same bound, connected list iframe."""
        started = time.perf_counter()
        self.guard_route()
        route_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        if self.frame.is_detached() or self.frame.url != self.frame_url:
            raise KkpRefused('frame_changed')
        frame_ms = (time.perf_counter() - started) * 1000
        started = time.perf_counter()
        result = self.frame_element.evaluate(
            '(frame, expected) => { const start = performance.now(); '
            f'const bound = ({_FRAME_BINDING})(frame, expected); '
            'return {bound, rendererMs: performance.now() - start}; }', self.frame_url)
        rpc_ms = (time.perf_counter() - started) * 1000
        if not isinstance(result, dict) or result.get('bound') is not True:
            raise KkpRefused('frame_changed')
        timings = {'kkp_guard_route_ms': route_ms, 'kkp_guard_frame_ms': frame_ms,
                   'kkp_guard_rpc_ms': rpc_ms}
        renderer_ms = result.get('rendererMs')
        if type(renderer_ms) in (int, float) and 0 <= renderer_ms <= 604_800_000:
            timings['kkp_guard_renderer_ms'] = renderer_ms
            timings['kkp_guard_residual_ms'] = max(0.0, rpc_ms - renderer_ms)
        return timings

    def _read_local_guard(self):
        self.guard_route()
        if (self.frame.is_detached() or self.frame.url != self.frame_url
                or self.frame.parent_frame != self.page.main_frame):
            raise KkpRefused('frame_changed')

    def evaluate_read(self, script, request):
        """One original-handle RPC, with child-realm read and binding checks on both sides."""
        return self._evaluate_bound(script, request, write=False)

    def evaluate_write(self, script, request):
        """Opt-in write transport; never retry or reacquire the bound handle."""
        return self._evaluate_bound(script, request, write=True)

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

    def _wait_delete_grid(self, seconds):
        grid = self.frame.locator('cswp-wp-overview p-table.ct-ovw-custom-table').filter(visible=True)
        deadline = time.monotonic() + seconds
        while True:
            self.guard()
            matches = grid.count()
            if matches == 1:
                return
            if matches > 1 or time.monotonic() >= deadline:
                raise KkpRefused('delete_grid_unavailable')
            self.page.wait_for_timeout(150)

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
