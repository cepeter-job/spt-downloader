"""Issue #143: synthetic, privacy-safe failure-stage evidence only.

These tests exercise existing fallback and PARTIAL gates; they do not perform
live Coretax calls, relax owned-source evidence or publish private data.
"""
import json
from types import SimpleNamespace

import pytest

from test_diagnostics import records
from test_mpn import scope_run
from test_mpn_capture_protocol import SyntheticUI


def _build_gate_page(observed, measurable=None):
    """Fake page: the build-hash call sees ``observed``, re-measurement sees
    ``measurable``. ``measurable=None`` models a page that cannot re-verify the
    pinned assets, so the gate must keep its fail-closed refusal.
    """
    import coretax_corporate

    def evaluate(script, *args):
        if script is coretax_corporate._MEASURE_PIN_JS:
            return measurable
        return observed

    return SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)


@pytest.mark.parametrize('stage', ['tabs'])
def test_corporate_unsupported_stage_keeps_whole_record_fallback(monkeypatch, tmp_path, stage):
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    if stage == 'tabs':
        monkeypatch.setattr(coretax_corporate, '_tabs',
                            lambda page: (object(), SimpleNamespace(count=lambda: 0)))
    page = _build_gate_page('c' * 64)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    approved = 'c' * 64
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(), approved_digest=approved)
        assert log.flush()
    assert forms is None
    events = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_unavailable']
    assert len(events) == 1 and events[0]['corporate_observer_stage'] == stage
    assert events[0].get('form_ordinal') is None
    assert 'SYNTHETIC-ID' not in json.dumps(events)


@pytest.mark.parametrize('observed,approved,expected', [
    # D: a digest that is missing or mismatched is a tripwire, not the gate.
    # The run continues to the structural probe, which is what refuses here.
    (None, None, 'tabs'),
    (None, 'a' * 64, 'tabs'),
    ('a' * 64, None, 'tabs'),
    ('a' * 64, 'b' * 64, 'tabs'),
    ('a' * 64, 'a' * 64, 'tabs'),
])
def test_corporate_build_gate_never_admits_missing_or_mismatched_digests(
        monkeypatch, tmp_path, observed, approved, expected):
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))
    page = _build_gate_page(observed)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(), approved_digest=approved)
        assert log.flush()
    assert forms is None
    events = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_unavailable']
    assert len(events) == 1 and events[0]['corporate_observer_stage'] == expected


def test_corporate_build_gate_refuses_when_nothing_loaded_and_fetch_succeeds(
        monkeypatch, tmp_path):
    """A page that never loaded the CIT chunk must stay fail-closed.

    The gate passes the loaded digest as the refresh expectation. When that
    digest is None but a fresh fetch of the same URL succeeds, a loose
    ``expected_digest is not None`` guard would skip the comparison and admit
    a build nobody verified (None == None). The gate must refuse -- while still
    recording the verified assets so the next run can self-heal.
    """
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))

    def evaluate(script, *args):
        # Nothing loaded -> None; a fresh fetch of the pinned URL succeeds.
        return None if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH) else 'b' * 64

    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(),
            approved_digest='a' * 64)
        assert log.flush()

    assert forms is None
    events = records(tmp_path)
    # D: the missing digest is a tripwire, so the drift is named and the
    # structural probe (empty tab list) is what refuses.
    assert [e for e in events if e['event'] == 'build.contract_drift']
    assert not [e for e in events if e['event'] == 'build.auto_admitted']
    unavailable, = [e for e in events if e['event'] == 'corporate.observe_unavailable']
    assert unavailable['corporate_observer_stage'] == 'tabs'
    # The verified assets are still recorded for the next run.
    assert (tmp_path / 'local' / 'SPTDownloader' / 'build-pins.local.json').exists()


def test_corporate_observer_exception_keeps_safe_type_not_exception_text(monkeypatch, tmp_path):
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics

    secret = 'SYNTHETIC_PRIVATE_CORPORATE_VALUE'
    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: secret)
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)

    def refuse(*args):
        raise RuntimeError(secret)
    page = SimpleNamespace(url=secret, evaluate=refuse)
    with diagnostics.session(tmp_path, 'worker') as log:
        result = coretax_corporate.observe_forms(
            page, {'list_url': secret, 'record_id': secret},
            ('synthetic', 2025, 'period'), object(), approved_digest='d' * 64)
        assert log.flush()
    assert result is None
    event, = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_unavailable']
    assert event['corporate_observer_stage'] == 'build'
    assert event['error']['type'] == 'RuntimeError'
    assert secret not in json.dumps(event)


