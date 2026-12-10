# Real Edge contracts: no DOM tax values, guessed requests or partial coverage.
import hashlib
import json

import pytest

import coretax_browser as driver
from coretax_json import JsonSafetyError
from masa_json_fixtures import SCOPE
from masa_observer_fixture import ASSETS, BUILD, FORMS, MAIN


from support_masa_native import browser as browser, observed


@pytest.mark.parametrize('tax', ['PPN', 'PPh Unifikasi'])
@pytest.mark.parametrize('layout', ['direct', 'wrapped'])
def test_all_masa_tabs_bind_real_requests_without_reading_tax_values(browser, tmp_path, monkeypatch, tax, layout):
    with observed(browser, tmp_path, monkeypatch, tax, layout=layout) as (module, fixture, capture):
        forms = module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5)
        assert forms is not None
        assert [f['name'] for f in forms] == [f[0] for f in FORMS[tax]]
        assert forms[0]['fields'] == [{'field': 'FullName', 'label': 'NAME', 'group': 'IDENTITY', 'column_label': '', 'tag': 'INPUT'}]
        assert forms[0]['builds'] == {MAIN: hashlib.sha256(BUILD).hexdigest(), ASSETS[tax]: hashlib.sha256(BUILD).hexdigest()}
        assert forms[0]['timezone'] == 'Asia/Jakarta'
        assert forms[0]['locale'] == 'id-ID'
        assert forms[0]['primary']['requests']
        bindings = [t for f in forms for t in f['tables'] if 'endpoint' in t]
        assert len(bindings) == (6 if tax == 'PPN' else 5)
        for table in bindings:
            assert table['headers'] == ['No.', 'Document / Number', 'Document / Date']
            assert table['footer_spans'] == ([[2, 1]] if tax == 'PPN' else
                                             [] if table['name'] == 'list-i-bpu' else [[], [2, 1]])
            assert table['source_total'] == 12
            assert [p['offset'] for p in table['pages']] == [0, 10]
            assert all(p['sequences'] for p in table['pages'])
            events = {e['sequence']: e for e in capture.request_observations()}
            for page in table['pages']:
                for sequence in page['sequences']:
                    assert events[sequence]['request_json'] == page['request_json']
                    assert events[sequence]['url'] == table['endpoint']
        if tax == 'PPh Unifikasi':
            assert forms[0]['tables'][0]['name'] == 'income-taxes'
            assert forms[0]['tables'][0]['headers'] == ['No.', 'DETAIL']
        if tax == 'PPN':
            source = forms[-1]['tables'][0]['footer_source']
            assert source['endpoint'].endswith('/loadndvat/lc-grid/footer')
            assert len(source['requests']) == 1
            footer_request = source['requests'][0]
            assert footer_request['request_json'] == {
                'ReturnSheetRecordId': '00000000-0000-4000-8000-000000000001', 'IsNormalVAT': True}
            assert footer_request['sequences']
            events = {e['sequence']: e for e in capture.request_observations()}
            for sequence in footer_request['sequences']:
                assert events[sequence]['url'] == source['endpoint']
                assert events[sequence]['request_json'] == footer_request['request_json']
        assert 'TRAP' not in json.dumps(forms)
        assert fixture.page.evaluate('window.valueReads') == 0
        assert fixture.page.evaluate('window.forbiddenClicks') == 0
        assert not fixture.unexpected
        assert capture.drain()['complete']


@pytest.mark.parametrize('defect', ['changed-build', 'changed-main', 'missing-form', 'extra-form',
                                    'duplicate-form', 'extra-table', 'missing-request', 'filtered',
                                    'missing-footer', 'wrong-footer-kind', 'untyped-footer-kind'])
def test_unknown_or_incomplete_structure_never_claims_observed_coverage(browser, tmp_path, monkeypatch, defect):
    if defect in {'missing-form', 'extra-form', 'duplicate-form'}:
        # These catalogs stay invalid; exercise the real readiness rejection
        # without spending the production deadline waiting for a repair.
        monkeypatch.setattr(driver, 'DETAIL_READY_TIMEOUT', 0.05)
    with observed(browser, tmp_path, monkeypatch, defect=defect) as (module, fixture, capture):
        assert module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5) is None
        assert fixture.page.evaluate('window.forbiddenClicks') == 0


