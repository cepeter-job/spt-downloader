"""Owned synthetic Edge UI only; no live accounts, endpoints or captured values."""
from math import ceil

import pytest

import coretax_browser as driver
from spt_desktop import diagnostics as d
from support_isolated_browser import browser as browser, context as context
from test_diagnostics import records


CAPTION = 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN'
COMPONENT = 'rshshr-citr-l3-grid2'
FORM = 'rshshr-citr-l3-form'


@pytest.fixture
def page(context):
    owned = context.new_page()
    owned.route('**/*', lambda route: route.abort())
    owned.set_default_timeout(500)
    return owned


def fixture(page, *, total=4654, sizes=(10, 25, 50, 100, 250, 500), selected=100,
            component=COMPONENT, caption=CAPTION, form=FORM, tab='L3', reported=None):
    # DOM installation is test setup, not a capture readiness condition.
    # On a loaded Windows shard it can exceed the 500 ms locator/action bound.
    page.set_content('''<main class="main-content"><div class="p-tabview">
      <ul class="p-tabview-nav"><li><a role="tab" aria-controls="l3">L3</a></li></ul>
      <div class="p-tabview-panels"><p-tabpanel><div class="p-tabview-panel" id="l3">
      <rshshr-citr-l3-form><p-accordiontab><div class="p-accordion-header"><a></a></div>
      <div class="p-accordion-content"><rshshr-citr-l3-grid2>
      <p-table><div class="p-datatable"><table><thead><tr><th>Ordinal</th><th>Value</th></tr></thead>
      <tbody></tbody><tfoot><tr><td>TOTAL</td><td>0</td></tr></tfoot></table>
      <div class="p-paginator"><button class="p-paginator-first" type="button">First</button>
      <span class="p-paginator-page p-highlight"></span>
      <button class="p-paginator-next" type="button">Next</button><span class="p-paginator-current"></span>
      <div class="p-paginator-rpp-options"><span class="p-dropdown-label"></span>
      <button class="p-dropdown-trigger" type="button">Size</button></div></div></div></p-table>
      </rshshr-citr-l3-grid2></div></p-accordiontab></rshshr-citr-l3-form>
      </div></p-tabpanel></div></div></main><ul class="p-dropdown-items" hidden></ul>
      <script>(()=>{
      window.at=0;window.moves=0;window.sizeChanges=[];window.noAdvance=false;
      window.draw=()=>{
        document.querySelector('tbody').innerHTML=Array.from(
          {length:Math.min(size,total-at*size)},(_,i)=>'<tr><td>'+String(Math.floor((at*size+i)/2)+1)+
          '</td><td>0</td></tr>').join('');
        document.querySelector('.p-highlight').textContent=String(at+1);
        document.querySelector('.p-paginator-first').disabled=at===0;
        document.querySelector('.p-paginator-next').disabled=(at+1)*size>=total;
        document.querySelector('.p-paginator-current').textContent='Showing '+(at*size+1)+' of '+reported+' entries';
        document.querySelector('.p-dropdown-label').textContent=String(size);
      };
      document.querySelector('.p-paginator-first').onclick=()=>{moves++;at=0;draw();};
      document.querySelector('.p-paginator-next').onclick=()=>{moves++;if(!noAdvance){at++;draw();}};
      const options=document.querySelector('.p-dropdown-items');
      document.querySelector('.p-dropdown-trigger').onclick=()=>options.hidden=false;
      document.addEventListener('keydown',e=>{if(e.key==='Escape')options.hidden=true;});
      window.configure=(c)=>{
        window.total=c.total;window.reported=c.reported;window.size=c.selected;
        options.innerHTML=c.sizes.map(n=>'<li>'+n+'</li>').join('');
        options.querySelectorAll('li').forEach(li=>li.onclick=()=>{
          sizeChanges.push(Number(li.textContent));size=Number(li.textContent);at=0;
          options.hidden=true;draw();
        });
        document.querySelector('[role=tab]').textContent=c.tab;
        document.querySelector('.p-accordion-header a').textContent=c.caption;
        const rename=(selector,name)=>{
          const old=document.querySelector(selector),replacement=document.createElement(name);
          replacement.append(...old.childNodes);old.replaceWith(replacement);
        };
        rename('rshshr-citr-l3-grid2',c.component);rename('rshshr-citr-l3-form',c.form);draw();
      };
      })();</script>''', wait_until='domcontentloaded', timeout=10000)
    page.evaluate('c=>configure(c)', dict(total=total, sizes=list(sizes), selected=selected,
                  component=component, caption=caption, form=form, tab=tab,
                  reported=total if reported is None else reported))
    return page.locator('table')


def capture(page, **kwargs):
    return driver.capture_detail(page, record={'meta': {'Jenis Pajak': 'PPh Badan'}}, **kwargs)


def captured_table(result):
    table = result['sections'][0]['tables'][0]
    # This fixture intentionally has no Induk/PDF; table success never certifies a job.
    assert not result['capture_complete']
    assert result['attachments'][0]['status'] == 'PARTIAL'
    return table