@pytest.mark.parametrize('observed,approved', [
    ('a' * 64, 'b' * 64),   # live asset hashed, reviewed pin differs
    (None, 'a' * 64),       # live digest unreadable
    ('a' * 64, None),       # reviewed pin absent
])
def test_corporate_build_mismatch_names_admission_and_lets_structure_decide(
        monkeypatch, tmp_path, observed, approved):
    """A corporate build mismatch must name itself, not return a bare refusal.

    The corporate observer previously collapsed every refusal into one silent
    ``unavailable()``, so a redeployed frontend and a structural gate were
    indistinguishable without a live CDP session. Under D the digest is a
    tripwire: the drift is reported as ``build.contract_drift`` and the
    structural probe below decides admission.
    """
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))
    page = _build_gate_page(observed)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(), approved_digest=approved)
        assert log.flush()
    assert forms is None
    events = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_unavailable']
    # The digest no longer refuses on its own: the structural probe decides.
    assert len(events) == 1 and events[0]['corporate_observer_stage'] == 'tabs'
    # The drift is named either way, with the fixed enum only: a re-measured
    # build is admitted, and one that cannot be re-measured is a tripwire.
    named = [e for e in records(tmp_path)
             if e['event'] in ('build.auto_admitted', 'build.contract_drift')]
    assert len(named) == 1 and named[0]['build_source'] == 'corporate'
    # Privacy: never the digest, URL or record identity.
    assert 'SYNTHETIC-ID' not in json.dumps(events + named)


def test_corporate_contract_drift_carries_only_fixed_enums(monkeypatch, tmp_path):
    """The diagnostic is bounded: a fixed source enum, never values or URLs."""
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))
    # A page whose assets cannot be re-measured is the drift path: the digest
    # is a tripwire, so the run continues to the structural probe.
    def evaluate(script, *args):
        return 'a' * 64 if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH) else 'fallback_html'

    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(), approved_digest='b' * 64)
        assert log.flush()
    assert forms is None
    drift, = [e for e in records(tmp_path) if e['event'] == 'build.contract_drift']
    assert drift['build_source'] == 'corporate'
    # Bounded: only the fixed source enum plus optional byte count; never a
    # digest, URL, tab caption or record identity.
    allowed = {
        'schema', 'timestamp', 'level', 'event', 'role', 'session_id', 'sequence',
        'elapsed_ms', 'python', 'frozen', 'build_source', 'observed_bytes',
        'source_requested', 'tax_kind', 'build_commit', 'build_run_id',
        'build_run_attempt', 'job_ref'}
    assert set(drift) <= allowed
    if 'observed_bytes' in drift:
        assert type(drift['observed_bytes']) is int


@pytest.mark.parametrize('phase', ['session', 'open', 'parent_inventory', 'final_drain'])
def test_mpn_unsupported_stage_does_not_grant_completion(monkeypatch, tmp_path, phase):
    import coretax_mpn_browser as browser
    from coretax_mpn import MpnUnsupported
    from spt_desktop import diagnostics

    secret = 'SYNTHETIC_PRIVATE_MPN_VALUE'

    class Refusal(SyntheticUI):
        def open(self):
            if phase == 'open':
                self.diagnostic_stage = 'source'
                raise MpnUnsupported(secret)

        def list_pages(self, max_pages):
            if phase == 'parent_inventory':
                raise MpnUnsupported(secret)
            yield from super().list_pages(max_pages)

        def finish(self):
            if phase == 'final_drain':
                raise MpnUnsupported(secret)

    def owned(*args, **kwargs):
        if phase == 'session':
            raise MpnUnsupported(secret)
        return Refusal(*args, **kwargs)

    monkeypatch.setattr(browser, 'open_accounting_ui', owned)
    run = scope_run()
    with diagnostics.session(tmp_path, 'worker') as log:
        result = browser.collect_mpn(object(), run, tmp_path)
        assert log.flush()
    assert result is run
    assert not run['complete']
    assert run['mpn']['status'] == 'PARTIAL'
    assert not run['mpn']['inventory_complete'] or phase == 'final_drain'
    event, = [e for e in records(tmp_path) if e['event'] == 'mpn.capture_failed']
    assert event['mpn_capture_stage'] == phase
    assert event.get('mpn_ui_stage') == ('source' if phase == 'open' else None)
    assert event['status'] == 'PARTIAL'
    assert event['error']['type'] == 'MpnUnsupported'
    assert secret not in json.dumps(event)


