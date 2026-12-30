"""Bind the authenticated case page and its Audit Program form iframe.

The owned browser loads the exact operator-provided case-routing page, binds
the one reviewed ``form-render`` iframe for ``FC I.02.1_FORM002``, then waits
for the form's Simpan control. All Audit Program reads and writes run through
``audit_program_api`` inside that iframe.
"""
import re
import time

from . import diagnostics
from .audit_program_api import AuditProgramRefused, AuditProgramWriteNotSent
from .interaction import AUDIT_PROGRAM_CASE_PATH as CASE_PATH
from .kkp_plan import GUID, ORIGIN

FORM_RENDER_PATH = '/case-components/id-ID/form-render/'
_CASE_ROUTE = re.compile(re.escape(ORIGIN + CASE_PATH) + '(' + GUID + ')')
_FRAME_ROUTE = re.compile(re.escape(ORIGIN + FORM_RENDER_PATH) + '(' + GUID + ')'
                          + r'\?subProcessId=' + GUID + r'&componentId=' + GUID
                          + r'&_pageVersion=[0-9]+')
_SAVE_BUTTON_TEXT = re.compile(r'^\s*Simpan\s*$')
_FRAME_READY_SECONDS = 45
_FRAME_BINDING = """(frame, expected) => {
    const url = new URL(expected);
    const hosts = [...frame.ownerDocument.querySelectorAll(
        'iframe.connector-iframe[componentrecordid]'
    )].filter(host => {
        const target = new URL(host.src);
        return target.origin === url.origin && target.pathname === url.pathname;
    });
    return frame.isConnected && hosts.length === 1 && hosts[0] === frame
        && frame.src === expected
        && frame.getAttribute('componentrecordid') === url.searchParams.get('componentId');
}"""


def case_id_from_url(url):
    match = _CASE_ROUTE.fullmatch(url) if isinstance(url, str) else None
    if match is None:
        raise AuditProgramRefused('case')
    return match[1]


