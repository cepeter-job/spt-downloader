"""Five-form value-free PPh21 observation; absent feature fails, never skips."""
import hashlib
import importlib
import importlib.util

import pytest

from coretax_json import JsonSafetyError
from masa_json_fixtures import SCOPE
from support.pph21_observer_fixture import (ARTICLE, BUILD, FIRST, FORMS, GRIDS, INDUK_CONTROLS,
                                    MAIN, TOTAL, browser as browser, observed)


def feature(monkeypatch):
    name = 'coretax_pph21_observer'
    assert importlib.util.find_spec(name) is not None, 'PPh21 observer is not implemented'
    module = importlib.import_module(name)
    from conftest import pin_override
    pin_override(monkeypatch, {MAIN: hashlib.sha256(BUILD).hexdigest(),
                              ARTICLE: hashlib.sha256(BUILD).hexdigest()})
    monkeypatch.setattr(module, '_auto_refresh_build_pins', lambda *a, **kw: None)
    return module.observe_pph21_forms


def assert_no_values_or_actions(fixture):
    assert fixture.page.evaluate('window.valueReads') == 0
    assert fixture.page.evaluate('window.forbiddenClicks') == 0
    assert not fixture.unexpected


def test_fixture_itself_loads_and_captures_a_primary_without_product_observer(browser, tmp_path):
    with observed(browser, tmp_path) as (fixture, capture):
        assert len(fixture.page.locator('[data-main-panel]').all()) == 5
        assert fixture.page.locator('ui-grid').count() == 7
        assert len(capture.request_observations()) == 1
        assert_no_values_or_actions(fixture)


@pytest.mark.parametrize('expression', ["document.querySelector('input').value",
    "document.querySelector('input').checked", "document.querySelector('textarea').value",
    "document.querySelector('tbody td').textContent", "document.querySelector('tfoot td').innerText"])
def test_fixture_getter_traps_reject_attempted_business_value_reads(browser, tmp_path, expression):
    from playwright.sync_api import Error
    with observed(browser, tmp_path) as (fixture, capture):
        with pytest.raises(Error, match='DOM values forbidden'):
            fixture.page.evaluate('() => ' + expression)
        assert fixture.page.evaluate('window.valueReads') == 1
        assert fixture.page.evaluate('window.forbiddenClicks') == 0
        assert not fixture.unexpected


def test_complete_observation_five_forms_seven_grids(browser, tmp_path, monkeypatch):
    observe = feature(monkeypatch)
    with observed(browser, tmp_path) as (fixture, capture):
        forms = observe(fixture.page, fixture.record, SCOPE, capture, max_pages=5)
        assert forms is not None and [f['name'] for f in forms] == list(FORMS)
        grids = [table for form in forms for table in form['tables'] if 'endpoint' in table]
        assert [table['name'] for table in grids] == GRIDS
        posted = [event for event in capture.request_observations() if event['url'].endswith('-grid')]
        assert posted[0]['request_json']['First'] == FIRST
        for table in grids:
            assert [page['offset'] for page in table['pages']] == [0, FIRST]
            assert table['source_total'] == TOTAL
            assert all(page['sequences'] for page in table['pages'])
            if table['name'] in ('l1b-bpa1', 'l2-bpa1'):
                assert table['footer_spans'] == []
        induk = forms[0]
        assert induk['primary']['requests']
        assert induk['builds'] == {MAIN: hashlib.sha256(BUILD).hexdigest(), ARTICLE: hashlib.sha256(BUILD).hexdigest()}
        assert induk['locale'] == 'id-ID' and induk['timezone'] == 'Asia/Jakarta'
        controls = [c['field'] for c in induk['fields'] if c['field'] in INDUK_CONTROLS]
        assert controls == list(INDUK_CONTROLS)
        assert all(c['tag'] == 'P-INPUTNUMBER' for c in induk['fields'])
        assert len(induk['tables']) == 4
        assert [field for table in induk['tables'] for row in table['row_fields'] for field in row] == list(INDUK_CONTROLS)
        assert all('value' not in c for c in induk['fields'])
        assert_no_values_or_actions(fixture)
        assert capture.drain()['complete']