def test_mpn_proven_empty_inventory_remains_complete_without_failure_event(monkeypatch, tmp_path):
    import coretax_mpn_browser as browser
    from spt_desktop import diagnostics

    monkeypatch.setattr(browser, 'open_accounting_ui', SyntheticUI)
    run = scope_run()
    with diagnostics.session(tmp_path, 'worker') as log:
        browser.collect_mpn(object(), run, tmp_path)
        assert log.flush()
    assert run['mpn']['status'] == 'COMPLETE'
    assert run['mpn']['inventory_complete'] and run['mpn']['details_complete']
    assert run['mpn']['evidence']
    assert not [e for e in records(tmp_path) if e['event'] == 'mpn.capture_failed']


@pytest.mark.parametrize('event,field', [
    ('mpn.capture_failed', 'mpn_capture_stage'),
    ('mpn.capture_failed', 'mpn_ui_stage'),
    ('corporate.observe_unavailable', 'corporate_observer_stage'),
])
def test_failure_stage_schema_refuses_arbitrary_private_values(monkeypatch, tmp_path, event, field):
    from spt_desktop import diagnostics

    class Poison:
        def __str__(self):
            raise AssertionError('Must not stringify')
    secret = 'SYNTHETIC_PRIVATE_STAGE'
    with diagnostics.session(tmp_path, 'worker') as log:
        diagnostics.record(event, **{field: secret}, url=secret, body=secret)
        diagnostics.record(event, **{field: Poison()}, headers=secret)
        diagnostics.record(event, **{field: True}, message=secret)
        assert log.flush()
    rows = [e for e in records(tmp_path) if e['event'] == event]
    assert len(rows) == 3
    assert all(field not in e for e in rows)
    assert secret not in json.dumps(rows)


def test_corporate_disabled_panel_binds_inert_path_without_inspection(monkeypatch):
    import coretax_browser
    import coretax_corporate
    import coretax_json

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)

    class Tab:
        def __init__(self, name, disabled):
            self.name, self.disabled = name, disabled

        def evaluate(self, expression, arg=None, *, timeout=None):
            return self.disabled

        def inner_text(self):
            return self.name

    tabs = [Tab('Induk', False), Tab('L1-D', True), Tab('L1-B', True),
            Tab('L2', True), Tab('L3', True), Tab('L4', True), Tab('L6', True),
            Tab('L7', True), Tab('L8', True), Tab('L9', True),
            Tab('L10-A', True), Tab('L10-B', True), Tab('L10-C', True),
            Tab('L10-D', True), Tab('L11-A', True), Tab('L11-B', True),
            Tab('L11-C', True)]

    def fake_tabs(page):
        return object(), SimpleNamespace(count=lambda: len(tabs),
                                         nth=lambda i: tabs[i])

    monkeypatch.setattr(coretax_corporate, '_tabs', fake_tabs)
    form = SimpleNamespace(count=lambda: 1, is_visible=lambda: True)
    panel = SimpleNamespace(locator=lambda selector: form)
    inspected = []

    def fake_panel(page, view, tab, caption, record, check_cancel):
        inspected.append(caption)
        return panel

    monkeypatch.setattr(coretax_corporate, '_native_panel', fake_panel)
    page = _build_gate_page('c' * 64)
    forms = coretax_corporate.observe_forms(
        page, {'list_url': 'https://synthetic.invalid/list',
               'record_id': 'SYNTHETIC-ID'},
        ('synthetic', 2025, 'period'), object(), approved_digest='c' * 64)
    assert forms is not None
    assert [form['name'] for form in forms] == ['Induk', 'L1-D', 'L1-B', 'L2',
                                                'L3', 'L4', 'L6', 'L7', 'L8',
                                                'L9', 'L10-A', 'L10-B',
                                                'L10-C', 'L10-D', 'L11-A',
                                                'L11-B', 'L11-C']
    disabled = forms[[form['name'] for form in forms].index('L1-B')]
    assert disabled['disabled'] is True
    assert disabled['paths'] == [['L1bFormData']]
    assert disabled['grids'] == [] and disabled['responses'] == []
    assert disabled['dependencies'] == []
    assert inspected == ['Induk']


