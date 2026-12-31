"""Real Edge DOM recovery contracts. All traffic is routed synthetic data."""
from types import SimpleNamespace
import pytest
import coretax_browser as driver
from support_isolated_browser import browser as browser, context as context
from test_ppn_capture_readiness import page as page, install
from support_browser_protocol import SourcePage, Table, run_fixture


@pytest.mark.parametrize('kind', ['aria', 'ancestor', 'nested'])
def test_real_disabled_previous_is_never_clicked(page, monkeypatch, tmp_path, kind):
    button='<button class="p-paginator-prev" onclick="window.clicks++">Previous</button>'
    if kind=='aria': button=button.replace('class=', 'aria-disabled="true" class=')
    elif kind=='ancestor': button='<span aria-disabled="true">'+button+'</span>'
    else: button='<p-table>'+button+'</p-table>'
    page.set_content('<p-table id="owner"><table></table><div class="p-paginator">'+button+'</div></p-table><script>window.clicks=0</script>')
    source=SourcePage()
    monkeypatch.setattr(Table,'evaluate_handle',lambda self,script: page.query_selector('#owner'))
    monkeypatch.setattr(driver,'wait_idle',lambda page:None)
    monkeypatch.setattr(driver,'capture_detail',lambda *a,**k:{'sections':[{'name':'Fixture','fields':[],'tables':[]}],'capture_complete':True,'errors':[]})
    # The list source emits a real observer-compatible response; the paginator
    # is a real browser element. Limit the missing-response timeout on RED.
    original_wait=driver.ListObserver.wait
    monkeypatch.setattr(driver.ListObserver,'wait',lambda self,after,timeout=45:original_wait(self,after,timeout=0.1))
    source.wait_for_timeout=lambda ms:page.wait_for_timeout(ms)
    result=driver.collect_details(source,run_fixture(),tmp_path,max_pages=2)
    assert page.evaluate('window.clicks')==0
    assert result['complete'],result['errors']


def test_failed_middle_panel_preserves_later_tab_and_partial(page,monkeypatch):
    # Real Edge round trips for a healthy panel may exceed 50 ms. Retain the
    # strict production deadline tests separately; this fixture tests recovery.
    monkeypatch.setattr(driver,'DETAIL_PANEL_TIMEOUT',2,raising=False)
    install(page,['First','Middle','Last'])
    page.locator('a[aria-controls="panel-1"]').evaluate('(e)=>e.setAttribute("aria-controls","missing")')
    locator_type=type(page.locator('body'))
    original_text=locator_type.inner_text
    def slow_healthy_read(locator,*args,**kwargs):
        text=original_text(locator,*args,**kwargs)
        if text=='First':page.wait_for_timeout(75)
        return text
    monkeypatch.setattr(locator_type,'inner_text',slow_healthy_read)
    result=driver.capture_detail(page)
    assert [s['name'] for s in result['sections']]==['First','Last']
    assert result['capture_complete'] is False
    assert [error['object'] for error in result['errors']]==['Middle']


def test_stop_while_waiting_for_panel_propagates(page,monkeypatch):
    monkeypatch.setattr(driver,'DETAIL_PANEL_TIMEOUT',2,raising=False)
    install(page,['First','Middle','Last'])
    page.locator('a[aria-controls="panel-1"]').evaluate('(e)=>{e.setAttribute("aria-controls","missing");e.onclick=()=>window.middle=true}')
    def cancel():
        if page.evaluate('Boolean(window.middle)'):raise driver.CaptureCancelled()
    with pytest.raises(driver.CaptureCancelled):driver.capture_detail(page,check_cancel=cancel)