def test_status_selected_text_getter_is_independently_trapped(browser, tmp_path):
    from playwright.sync_api import Error
    with observed(browser, tmp_path, defect='with-status') as (fixture, capture):
        with pytest.raises(Error, match='DOM values forbidden'):
            fixture.page.evaluate("() => document.querySelector('ui-dropdown .p-dropdown-label').textContent")
        assert fixture.page.evaluate('window.valueReads') == 1


def test_status_custom_control_is_bound_from_static_structure_without_selected_text(browser, tmp_path, monkeypatch):
    observe = feature(monkeypatch)
    with observed(browser, tmp_path, defect='with-status') as (fixture, capture):
        forms = observe(fixture.page, fixture.record, SCOPE, capture, max_pages=5)
        assert forms is not None
        controls = [f for f in forms[0]['fields'] if f['field'] == 'Status']
        assert len(controls) == 1
        assert controls[0]['label'] == 'Status SPT' and controls[0]['group'] == 'HEADER'
        assert controls[0]['tag'] == 'UI-DROPDOWN'
        assert_no_values_or_actions(fixture)


@pytest.mark.parametrize('defect', ['missing-form', 'extra-form', 'changed-build',
                                     'invalid-group', 'extra-ui-grid', 'missing-request',
                                     'unknown-status-label', 'ambiguous-status'])
def test_unsupported_structure_never_becomes_native_coverage(browser, tmp_path, monkeypatch, defect):
    observe = feature(monkeypatch)
    with observed(browser, tmp_path, defect=defect) as (fixture, capture):
        assert observe(fixture.page, fixture.record, SCOPE, capture, max_pages=5) is None
        assert_no_values_or_actions(fixture)


@pytest.mark.parametrize('defect,gate', [
    ('missing-form', 'tab_set'),
    ('extra-form', 'tab_set'),
    ('changed-build', 'build_digest'),
    ('invalid-group', 'table_shape'),
    ('extra-ui-grid', 'grid_structure'),
    ('unknown-status-label', 'fields'),
    ('ambiguous-status', 'fields'),
])
def test_observer_gate_records_which_strict_gate_refused(browser, tmp_path, monkeypatch, defect, gate):
    from spt_desktop import diagnostics
    from test_diagnostics import records
    observe = feature(monkeypatch)
    root = tmp_path / 'diag'
    with diagnostics.session(root, 'worker') as log:
        with observed(browser, tmp_path, defect=defect) as (fixture, capture):
            assert observe(fixture.page, fixture.record, SCOPE, capture, max_pages=5) is None
        assert log.flush()
    gates = [row for row in records(root) if row['event'] == 'pph21.observer_gate']
    assert [row['pph21_observer_gate'] for row in gates] == [gate]


@pytest.mark.parametrize('defect', ['foreign-request', 'unauthorized', 'forbidden'])
def test_identity_and_authorization_failures_never_become_dom_fallback(browser, tmp_path, monkeypatch, defect):
    observe = feature(monkeypatch)
    with observed(browser, tmp_path, defect=defect) as (fixture, capture):
        with pytest.raises(JsonSafetyError):
            observe(fixture.page, fixture.record, SCOPE, capture, max_pages=5)
        assert_no_values_or_actions(fixture)

@pytest.mark.parametrize('defect', [None, 'branch-header'])
def test_native_observer_binds_owned_branch_summary_without_reading_values(browser, tmp_path, monkeypatch, defect):
    from coretax_pph21_json_bindings import BRANCH_SUMMARY_ENDPOINT, BRANCH_SUMMARY_NAME
    observe = feature(monkeypatch)
    with observed(browser, tmp_path, native=True, branch_summary=True, defect=defect) as (fixture, capture):
        forms = observe(fixture.page, fixture.record, SCOPE, capture)
        assert_no_values_or_actions(fixture)
        if defect:
            assert forms is None
        else:
            assert forms[-1]['name'] == BRANCH_SUMMARY_NAME
            table, = forms[-1]['tables']
            assert table['endpoint'] == BRANCH_SUMMARY_ENDPOINT
            assert table['source_total'] == 1
            assert table['requests'][0]['request_json'] == {'ReturnSheetRecordId': fixture.record['record_id']}