def _tab_read_observer(monkeypatch, tab, *, check_cancel=None, inspected=None):
    import coretax_browser
    import coretax_corporate
    import coretax_json

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    tabs = [tab]
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: len(tabs),
                                                                 nth=lambda i: tabs[i])))
    form = SimpleNamespace(count=lambda: 1, is_visible=lambda: True)
    panel = SimpleNamespace(locator=lambda selector: form)

    def fake_panel(page, view, tab_arg, caption, record, cancel):
        if inspected is not None:
            inspected.append(caption)
        return panel

    monkeypatch.setattr(coretax_corporate, '_native_panel', fake_panel)
    page = _build_gate_page('c' * 64)
    return coretax_corporate.observe_forms(
        page, {'list_url': 'https://synthetic.invalid/list',
               'record_id': 'SYNTHETIC-ID'},
        ('synthetic', 2025, 'period'), object(), approved_digest='c' * 64,
        check_cancel=check_cancel)


def test_corporate_tab_read_retries_transient_timeout(monkeypatch):
    import coretax_browser

    calls, inspected = [], []

    class Tab:
        def evaluate(self, expression, arg=None, *, timeout=None):
            calls.append(timeout)
            if len(calls) == 1:
                raise coretax_browser.PlaywrightTimeoutError('synthetic busy renderer')
            return False

        def inner_text(self):
            return 'Induk'

    forms = _tab_read_observer(monkeypatch, Tab(), inspected=inspected)
    assert forms is not None and forms[0]['name'] == 'Induk'
    assert inspected == ['Induk']
    assert len(calls) == 2
    assert all(timeout is not None and 0 < timeout <= 1000 for timeout in calls)


def test_corporate_tab_read_persistent_timeout_falls_back_whole_record(
        monkeypatch, tmp_path):
    import coretax_browser
    import coretax_corporate
    from spt_desktop import diagnostics

    clock = [0.0]
    monkeypatch.setattr(coretax_corporate.time, 'monotonic', lambda: clock[0])
    monkeypatch.setattr(coretax_browser, 'time', SimpleNamespace(monotonic=lambda: clock[0]))
    monkeypatch.setattr(coretax_browser, 'DETAIL_PANEL_TIMEOUT', 2)
    calls, inspected = [], []

    class Tab:
        def evaluate(self, expression, arg=None, *, timeout=None):
            calls.append(timeout)
            clock[0] += 1.0
            raise coretax_browser.PlaywrightTimeoutError('synthetic busy renderer')

        def inner_text(self):
            return 'Induk'

    with diagnostics.session(tmp_path, 'worker') as log:
        forms = _tab_read_observer(monkeypatch, Tab(), inspected=inspected)
        assert log.flush()
    assert forms is None and inspected == []
    assert len(calls) == 2
    event, = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_unavailable']
    assert event['corporate_observer_stage'] == 'tab'
    assert event['corporate_refusal_reason'] == 'tab_unrecognized'
    assert event['error']['type'] == 'TimeoutError'


def test_corporate_tab_read_retry_honors_stop(monkeypatch):
    import coretax_browser

    calls = []

    class Tab:
        def evaluate(self, expression, arg=None, *, timeout=None):
            calls.append(timeout)
            raise coretax_browser.PlaywrightTimeoutError('synthetic busy renderer')

        def inner_text(self):
            return 'Induk'

    def cancel():
        if calls:
            raise coretax_browser.CaptureCancelled('synthetic stop')

    with pytest.raises(coretax_browser.CaptureCancelled):
        _tab_read_observer(monkeypatch, Tab(), check_cancel=cancel)
    assert len(calls) == 1