def assert_rows(table, total):
    assert table['complete'], table.get('warning')
    assert table['source_total'] == table['body_row_count'] == total
    assert table['rows'] == [[str(i // 2 + 1), '0'] for i in range(total)] + [['TOTAL', '0']]
    assert table['footer'] == [['TOTAL', '0']]
    assert 'source_structure' not in table  # No new output/eligibility declaration.


def test_detail_table_page_size_policy_is_50():
    assert driver.DETAIL_TABLE_PAGE_SIZE == 50


def test_corporate_l3_b_4654_rows_uses_detail_cap_50_without_losing_rows_or_footer(page):
    fixture(page)
    captured = captured_table(capture(page))
    assert captured['pages'] == 94
    assert_rows(captured, 4654)
    assert page.evaluate('({sizeChanges,moves,size})') == {'sizeChanges': [50], 'moves': 93, 'size': 50}
    # The low-level helper still accepts an explicit reviewed 500-row cap.
    table = fixture(page, sizes=(10, 25, 50, 100, 250, 500, 1000), selected=1000)
    reduced = driver.capture_table(page, table, 1, max_pages=1000, max_page_size=500)
    assert_rows(reduced, 4654)
    assert reduced['pages'] == 10
    assert page.evaluate('({sizeChanges,moves,size})') == {'sizeChanges': [500], 'moves': 9, 'size': 500}
    assert captured['rows'] == reduced['rows']


def test_l3b_dom_fallback_progress_reports_each_verified_page_once(page):
    fixture(page, total=1201, selected=500)
    pages = []

    result = capture(page, on_l3b_dom_progress=pages.append)

    table = captured_table(result)
    assert table['complete']
    assert table['pages'] == 25
    assert pages == list(range(1, 26))


@pytest.mark.parametrize('sizes,selected,chosen,changes', [
    ((10, 25, 50, 100), 10, 50, [50]),
    ((10, 25), 10, 25, [25]),
    ((10, 25), 25, 25, []),
    ((10, 50), 50, 50, []),
    ((10, 100), 100, 10, [10]),
])
def test_corporate_size_uses_only_available_bounded_options_and_avoids_reload(page, sizes, selected, chosen, changes):
    fixture(page, total=601, sizes=sizes, selected=selected)
    result = captured_table(capture(page))
    assert_rows(result, 601)
    assert result['pages'] == ceil(601 / chosen)
    assert page.evaluate('sizeChanges') == changes
    assert page.locator('.p-dropdown-items').is_hidden()


def test_large_pilot_guard_uses_one_owner_bound_label_read_without_remote_handle(
        page, monkeypatch):
    from playwright.sync_api import ElementHandle

    table = fixture(page, total=601, selected=500)
    # The inspected size is already 500; isolate only the post-size pilot
    # guard, not maximize_page_size's separate inspected UI interactions.
    monkeypatch.setattr(driver, 'maximize_page_size',
                        lambda *a, **kw: False)
    original_eval = ElementHandle.evaluate
    original_query = ElementHandle.query_selector
    calls = {'pilot_eval': 0, 'pilot_query': 0}

    def track_evaluate(self, expression, arg=None):
        if expression == driver.OWNED_PILOT_LABEL_TEXT_JS:
            calls['pilot_eval'] += 1
        return original_eval(self, expression, arg)

    def track_query(self, selector):
        if selector == '.p-paginator-rpp-options .p-dropdown-label':
            calls['pilot_query'] += 1
        return original_query(self, selector)

    monkeypatch.setattr(ElementHandle, 'evaluate', track_evaluate)
    monkeypatch.setattr(ElementHandle, 'query_selector', track_query)
    result = driver.capture_table(page, table, 3, 100, max_page_size=500)
    assert_rows(result, 601)
    assert calls == {'pilot_eval': 1, 'pilot_query': 0}
    assert page.evaluate('moves') == 1


@pytest.mark.parametrize('label', ['1000', '501', '500x', '５００', '', None])
def test_large_pilot_owner_read_rejects_invalid_or_missing_label_before_pagination(
        page, monkeypatch, label):
    # This test proves semantic refusal, not a 500ms browser RPC deadline.
    # Give the real locator acquisition headroom on loaded hosted runners;
    # the separate production timeout/budget tests keep their original bounds.
    page.set_default_timeout(3000)
    table = fixture(page, total=601, selected=500)
    table.wait_for(state='attached', timeout=5000)
    assert table.count() == 1
    monkeypatch.setattr(driver, 'maximize_page_size',
                        lambda *a, **kw: False)
    if label is None:
        page.locator('.p-paginator-rpp-options .p-dropdown-label').evaluate(
            '(e)=>e.remove()')
    else:
        page.locator('.p-paginator-rpp-options .p-dropdown-label').evaluate(
            '(e,t)=>e.innerText=t', label)
    with pytest.raises(RuntimeError, match='page size'):
        driver.capture_table(page, table, 3, 100, max_page_size=500)
    assert page.evaluate('moves') == 0


def test_large_pilot_owner_read_rejects_detached_owner(page):
    from playwright.sync_api import Error as PlaywrightError

    table = fixture(page, total=601, selected=500)
    owner = table.element_handle().evaluate_handle(
        "e=>e.closest('p-table')")
    try:
        page.evaluate("document.querySelector('p-table').remove()")
        with pytest.raises(PlaywrightError):
            owner.evaluate(driver.OWNED_PILOT_LABEL_TEXT_JS)
    finally:
        owner.dispose()


def test_guarded_500_cap_refuses_unbounded_current_ui_option(page):
    table = fixture(page, total=1001, sizes=(1000,), selected=1000)
    with pytest.raises(RuntimeError, match='page size'):
        driver.capture_table(page, table, 1, max_pages=1000, max_page_size=500)
    assert page.evaluate('({sizeChanges,moves,size})') == {
        'sizeChanges': [], 'moves': 0, 'size': 1000}


def test_detail_cap_50_refuses_unbounded_current_ui_option(page):
    table = fixture(page, total=601, sizes=(100, 250), selected=100)
    with pytest.raises(RuntimeError, match='page size'):
        driver.capture_table(page, table, 1, max_pages=1000, max_page_size=50)
    assert page.evaluate('({sizeChanges,moves,size})') == {
        'sizeChanges': [], 'moves': 0, 'size': 100}
    assert page.locator('.p-dropdown-items').is_hidden()


def test_detail_route_change_on_next_keeps_first_50_rows_and_no_second_click(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=100)
    page.evaluate("""() => {
        const next = document.querySelector('.p-paginator-next');
        const advance = next.onclick;
        next.onclick = () => {
            history.replaceState({}, '', '#different-document-route');
            advance();
        };
    }""")
    table = captured_table(capture(page))
    assert not table['complete']
    assert table['warning'] == 'Table ownership or uniqueness changed during pagination'
    assert table['pages'] == 1
    assert table['body_row_count'] == 50
    assert table['source_total'] == 101
    assert table['rows'] == [[str(i // 2 + 1), '0'] for i in range(50)] + [['TOTAL', '0']]
    assert page.evaluate('({sizeChanges,moves,size,at})') == {
        'sizeChanges': [50], 'moves': 1, 'size': 50, 'at': 1}


def test_detail_ignored_size_click_refuses_oversized_selection_before_snapshot(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=500)
    page.evaluate("""() => {
        const options = document.querySelector('.p-dropdown-items');
        options.querySelectorAll('li').forEach(li => {
            li.onclick = () => { options.hidden = true; };
        });
    }""")
    result = capture(page)
    assert all(table == {} for section in result['sections'] for table in section['tables'])
    assert not result['capture_complete']
    assert result['attachments'][0]['status'] == 'PARTIAL'
    assert {'object': 'L3/table 1', 'message': 'capture_failed'} in result['errors']
    assert page.evaluate('({sizeChanges,moves,size,at})') == {
        'sizeChanges': [], 'moves': 0, 'size': 500, 'at': 0}
    assert page.locator('.p-dropdown-items').is_hidden()


def test_detail_1000_only_fixture_fails_closed_without_size_change_or_rows(page):
    fixture(page, total=601, sizes=(1000,), selected=1000)
    result = capture(page)
    assert all(table == {} for section in result['sections'] for table in section['tables'])
    assert not result['capture_complete']
    assert result['attachments'][0]['status'] == 'PARTIAL'
    assert {'object': 'L3/table 1', 'message': 'capture_failed'} in result['errors']
    assert page.evaluate('({sizeChanges,moves,size,at})') == {
        'sizeChanges': [], 'moves': 0, 'size': 1000, 'at': 0}
    assert page.locator('.p-dropdown-items').is_hidden()


def test_detail_wrapperless_next_keeps_route_guard_and_retains_first_50_rows(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        const wrapper = document.querySelector('.p-paginator');
        wrapper.replaceWith(...wrapper.childNodes);
        const next = document.querySelector('.p-paginator-next');
        const advance = next.onclick;
        next.onclick = () => {
            history.replaceState({}, '', '#different-document-route');
            advance();
        };
    }""")
    table = captured_table(capture(page))
    assert not table['complete']
    assert table['warning'] == 'Table ownership or uniqueness changed during pagination'
    assert table['pages'] == 1
    assert table['body_row_count'] == 50
    assert table['source_total'] == 101
    assert table['rows'] == [[str(i // 2 + 1), '0'] for i in range(50)] + [['TOTAL', '0']]
    assert page.evaluate('({sizeChanges,moves,size,at})') == {
        'sizeChanges': [], 'moves': 1, 'size': 50, 'at': 1}


def test_detail_new_next_after_initial_probe_keeps_route_guard(page, monkeypatch):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        const next = document.querySelector('.p-paginator-next');
        const base = window.draw;
        window.draw = () => {
            base();
            next.disabled = at === 0 ? true : (at + 1) * size >= total;
        };
        window.draw();
        next.onclick = () => {
            moves++;
            history.replaceState({}, '', '#different-document-route');
            at++; draw();
        };
    }""")
    original_initial = driver._capture_table_initial

    def enable_next_after_initial(*args, **kwargs):
        outcome = original_initial(*args, **kwargs)
        page.evaluate("""() => {
            document.querySelector('.p-paginator-next').disabled = false;
        }""")
        return outcome

    monkeypatch.setattr(driver, '_capture_table_initial', enable_next_after_initial)
    table = captured_table(capture(page))
    assert not table['complete']
    assert table['warning'] == 'Table ownership or uniqueness changed during pagination'
    assert table['pages'] == 1
    assert table['body_row_count'] == 50
    assert table['source_total'] == 101
    assert table['rows'] == [[str(i // 2 + 1), '0'] for i in range(50)] + [['TOTAL', '0']]
    assert page.evaluate('({sizeChanges,moves,size,at})') == {
        'sizeChanges': [], 'moves': 1, 'size': 50, 'at': 1}


def test_detail_ambiguous_sibling_pagination_refuses_before_snapshot(page):
    fixture(page, total=1, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        const owner = document.querySelector('p-table');
        const table = owner.querySelector('table');
        table.id = 'pinned';
        const sibling = document.createElement('table');
        sibling.innerHTML = '<thead><tr><th>Ordinal</th><th>Value</th></tr></thead>' +
            '<tbody><tr><td>1</td><td>0</td></tr></tbody>';
        table.before(sibling);
        const next = document.querySelector('.p-paginator-next');
        next.disabled = false;
        next.onclick = () => {
            moves++;
            sibling.querySelector('tbody').innerHTML = '<tr><td>2</td><td>0</td></tr>';
            next.disabled = true;
            document.querySelector('.p-paginator-current').textContent = 'Showing 1 of 2 entries';
        };
    }""")
    with pytest.raises(Exception, match='Ambiguous pagination ownership'):
        driver.capture_table(page, page.locator('#pinned'), 1, 1000,
                             max_page_size=driver.DETAIL_TABLE_PAGE_SIZE,
                             pin_ownership=True)
    assert page.evaluate('({moves,size})') == {'moves': 0, 'size': 50}


def test_detail_sibling_inserted_after_initial_snapshot_refuses_before_next(page, monkeypatch):
    table = fixture(page, total=1, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        const next = document.querySelector('.p-paginator-next');
        next.disabled = false;
        next.onclick = () => { moves++; next.disabled = true; };
    }""")
    original_initial = driver._capture_table_initial

    def insert_sibling_after_initial(*args, **kwargs):
        outcome = original_initial(*args, **kwargs)
        page.evaluate("""() => {
            const owner = document.querySelector('p-table');
            const sibling = document.createElement('table');
            sibling.innerHTML = '<thead><tr><th>Ordinal</th><th>Value</th></tr></thead>' +
                '<tbody><tr><td>B</td><td>0</td></tr></tbody>';
            owner.querySelector('table').before(sibling);
        }""")
        return outcome

    monkeypatch.setattr(driver, '_capture_table_initial', insert_sibling_after_initial)
    captured = driver.capture_table(page, table, 1, 1000,
                                    max_page_size=driver.DETAIL_TABLE_PAGE_SIZE,
                                    pin_ownership=True)
    assert not captured['complete']
    assert captured['warning'] == 'Table ownership or uniqueness changed during pagination'
    assert captured['pages'] == 1
    assert captured['body_row_count'] == 1
    assert captured['rows'] == [['1', '0'], ['TOTAL', '0']]
    assert page.evaluate('moves') == 0


def test_detail_replaced_table_before_cursor_init_fails_closed(page, monkeypatch):
    table = fixture(page, total=1, sizes=(10, 25, 50), selected=50)
    original_initial = driver._capture_table_initial

    def replace_table_after_initial(*args, **kwargs):
        outcome = original_initial(*args, **kwargs)
        page.evaluate("""() => {
            const prior = document.querySelector('table');
            const replacement = prior.cloneNode(true);
            replacement.querySelector('tbody').innerHTML = '<tr><td>9</td><td>0</td></tr>';
            prior.replaceWith(replacement);
        }""")
        return outcome

    monkeypatch.setattr(driver, '_capture_table_initial', replace_table_after_initial)
    with pytest.raises(Exception, match='Pinned table detached or owner changed'):
        driver.capture_table(page, table, 1, 1000,
                             max_page_size=driver.DETAIL_TABLE_PAGE_SIZE,
                             pin_ownership=True)
    assert page.evaluate('moves') == 0


def test_detail_static_sibling_without_pagination_keeps_rows(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        document.querySelector('.p-paginator').remove();
        window.draw = () => {
            document.querySelector('tbody').innerHTML = Array.from(
              {length: total}, (_, i) => '<tr><td>' + String(Math.floor(i / 2) + 1) +
              '</td><td>0</td></tr>').join('');
        };
        window.draw();
        const owner = document.querySelector('p-table');
        const sibling = document.createElement('table');
        sibling.innerHTML = '<thead><tr><th>Ordinal</th><th>Value</th></tr></thead>' +
            '<tbody><tr><td>B</td><td>0</td></tr></tbody>';
        owner.querySelector('table').before(sibling);
    }""")
    table = driver.capture_table(page, page.locator('table').last, 1, 1000,
                                 max_page_size=driver.DETAIL_TABLE_PAGE_SIZE,
                                 pin_ownership=True)
    assert table['complete']
    assert table['body_row_count'] == 101
    assert table['rows'] == [[str(i // 2 + 1), '0'] for i in range(101)] + [['TOTAL', '0']]


def test_detail_route_change_after_initial_read_refuses_before_next(page, monkeypatch):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        const next = document.querySelector('.p-paginator-next');
        next.disabled = false;
        next.onclick = () => {
            moves++;
            const rows = document.querySelector('tbody');
            rows.innerHTML = '<tr><td>B1</td><td>0</td></tr>';
            next.disabled = true;
            document.querySelector('.p-paginator-current').textContent = 'Showing 1 of 51 entries';
        };
    }""")
    original_initial = driver._capture_table_initial

    def switch_route_after_initial(*args, **kwargs):
        outcome = original_initial(*args, **kwargs)
        page.evaluate("""() => {
            history.replaceState({}, '', '#other-return');
            document.querySelector('tbody').innerHTML =
                Array.from({length: 50}, (_, i) =>
                    '<tr><td>' + String(Math.floor(i / 2) + 1) + '</td><td>0</td></tr>').join('');
        }""")
        return outcome

    monkeypatch.setattr(driver, '_capture_table_initial', switch_route_after_initial)
    table = captured_table(capture(page))
    assert not table['complete']
    assert table['warning'] == 'Table ownership or uniqueness changed during pagination'
    assert table['pages'] == 1
    assert table['body_row_count'] == 50
    assert table['source_total'] == 101
    assert table['rows'] == [[str(i // 2 + 1), '0'] for i in range(50)] + [['TOTAL', '0']]
    assert page.evaluate('moves') == 0


def test_detail_empty_grid_selects_supported_cap_and_keeps_footer(page):
    fixture(page, total=0, sizes=(10, 50, 100), selected=100)
    table = captured_table(capture(page))
    assert table['complete']
    assert table['pages'] == 1
    assert table['body_row_count'] == 0
    assert table['source_total'] == 0
    assert table['rows'] == [['TOTAL', '0']]
    assert table['footer'] == [['TOTAL', '0']]
    assert page.evaluate('({sizeChanges,moves,size})') == {
        'sizeChanges': [50], 'moves': 0, 'size': 50}


def test_detail_route_switch_during_size_selection_refuses_before_snapshot(page):
    fixture(page, total=51, sizes=(50, 100), selected=100)
    page.evaluate("""() => {
        const options = document.querySelector('.p-dropdown-items');
        options.querySelectorAll('li').forEach(li => li.onclick = () => {
            sizeChanges.push(Number(li.textContent));
            size = Number(li.textContent); at = 0; options.hidden = true;
            history.replaceState({}, '', '#return-b');
            draw();
            document.querySelector('tbody').innerHTML =
                Array.from({length: 51}, (_, i) =>
                    '<tr><td>B' + i + '</td><td>0</td></tr>').join('');
        });
    }""")
    result = capture(page)
    assert all(table == {} for section in result['sections'] for table in section['tables'])
    assert not result['capture_complete']
    assert result['attachments'][0]['status'] == 'PARTIAL'
    assert {'object': 'SPT detail',
            'message': 'Detail route changed from the verified return'} in result['errors']
    assert page.evaluate('({sizeChanges,moves,size})') == {
        'sizeChanges': [50], 'moves': 0, 'size': 50}


def test_detail_empty_grid_already_bounded_with_disabled_picker_keeps_footer(page):
    fixture(page, total=0, sizes=(10, 50, 100), selected=50)
    page.evaluate("""() => {
        document.querySelector('.p-dropdown-trigger').disabled = true;
    }""")
    table = captured_table(capture(page))
    assert table['complete']
    assert table['pages'] == 1
    assert table['body_row_count'] == 0
    assert table['source_total'] == 0
    assert table['rows'] == [['TOTAL', '0']]
    assert table['footer'] == [['TOTAL', '0']]
    assert page.evaluate('({sizeChanges,moves,size})') == {
        'sizeChanges': [], 'moves': 0, 'size': 50}


def test_detail_route_switch_during_initial_readiness_returns_held_route(page):
    fixture(page, total=51, sizes=(50, 100), selected=100)
    page.evaluate("""() => {
        setTimeout(() => history.replaceState({}, '', '#return-b'), 40);
    }""")
    expected = page.url
    result = driver.capture_detail(page, record={'meta': {'Jenis Pajak': 'PPh Badan'}},
                                   expected_route=expected)
    assert result['sections'] == []
    assert not result['capture_complete']
    assert result['detail_url'] == expected
    assert {'object': 'SPT detail',
            'message': 'Detail route changed from the verified return'} in result['errors']


def test_detail_route_loss_stops_later_tabs_and_keeps_held_url(page):
    fixture(page, total=51, sizes=(50, 100), selected=100)
    page.evaluate("""() => {
        const nav = document.querySelector('.p-tabview-nav');
        const item = document.createElement('li');
        item.innerHTML = '<a role="tab" aria-controls="other">Induk</a>';
        nav.appendChild(item);
        const panels = document.querySelector('.p-tabview-panels');
        const wrapper = document.createElement('p-tabpanel');
        wrapper.innerHTML = '<div class="p-tabview-panel" id="other">' +
            '<input value="B-ONLY-MARKER">' +
            '<p>B-ONLY-MARKER foreign return text</p></div>';
        panels.appendChild(wrapper);
        window.tabClicks = 0;
        nav.addEventListener('click', e => { if (e.target.closest('[role=tab]')) tabClicks++; });
        const options = document.querySelector('.p-dropdown-items');
        options.querySelectorAll('li').forEach(li => li.onclick = () => {
            sizeChanges.push(Number(li.textContent));
            size = Number(li.textContent); at = 0; options.hidden = true;
            history.replaceState({}, '', '#return-b');
            draw();
            document.querySelector('tbody').innerHTML =
                Array.from({length: 51}, (_, i) =>
                    '<tr><td>B' + i + '</td><td>0</td></tr>').join('');
        });
    }""")
    expected = page.url
    result = driver.capture_detail(page, record={'meta': {'Jenis Pajak': 'PPh Badan'}},
                                   expected_route=expected)
    assert result['detail_url'] == expected
    assert not result['capture_complete']
    assert 'B-ONLY-MARKER' not in repr(result['sections'])
    assert {'object': 'SPT detail',
            'message': 'Detail route changed from the verified return'} in result['errors']
    assert page.evaluate('moves') == 0
    assert page.evaluate('tabClicks') == 1


def test_detail_snapshot_route_error_stops_l9_recovery_and_tabs(page, monkeypatch):
    fixture(page, total=51, sizes=(50, 100), selected=100)
    page.evaluate("""() => {
        const nav = document.querySelector('.p-tabview-nav');
        const item = document.createElement('li');
        item.innerHTML = '<a role="tab" aria-controls="other">Induk</a>';
        nav.appendChild(item);
        window.tabClicks = 0;
        nav.addEventListener('click', e => { if (e.target.closest('[role=tab]')) tabClicks++; });
    }""")
    recoveries = []
    monkeypatch.setattr(driver, '_recover_l9_dom_table',
                        lambda *args, **kwargs: recoveries.append(True) or False)
    original_initial = driver._capture_table_initial

    def snapshot_route_error(*args, **kwargs):
        outcome = original_initial(*args, **kwargs)
        page.evaluate("() => history.replaceState({}, '', '#return-b')")
        raise driver.PlaywrightError('Detail route changed before initial snapshot')

    monkeypatch.setattr(driver, '_capture_table_initial', snapshot_route_error)
    expected = page.url
    result = driver.capture_detail(page, record={'meta': {'Jenis Pajak': 'PPh Badan'}},
                                   expected_route=expected)
    assert result['detail_url'] == expected
    assert not result['capture_complete']
    assert {'object': 'SPT detail',
            'message': 'Detail route changed from the verified return'} in result['errors']
    assert page.evaluate('tabClicks') == 1
    assert recoveries == []


def test_detail_first_reset_redraw_at_500_fails_closed_before_initial_snapshot(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        at = 1; draw();
        const first = document.querySelector('.p-paginator-first');
        const original = first.onclick;
        first.onclick = () => { original(); size = 500; at = 0; draw(); };
    }""")
    result = capture(page)
    assert all(table == {} for section in result['sections'] for table in section['tables'])
    assert not result['capture_complete']
    assert result['attachments'][0]['status'] == 'PARTIAL'
    assert {'object': 'L3/table 1', 'message': 'capture_failed'} in result['errors']
    assert page.evaluate('({sizeChanges,moves,size,at})') == {
        'sizeChanges': [], 'moves': 1, 'size': 500, 'at': 0}


def test_detail_reset_size_change_without_precheck_is_refused(page, monkeypatch):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        at = 1; draw();
        const first = document.querySelector('.p-paginator-first');
        const original = first.onclick;
        first.onclick = () => { original(); size = 500; at = 0; draw(); };
    }""")
    original_guard = driver._table_pilot_guard

    def guard_that_misses_change(container, ordinal, max_page_size, pre_read_deadline,
                                 check_cancel, passive_rpc_slots, host_cpu_slots, *,
                                 enforce_selected=False):
        expired, absence, selected, present = original_guard(
            container, ordinal, max_page_size, pre_read_deadline, check_cancel,
            passive_rpc_slots, host_cpu_slots, enforce_selected=enforce_selected)
        return expired, absence, selected, False

    monkeypatch.setattr(driver, '_table_pilot_guard', guard_that_misses_change)
    result = capture(page)
    assert all(table == {} for section in result['sections'] for table in section['tables'])
    assert not result['capture_complete']
    assert result['attachments'][0]['status'] == 'PARTIAL'
    assert page.evaluate('({sizeChanges,moves,size,at})') == {
        'sizeChanges': [], 'moves': 1, 'size': 500, 'at': 0}


def test_detail_observed_picker_disappearing_before_initial_read_fails_closed(page, monkeypatch):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    original_guard = driver._table_pilot_guard

    def guard_then_remove_picker(container, ordinal, max_page_size, pre_read_deadline,
                                 check_cancel, passive_rpc_slots, host_cpu_slots, *,
                                 enforce_selected=False):
        outcome = original_guard(
            container, ordinal, max_page_size, pre_read_deadline, check_cancel,
            passive_rpc_slots, host_cpu_slots, enforce_selected=enforce_selected)
        page.evaluate("""() => {
            document.querySelector('.p-paginator-rpp-options .p-dropdown-label').remove();
        }""")
        return outcome

    monkeypatch.setattr(driver, '_table_pilot_guard', guard_then_remove_picker)
    with pytest.raises(Exception, match='Pinned page size picker disappeared'):
        driver.capture_table(page, page.locator('table'), 1, 1000,
                             max_page_size=driver.DETAIL_TABLE_PAGE_SIZE,
                             pin_ownership=True)


def test_detail_static_table_without_paginator_still_captures_rows(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        document.querySelector('.p-paginator').remove();
        window.draw = () => {
            document.querySelector('tbody').innerHTML = Array.from(
              {length: total}, (_, i) => '<tr><td>' + String(Math.floor(i / 2) + 1) +
              '</td><td>0</td></tr>').join('');
        };
        window.draw();
    }""")
    table = captured_table(capture(page))
    assert table['complete']
    assert table['pages'] == 1
    assert table['body_row_count'] == 101
    assert table['rows'] == [[str(i // 2 + 1), '0'] for i in range(101)] + [['TOTAL', '0']]


def test_detail_static_table_without_picker_supplied_callback(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    page.evaluate("""() => {
        document.querySelector('.p-paginator').remove();
        window.draw = () => {
            document.querySelector('tbody').innerHTML = Array.from(
              {length: total}, (_, i) => '<tr><td>' + String(Math.floor(i / 2) + 1) +
              '</td><td>0</td></tr>').join('');
        };
        window.draw();
    }""")
    table = driver.capture_table(page, page.locator('table'), 1, 1000,
                                 max_page_size=driver.DETAIL_TABLE_PAGE_SIZE,
                                 check_cancel=lambda: None, pin_ownership=True)
    assert table['complete']
    assert table['body_row_count'] == 101


def test_detail_picker_table_omitted_callback_keeps_rows(page):
    fixture(page, total=101, sizes=(10, 25, 50), selected=50)
    table = driver.capture_table(page, page.locator('table'), 1, 1000,
                                 max_page_size=driver.DETAIL_TABLE_PAGE_SIZE,
                                 pin_ownership=True)
    assert table['complete']
    assert table['body_row_count'] == 101


@pytest.mark.parametrize('override', [
    {'component': 'unknown-grid'},
    {'caption': 'OTHER GROUP'},
    {'component': 'rsh-citr-l3-grid1', 'caption': 'A. PENGHASILAN DARI LUAR NEGERI'},
    {'form': 'foreign-form'},
    {'tab': 'L4'},
])
def test_unproved_or_other_corporate_table_uses_detail_cap_50(page, override):
    fixture(page, total=201, **override)
    result = captured_table(capture(page))
    assert_rows(result, 201)
    assert result['pages'] == 5
    assert page.evaluate('sizeChanges') == [50]


@pytest.mark.parametrize('record', [None, {'meta': {'Jenis Pajak': 'PPh Pasal 21/26'}}])
def test_noncorporate_detail_uses_detail_cap_50(page, record):
    fixture(page, total=201)
    result = driver.capture_detail(page, record=record)
    table = result['sections'][0]['tables'][0]
    assert_rows(table, 201)
    assert table['pages'] == 5
    assert page.evaluate('sizeChanges') == [50]


def test_large_page_capture_preserves_partial_count_and_page_limit(page):
    fixture(page, total=601)
    limited = captured_table(capture(page, max_pages=1))
    assert not limited['complete'] and limited['pages'] == 1
    assert limited['body_row_count'] == 50 and limited['source_total'] == 601
    assert page.evaluate('moves') == 0
    fixture(page, total=601, reported=602)
    mismatch = captured_table(capture(page))
    assert not mismatch['complete'] and mismatch['body_row_count'] == 601
    assert mismatch['source_total'] == 602


def test_large_page_capture_stop_after_first_move_propagates(page):
    fixture(page, total=1201)

    def stop():
        if page.evaluate('moves'):
            raise driver.CaptureCancelled('synthetic stop')

    with pytest.raises(driver.CaptureCancelled):
        capture(page, check_cancel=stop)
    assert page.evaluate('sizeChanges') == [50]
    assert page.evaluate('moves') == 1


def test_large_dom_reset_timings_attribute_first_and_previous_without_extra_clicks(
        page, tmp_path, monkeypatch):
    from playwright.sync_api import ElementHandle

    table = fixture(page, total=601, selected=500)
    real_query = ElementHandle.query_selector
    real_handle = ElementHandle.evaluate_handle
    real_evaluate = ElementHandle.evaluate
    calls = {'owned': 0, 'legacy': 0, 'final_limit': 0}
    selector = '.p-paginator-prev:not([disabled]):not(.p-disabled)'

    def track_query(self, value):
        if value == selector:
            calls['legacy'] += 1
        return real_query(self, value)

    def track_handle(self, expression, arg=None):
        if expression == driver.OWNED_PREVIOUS_CONTROL_JS:
            assert arg == selector
            calls['owned'] += 1
        return real_handle(self, expression, arg)

    def track_evaluate(self, expression, arg=None):
        if expression == driver.OWNED_PREVIOUS_PRESENT_JS:
            assert arg == selector
            calls['final_limit'] += 1
        return real_evaluate(self, expression, arg)

    monkeypatch.setattr(ElementHandle, 'query_selector', track_query)
    monkeypatch.setattr(ElementHandle, 'evaluate_handle', track_handle)
    monkeypatch.setattr(ElementHandle, 'evaluate', track_evaluate)
    # Synthetic page: First legitimately lands on page 3 and the existing
    # inspected Previous fallback must restore page 1. Never skip source pages.
    page.evaluate("""() => {
        const first = document.querySelector('.p-paginator-first');
        const prev = document.createElement('button');
        prev.className = 'p-paginator-prev';
        prev.textContent = 'Previous';
        first.after(prev);
        const previousDraw = window.draw;
        window.draw = () => { previousDraw(); prev.disabled = at === 0; };
        first.onclick = () => { moves++; at = 2; draw(); };
        prev.onclick = () => { moves++; at--; draw(); };
        at = 4;
        draw();
    }""")
    with d.session(tmp_path, 'worker') as log:
        captured = driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    assert_rows(captured, 601)
    assert captured['pages'] == 2
    # First (one), Previous (two), Next (one) are the original required actions.
    assert page.evaluate('moves') == 4
    # Two Previous controls + final absent probe, without extra handle lookup.
    assert calls == {'owned': 3, 'legacy': 0, 'final_limit': 1}
    rows = [row for row in records(tmp_path) if row['event'] == 'table.reset_timing']
    steps = {row['table_reset_step']: row for row in rows}
    assert set(steps) == {'size_action', 'pilot_guard', 'first_lookup',
                          'first_click', 'first_idle', 'first_navigation',
                          'previous_stop_check', 'previous_lookup',
                          'previous_state', 'previous_click',
                          'previous_idle', 'previous_verify',
                          'previous_limit_lookup', 'previous_rewind',
                          'total_pre_read'}
    assert steps['previous_stop_check']['count'] == 3
    assert steps['previous_lookup']['count'] == 3
    assert steps['previous_state']['count'] == 2
    assert steps['previous_click']['count'] == 2
    assert steps['previous_idle']['count'] == 2
    assert steps['previous_verify']['count'] == 2
    assert steps['previous_limit_lookup']['count'] == 1
    assert steps['pilot_guard']['count'] == 1
    # Only existing calls are wrapped: no additional Playwright dispatch.
    first_parts = [row for row in records(tmp_path)
                   if row['event'] == 'table.first_page_timing']
    assert [r['table_first_page_step'] for r in first_parts] == [
        'pilot_label_lookup', 'pilot_label_text',
        'first_overlay_wait', 'first_settle_wait']
    assert all(r['table_first_page_outcome'] == 'returned' for r in first_parts)
    assert all(r['form_ordinal'] == 1 and r['table_ordinal'] == 3
               for r in first_parts)
    # The real owner-bound label evaluation emits its renderer boundary
    # within the existing passive RPC event; it sends no diagnostic probe.
    pilot_rpc = [row for row in records(tmp_path)
                 if row['event'] == 'table.existing_rpc_timing'
                 and row['table_existing_rpc_stage'] == 'pilot_label_lookup']
    assert len(pilot_rpc) == 1
    assert pilot_rpc[0]['table_rpc_renderer_ms'] >= 0
    assert pilot_rpc[0]['table_rpc_residual_ms'] >= 0
    assert steps['first_lookup']['count'] == 1
    assert steps['first_click']['count'] == 1
    assert steps['first_idle']['count'] == 1
    assert steps['first_navigation']['count'] == 1
    assert steps['first_navigation']['duration_ms'] >= steps['first_idle']['duration_ms']
    assert steps['previous_rewind']['count'] == 2
    assert steps['previous_rewind']['duration_ms'] > 0
    assert steps['total_pre_read']['duration_ms'] >= steps['previous_rewind']['duration_ms']
    assert all(row['form_ordinal'] == 1 and row['table_ordinal'] == 3 for row in rows)
    assert all(set(row).isdisjoint({'url', 'body', 'marker', 'table_text'}) for row in rows)


def test_large_dom_first_click_stop_preserves_cancel_and_zero_click_timing(
        page, tmp_path, monkeypatch):
    table = fixture(page, total=601, selected=500)
    page.evaluate('at=1; draw()')

    def cancel_during_first_click(_control, _container, _check_cancel):
        raise driver.CaptureCancelled('synthetic stop during First click')

    monkeypatch.setattr(driver, '_click_table_paginator', cancel_during_first_click)
    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(driver.CaptureCancelled,
                           match='synthetic stop during First click'):
            driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()

    assert page.evaluate('moves') == 0
    events = records(tmp_path)
    reset_events = [row for row in events
                    if row['event'] == 'table.reset_timing']
    steps = {row['table_reset_step']: row for row in reset_events}
    assert set(steps) == {'size_action', 'pilot_guard', 'first_lookup',
                          'first_click', 'first_navigation'}
    assert steps['first_lookup']['count'] == 1
    assert steps['first_click']['count'] == 0
    assert steps['first_navigation']['count'] == 0
    assert all(row['duration_ms'] >= 0 for row in reset_events)
    assert not any(row['event'] == 'table.page_timing' for row in events)


def test_large_dom_first_idle_timeout_preserves_original_failure_and_timing(
        page, tmp_path, monkeypatch):
    table = fixture(page, total=601, selected=500)
    page.evaluate('at=1; draw()')
    def original_wait_times_out(_page, **kwargs):
        raise driver.PlaywrightTimeoutError('synthetic first idle timeout')

    monkeypatch.setattr(driver, 'wait_idle', original_wait_times_out)
    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(driver.PlaywrightTimeoutError):
            driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    # No retry, Previous, Next, DOM snapshot or altered source acceptance.
    assert page.evaluate('moves') == 1
    records_for_reset = [row for row in records(tmp_path)
                         if row['event'] == 'table.reset_timing']
    steps = {row['table_reset_step']: row for row in records_for_reset}
    assert set(steps) == {'size_action', 'pilot_guard', 'first_lookup',
                          'first_click', 'first_idle', 'first_navigation'}
    assert steps['first_idle']['count'] == 1
    assert steps['first_navigation']['count'] == 1
    assert steps['first_navigation']['duration_ms'] >= steps['first_idle']['duration_ms']
    # The synthetic monkeypatch replaces wait_idle entirely, so no false
    # overlay-wait outcome is invented; only actual pilot RPCs were sampled.
    first_parts = [r for r in records(tmp_path)
                   if r['event'] == 'table.first_page_timing']
    assert [r['table_first_page_step'] for r in first_parts] == [
        'pilot_label_lookup', 'pilot_label_text']
    assert not any(row['event'] == 'table.page_timing'
                   for row in records(tmp_path))
    assert all('error' not in row for row in records_for_reset)


def test_small_dom_table_does_not_emit_large_reset_diagnostics(page, tmp_path):
    table = fixture(page, total=101, selected=100)
    with d.session(tmp_path, 'worker') as log:
        captured = driver.capture_table(page, table, 1, 100, max_page_size=100)
        assert log.flush()
    assert_rows(captured, 101)
    assert not [r for r in records(tmp_path) if r['event'] == 'table.reset_timing']


def test_large_dom_zero_previous_clicks_attributes_lookup_without_retry(
        page, tmp_path):
    table = fixture(page, total=601, selected=500)
    # First is disabled on page 1 and the synthetic table has no Previous.
    with d.session(tmp_path, 'worker') as log:
        result = driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    assert_rows(result, 601)
    assert page.evaluate('moves') == 1  # The original Next only.
    events = records(tmp_path)
    timing = {row['table_reset_step']: row for row in events
              if row['event'] == 'table.reset_timing'}
    assert timing['previous_rewind']['count'] == 0
    assert timing['previous_stop_check']['count'] == 1
    assert timing['previous_lookup']['count'] == 1
    assert timing['previous_limit_lookup']['count'] == 1
    assert set(timing).isdisjoint({'previous_state', 'previous_click',
                                   'previous_idle', 'previous_verify'})
    assert timing['previous_rewind']['duration_ms'] >= timing['previous_lookup']['duration_ms']


@pytest.mark.parametrize('limit,expected_legacy,expected_owned', [
    (500, 0, 1),  # No handle lookup or extra probe on the large-table path.
    (100, 2, 0),  # Small DOM tables retain their two original lookups.
])
def test_absent_previous_uses_one_owned_lookup_and_bounded_final_check(
        page, monkeypatch, limit, expected_legacy, expected_owned):
    from playwright.sync_api import ElementHandle

    table = fixture(page, total=601, selected=100)
    old_query = ElementHandle.query_selector
    old_eval_handle = ElementHandle.evaluate_handle
    old_evaluate = ElementHandle.evaluate
    old_dispose = driver._dispose_table_handle
    legacy_queries, owned_handles, final_checks, disposed = [], [], [], []
    selector = '.p-paginator-prev:not([disabled]):not(.p-disabled)'

    def track_query(self, value):
        if value == selector:
            legacy_queries.append(value)
        return old_query(self, value)

    def track_handle(self, expression, arg=None):
        result = old_eval_handle(self, expression, arg)
        if expression == driver.OWNED_PREVIOUS_CONTROL_JS:
            assert arg == selector
            owned_handles.append(result)
        return result

    def track_evaluate(self, expression, arg=None):
        if expression == driver.OWNED_PREVIOUS_PRESENT_JS:
            assert arg == selector
            final_checks.append(arg)
        return old_evaluate(self, expression, arg)

    def track_dispose(handle):
        if any(handle is item for item in owned_handles):
            disposed.append(handle)
        return old_dispose(handle)

    monkeypatch.setattr(ElementHandle, 'query_selector', track_query)
    monkeypatch.setattr(ElementHandle, 'evaluate_handle', track_handle)
    monkeypatch.setattr(ElementHandle, 'evaluate', track_evaluate)
    monkeypatch.setattr(driver, '_dispose_table_handle', track_dispose)
    result = driver.capture_table(page, table, 3, 100, max_page_size=limit)
    assert_rows(result, 601)
    assert len(legacy_queries) == expected_legacy
    assert len(owned_handles) == expected_owned
    assert len(disposed) == expected_owned
    assert len(final_checks) == (1 if limit >= 250 else 0)
    assert page.evaluate('moves') == ceil(601 / limit) - 1


def test_large_previous_owned_handle_refuses_disappearing_control_before_click(
        page, monkeypatch):
    table = fixture(page, total=601, selected=500)
    page.evaluate("""() => {
        const first = document.querySelector('.p-paginator-first');
        const previous = document.createElement('button');
        previous.className = 'p-paginator-prev';
        first.after(previous);
    }""")
    original = driver._click_table_paginator
    original_dispose = driver._dispose_table_handle
    disposed = []

    def disappear_before_click(control, container, check_cancel):
        if control.evaluate("(e)=>e.matches('.p-paginator-prev')"):
            page.evaluate("document.querySelector('.p-paginator-prev').remove()")
        return original(control, container, check_cancel)

    def tracked_dispose(handle):
        disposed.append(handle)
        return original_dispose(handle)

    monkeypatch.setattr(driver, '_click_table_paginator', disappear_before_click)
    monkeypatch.setattr(driver, '_dispose_table_handle', tracked_dispose)
    with pytest.raises(RuntimeError, match='Unavailable or unsupported pagination control'):
        driver.capture_table(page, table, 3, 100, max_page_size=500)
    assert page.evaluate('moves') == 0  # Neither speculative click nor retry.
    assert len(disposed) >= 3  # Original table, owner and owned Previous.


def test_large_previous_probe_rejects_nested_foreign_control(page):
    table = fixture(page, total=601, selected=500)
    page.evaluate("""() => {
        const foreign = document.createElement('p-table');
        const previous = document.createElement('button');
        previous.className = 'p-paginator-prev';
        foreign.append(previous);
        document.querySelector('p-table').append(foreign);
    }""")
    # A nested paginator may match the selector, but cannot belong to
    # the original owner. The old guarded click must still reject it.
    with pytest.raises(RuntimeError, match='Unavailable or unsupported pagination control'):
        driver.capture_table(page, table, 3, 100, max_page_size=500)
    assert page.evaluate('moves') == 0


def test_large_previous_owned_handle_disappearing_at_panel_omits_table(
        page, monkeypatch):
    fixture(page, total=601, selected=500)
    page.evaluate("""() => {
        const first = document.querySelector('.p-paginator-first');
        const previous = document.createElement('button');
        previous.className = 'p-paginator-prev';
        first.after(previous);
    }""")
    original = driver._click_table_paginator

    def disappear_before_click(control, container, check_cancel):
        if control.evaluate("(e)=>e.matches('.p-paginator-prev')"):
            page.evaluate("document.querySelector('.p-paginator-prev').remove()")
        return original(control, container, check_cancel)

    monkeypatch.setattr(driver, '_click_table_paginator', disappear_before_click)
    result = capture(page)
    assert not result['capture_complete']
    assert all(table == {} for section in result['sections'] for table in section['tables'])
    assert any(e['message'] == 'capture_failed' and
               e['object'] == 'L3/table 1' for e in result['errors'])
    assert page.evaluate('moves') == 0


def test_large_previous_owned_lookup_rejects_detached_owner(page):
    from playwright.sync_api import Error as PlaywrightError

    table = fixture(page, total=601, selected=500)
    owner = table.element_handle().evaluate_handle(
        "e=>e.closest('p-table')")
    try:
        page.evaluate("document.querySelector('p-table').remove()")
        with pytest.raises(PlaywrightError):
            owner.evaluate_handle(driver.OWNED_PREVIOUS_CONTROL_JS,
                                  '.p-paginator-prev:not([disabled]):not(.p-disabled)')
        with pytest.raises(PlaywrightError):
            owner.evaluate(driver.OWNED_PREVIOUS_PRESENT_JS,
                           '.p-paginator-prev:not([disabled]):not(.p-disabled)')
    finally:
        owner.dispose()


def test_large_previous_owned_handle_disposed_on_cancel(page, monkeypatch):
    from playwright.sync_api import ElementHandle

    table = fixture(page, total=601, selected=500)
    page.evaluate("""() => {
        const first = document.querySelector('.p-paginator-first');
        const prev = document.createElement('button');
        prev.className = 'p-paginator-prev';
        first.after(prev);
        const drawOriginal = window.draw;
        window.draw = () => {drawOriginal();prev.disabled = at === 0;};
        first.onclick = () => {moves++;at=2;draw();};
        prev.onclick = () => {moves++;at--;draw();};
        at=4;draw();
    }""")
    old_eval_handle = ElementHandle.evaluate_handle
    old_dispose = driver._dispose_table_handle
    old_click = driver._click_table_paginator
    owned, disposed = [], []

    def track_handle(self, expression, arg=None):
        h = old_eval_handle(self, expression, arg)
        if expression == driver.OWNED_PREVIOUS_CONTROL_JS:
            owned.append(h)
        return h

    def track_dispose(h):
        if any(h is x for x in owned):
            disposed.append(h)
        return old_dispose(h)

    def stop_during_previous_click(control, container, check_cancel):
        if control.evaluate("(e)=>e.matches('.p-paginator-prev')"):
            raise driver.CaptureCancelled('synthetic stop before Previous click')
        return old_click(control, container, check_cancel)

    monkeypatch.setattr(ElementHandle, 'evaluate_handle', track_handle)
    monkeypatch.setattr(driver, '_dispose_table_handle', track_dispose)
    monkeypatch.setattr(driver, '_click_table_paginator', stop_during_previous_click)
    with pytest.raises(driver.CaptureCancelled, match='synthetic stop before Previous click'):
        driver.capture_table(page, table, 3, 100, max_page_size=500)
    assert page.evaluate('moves') == 1  # First dispatched, no Previous click.
    assert len(owned) == len(disposed) == 1


def test_large_previous_page_limit_retains_guard_with_owner_bool_lookup(page):
    table = fixture(page, total=1501, selected=500)
    page.evaluate("""() => {
        const first = document.querySelector('.p-paginator-first');
        const prev = document.createElement('button');
        prev.className = 'p-paginator-prev';
        first.after(prev);
        const drawOriginal=window.draw;
        window.draw=()=>{drawOriginal();prev.disabled=at===0;};
        first.onclick=()=>{moves++;at=2;draw();};
        prev.onclick=()=>{moves++;at--;draw();};
        at=2;draw();
    }""")
    with pytest.raises(RuntimeError, match='Table reset page limit 1 reached'):
        driver.capture_table(page, table, 3, max_pages=1, max_page_size=500)
    assert page.evaluate('moves') == 2  # First + bounded Previous only.


def test_large_dom_reset_stop_preserves_original_cancel_and_emits_bounded_elapsed(
        page, tmp_path):
    table = fixture(page, total=601, selected=500)
    page.evaluate("""() => {
        const first = document.querySelector('.p-paginator-first');
        const prev = document.createElement('button');
        prev.className = 'p-paginator-prev';
        first.after(prev);
        const drawOriginal = window.draw;
        window.draw = () => { drawOriginal(); prev.disabled = at === 0; };
        first.onclick = () => { moves++; at = 2; draw(); };
        prev.onclick = () => { moves++; at--; draw(); };
        at = 4;
        draw();
    }""")

    def cancel_after_first_previous():
        if page.evaluate('moves') >= 2:
            raise driver.CaptureCancelled('synthetic stop')

    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(driver.CaptureCancelled):
            driver.capture_table(page, table, 3, 100,
                                 check_cancel=cancel_after_first_previous,
                                 max_page_size=500)
        assert log.flush()
    assert page.evaluate('moves') == 2
    timing = [row for row in records(tmp_path)
              if row['event'] == 'table.reset_timing']
    steps = {row['table_reset_step']: row for row in timing}
    assert steps['previous_rewind']['count'] == 1
    # Stop is now honoured immediately after the Previous click, before the
    # overlay wait and the state verification, so only one iteration runs.
    assert steps['previous_stop_check']['count'] == 1
    assert steps['previous_lookup']['count'] == 1
    assert steps['previous_click']['count'] == 1
    assert 'previous_idle' not in steps
    assert 'previous_verify' not in steps
    assert 'previous_limit_lookup' not in steps
    assert all(row['duration_ms'] >= 0 for row in timing)


def test_optional_dom_rpc_probe_disabled_by_default_avoids_extra_browser_calls(
        page, monkeypatch, tmp_path):
    from playwright.sync_api import ElementHandle

    monkeypatch.delenv('SPT_DIAG_DOM_RPC_PROBE', raising=False)
    table = fixture(page, total=601, selected=500)
    original_evaluate = ElementHandle.evaluate

    def track_evaluate(self, expression, arg=None):
        if expression == driver.DOM_RPC_TIMING_JS:
            raise AssertionError('Diagnostic-only RPC must remain disabled by default')
        return original_evaluate(self, expression, arg)

    monkeypatch.setattr(ElementHandle, 'evaluate', track_evaluate)
    with d.session(tmp_path, 'worker') as log:
        result = driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    assert_rows(result, 601)
    assert not [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']


def test_optional_dom_rpc_probe_records_renderer_and_host_residual_without_business_values(
        page, monkeypatch, tmp_path):
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    table = fixture(page, total=601, selected=500)
    with d.session(tmp_path, 'worker') as log:
        result = driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    assert_rows(result, 601)
    rows = [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']
    assert len(rows) == 2
    assert [r['table_rpc_stage'] for r in rows] == [
        'before_previous_lookup', 'before_previous_limit_lookup']
    assert [r['table_rpc_state'] for r in rows] == ['absent', 'absent']
    assert all(r['form_ordinal'] == 1 and r['table_ordinal'] == 3 for r in rows)
    for row in rows:
        assert row['duration_ms'] >= row['table_rpc_renderer_ms'] >= 0
        assert row['table_rpc_residual_ms'] >= 0
        assert abs(row['duration_ms'] - row['table_rpc_renderer_ms'] -
                   row['table_rpc_residual_ms']) <= 0.03
        assert not {'selector', 'html', 'url', 'body', 'rows', 'marker', 'name'} & row.keys()


def test_optional_dom_rpc_probe_present_previous_still_preserves_rewind(
        page, monkeypatch, tmp_path):
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    table = fixture(page, total=601, selected=500)
    page.evaluate("""() => {
        const first = document.querySelector('.p-paginator-first');
        const prev = document.createElement('button');
        prev.className = 'p-paginator-prev';
        first.after(prev);
        const originalDraw = window.draw;
        window.draw = () => {originalDraw();prev.disabled = at === 0;};
        first.onclick = () => {moves++;at=2;draw();};
        prev.onclick = () => {moves++;at--;draw();};
        at = 4;draw();
    }""")
    with d.session(tmp_path, 'worker') as log:
        result = driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    assert_rows(result, 601)
    assert page.evaluate('moves') == 4  # First + two Previous + Next.
    rows = [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']
    assert len(rows) == 2  # Never one RPC per Previous click.
    assert [r['table_rpc_state'] for r in rows] == ['present', 'absent']
    assert [r['table_rpc_stage'] for r in rows] == [
        'before_previous_lookup', 'before_previous_limit_lookup']


def test_optional_dom_rpc_probe_failures_never_block_original_capture(
        page, monkeypatch, tmp_path):
    from playwright.sync_api import ElementHandle

    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    table = fixture(page, total=601, selected=500)
    original = ElementHandle.evaluate
    secret = 'SYNTHETIC_PRIVATE_DOM_TIMING_SENTINEL'

    def fail_only_diagnostic(self, expression, arg=None):
        if expression == driver.DOM_RPC_TIMING_JS:
            raise RuntimeError(secret)
        return original(self, expression, arg)

    monkeypatch.setattr(ElementHandle, 'evaluate', fail_only_diagnostic)
    with d.session(tmp_path, 'worker') as log:
        result = driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    assert_rows(result, 601)
    rows = [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']
    assert len(rows) == 2
    assert all(r['table_rpc_state'] == 'error' and 'error' in r for r in rows)
    import json
    assert secret not in json.dumps(records(tmp_path))


@pytest.mark.parametrize('stage,seconds_left,simulated_rpc_seconds', [
    ('before_previous_lookup', 30.01, 36.99),
    ('before_previous_lookup', 119.9, 130),
    # 120.1s is above the *first* probe guard but below the stricter
    # 150s *final* guard; a modeled 130s RPC must not be dispatched.
    ('before_previous_limit_lookup', 120.1, 130),
    ('before_previous_limit_lookup', 149.9, 151),
])
def test_optional_dom_rpc_probe_skips_unsafe_budget_before_dispatch(
        monkeypatch, tmp_path, stage, seconds_left, simulated_rpc_seconds):
    import time

    class SlowOwner:
        def evaluate(self, _expression, _arg):
            raise AssertionError('A slow diagnostic RPC must have been skipped')

    assert seconds_left < simulated_rpc_seconds
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    with d.session(tmp_path, 'worker') as log:
        driver._observe_dom_rpc_delay(
            SlowOwner(), '.p-paginator-prev:not([disabled]):not(.p-disabled)',
            stage=stage, ordinal=3, max_page_size=500,
            capture_deadline=time.monotonic() + seconds_left, check_cancel=None)
        assert log.flush()
    assert not [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']


def test_optional_dom_rpc_probe_small_tables_have_no_extra_browser_calls(
        page, monkeypatch, tmp_path):
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    table = fixture(page, total=101, selected=100)
    with d.session(tmp_path, 'worker') as log:
        result = driver.capture_table(page, table, 1, 100, max_page_size=100)
        assert log.flush()
    assert_rows(result, 101)
    assert not [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']


def test_optional_dom_rpc_probe_preserves_stop_before_browser_rpc(
        monkeypatch, tmp_path):
    import time

    class Owner:
        def evaluate(self, _expression, _arg):
            raise AssertionError('Stop must win before diagnostic browser RPC')

    def stop():
        raise driver.CaptureCancelled('synthetic stop signal')

    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(driver.CaptureCancelled, match='synthetic stop signal'):
            driver._observe_dom_rpc_delay(
                Owner(), '.p-paginator-prev:not([disabled]):not(.p-disabled)',
                stage='before_previous_lookup', ordinal=3, max_page_size=500,
                capture_deadline=time.monotonic() + 170,
                check_cancel=stop)
        assert log.flush()
    assert not [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']


def test_optional_dom_rpc_probe_requires_active_diagnostic_session(
        monkeypatch):
    import time

    class Owner:
        def evaluate(self, _expression, _arg):
            raise AssertionError('No probe without an active diagnostic session')

    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    driver._observe_dom_rpc_delay(
        Owner(), '.p-paginator-prev:not([disabled]):not(.p-disabled)',
        stage='before_previous_lookup', ordinal=3, max_page_size=500,
        capture_deadline=time.monotonic() + 170, check_cancel=None)


def test_optional_dom_rpc_probe_eligible_guard_still_includes_rpc_without_timeout(
        monkeypatch, tmp_path):
    import time

    class FastOwner:
        def evaluate(self, expression, selector):
            assert expression == driver.DOM_RPC_TIMING_JS
            assert selector == '.p-paginator-prev:not([disabled]):not(.p-disabled)'
            return {'status': 'absent', 'renderer_ms': 0.01}

    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    for stage in ('before_previous_lookup', 'before_previous_limit_lookup'):
        with d.session(tmp_path, 'worker') as log:
            driver._observe_dom_rpc_delay(
                FastOwner(), '.p-paginator-prev:not([disabled]):not(.p-disabled)',
                stage=stage, ordinal=3, max_page_size=500,
                capture_deadline=time.monotonic() + (
                    driver.DOM_RPC_DIAGNOSTIC_MIN_REMAINING_SECONDS[stage] + 1),
                check_cancel=None)
            assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']
    assert events and all(e['table_rpc_state'] == 'absent' for e in events)
    # This verifies only the guard; an RPC exceeding the remaining time
    # cannot be interrupted by a synchronous Playwright evaluate.


def test_optional_dom_rpc_probe_skipped_on_full_synthetic_capture_preserves_rows(
        page, monkeypatch, tmp_path):
    from playwright.sync_api import ElementHandle

    table = fixture(page, total=601, selected=500)
    monkeypatch.setenv('SPT_DIAG_DOM_RPC_PROBE', '1')
    # Both stages fail their pre-dispatch threshold, so no extra RPC may
    # perturb the original source capture or completion decision.
    monkeypatch.setattr(driver, 'DOM_RPC_DIAGNOSTIC_MIN_REMAINING_SECONDS',
                        {'before_previous_lookup': 181,
                         'before_previous_limit_lookup': 181})
    original = ElementHandle.evaluate

    def fail_if_probed(self, expression, arg=None):
        if expression == driver.DOM_RPC_TIMING_JS:
            raise AssertionError('Disallowed probe dispatched')
        return original(self, expression, arg)

    monkeypatch.setattr(ElementHandle, 'evaluate', fail_if_probed)
    with d.session(tmp_path, 'worker') as log:
        result = driver.capture_table(page, table, 3, 100, max_page_size=500)
        assert log.flush()
    assert_rows(result, 601)
    assert not [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']


def test_passive_large_rpc_timing_records_existing_calls_without_an_extra_rpc(
        page, tmp_path, monkeypatch):
    from collections import Counter
    from playwright.sync_api import ElementHandle

    monkeypatch.delenv('SPT_DIAG_DOM_RPC_PROBE', raising=False)
    monkeypatch.delenv('SPT_DIAG_HOST_CPU', raising=False)
    real_evaluate = ElementHandle.evaluate
    real_handle = ElementHandle.evaluate_handle
    real_query = ElementHandle.query_selector
    calls = Counter()

    def tracked_evaluate(self, expression, arg=None):
        assert expression != driver.DOM_RPC_TIMING_JS
        calls['evaluate'] += 1
        return real_evaluate(self, expression, arg)

    def tracked_handle(self, expression, arg=None):
        calls['evaluate_handle'] += 1
        return real_handle(self, expression, arg)

    def tracked_query(self, expression):
        calls['query_selector'] += 1
        return real_query(self, expression)

    monkeypatch.setattr(ElementHandle, 'evaluate', tracked_evaluate)
    monkeypatch.setattr(ElementHandle, 'evaluate_handle', tracked_handle)
    monkeypatch.setattr(ElementHandle, 'query_selector', tracked_query)

    table = fixture(page, total=601, selected=500)
    assert_rows(driver.capture_table(page, table, 3, 100, max_page_size=500), 601)
    uninstrumented = calls.copy()
    calls.clear()
    # Opt in the child-CPU observer with fake local OS counters; the browser
    # method-call inventory must remain byte-for-byte unchanged.
    monkeypatch.setenv('SPT_DIAG_HOST_CPU', '1')
    monkeypatch.setattr(driver.owned_process_cpu, 'supported', lambda: True)
    snapshots = []

    def fake_process_sample():
        n = len(snapshots)
        snapshots.append(n)
        return {421: (100, 10_000 + n * 1000, 1),
                422: (200, 20_000 + n * 2000, 2)}

    monkeypatch.setattr(driver.owned_process_cpu, 'snapshot', fake_process_sample)
    table = fixture(page, total=601, selected=500)
    with d.session(tmp_path, 'worker') as log:
        assert_rows(driver.capture_table(page, table, 3, 100, max_page_size=500), 601)
        assert log.flush()
    # Logging only: exactly the same set of original Playwright method calls.
    assert calls == uninstrumented
    rows = [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']
    assert 4 <= len(rows) <= driver.PASSIVE_RPC_MAX_EVENTS_PER_TABLE
    assert {'pilot_label_lookup', 'previous_lookup', 'previous_limit_lookup',
            'initial_snapshot', 'cursor_init', 'cursor_turn'} <= {
                r['table_existing_rpc_stage'] for r in rows}
    assert all(r['table_existing_rpc_outcome'] == 'returned' for r in rows)
    assert all(r['form_ordinal'] == 1 and r['table_ordinal'] == 3 for r in rows)
    assert all(r['duration_ms'] >= 0 and r['table_rpc_thread_cpu_ms'] >= 0
               for r in rows)
    assert not [r for r in records(tmp_path) if r['event'] == 'table.browser_rpc_probe']
    cpu_rows = [r for r in rows if r.get('table_host_cpu_state') == 'paired']
    assert len(cpu_rows) >= 4
    pilot = [r for r in cpu_rows if r['table_existing_rpc_stage'] == 'pilot_label_lookup']
    assert len(pilot) == 1
    assert all(r['table_rpc_direct_child_cpu_ms'] == 0.1
               and r['table_rpc_nested_child_cpu_ms'] == 0.2 for r in cpu_rows)
    assert len(snapshots) == 2 * len(cpu_rows)


def test_passive_rpc_records_raised_call_without_changing_original_exception(
        tmp_path):
    secret = 'SYNTHETIC_PRIVATE_RPC_EXCEPTION'
    slots = [0]

    def synthetic_call(should_fail):
        if should_fail:
            raise RuntimeError(secret)
        return None

    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(RuntimeError, match=secret):
            with driver._timed_existing_rpc('cursor_snapshot', 3, 500, slots):
                synthetic_call(True)
        assert log.flush()
    rows = [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']
    assert len(rows) == 1
    assert rows[0]['table_existing_rpc_outcome'] == 'raised'
    import json
    assert secret not in json.dumps(rows)


def test_passive_rpc_stop_and_record_cap_preserve_bounded_diagnostics(tmp_path):
    slots = [0]

    def synthetic_stop(cancelled):
        if cancelled:
            raise driver.CaptureCancelled('synthetic stop')
        return None

    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(driver.CaptureCancelled):
            with driver._timed_existing_rpc('cursor_poll', 3, 500, slots):
                synthetic_stop(True)
        assert log.flush()
        slots[0] = driver.PASSIVE_RPC_MAX_EVENTS_PER_TABLE
        with driver._timed_existing_rpc('cursor_advance', 3, 500, slots):
            pass
        assert log.flush()
    rows = [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']
    assert len(rows) == 1
    assert rows[0]['table_existing_rpc_outcome'] == 'raised'
    assert slots[0] == driver.PASSIVE_RPC_MAX_EVENTS_PER_TABLE


def test_passive_rpc_disabled_for_small_tables_even_with_diagnostics(page, tmp_path):
    table = fixture(page, total=101, selected=100)
    with d.session(tmp_path, 'worker') as log:
        assert_rows(driver.capture_table(page, table, 1, 100, max_page_size=100),
                    101)
        assert log.flush()
    assert not [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']


def test_host_cpu_sampler_opt_in_bounded_on_raised_and_unavailable(
        tmp_path, monkeypatch):
    secret = 'SYNTHETIC_CANCEL_PRIVATE_VALUE'
    monkeypatch.setenv('SPT_DIAG_HOST_CPU', '1')
    monkeypatch.setattr(driver.owned_process_cpu, 'supported', lambda: True)
    samples = []

    def fake_snapshot():
        samples.append(None)
        return {91: (2, 10000 + len(samples) * 1000, 1)}

    monkeypatch.setattr(driver.owned_process_cpu, 'snapshot', fake_snapshot)
    slots, host_slots = [0], {}
    with d.session(tmp_path, 'worker') as log:
        def synthetic_stop():
            raise driver.CaptureCancelled(secret)

        with pytest.raises(driver.CaptureCancelled):
            with driver._timed_existing_rpc('cursor_snapshot', 3, 500,
                                            slots, host_slots):
                synthetic_stop()
        for _ in range(5):
            with driver._timed_existing_rpc('cursor_snapshot', 3, 500,
                                            slots, host_slots):
                pass
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']
    assert len(events) == 6
    assert events[0]['table_existing_rpc_outcome'] == 'raised'
    assert [e.get('table_host_cpu_state') for e in events] == [
        'paired', 'paired', 'paired', None, None, None]
    assert host_slots['cursor_snapshot'] == 3
    assert len(samples) == 6
    import json
    assert secret not in json.dumps(events)


def test_pilot_label_host_cpu_unavailable_preserves_stop_and_privacy(
        tmp_path, monkeypatch):
    secret = 'SYNTHETIC_PILOT_PRIVATE_STOP'
    monkeypatch.setenv('SPT_DIAG_HOST_CPU', '1')
    monkeypatch.setattr(driver.owned_process_cpu, 'supported', lambda: True)
    monkeypatch.setattr(driver.owned_process_cpu, 'snapshot', lambda: None)
    def synthetic_stop():
        raise driver.CaptureCancelled(secret)

    with d.session(tmp_path, 'worker') as log:
        with pytest.raises(driver.CaptureCancelled, match=secret):
            with driver._timed_existing_rpc('pilot_label_lookup', 3, 500,
                                            [0], {}):
                synthetic_stop()
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']
    assert len(events) == 1
    assert events[0]['table_existing_rpc_stage'] == 'pilot_label_lookup'
    assert events[0]['table_existing_rpc_outcome'] == 'raised'
    assert events[0]['table_host_cpu_state'] == 'unavailable'
    assert 'table_rpc_direct_child_cpu_ms' not in events[0]
    assert 'table_rpc_nested_child_cpu_ms' not in events[0]
    import json
    assert secret not in json.dumps(events)


def test_host_cpu_sampler_missing_process_data_does_not_invent_cpu(
        tmp_path, monkeypatch):
    monkeypatch.setenv('SPT_DIAG_HOST_CPU', '1')
    monkeypatch.setattr(driver.owned_process_cpu, 'supported', lambda: True)
    monkeypatch.setattr(driver.owned_process_cpu, 'snapshot', lambda: None)
    with d.session(tmp_path, 'worker') as log:
        with driver._timed_existing_rpc('previous_lookup', 3, 500, [0], {}):
            pass
        assert log.flush()
    events = [r for r in records(tmp_path) if r['event'] == 'table.existing_rpc_timing']
    assert len(events) == 1
    assert events[0]['table_host_cpu_state'] == 'unavailable'
    assert 'table_rpc_direct_child_cpu_ms' not in events[0]
    assert 'table_rpc_nested_child_cpu_ms' not in events[0]