@pytest.mark.parametrize('summary', [False, True])
def test_observer_accepts_reordered_owned_tabs(browser, tmp_path, monkeypatch, summary):
    observe = feature(monkeypatch)
    with observed(browser, tmp_path, native=True, branch_summary=summary) as (fixture, capture):
        fixture.page.evaluate("""() => {
            const nav = document.querySelector('.p-tabview-nav');
            for (const item of [...nav.children].reverse()) nav.appendChild(item);
        }""")
        forms = observe(fixture.page, fixture.record, SCOPE, capture)
        assert forms is not None
        assert [form['name'] for form in forms] == list(reversed(
            ['Induk', 'L-IA', 'L-IB', 'L-II', 'L-III'] + (['Branch ID Summary'] if summary else [])))
        assert_no_values_or_actions(fixture)


@pytest.mark.parametrize('defect,reason', [
    (None, None),
    ('duplicate-label', 'status_label_ambiguous'),
    ('wrong-label', 'status_caption'),
    ('second-dropdown', 'status_owner'),
    ('other-control', 'status_owner'),
    ('hidden-label', 'status_label_ambiguous'),
    ('nested-group', 'status_owner'),
])
def test_owned_status_wrapped_static_label(browser, tmp_path, monkeypatch, defect, reason):
    """Exercise only static header ownership; never read dropdown selection."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    observe = feature(monkeypatch)
    log_root = tmp_path / 'wrapped-status-diag'
    with diagnostics.session(log_root, 'worker') as log:
        with observed(browser, tmp_path, defect='with-status') as (fixture, capture):
            fixture.page.evaluate("""defect => {
                const dropdown = document.querySelector('rshshr-art2126-main-form ui-dropdown');
                const row = dropdown.closest('.form-group');
                const label = row.querySelector(':scope > label');
                const wrapper = document.createElement('div');
                row.insertBefore(wrapper, label);
                wrapper.appendChild(label);
                if (defect === 'duplicate-label') wrapper.appendChild(label.cloneNode(true));
                if (defect === 'wrong-label') label.textContent = 'UNREVIEWED STATUS';
                if (defect === 'second-dropdown') row.appendChild(dropdown.cloneNode(true));
                if (defect === 'other-control') row.appendChild(document.createElement('input'));
                if (defect === 'hidden-label') label.hidden = true;
                if (defect === 'nested-group') wrapper.className = 'form-group';
            }""", defect)
            forms = observe(fixture.page, fixture.record, SCOPE, capture, max_pages=5)
            assert_no_values_or_actions(fixture)
            if reason is None:
                assert forms is not None
                status, = [field for field in forms[0]['fields'] if field['field'] == 'Status']
                assert status == {'field': 'Status', 'label': 'Status SPT', 'group': 'HEADER',
                                  'column_label': '', 'tag': 'UI-DROPDOWN'}
            else:
                assert forms is None
        assert log.flush()
    gates = [row for row in records(log_root) if row['event'] == 'pph21.observer_gate']
    if reason is None:
        assert not gates
    else:
        gate, = gates
        assert gate['pph21_observer_gate'] == 'fields'
        assert gate['pph21_form'] == 'induk'
        assert gate['pph21_field_refusal'] == reason
        assert 'UNREVIEWED STATUS' not in str(gate)


@pytest.mark.parametrize('defect', [
    None, 'combined-filter', 'foreign-paginator', 'duplicate-paginator', 'named-dropdown',
    'unknown-paginator-input', 'unknown-header-input', 'unknown-table-input', 'named-jump-input',
    'marker-on-host', 'foreign-marker', 'editable-input', 'wrong-accessible-owner',
    'wrong-grid-owner', 'top-paginator', 'second-dropdown', 'named-accessible-input',
])
def test_branch_summary_owned_navigation_is_not_a_business_field(browser, tmp_path, monkeypatch, defect):
    """Reproduce the pinned PrimeNG bottom paginator and inner styleClass contract."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    observe = feature(monkeypatch)
    log_root = tmp_path / 'branch-navigation-diag'
    accepted = defect in (None, 'combined-filter')
    with diagnostics.session(log_root, 'worker') as log:
        with observed(browser, tmp_path, native=True, branch_summary=True) as (fixture, capture):
            fixture.page.evaluate("""defect => {
                const table = document.querySelector('[data-branch-summary]');
                const parent = table.parentElement;
                const host = document.createElement('rshshr-branchid-summary-grid');
                const grid = document.createElement('ui-grid-offline');
                const tableHost = document.createElement('p-table');
                tableHost.dataset.loaded = '1';
                const widget = document.createElement('div');
                widget.className = 'p-datatable p-component';
                const wrapper = document.createElement('div');
                wrapper.className = 'p-datatable-wrapper';
                parent.insertBefore(host, table);
                host.appendChild(grid);
                grid.appendChild(tableHost);
                tableHost.appendChild(widget);
                widget.appendChild(wrapper);
                wrapper.appendChild(table);
                const paginator = document.createElement('p-paginator');
                const nav = document.createElement('div');
                nav.className = 'p-paginator p-component p-paginator-bottom';
                nav.style.display = 'block';
                nav.innerHTML = '<p-dropdown class="p-element p-inputwrapper" style="display:block">' +
                    '<div class="p-dropdown p-component p-paginator-rpp-options">' +
                    '<div class="p-hidden-accessible"><input type="text" readonly role="combobox" ' +
                    'aria-haspopup="listbox" value="DOM-NAV-TRAP"></div>' +
                    '<span class="p-dropdown-label p-inputtext">DOM-NAV-TRAP</span>' +
                    '<div class="p-dropdown-trigger" role="button"></div></div></p-dropdown>';
                paginator.appendChild(nav);
                (defect === 'foreign-paginator' ? parent : widget).appendChild(paginator);
                const dropdown = nav.querySelector('p-dropdown');
                const marker = dropdown.firstElementChild;
                const accessible = dropdown.querySelector('input');
                if (defect === 'duplicate-paginator') widget.appendChild(paginator.cloneNode(true));
                if (defect === 'named-dropdown')
                    dropdown.setAttribute('formcontrolname', 'UnexpectedBusiness');
                if (defect === 'unknown-paginator-input') nav.appendChild(document.createElement('input'));
                if (defect === 'unknown-header-input')
                    parent.insertBefore(document.createElement('input'), host);
                if (defect === 'unknown-table-input')
                    table.querySelector('td').appendChild(document.createElement('input'));
                if (defect === 'named-jump-input') {
                    const jump = document.createElement('p-inputnumber');
                    jump.className = 'p-paginator-page-input';
                    jump.innerHTML = '<input type="number" name="UnexpectedBusiness">';
                    nav.appendChild(jump);
                }
                if (defect === 'marker-on-host') {
                    marker.classList.remove('p-paginator-rpp-options');
                    dropdown.classList.add('p-paginator-rpp-options');
                }
                if (defect === 'foreign-marker') {
                    marker.classList.remove('p-paginator-rpp-options');
                    nav.appendChild(marker.cloneNode(false)).classList.add('p-paginator-rpp-options');
                }
                if (defect === 'editable-input') accessible.removeAttribute('readonly');
                if (defect === 'wrong-accessible-owner') accessible.parentElement.className = 'unreviewed';
                if (defect === 'wrong-grid-owner') parent.appendChild(tableHost);
                if (defect === 'top-paginator')
                    nav.classList.replace('p-paginator-bottom', 'p-paginator-top');
                if (defect === 'second-dropdown') nav.appendChild(dropdown.cloneNode(true));
                if (defect === 'named-accessible-input') accessible.name = 'UnexpectedBusiness';
                if (defect === 'combined-filter') {
                    const row = table.tHead.insertRow();
                    for (let i = 0; i < 17; i++) row.appendChild(document.createElement('th'));
                    row.cells[1].innerHTML = '<ui-grid-offline-filter><p-columnfilter>' +
                        '<input type="text" pInputText value="DOM-NAV-TRAP">' +
                        '</p-columnfilter></ui-grid-offline-filter>';
                }
            }""", defect)
            forms = observe(fixture.page, fixture.record, SCOPE, capture)
            assert_no_values_or_actions(fixture)
            if accepted:
                assert forms is not None
                summary = forms[-1]
                assert {f['field'] for f in summary['fields']} == {'Tin', 'TaxPeriod'}
                assert len(summary['fields']) == 2
                table, = summary['tables']
                from coretax_pph21_json_bindings import BRANCH_SUMMARY_HEADERS, BRANCH_SUMMARY_ENDPOINT
                assert table['headers'] == BRANCH_SUMMARY_HEADERS
                assert table['source_total'] == 1
                assert table['endpoint'] == BRANCH_SUMMARY_ENDPOINT
                assert table['requests'][0]['request_json'] == {'ReturnSheetRecordId': fixture.record['record_id']}
            else:
                assert forms is None
        assert log.flush()
    gates = [row for row in records(log_root) if row['event'] == 'pph21.observer_gate']
    if accepted:
        assert not gates
    else:
        gate, = gates
        assert gate['pph21_observer_gate'] == 'fields'
        assert gate['pph21_form'] == 'branch_summary'
        assert gate['pph21_field_refusal'] == (
            'unnamed_control' if defect in ('unknown-header-input', 'unknown-table-input')
            else 'branch_navigation')
        assert gate['pph21_field_location'] == (
            'panel' if defect == 'unknown-header-input' else
            'table' if defect == 'unknown-table-input' else 'paginator')
        assert 'UnexpectedBusiness' not in str(gate)
        assert 'DOM-NAV-TRAP' not in str(gate)