def _observe_with_tabs(monkeypatch, tabs, captions):
    import coretax_browser
    import coretax_corporate
    import coretax_json

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)

    class Tab:
        def __init__(self, name, disabled):
            self.name, self.disabled = name, disabled

        def evaluate(self, expression, arg=None, *, timeout=None):
            return self.disabled

        def inner_text(self):
            return self.name

    fake = [Tab(name, dis) for name, dis in zip(captions, tabs)]

    def fake_tabs(page):
        return object(), SimpleNamespace(count=lambda: len(fake),
                                         nth=lambda i: fake[i])

    monkeypatch.setattr(coretax_corporate, '_tabs', fake_tabs)
    form = SimpleNamespace(count=lambda: 1, is_visible=lambda: True)
    panel = SimpleNamespace(locator=lambda selector: form)
    inspected = []

    def fake_panel(page, view, tab, caption, record, check_cancel):
        inspected.append(caption)
        return panel

    monkeypatch.setattr(coretax_corporate, '_native_panel', fake_panel)
    page = _build_gate_page('c' * 64)
    forms = coretax_corporate.observe_forms(
        page, {'list_url': 'https://synthetic.invalid/list',
               'record_id': 'SYNTHETIC-ID'},
        ('synthetic', 2025, 'period'), object(), approved_digest='c' * 64)
    return forms, inspected


def test_corporate_disabled_duplicate_or_unknown_caption_fails_closed(monkeypatch):
    forms, _ = _observe_with_tabs(monkeypatch, [False, True, True],
                                  ['Induk', 'L1-B', 'L1-B'])
    assert forms is None
    forms, _ = _observe_with_tabs(monkeypatch, [False, True],
                                  ['Induk', 'Surat Tanpa Panel'])
    assert forms is None
    captions = ['L1-B', 'Induk', 'L1-D', 'L2', 'L3', 'L4', 'L6', 'L7', 'L8',
                'L9', 'L10-A', 'L10-B', 'L10-C', 'L10-D', 'L11-A',
                'L11-B', 'L11-C']
    tabs = [True, False] + [True] * 15
    forms, inspected = _observe_with_tabs(monkeypatch, tabs, captions)
    assert forms is not None
    assert forms[0]['name'] == 'L1-B'
    assert forms[0]['disabled'] is True
    assert inspected == ['Induk']


def test_corporate_absent_panel_binds_inert_path(monkeypatch):
    forms, inspected = _observe_with_tabs(monkeypatch, [False] + [True] * 14,
                                          ['Induk', 'L1-D', 'L2', 'L3', 'L4',
                                           'L6', 'L7', 'L9', 'L10-A', 'L10-B',
                                           'L10-C', 'L10-D', 'L11-A', 'L11-B',
                                           'L11-C'])
    assert forms is not None
    names = [form['name'] for form in forms]
    assert 'L1-B' in names and 'L8' in names
    absent = forms[names.index('L1-B')]
    assert absent['disabled'] is True
    assert absent['paths'] == [['L1bFormData']]
    assert absent['grids'] == [] and absent['responses'] == []
    assert absent['dependencies'] == []
    assert inspected == ['Induk']


def test_corporate_absent_grid_bearing_tab_binds_nothing(monkeypatch):
    import coretax_corporate
    monkeypatch.setattr(coretax_corporate, '_observe_l3', lambda *a, **k: {'grids': []})
    monkeypatch.setattr(coretax_corporate, '_observe_l11a', lambda *a, **k: {'grids': []})
    monkeypatch.setattr(coretax_corporate, '_observe_l1d', lambda *a, **k: {})
    # This composition-only double has no DOM handles; ownership is exercised
    # by the real L1-D browser fixture, not this name inventory.
    monkeypatch.setattr(coretax_corporate, '_enabled_form_binding', lambda *a: True)
    forms, _ = _observe_with_tabs(monkeypatch, [False, False, False, False],
                                  ['Induk', 'L1-D', 'L2', 'L6'])
    assert forms is not None
    names = [form['name'] for form in forms]
    assert 'L3' not in names and 'L4' not in names and 'L11-A' not in names


@pytest.mark.parametrize('missing', ['L3', 'L9'])
def test_pinned_corporate_build_refuses_unseen_required_grid_tab(monkeypatch, missing):
    import coretax_corporate

    # A synthetic pin standing in for the reviewed 525 asset: the always-present
    # (non data-conditional) forms are contractual. L1-A/L4/L7/L10-A/L10-B/L10-C/
    # L10-D/L11-A/L11-C are data-conditional and are tolerated as absent when
    # the return lacks them.
    monkeypatch.setattr(coretax_corporate, 'CIT_SOURCE_SHA256', 'c' * 64)
    data_conditional = {'L1-A', 'L1-B', 'L8', 'L4', 'L7', 'L10-A', 'L10-B', 'L10-C',
                        'L10-D', 'L11-A', 'L11-C'}
    required = [name for name in coretax_corporate.FORMS
                if name not in data_conditional and name != missing]
    assert required[0] == 'Induk'
    forms, inspected = _observe_with_tabs(
        monkeypatch, [False] + [True] * (len(required) - 1), required)
    assert forms is None
    assert inspected == ['Induk']