def test_portal_block_during_detail_keeps_checkpoint_and_skips_progress_export(monkeypatch, tmp_path):
    import json
    source = SourcePage()
    monkeypatch.setattr(driver, 'wait_idle', lambda page: None)

    def blocked(*args, **kwargs):
        raise driver.PortalAccessBlocked(driver.PortalAccessBlocked.public_message)

    monkeypatch.setattr(driver, 'capture_detail', blocked)
    progress = []
    run = run_fixture()
    second = dict(run['records'][0], key='fixture-key-2', record_id='fixture-record-2')
    run['records'].append(second)
    with pytest.raises(driver.PortalAccessBlocked):
        driver.collect_details(source, run, tmp_path, max_pages=2,
                               on_progress=lambda *args: progress.append(args))
    assert not progress
    assert not run['complete']
    record = json.loads((tmp_path / 'returns' / '0001.json').read_text(encoding='utf-8'))
    assert record['capture_complete'] is False
    assert record['sections'] == []
    assert not (tmp_path / 'returns' / '0002.json').exists()
    assert second['capture_complete'] is False
    assert json.loads((tmp_path / 'run.json').read_text(encoding='utf-8'))['complete'] is False



def test_tab_eligibility_timeout_is_not_panel_activation_failure(page, monkeypatch, tmp_path):
    import json
    from test_diagnostics import records

    install(page, ['First', 'Middle', 'Last'])
    clock = {'now': 0.0}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    monkeypatch.setattr(driver, 'DETAIL_PANEL_TIMEOUT', 10)
    locator_type = type(page.locator('body'))
    original = locator_type.evaluate
    failures = []

    def evaluate(locator, expression, *args, **kwargs):
        if 'p-disabled' in expression and locator.get_attribute('aria-controls') == 'panel-1':
            failures.append(True)
            clock['now'] = 11.0
            raise driver.PlaywrightTimeoutError('SYNTHETIC_PRIVATE_TAB_PROBE')
        return original(locator, expression, *args, **kwargs)

    monkeypatch.setattr(locator_type, 'evaluate', evaluate)
    with driver.diagnostics.session(tmp_path, 'worker') as log:
        result = driver.capture_detail(page)
        assert log.flush()
    assert failures == [True]
    assert result['capture_complete'] is False
    assert [s['name'] for s in result['sections']] == ['First', 'Last']
    rows = records(tmp_path)
    failed, = [r for r in rows if r['event'] == 'capture.partial']
    assert failed['panel_failure_stage'] == 'tab_eligibility'
    assert failed['ordinal'] == 2
    assert failed['error']['type'] == 'TimeoutError'
    assert 'SYNTHETIC_PRIVATE_TAB_PROBE' not in json.dumps(rows)
    assert not any(r['event'] == 'capture.panel_timeout' for r in rows)


def test_transient_tab_eligibility_timeout_recovers(page, monkeypatch):
    install(page, ['First', 'Middle', 'Last'])
    locator_type = type(page.locator('body'))
    original = locator_type.evaluate
    failures = []

    def evaluate(locator, expression, *args, **kwargs):
        if ('p-disabled' in expression and not failures
                and locator.get_attribute('aria-controls') == 'panel-0'):
            failures.append(True)
            raise driver.PlaywrightTimeoutError('SYNTHETIC_PRIVATE_TAB_PROBE')
        return original(locator, expression, *args, **kwargs)

    monkeypatch.setattr(locator_type, 'evaluate', evaluate)
    result = driver.capture_detail(page)
    assert failures == [True]
    assert result['capture_complete'] is True, result['errors']
    assert [s['name'] for s in result['sections']] == ['First', 'Middle', 'Last']


