"""Real Edge DOM recovery contracts. All traffic is routed synthetic data."""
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
    with pytest.raises(driver.PortalAccessBlocked):
        driver.collect_details(source, run, tmp_path, max_pages=2,
                               on_progress=lambda *args: progress.append(args))
    assert not progress
    assert not run['complete']
    record = json.loads((tmp_path / 'returns' / '0001.json').read_text(encoding='utf-8'))
    assert record['capture_complete'] is False
    assert record['sections'] == []
    assert json.loads((tmp_path / 'run.json').read_text(encoding='utf-8'))['complete'] is False



def test_tab_eligibility_timeout_is_not_panel_activation_failure(page, monkeypatch, tmp_path):
    import json
    from test_diagnostics import records

    install(page, ['First', 'Middle', 'Last'])
    monkeypatch.setattr(driver, 'DETAIL_PANEL_TIMEOUT', 0.05)
    locator_type = type(page.locator('body'))
    original = locator_type.evaluate
    failures = []

    def evaluate(locator, expression, *args, **kwargs):
        if 'p-disabled' in expression and locator.get_attribute('aria-controls') == 'panel-1':
            failures.append(True)
            raise driver.PlaywrightTimeoutError('SYNTHETIC_PRIVATE_TAB_PROBE')
        return original(locator, expression, *args, **kwargs)

    monkeypatch.setattr(locator_type, 'evaluate', evaluate)
    with driver.diagnostics.session(tmp_path, 'worker') as log:
        result = driver.capture_detail(page)
        assert log.flush()
    assert failures and set(failures) == {True}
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