def test_pinned_corporate_build_accepts_data_conditional_absent_inventory(monkeypatch):
    import coretax_corporate

    # Live returns carry data only for the sheets they render; the
    # data-conditional sheets (absent from CurrentFormData / not rendered as
    # tabs) are legitimately absent and must not force a DOM fallback. Two
    # witnessed compositions: the Normal return missing L4/L7/L10-D/L11-A/
    # L11-C, and the Amendment return missing L10-A/L10-B/L10-C.
    monkeypatch.setattr(coretax_corporate, 'CIT_SOURCE_SHA256', 'c' * 64)
    for captions in (['Induk', 'L1-D', 'L2', 'L3', 'L6', 'L8', 'L9',
                      'L10-A', 'L10-B', 'L10-C', 'L11-B'],
                     ['Induk', 'L1-D', 'L2', 'L3', 'L6', 'L8', 'L9', 'L11-B']):
        forms, inspected = _observe_with_tabs(
            monkeypatch, [False] + [True] * (len(captions) - 1), captions)
        assert forms is not None
        names = {item['name'] for item in forms}
        assert 'Induk' in names and 'L1-A' not in names
        assert inspected == ['Induk']


def test_pinned_corporate_build_accepts_reviewed_fifteen_tab_inventory(monkeypatch):
    import coretax_corporate

    monkeypatch.setattr(coretax_corporate, 'CIT_SOURCE_SHA256', 'c' * 64)
    required = [name for name in coretax_corporate.FORMS
                if name not in ('L1-B', 'L8')]
    forms, inspected = _observe_with_tabs(
        monkeypatch, [False] + [True] * (len(required) - 1), required)
    assert forms is not None
    assert {item['name'] for item in forms} == set(coretax_corporate.FORMS)
    assert inspected == ['Induk']


def test_corporate_observe_timing_records_stage_bounds_only(monkeypatch, tmp_path):
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)

    class Tab:
        def __init__(self, name, disabled):
            self.name, self.disabled = name, disabled

        def evaluate(self, expression, arg=None, *, timeout=None):
            return self.disabled

        def inner_text(self):
            return self.name

    fake = [Tab('Induk', False), Tab('L1-D', True), Tab('L1-B', True),
            Tab('L2', True), Tab('L3', True), Tab('L4', True), Tab('L6', True),
            Tab('L7', True), Tab('L8', True), Tab('L9', True),
            Tab('L10-A', True), Tab('L10-B', True), Tab('L10-C', True),
            Tab('L10-D', True), Tab('L11-A', True), Tab('L11-B', True),
            Tab('L11-C', True)]

    def fake_tabs(page):
        return object(), SimpleNamespace(count=lambda: len(fake),
                                         nth=lambda i: fake[i])

    monkeypatch.setattr(coretax_corporate, '_tabs', fake_tabs)
    form = SimpleNamespace(count=lambda: 1, is_visible=lambda: True)
    panel = SimpleNamespace(locator=lambda selector: form)
    monkeypatch.setattr(coretax_corporate, '_native_panel',
                        lambda page, view, tab, caption, record, cc: panel)
    page = _build_gate_page('c' * 64)
    with diagnostics.session(tmp_path, 'worker'):
        forms = coretax_corporate.observe_forms(
            page, {'list_url': 'https://synthetic.invalid/list',
                   'record_id': 'SYNTHETIC-ID'},
            ('synthetic', 2025, 'period'), object(), approved_digest='c' * 64)
    assert forms is not None
    rows = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_timing']
    assert rows
    ordinals = [row['form_ordinal'] for row in rows if 'form_ordinal' in row]
    # segments close in tab order: the L1-B tab's own segment must carry
    # ordinal 1, not the following tab's.
    assert set(ordinals) == set(range(17))
    assert ordinals == sorted(ordinals)
    for row in rows:
        assert row['corporate_observer_stage'] in (
            'build', 'tabs', 'tab', 'panel', 'form', 'grid')
        assert 0 <= row['duration_ms'] <= 604_800_000
    dump = json.dumps(rows)
    assert 'Induk' not in dump and 'L1-B' not in dump and 'SYNTHETIC' not in dump
    assert 'synthetic.invalid' not in dump