class AuditProgramPage:
    """The exact case page and form-render iframe that host Audit Program calls."""

    def __init__(self, page, url, check_cancel):
        self.page = page
        self.url = url
        self.check_cancel = check_cancel
        self.case_id = case_id_from_url(url)
        self._routing = None
        self._load_case()

    @staticmethod
    def _record_load_step(step, started):
        diagnostics.record('audit_program.load_timing', operation='audit_program',
                           audit_program_load_step=step,
                           duration_ms=(time.monotonic() - started) * 1000)
        return time.monotonic()

    def _load_case(self):
        page, url = self.page, self.url
        self.check_cancel()
        started = time.monotonic()
        page.goto(url, wait_until='domcontentloaded', timeout=30000)
        started = self._record_load_step('navigation', started)
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            self.guard_route()
            frames = []
            for frame in page.frames:
                match = _FRAME_ROUTE.fullmatch(frame.url)
                if frame.parent_frame == page.main_frame and match:
                    if match[1].lower() != self.case_id.lower():
                        raise AuditProgramRefused('case_binding')
                    frames.append(frame)
            if len(frames) > 1:
                raise AuditProgramRefused('frame')
            if frames:
                self.frame = frames[0]
                self.frame_url = self.frame.url
                self.frame_element = self.frame.frame_element()
                started = self._record_load_step('frame', started)
                self._wait_save_button(_FRAME_READY_SECONDS)
                started = self._record_load_step('view', started)
                self.frame.wait_for_load_state('networkidle', timeout=15000)
                self._record_load_step('routing', started)
                self.guard()
                return
            page.wait_for_timeout(150)
        raise AuditProgramRefused('frame')

    def frame_ids(self):
        return (sub_process_id_from_frame(self.frame_url), component_id_from_frame(self.frame_url))

    def require_routing(self, sub_process_id, component_id):
        if not isinstance(sub_process_id, str) or not isinstance(component_id, str):
            raise AuditProgramRefused('identifier')
        frame_sub, frame_component = self.frame_ids()
        if (frame_sub.lower() != sub_process_id.lower()
                or frame_component.lower() != component_id.lower()):
            raise AuditProgramRefused('frame_binding')
        self._routing = (sub_process_id.lower(), component_id.lower())

    def _guard_routing(self):
        if self._routing is None:
            return
        frame_sub, frame_component = self.frame_ids()
        if frame_sub.lower() != self._routing[0] or frame_component.lower() != self._routing[1]:
            raise AuditProgramRefused('frame_binding')

    def guard_route(self):
        self.check_cancel()
        if self.page.url != self.url:
            raise AuditProgramRefused('route_changed')

    def guard(self):
        self.guard_route()
        if self.frame.is_detached() or self.frame.url != self.frame_url:
            raise AuditProgramRefused('frame_changed')
        self._guard_routing()
        result = self.frame_element.evaluate(_FRAME_BINDING, self.frame_url)
        if result is not True:
            raise AuditProgramRefused('frame_changed')
        return {}

    def _read_local_guard(self):
        self.guard_route()
        if (self.frame.is_detached() or self.frame.url != self.frame_url
                or self.frame.parent_frame != self.page.main_frame):
            raise AuditProgramRefused('frame_changed')
        self._guard_routing()

    def evaluate_read(self, script, request):
        return self._evaluate_bound(script, request, write=False)

    def evaluate_write(self, script, request):
        return self._evaluate_bound(script, request, write=True)

    def _evaluate_bound(self, script, request, *, write):
        try:
            self._read_local_guard()
        except AuditProgramRefused as error:
            if write and error.reason in ('route_changed', 'frame_changed', 'frame_binding'):
                raise AuditProgramWriteNotSent(error.reason) from error
            raise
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
                    TextDecoder, FormData, File, atob} = child;
                const originalFetch = child.fetch.bind(child);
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
        before_refusal = (write and isinstance(result, dict) and set(result) == {'reason', 'stage'}
                          and result['stage'] == 'before' and result['reason'] in ('route_changed', 'frame_changed'))
        try:
            self._read_local_guard()
        except AuditProgramRefused as error:
            if before_refusal and error.reason in ('route_changed', 'frame_changed', 'frame_binding'):
                raise AuditProgramWriteNotSent(error.reason) from error
            raise
        if before_refusal:
            raise AuditProgramWriteNotSent(result['reason'])
        if not isinstance(result, dict) or set(result) != {'result'}:
            reason = result.get('reason') if isinstance(result, dict) else None
            raise AuditProgramRefused('route_changed' if reason == 'route_changed' else 'frame_changed')
        return result['result']

    def _save_button_parts(self):
        by_text = self.frame.locator('button[type="submit"]').filter(
            has_text=_SAVE_BUTTON_TEXT, visible=True)
        return by_text

    def _wait_save_button(self, seconds):
        button = self._save_button_parts()
        ready = button.and_(self.frame.locator('button:enabled:not([aria-disabled="true"]):visible'))
        deadline = time.monotonic() + seconds
        while True:
            self.guard()
            matches = button.count()
            if matches == 1 and ready.count() == 1:
                return
            if matches > 1 or time.monotonic() >= deadline:
                raise AuditProgramRefused('frame')
            self.page.wait_for_timeout(150)


def sub_process_id_from_frame(frame_url):
    match = _FRAME_ROUTE.fullmatch(frame_url or '')
    if match is None:
        raise AuditProgramRefused('frame')
    found = re.search(r'[?&]subProcessId=(' + GUID + ')', frame_url)
    if found is None:
        raise AuditProgramRefused('frame')
    return found.group(1)


def component_id_from_frame(frame_url):
    if _FRAME_ROUTE.fullmatch(frame_url or '') is None:
        raise AuditProgramRefused('frame')
    found = re.search(r'[?&]componentId=(' + GUID + ')', frame_url)
    if found is None:
        raise AuditProgramRefused('frame')
    return found.group(1)