@pytest.mark.parametrize('defect', ['foreign-request', 'unauthorized'])
@pytest.mark.parametrize('unknown_build', [False, True])
def test_source_contradictions_fail_closed_even_without_build_eligibility(browser, tmp_path, monkeypatch, defect, unknown_build):
    with observed(browser, tmp_path, monkeypatch, defect=defect) as (module, fixture, capture):
        if unknown_build:
            from conftest import pin_override
            from coretax_build_pins import load_build_pins
            pin_override(monkeypatch, {**load_build_pins(), MAIN: '0' * 64})
        with pytest.raises(JsonSafetyError):
            module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5)


def test_page_budget_cannot_certify_incomplete_traversal(browser, tmp_path, monkeypatch):
    with observed(browser, tmp_path, monkeypatch) as (module, fixture, capture):
        assert module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=1) is None


def test_cancellation_propagates_instead_of_fallback(browser, tmp_path, monkeypatch):
    with observed(browser, tmp_path, monkeypatch) as (module, fixture, capture):
        def stop():
            raise driver.CaptureCancelled()
        with pytest.raises(driver.CaptureCancelled):
            module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, check_cancel=stop)


@pytest.mark.parametrize('defect', ['nested-panel-target', 'duplicate-panel-target'])
@pytest.mark.parametrize('layout', ['direct', 'wrapped'])
def test_aria_controls_must_identify_one_panel_owned_by_the_main_view(browser, tmp_path, monkeypatch, defect, layout):
    with observed(browser, tmp_path, monkeypatch, defect=defect, layout=layout) as (module, fixture, capture):
        if defect == 'nested-panel-target':
            # The owned panel is already present; a nested target cannot become its owner.
            assert fixture.page.locator('[data-main-panel]#outer0').count() == 1
            assert fixture.page.locator('[id="p0"]').count() == 1
            monkeypatch.setattr(driver, 'DETAIL_PANEL_TIMEOUT', 2)
        assert module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5) is None
        assert fixture.page.evaluate('window.forbiddenClicks') == 0
        assert fixture.page.evaluate('window.valueReads') == 0


def test_foreign_footer_request_cannot_hide_behind_final_tab_or_fallback(browser, tmp_path, monkeypatch):
    with observed(browser, tmp_path, monkeypatch, defect='foreign-footer') as (module, fixture, capture):
        with pytest.raises(JsonSafetyError):
            module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5)


@pytest.mark.parametrize('defect,gate', [
    ('changed-main', 'build_digest'),
    ('changed-build', 'build_digest'),
    ('missing-form', 'catalog'),
    ('extra-form', 'catalog'),
    ('duplicate-form', 'catalog'),
    ('extra-table', 'grid_structure'),
    ('filtered', 'evaluation_error'),
    ('business-dropdown', 'fields'),
])
def test_masa_observer_gate_records_which_strict_gate_refused(browser, tmp_path, monkeypatch, defect, gate):
    from spt_desktop import diagnostics
    from test_diagnostics import records
    if defect in {'missing-form', 'extra-form', 'duplicate-form'}:
        monkeypatch.setattr(driver, 'DETAIL_READY_TIMEOUT', 0.05)
    root = tmp_path / 'diag'
    with diagnostics.session(root, 'worker') as log:
        with observed(browser, tmp_path, monkeypatch, defect=defect) as (module, fixture, capture):
            assert module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5) is None
            assert fixture.page.evaluate('window.forbiddenClicks') == 0
        assert log.flush()
    gates = [row for row in records(root) if row['event'] == 'masa.observer_gate']
    assert [row['masa_observer_gate'] for row in gates] == [gate]


def test_unifikasi_passing_fixture_emits_no_gate_event(browser, tmp_path, monkeypatch):
    from spt_desktop import diagnostics
    from test_diagnostics import records
    root = tmp_path / 'diag'
    with diagnostics.session(root, 'worker') as log:
        with observed(browser, tmp_path, monkeypatch, 'PPh Unifikasi') as (module, fixture, capture):
            assert module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5) is not None
        assert log.flush()
    assert not [row for row in records(root) if row['event'] == 'masa.observer_gate']


@pytest.mark.parametrize('defect,gate', [('extra-table', 'grid_structure'), ('changed-build', 'build_digest'),
                                        ('business-dropdown', 'fields')])