def test_late_tab_eligibility_result_is_rejected(page, monkeypatch, tmp_path):
    from test_diagnostics import records

    install(page, ['First', 'Middle', 'Last'])
    clock = {'now': 0.0}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    monkeypatch.setattr(driver, 'DETAIL_PANEL_TIMEOUT', 10)
    locator_type = type(page.locator('body'))
    original = locator_type.evaluate
    late = []

    def evaluate(locator, expression, *args, **kwargs):
        if ('p-disabled' in expression and not late
                and locator.get_attribute('aria-controls') == 'panel-0'):
            late.append(True)
            clock['now'] = 11.0
            return True
        return original(locator, expression, *args, **kwargs)

    monkeypatch.setattr(locator_type, 'evaluate', evaluate)
    with driver.diagnostics.session(tmp_path, 'worker') as log:
        result = driver.capture_detail(page)
        assert log.flush()
    assert late == [True]
    assert result['capture_complete'] is False
    assert [s['name'] for s in result['sections']] == ['Middle', 'Last']
    rows = records(tmp_path)
    failed, = [r for r in rows if r['event'] == 'capture.partial']
    assert failed['panel_failure_stage'] == 'tab_eligibility'
    assert failed['ordinal'] == 1


def test_late_tab_click_does_not_start_overlay_wait(page, monkeypatch):
    install(page, ['First', 'Middle'])
    clock = {'now': 0.0}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    monkeypatch.setattr(driver, 'DETAIL_PANEL_TIMEOUT', 10)
    sample = page.locator('body').element_handle()
    handle_type = type(sample)
    sample.dispose()
    original = handle_type.evaluate
    late = []

    def evaluate(handle, expression, *args, **kwargs):
        if ('e.click()' in expression and not late
                and handle.get_attribute('aria-controls') == 'panel-0'):
            late.append(True)
            outcome = original(handle, expression, *args, **kwargs)
            clock['now'] = 11.0
            return outcome
        return original(handle, expression, *args, **kwargs)

    monkeypatch.setattr(handle_type, 'evaluate', evaluate)
    overlay_calls = []
    real_overlay = driver._wait_tab_overlay

    def overlay(page_arg, deadline, check_cancel):
        overlay_calls.append(deadline)
        return real_overlay(page_arg, deadline, check_cancel)

    monkeypatch.setattr(driver, '_wait_tab_overlay', overlay)
    result = driver.capture_detail(page)
    assert late == [True]
    assert len(overlay_calls) == 1
    assert [s['name'] for s in result['sections']] == ['Middle']
    assert result['capture_complete'] is False
    assert result['errors'][0]['object'] == 'First'


def test_delayed_tab_resolution_retries_before_single_click(page, monkeypatch):
    install(page, ['First', 'Middle'])
    page.evaluate('''() => {
        const original = window.show;
        window.tabClicks = [];
        window.show = i => { window.tabClicks.push(i); original(i); };
    }''')
    locator_type = type(page.locator('body'))
    original = locator_type.element_handle
    failures = []

    def element_handle(locator, *args, **kwargs):
        if (not failures and locator.get_attribute('aria-controls') == 'panel-0'):
            failures.append(True)
            raise driver.PlaywrightTimeoutError('SYNTHETIC delayed tab resolution')
        return original(locator, *args, **kwargs)

    monkeypatch.setattr(locator_type, 'element_handle', element_handle)
    result = driver.capture_detail(page)
    assert failures == [True]
    assert result['capture_complete'] is True, result['errors']
    assert page.evaluate('window.tabClicks') == [0, 1]