def test_corporate_observe_timing_emitted_on_refusal(monkeypatch, tmp_path):
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(
                            count=lambda: 0)))
    page = _build_gate_page('c' * 64)
    with diagnostics.session(tmp_path, 'worker'):
        forms = coretax_corporate.observe_forms(
            page, {'list_url': 'https://synthetic.invalid/list',
                   'record_id': 'SYNTHETIC-ID'},
            ('synthetic', 2025, 'period'), object(), approved_digest='c' * 64)
    assert forms is None
    rows = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_timing']
    assert rows
    assert any(row['corporate_observer_stage'] == 'build' for row in rows)
    assert all(isinstance(row['duration_ms'], float) for row in rows)


def test_corporate_observe_timing_closes_slow_l3_refusal(monkeypatch, tmp_path):
    import coretax_corporate
    from spt_desktop import diagnostics

    # Inject a deterministic observer-local monotonic clock. A refused grid
    # observer must retain the costly current stage, not just earlier stages.
    clock = [100.0]
    monkeypatch.setattr(coretax_corporate, 'time',
                        SimpleNamespace(monotonic=lambda: clock[0]))

    def slow_l3(*args, **kwargs):
        clock[0] += 90.0
        return None

    monkeypatch.setattr(coretax_corporate, '_observe_l3', slow_l3)
    with diagnostics.session(tmp_path, 'worker'):
        forms, _ = _observe_with_tabs(monkeypatch, [False, False], ['Induk', 'L3'])
    assert forms is None
    rows = [e for e in records(tmp_path) if e['event'] == 'corporate.observe_timing']
    failing = [e for e in rows if e['corporate_observer_stage'] == 'l3']
    assert len(failing) == 1
    assert failing[0]['form_ordinal'] == 1
    assert failing[0]['duration_ms'] >= 90_000
    assert len(rows) == len({(e['corporate_observer_stage'], e.get('form_ordinal'))
                            for e in rows})


def _observe_with_capture(monkeypatch, tmp_path, *, missing_tab=None):
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)

    class Tab:
        def __init__(self, name, disabled):
            self.name, self.disabled = name, disabled

        def evaluate(self, expression, arg=None, *, timeout=None):
            return self.disabled

        def inner_text(self):
            return self.name

    captions = ['Induk', 'L1-D', 'L2', 'L3', 'L4', 'L6', 'L7', 'L9',
                'L10-A', 'L10-B', 'L10-C', 'L10-D', 'L11-A', 'L11-B', 'L11-C']
    assert missing_tab is None or missing_tab in captions
    present = [c for c in captions if c != missing_tab]

    def fake_tabs(page):
        return object(), SimpleNamespace(count=lambda: len(present),
                                         nth=lambda i: Tab(present[i], True))

    monkeypatch.setattr(coretax_corporate, '_tabs', fake_tabs)
    page = _build_gate_page('c' * 64)
    with diagnostics.session(tmp_path, 'worker'):
        forms = coretax_corporate.observe_forms(
            page, {'list_url': 'https://synthetic.invalid/list',
                   'record_id': 'SYNTHETIC-ID'},
            ('synthetic', 2025, 'period'), object(), approved_digest='c' * 64)
    return forms, records(tmp_path)


def test_corporate_observe_timing_exactly_once_on_missing_required_tab(monkeypatch, tmp_path):
    forms, all_rows = _observe_with_capture(monkeypatch, tmp_path, missing_tab='L3')
    # An absent required panel leaves the observation structurally complete
    # here; the adapter refuses its uncovered evidence. Timings must still
    # flush unduplicated on the success path.
    assert forms is not None
    rows = [e for e in all_rows if e['event'] == 'corporate.observe_timing']
    assert rows
    import collections
    counts = collections.Counter((row['corporate_observer_stage'],
                                  row.get('form_ordinal')) for row in rows)
    assert max(counts.values()) == 1