def test_branch_summary_evaluation_error_reports_stage_without_exception_message(browser, tmp_path, monkeypatch):
    import coretax_pph21_observer as mod
    from coretax_pph21_json_bindings import BRANCH_SUMMARY_ENDPOINT
    from spt_desktop import diagnostics
    from test_diagnostics import records

    observe = feature(monkeypatch)
    original = mod._requests

    def request_failure(observations, endpoint, *args, **kwargs):
        if endpoint == BRANCH_SUMMARY_ENDPOINT:
            raise RuntimeError('SYNTHETIC PRIVATE REQUEST MESSAGE')
        return original(observations, endpoint, *args, **kwargs)

    monkeypatch.setattr(mod, '_requests', request_failure)
    root = tmp_path / 'branch-evaluation-diag'
    with diagnostics.session(root, 'worker') as log:
        with observed(browser, tmp_path, native=True, branch_summary=True) as (fixture, capture):
            assert observe(fixture.page, fixture.record, SCOPE, capture) is None
            assert_no_values_or_actions(fixture)
        assert log.flush()
    gate, = [row for row in records(root) if row['event'] == 'pph21.observer_gate']
    assert gate['pph21_observer_gate'] == 'evaluation_error'
    assert gate['pph21_form'] == 'branch_summary'
    assert gate['pph21_eval_stage'] == 'branch_request'
    assert gate['pph21_eval_kind'] == 'other'
    assert 'SYNTHETIC PRIVATE REQUEST MESSAGE' not in str(gate)