def test_tab_panel_readiness_keeps_remaining_shared_deadline(page, monkeypatch, tmp_path):
    from test_diagnostics import records

    install(page, ['First', 'Middle'])
    page.locator('a[aria-controls="panel-0"]').evaluate(
        '(e)=>e.setAttribute("aria-controls","missing")')
    clock = {'now': 0.0}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    monkeypatch.setattr(driver, 'DETAIL_PANEL_TIMEOUT', 10)
    real_overlay = driver._wait_tab_overlay

    def overlay(page_arg, deadline, check_cancel):
        clock['now'] = max(clock['now'], 9.5)
        return real_overlay(page_arg, deadline, check_cancel)

    monkeypatch.setattr(driver, '_wait_tab_overlay', overlay)
    locator_type = type(page.locator('body'))
    original_wait_for = locator_type.wait_for
    panel_failures = []

    def wait_for(locator, *args, **kwargs):
        if (not panel_failures and kwargs.get('state') == 'visible'
                and clock['now'] >= 9.5):
            clock['now'] += 0.3
            if clock['now'] >= 10.0:
                panel_failures.append(clock['now'])
            raise driver.PlaywrightTimeoutError('SYNTHETIC missing panel')
        return original_wait_for(locator, *args, **kwargs)

    monkeypatch.setattr(locator_type, 'wait_for', wait_for)
    with driver.diagnostics.session(tmp_path, 'worker') as log:
        result = driver.capture_detail(page)
        assert log.flush()
    assert panel_failures == [pytest.approx(10.1)]
    assert clock['now'] <= 10.2
    assert result['capture_complete'] is False
    assert [s['name'] for s in result['sections']] == ['Middle']
    rows = records(tmp_path)
    events = [r['event'] for r in rows]
    assert events.count('capture.panel_timeout') == 1, events
    timeout, = [r for r in rows if r['event'] == 'capture.panel_timeout']
    assert timeout['duration_ms'] < 1000
    failed, = [r for r in rows if r['event'] == 'capture.partial']
    assert failed['panel_failure_stage'] == 'panel_binding'


def test_stop_between_tab_eligibility_reads_propagates(page, monkeypatch):
    install(page, ['First', 'Middle'])
    locator_type = type(page.locator('body'))
    original = locator_type.evaluate
    armed = []

    def evaluate(locator, expression, *args, **kwargs):
        if ('p-disabled' in expression and not armed
                and locator.get_attribute('aria-controls') == 'panel-0'):
            armed.append(True)
            raise driver.PlaywrightTimeoutError('SYNTHETIC_PRIVATE_TAB_PROBE')
        return original(locator, expression, *args, **kwargs)

    monkeypatch.setattr(locator_type, 'evaluate', evaluate)

    def cancel():
        if armed:
            raise driver.CaptureCancelled()

    with pytest.raises(driver.CaptureCancelled):
        driver.capture_detail(page, check_cancel=cancel)
    assert armed == [True]


def test_tab_overlay_wait_caps_remaining_budget_for_persistent_overlay(monkeypatch):
    clock = {'now': 9.5}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    waits = []

    def wait_idle(page, timeout_ms=45000, *, settle=True):
        waits.append((timeout_ms, settle))
        clock['now'] += timeout_ms / 1000
        raise driver.PlaywrightTimeoutError('overlay still visible')

    monkeypatch.setattr(driver, 'wait_idle', wait_idle)
    with pytest.raises(driver.PlaywrightTimeoutError, match='tab overlay'):
        driver._wait_tab_overlay(object(), 10.0, None)
    assert waits == [(500, False)]


def test_tab_overlay_wait_rejects_late_success(monkeypatch):
    clock = {'now': 9.5}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))

    def wait_idle(page, timeout_ms=45000, *, settle=True):
        clock['now'] = 10.5

    monkeypatch.setattr(driver, 'wait_idle', wait_idle)
    with pytest.raises(driver.PlaywrightTimeoutError, match='tab overlay'):
        driver._wait_tab_overlay(object(), 10.0, None)


def test_tab_overlay_wait_stops_between_slices(monkeypatch):
    clock = {'now': 0.0}
    monkeypatch.setattr(driver, 'time', SimpleNamespace(monotonic=lambda: clock['now']))
    slices = []

    def wait_idle(page, timeout_ms=45000, *, settle=True):
        slices.append(timeout_ms)
        clock['now'] += 0.5
        raise driver.PlaywrightTimeoutError('overlay still visible')

    monkeypatch.setattr(driver, 'wait_idle', wait_idle)

    def cancel():
        if slices:
            raise driver.CaptureCancelled()

    with pytest.raises(driver.CaptureCancelled):
        driver._wait_tab_overlay(object(), 10.0, cancel)
    assert slices == [1000]