def test_unifikasi_observer_gate_records_which_strict_gate_refused(browser, tmp_path, monkeypatch, defect, gate):
    from spt_desktop import diagnostics
    from test_diagnostics import records
    root = tmp_path / 'diag'
    with diagnostics.session(root, 'worker') as log:
        with observed(browser, tmp_path, monkeypatch, 'PPh Unifikasi', defect=defect) as (module, fixture, capture):
            assert module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=5) is None
        assert log.flush()
    gates = [row for row in records(root) if row['event'] == 'masa.observer_gate']
    assert [row['masa_observer_gate'] for row in gates] == [gate]


@pytest.mark.parametrize('gate,tax', [
    ('unsupported_tax', 'PPN'),
    ('tab_set', 'PPh Unifikasi'),
    ('tab_disabled', 'PPh Unifikasi'),
    ('form_root', 'PPN'),
    ('grid_structure', 'PPh Unifikasi'),
    ('total', 'PPN'),
    ('table_shape', 'PPN'),
    ('reference', 'PPh Unifikasi'),
    ('grid_structure_physical', 'PPN'),
])
def test_masa_observer_gate_covers_remaining_real_browser_refusals(
        browser, tmp_path, monkeypatch, gate, tax):
    """Exercise fail-closed gates through synthetic owned Edge pages, not direct _gate calls."""
    from spt_desktop import diagnostics
    from test_diagnostics import records

    root = tmp_path / 'diag'
    with diagnostics.session(root, 'worker') as log:
        with observed(browser, tmp_path, monkeypatch, tax) as (module, fixture, capture):
            if gate == 'unsupported_tax':
                monkeypatch.setattr(module, 'FORMS', {})
            elif gate == 'tab_set':
                forms = {**module.FORMS}
                forms[tax] = {**forms[tax], 'UNREVIEWED': (None, [])}
                monkeypatch.setattr(module, 'FORMS', forms)
            elif gate == 'tab_disabled':
                fixture.page.locator(
                    '.main-content > .p-tabview > .p-tabview-nav > li > a'
                ).first.evaluate('(e) => e.setAttribute("aria-disabled", "true")')
            elif gate == 'form_root':
                forms = {**module.FORMS}
                forms[tax] = {**forms[tax], 'INDUK': ('missing-coretax-form', [])}
                monkeypatch.setattr(module, 'FORMS', forms)
            elif gate == 'grid_structure':
                fixture.page.locator('rshshr-spt-unifikasi-grid').evaluate(
                    '(e) => e.remove()')
            elif gate in {'total', 'grid_structure_physical'}:
                original_turn = module._turn_grid

                def tampered_grid(page, table, max_pages, check_cancel):
                    ok = original_turn(page, table, max_pages, check_cancel)
                    if ok:
                        if gate == 'total':
                            table.locator('.p-paginator-current').evaluate(
                                '(e) => { e.textContent = "unknown total"; }')
                        else:
                            table.locator('table:visible').first.evaluate(
                                '(e) => { e.style.display = "none"; }')
                    return ok

                monkeypatch.setattr(module, '_turn_grid', tampered_grid)
            elif gate == 'table_shape':
                monkeypatch.setattr(module, 'TABLE', '(node) => ({headers: [], rows: []})')
            elif gate == 'reference':
                import coretax_pph21_observer
                monkeypatch.setattr(coretax_pph21_observer, '_reference_bindings',
                                    lambda *args, **kwargs: None)

            assert module.observe_masa_forms(
                fixture.page, fixture.record, SCOPE, capture, max_pages=5
            ) is None
            assert fixture.page.evaluate('window.forbiddenClicks') == 0
            assert fixture.page.evaluate('window.valueReads') == 0
        assert log.flush()
    gates = [row['masa_observer_gate'] for row in records(root)
             if row['event'] == 'masa.observer_gate']
    assert gates == ['grid_structure' if gate == 'grid_structure_physical' else gate]

def test_ppn_catalog_readiness_precedes_loaded_pin_probe(browser, tmp_path, monkeypatch):
    with observed(browser, tmp_path, monkeypatch, 'PPN') as (module, fixture, capture):
        order = []
        actual_ready = driver._ppn_catalog_ready
        actual_builds = module._masa_builds

        def ready(*args, **kwargs):
            order.append('catalog')
            return actual_ready(*args, **kwargs)

        def builds(*args, **kwargs):
            assert order == ['catalog']
            order.append('builds')
            return actual_builds(*args, **kwargs)

        monkeypatch.setattr(driver, '_ppn_catalog_ready', ready)
        monkeypatch.setattr(module, '_masa_builds', builds)
        assert module.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture) is not None
        assert order == ['catalog', 'builds']