@pytest.mark.parametrize('defect', [
    None, 'wrong-column', 'body-filter', 'wrong-owner', 'named-input',
    'duplicate-input', 'wrong-type', 'extra-body-input', 'wrong-attribute',
    'wrong-row-width', 'foreign-filter',
])
def test_branch_summary_source_owned_nitku_filter(browser, tmp_path, monkeypatch, defect):
    """The reviewed offline grid has one filterable column: Branch ID."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    observe = feature(monkeypatch)
    root = tmp_path / 'branch-filter-diag'
    with diagnostics.session(root, 'worker') as log:
        with observed(browser, tmp_path, native=True, branch_summary=True) as (fixture, capture):
            fixture.page.evaluate("""defect => {
                const table = document.querySelector('[data-branch-summary]');
                const parent = table.parentElement;
                const host = document.createElement('rshshr-branchid-summary-grid');
                const grid = document.createElement('ui-grid-offline');
                const widget = document.createElement('p-table');
                // The fixture's generic server-paged loader must not load the offline table.
                widget.dataset.loaded = '1';
                parent.insertBefore(host, table);
                host.appendChild(grid);
                grid.appendChild(widget);
                widget.appendChild(table);
                const row = document.createElement('tr');
                for (let i = 0; i < 17; i++) {
                    const cell = document.createElement('th');
                    row.appendChild(cell);
                }
                table.tHead.appendChild(row);
                const filter = document.createElement('ui-grid-offline-filter');
                const columnFilter = document.createElement('p-columnfilter');
                const input = document.createElement('input');
                input.setAttribute('type', 'text');
                input.setAttribute('pInputText', '');
                input.setAttribute('value', 'SYNTHETIC FILTER VALUE');
                columnFilter.appendChild(input);
                filter.appendChild(columnFilter);
                row.cells[defect === 'wrong-column' ? 2 : 1].appendChild(filter);
                if (defect === 'body-filter')
                    table.tBodies[0].rows[0].cells[1].appendChild(filter);
                if (defect === 'body-filter') {
                    // Keep the original header geometry valid without the filter row.
                    row.remove();
                }
                if (defect === 'wrong-owner') parent.appendChild(widget);
                if (defect === 'named-input') input.name = 'UnexpectedBusiness';
                if (defect === 'duplicate-input') columnFilter.appendChild(input.cloneNode(true));
                if (defect === 'wrong-type') input.type = 'number';
                if (defect === 'extra-body-input')
                    table.tBodies[0].rows[0].cells[1].appendChild(document.createElement('input'));
                if (defect === 'wrong-attribute') input.removeAttribute('pInputText');
                if (defect === 'wrong-row-width') row.deleteCell(16);
                if (defect === 'foreign-filter') {
                    const extra = filter.cloneNode(true);
                    parent.appendChild(extra);
                }
            }""", defect)
            forms = observe(fixture.page, fixture.record, SCOPE, capture)
            assert_no_values_or_actions(fixture)
            if defect is None:
                assert forms is not None
                summary = forms[-1]
                assert {field['field'] for field in summary['fields']} == {'Tin', 'TaxPeriod'}
                assert len(summary['fields']) == 2
                table, = summary['tables']
                from coretax_pph21_json_bindings import BRANCH_SUMMARY_HEADERS, BRANCH_SUMMARY_ENDPOINT
                assert table['headers'] == BRANCH_SUMMARY_HEADERS
                assert table['source_total'] == 1
                assert table['endpoint'] == BRANCH_SUMMARY_ENDPOINT
                assert table['requests'][0]['request_json'] == {'ReturnSheetRecordId': fixture.record['record_id']}
            else:
                assert forms is None
        assert log.flush()
    gates = [entry for entry in records(root) if entry['event'] == 'pph21.observer_gate']
    if defect is None:
        assert not gates
    else:
        gate, = gates
        assert gate['pph21_observer_gate'] == 'fields'
        assert gate['pph21_form'] == 'branch_summary'
        assert gate['pph21_field_refusal'] == (
            'unnamed_control' if defect == 'extra-body-input' else 'branch_filter')
        assert gate['pph21_field_location'] == ('panel' if defect == 'foreign-filter' else 'table')
        assert 'SYNTHETIC FILTER VALUE' not in str(gate)
        assert 'UnexpectedBusiness' not in str(gate)
