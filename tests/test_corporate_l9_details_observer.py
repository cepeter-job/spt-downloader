"""Hosted full L9 consumer pipeline with the explicit shared-producer interface.

The test-only registration dependency is defined in details_consumer; production
admission is not claimed before the separately owned producer is integrated.
"""
from copy import deepcopy
import html
import json

import pytest

import coretax_browser as driver
from conftest import pin_override
import coretax_corporate as observer
import coretax_corporate_projection_l9 as l9_slice
import coretax_json as adapter
from coretax_json_capture import DetailJsonCapture, checkpoint_bodies
import support_json_corpus as corpus
from test_corporate_l1d_observer import open_selected
from test_corporate_l9_projection import ROUTE, payload_form
from test_corporate_l9_grids import HEADERS
from test_corporate_l9_details_consumer import (recap, wire_asset, LABELS,
    shared_catalog_contract as shared_catalog_contract)
from test_corporate_l9_observer import Fixture as RecapFixture
from l1d_observer_fixture import ASSET
from test_json_hybrid_native import browser as browser


class Fixture(RecapFixture):
    def __init__(self, browser, monkeypatch, urls, *, defect=None):
        self.urls, self.detail_defect = urls, defect
        super().__init__(browser, monkeypatch, natural_refs=list(self.urls.values()))
        pin_override(monkeypatch, self.pins)
        current = corpus.current_form()
        current['MainFormData']['IsMigrated'] = defect == 'migrated'
        current[l9_slice.L9_ROOT] = payload_form(recap())
        if defect == 'unprojected-form':
            current['ListOfOwnership'] = {'SyntheticUntouched': 'SYNTHETIC OTHER FORM'}
        self.raw = corpus.primary(current)['body']

    def route(self, route):
        if route.request.url in self.urls.values():
            self.requests.append((route.request.url, route.request.method))
            assert route.request.method == 'GET' and route.request.post_data is None
            kind, = [kind for kind, url in self.urls.items() if url == route.request.url]
            catalog = [{'ReferenceDataType': kind, 'language': 'id-ID', 'Details': [
                {'Code': code, 'CodeDescription': label, 'ValidTo': None, 'ValidFrom': None,
                 'ParameterData': None} for code, label in LABELS[kind].items()]}]
            return route.fulfill(content_type='application/json', body=corpus.wire({
                'IsSuccessful': True, 'Payload': catalog}))
        if route.request.url in {url for _, url in l9_slice.L9_GRIDS}:
            self.requests.append((route.request.url, route.request.method))
            request = route.request.post_data_json
            index, = [i for i, (name, endpoint) in enumerate(l9_slice.L9_GRIDS)
                      if endpoint == route.request.url and name.rsplit('/', 1)[1] == request['GroupType']]
            row = wire_asset(index)
            if self.detail_defect == 'one-grid-month' and index == 11:
                row['MonthYearAcquisition'] = '2024-01-01T23:00:00Z'
            return route.fulfill(content_type='application/json', body=corpus.wire({
                'IsSuccessful': True, 'Payload': {'Data': [row, row], 'TotalRecords': 2, 'Index': None}}))
        return super().route(route)

    def detail(self):
        grids = []
        for index, (name, endpoint) in enumerate(l9_slice.L9_GRIDS):
            structure = l9_slice.l9_grid_structure(index)
            component = structure['component']
            headings = list(HEADERS)
            if self.detail_defect == 'header' and index == 2:
                headings[0] = 'SYNTHETIC WRONG HEADER'
            outer, inner = structure['groups']
            if self.detail_defect == 'owner' and index == 2:
                inner = 'KELOMPOK 4'
            config = html.escape(json.dumps({'endpoint': endpoint, 'group': name.rsplit('/', 1)[1]}), quote=True)
            grid = ('<' + component + '><ui-grid><p-table data-grid="' + config + '"><table><thead><tr>'
                + ''.join('<th>' + html.escape(value) + '</th>' for value in headings) + '</tr></thead>'
                '<tbody><tr>' + '<td>SYNTHETIC BUSINESS BAIT</td>' * 9 + '</tr></tbody>'
                '<tfoot><tr><td colspan="7">SYNTHETIC BUSINESS BAIT</td><td>SYNTHETIC BUSINESS BAIT</td>'
                '<td></td></tr></tfoot></table><p-paginator><div class="p-paginator">'
                '<span class="p-paginator-current">Showing 1 to 2 of 2</span>'
                '<button class="p-paginator-prev" disabled>Prev</button>'
                '<button class="p-paginator-next" disabled>Next</button></div></p-paginator></p-table></ui-grid></' + component + '>')
            grids.append('<p-accordiontab><div class="p-accordion-header"><a aria-expanded="true">'
                '<span class="p-accordion-header-text">' + outer + '</span></a></div>'
                '<p-panel><span class="p-panel-title">' + inner + '</span>' + grid + '</p-panel></p-accordiontab>')
        tabs, panels = [], []
        for index, name in enumerate(observer.FORMS):
            enabled = name in ('Induk', 'L9') or name == 'L2' and self.detail_defect == 'unprojected-form'
            tabs.append('<li' + ('' if enabled else ' class="p-disabled"') + '><a role="tab" '
                'aria-controls="panel-' + str(index) + '" href="#" onclick="show(' + str(index)
                + ');return false">' + name + '</a></li>')
            content = ('<rshshr-citr-main-form><label>SYNTHETIC STRUCTURE</label></rshshr-citr-main-form>'
                if name == 'Induk' else '<rshshr-citr-l9-form>' + ''.join(grids) + '</rshshr-citr-l9-form>'
                if name == 'L9' else '<rshshr-citr-l2-form><label>SYNTHETIC STRUCTURE</label></rshshr-citr-l2-form>'
                if enabled else '')
            panels.append('<div class="p-tabview-panel" role="tabpanel" id="panel-' + str(index)
                + '"' + ('' if name == 'Induk' else ' style="display:none"') + '>' + content + '</div>')
        return ('<rshshr-corporate-income-tax-return><div class="main-content"><div class="p-tabview">'
            '<ul class="p-tabview-nav">' + ''.join(tabs) + '</ul><div class="p-tabview-panels">'
            + ''.join(panels) + '</div></div></div></rshshr-corporate-income-tax-return>')

    def document(self):
        # The natural reference GETs run through the page-level SPA cache
        # (natural_refs registered in __init__), so only the L9 block styles
        # are added here.
        return super().document().replace('</head>', '<style>ui-grid,p-panel,p-accordiontab,'
            'rshshr-citr-l2-form{display:block}</style></head>')


@pytest.mark.parametrize('defect', [None, 'one-grid-month', 'unprojected-form', 'migrated', 'header', 'owner'])
def test_real_observer_original_custody_held_replay_and_reopened_full_l9(
        browser, tmp_path, monkeypatch, shared_catalog_contract, defect):
    from openpyxl import load_workbook
    import coretax_exporter as exporter
    from support_templates import source_run
    fixture = Fixture(browser, monkeypatch, shared_catalog_contract, defect=defect)
    forms_seen, decoded, fallback = [], [], []
    original_observe, original_adapt = driver.observe_corporate_forms, adapter.adapt_corporate_detail
    def observe(*args, **kwargs):
        forms = original_observe(*args, **kwargs)
        forms_seen.append(deepcopy(forms))
        return forms
    def project(*args, **kwargs):
        result = original_adapt(*args, **kwargs)
        decoded.append(deepcopy(result))
        return result
    def dom(*args, **kwargs):
        fallback.append(True)
        return {'capture_complete': False, 'sections': [{'name': 'DOM-FALLBACK-SENTINEL'}],
                'errors': [], 'attachments': []}
    monkeypatch.setattr(driver, 'observe_corporate_forms', observe)
    monkeypatch.setattr(adapter, 'adapt_corporate_detail', project)
    monkeypatch.setattr(driver, 'capture_detail', dom)
    # Financial PDFs remain an independent acceptance gate; no fabricated PDF.
    monkeypatch.setattr(driver, 'capture_financial_detail', lambda *a, **k: {
        'capture_complete': False, 'errors': [], 'attachments': []})
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            native = driver._hybrid_detail(page, fixture.record, corpus.SCOPE, tmp_path, capture, 10, None)
            forms, = forms_seen
            assert forms is not None
            binding, = [f for f in forms if f['name'] == 'L9']
            result, = decoded
            expected_native = defect is None
            assert native['detail_source']['used'] == ('json' if expected_native else 'dom')
            assert bool(fallback) is not expected_native
            assert native['capture_complete'] is False  # Independent PDF deliberately not certified.
            if defect not in ('header', 'owner'):
                assert binding['projection']['kind'] == 'corporate-l9-details-v1'
            manifest = capture.drain()
            assert manifest['complete'] and manifest['component_lifetime']['same_document']
            held_record = {**fixture.record, 'detail_url': ROUTE}
            held = checkpoint_bodies(tmp_path, manifest, held_record, corpus.SCOPE)
            assert original_adapt(held, held_record, corpus.SCOPE, forms) == result
            assert next(p for p in held if p['context']['url'] == corpus.PRIMARY_URL)['body'] == fixture.raw
            if expected_native:
                overridden = deepcopy(manifest)
                overridden['responses'][0]['component_lifetime'] = dict(manifest['component_lifetime'])
                with pytest.raises(adapter.JsonSafetyError):
                    checkpoint_bodies(tmp_path, overridden, held_record, corpus.SCOPE)
                section, = [s for s in native['sections'] if s['name'] == 'L9']
                assert section['projection_complete'] and not section['unprojected_grids']
                assert len(section['tables']) == 12 and len(section['custody_tables']) == 13
                run = source_run('PPh Badan', [section])
                run['records'][0]['meta']['Masa Pajak'] = 'Januari - Desember 2025'
                reports = []
                out = tmp_path / 'saved'
                paths = exporter.export_split_workbooks(run, out, mapping_reports=reports)
                name, = [name for name in paths if name != 'resume.xlsx']
                book = load_workbook(out / name)
                try:
                    rows = [row for row in book['L9'] if row[0].value == 'SYNTHETIC-001']
                    assert len(rows) == 24 and all(row[2].value == '02-2024' for row in rows)
                    assert all(row[3].value == 1235 and row[7].value == 26 for row in rows)
                    assert reports[0]['complete'] and reports[0]['unmapped_rows'] == 0
                finally:
                    book.close()
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.unexpected == []
    finally:
        fixture.close()



class SharedOffsetFixture(Fixture):
    """All tangible groups inherit the same persisted 50/150 state."""
    totals = [183, 1, 0, 0, 0] + [0] * 7

    def __init__(self, browser, monkeypatch, urls, *, mode='ok'):
        self.mode, self.group_queries = mode, []
        super().__init__(browser, monkeypatch, urls)

    def route(self, route):
        req = route.request
        if req.url not in {url for _, url in l9_slice.L9_GRIDS}:
            return super().route(route)
        q = req.post_data_json
        index, = [i for i, (name, endpoint) in enumerate(l9_slice.L9_GRIDS)
                  if endpoint == req.url and name.rsplit('/', 1)[1] == q['GroupType']]
        first, size = q['First'], q['Rows']
        assert size == (50 if index < 5 else 10)
        self.group_queries.append((index, first, size))
        total = self.totals[index]
        if self.mode == 'changed_total' and index == 1 and first == 0:
            total += 1
        if self.mode == 'auth' and index == 1 and first == 0:
            return route.fulfill(status=403, content_type='application/json', body='{}')
        data = [{**wire_asset(index), 'RecordId': f'synthetic-{index}-{n}'}
                for n in range(first, min(first + size, total))]
        if self.mode == 'nonempty_overflow' and index == 1 and first == 150:
            data = [wire_asset(index)]
        if (self.mode == 'changed_repeat' and index == 0 and first == 150
                and self.group_queries.count((index, first, size)) > 1):
            data[0]['Notes'] = 'SYNTHETIC CHANGED'
        self.requests.append((req.url, req.method))
        return route.fulfill(content_type='application/json', body=corpus.wire({
            'IsSuccessful': True, 'Payload': {'Data': data, 'TotalRecords': total, 'Index': None}}))

    def document(self):
        source = super().document()
        old = "GroupType:c.group,First:first,Rows:10,SortField:''"
        new = ("GroupType:c.group,First:c.endpoint.endsWith('/l9-table-1-grid')?150:first,"
               "Rows:c.endpoint.endsWith('/l9-table-1-grid')?50:10,SortField:''")
        assert old in source
        return source.replace(old, new)


@pytest.mark.parametrize('mode', ['ok', 'changed_total', 'nonempty_overflow', 'changed_repeat', 'auth'])
def test_l9_group_reset_50_150_with_exact_original_custody(
        browser, tmp_path, monkeypatch, shared_catalog_contract, mode):
    from coretax_l9_pagination import MODE
    fixture = SharedOffsetFixture(browser, monkeypatch, shared_catalog_contract, mode=mode)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
                JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")
            if mode in ('changed_total', 'nonempty_overflow', 'changed_repeat'):
                with pytest.raises(adapter.JsonSafetyError):
                    observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
                return
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            manifest = capture.drain()
            if mode == 'auth':
                assert forms is None and 'authorization-rejected' in manifest['reasons']
                return
            assert forms is not None and manifest['complete']
            l9 = next(f for f in forms if f['name'] == 'L9')
            assert l9['projection']['group_pagination'] == MODE
            assert [[p['offset'] for p in g['pages']] for g in l9['grids']] == [
                [0,50,100,150]] + [[0]]*11
            assert len(l9['dependencies']) == 4
            assert all(d['request_json']['First'] == 150 for d in l9['dependencies'])
            for i in range(5):
                actual = [first for group, first, _ in fixture.group_queries if group == i]
                assert actual == ([150,0,50,100,150] if i == 0 else [150,0])
            original = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(iter(original), fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
            section = next(s for s in result['sections'] if s['name'] == 'L9')
            assert [t['body_row_count'] for t in section['tables']] == fixture.totals
            receipt = result['provenance']['field_contracts']['L9']['pagination_initialization']
            assert [r['total'] for r in receipt] == [1,0,0,0]
            held_record = {**fixture.record, 'detail_url': ROUTE}
            held = checkpoint_bodies(tmp_path, manifest, held_record, corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held, held_record, corpus.SCOPE, forms) == result
            assert fixture.unexpected == []
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            receipt[0]['total'] = 0
            assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    finally:
        fixture.close()


class NaturalOffsetFixture(Fixture):
    """Natural offset-zero group seed that may probe Rows=100 for Group 1."""

    def __init__(self, browser, monkeypatch, urls, *, totals=None, seed_size=50, defect=None):
        self.totals = list(totals or ([183, 1] + [0] * 10))
        self.seed_size, self.natural_defect = seed_size, defect
        self.group_queries = []
        super().__init__(browser, monkeypatch, urls)

    def route(self, route):
        req = route.request
        if req.url not in {url for _, url in l9_slice.L9_GRIDS}:
            return super().route(route)
        q = req.post_data_json
        index, = [i for i, (name, endpoint) in enumerate(l9_slice.L9_GRIDS)
                  if endpoint == req.url and name.rsplit('/', 1)[1] == q['GroupType']]
        first, size = q['First'], q['Rows']
        if index < 5:
            assert size in (self.seed_size, 100)
        else:
            assert size == 10
        self.group_queries.append((index, first, size))
        total = self.totals[index]
        data = [{**wire_asset(index), 'RecordId': f'synthetic-{index}-{n}'}
                for n in range(first, min(first + size, total))]
        if index == 0 and size == 100 and self.natural_defect == 'probe-short':
            data = data[:5]
        if index == 0 and size == 100 and self.natural_defect == 'probe-short-10':
            data = data[:10]
        if index == 0 and size == 100 and self.natural_defect == 'probe-short-foreign':
            data = data[:10]
            data[0]['GroupType'] = 'Group 2'
        if index == 0 and size == 100 and self.natural_defect == 'probe-prefix':
            data = [{**wire_asset(index), 'RecordId': f'synthetic-{index}-{n}'}
                    for n in range(first, min(first + size, total))]
            if data:
                data[0]['Notes'] = 'SYNTHETIC CHANGED PREFIX'
        if index == 0 and size == 100 and self.natural_defect == 'auth':
            return route.fulfill(status=403, content_type='application/json', body='{}')
        self.requests.append((req.url, req.method))
        return route.fulfill(content_type='application/json', body=corpus.wire({
            'IsSuccessful': True, 'Payload': {
                'Data': data, 'TotalRecords': total, 'Index': None}}))

    def document(self):
        source = super().document()
        old = "GroupType:c.group,First:first,Rows:10,SortField:''"
        new = ("GroupType:c.group,First:first,Rows:"
               "c.endpoint.endsWith('/l9-table-1-grid')?" + str(self.seed_size) +
               ":10,SortField:''")
        assert old in source
        return source.replace(old, new)


def test_l9_natural_offset_probe_rows100_adopts_and_keeps_seed_out_of_pages(
        browser, tmp_path, monkeypatch, shared_catalog_contract):
    from coretax_l9_pagination import MODE
    fixture = NaturalOffsetFixture(browser, monkeypatch, shared_catalog_contract, seed_size=50)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
                JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            l9 = next(f for f in forms if f['name'] == 'L9')
            assert l9['projection']['group_pagination'] == MODE
            assert [[p['offset'] for p in g['pages']] for g in l9['grids']] == [
                [0, 100]] + [[0]] * 11
            assert [p['request_json']['Rows'] for p in l9['grids'][0]['pages']] == [100, 100]
            assert [(first, size) for group, first, size in fixture.group_queries
                    if group == 0] == [(0, 50), (0, 100), (100, 100)]
            original = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(iter(original), fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
            section = next(s for s in result['sections'] if s['name'] == 'L9')
            assert [t['body_row_count'] for t in section['tables']] == fixture.totals
            contract = result['provenance']['field_contracts']['L9']
            assert [p['rows'] for p in contract['groups'][0]['pages']] == [100, 83]
            assert any(e['url'] == l9_slice.L9_GRIDS[0][1]
                       and isinstance(e.get('request_json'), dict)
                       and e['request_json'].get('Rows') == 50
                       for e in result['provenance']['events'])
            held_record = {**fixture.record, 'detail_url': ROUTE}
            held = checkpoint_bodies(tmp_path, manifest, held_record, corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held, held_record, corpus.SCOPE, forms) == result
            assert fixture.unexpected == []
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', ['probe-short', 'probe-prefix'])
def test_l9_probe_rejection_falls_back_to_seed_size(
        browser, tmp_path, monkeypatch, shared_catalog_contract, defect):
    fixture = NaturalOffsetFixture(
        browser, monkeypatch, shared_catalog_contract,
        totals=[25, 1] + [0] * 10, seed_size=10, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
                JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            l9 = next(f for f in forms if f['name'] == 'L9')
            assert [[p['offset'] for p in g['pages']] for g in l9['grids']] == [
                [0, 10, 20]] + [[0]] * 11
            assert [p['request_json']['Rows'] for p in l9['grids'][0]['pages']] == [10, 10, 10]
            assert [(first, size) for group, first, size in fixture.group_queries
                    if group == 0] == [(0, 10), (0, 100), (10, 10), (20, 10)]
            original = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(iter(original), fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
            section = next(s for s in result['sections'] if s['name'] == 'L9')
            assert [t['body_row_count'] for t in section['tables']] == fixture.totals
            contract = result['provenance']['field_contracts']['L9']
            assert [p['rows'] for p in contract['groups'][0]['pages']] == [10, 10, 5]
            assert any(e['url'] == l9_slice.L9_GRIDS[0][1]
                       and isinstance(e.get('request_json'), dict)
                       and e['request_json'].get('Rows') == 100
                       for e in result['provenance']['events'])
            held_record = {**fixture.record, 'detail_url': ROUTE}
            held = checkpoint_bodies(tmp_path, manifest, held_record, corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held, held_record, corpus.SCOPE, forms) == result
            assert fixture.unexpected == []
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', ['probe-short-10', 'probe-short-foreign'])
def test_l9_short_group1_probe_falls_back_and_foreign_group_probe_is_fatal(
        browser, tmp_path, monkeypatch, shared_catalog_contract, defect):
    fixture = NaturalOffsetFixture(
        browser, monkeypatch, shared_catalog_contract,
        totals=[25, 1] + [0] * 10, seed_size=10, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
                JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")
            if defect == 'probe-short-foreign':
                with pytest.raises(adapter.JsonSafetyError, match='identity'):
                    observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
                assert [(first, size) for index, first, size in fixture.group_queries
                        if index == 0] == [(0, 10), (0, 100)]
                return
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            l9 = next(f for f in forms if f['name'] == 'L9')
            assert [[p['offset'] for p in g['pages']] for g in l9['grids']] == [
                [0, 10, 20]] + [[0]] * 11
            assert [p['request_json']['Rows'] for p in l9['grids'][0]['pages']] == [10, 10, 10]
            assert [(first, size) for index, first, size in fixture.group_queries
                    if index == 0] == [(0, 10), (0, 100), (10, 10), (20, 10)]
            original = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(iter(original), fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
            assert fixture.unexpected == []
    finally:
        fixture.close()



@pytest.mark.parametrize('payload,reason', [
    (None, 'unsupported_l9_initialization_payload'),
    ({'Data': [], 'TotalRecords': adapter._CorporateNumber('0'), 'Index': 1}, 'unsupported_l9_initialization_payload'),
    ({'Data': [], 'TotalRecords': adapter._CorporateNumber('10001'), 'Index': None}, 'unsupported_l9_initialization_total'),
    ({'Data': None, 'TotalRecords': adapter._CorporateNumber('1'), 'Index': None}, 'unsupported_l9_initialization_data'),
    ({'Data': [None], 'TotalRecords': adapter._CorporateNumber('1'), 'Index': None}, 'unsupported_l9_initialization_data'),
    ({'Data': [], 'TotalRecords': adapter._CorporateNumber('1'), 'Index': None}, 'incomplete_l9_initialization_page'),
])
def test_l9_group_initialization_refuses_unreviewed_payload(payload, reason):
    from coretax_l9_pagination import page_shape
    with pytest.raises(adapter._UnsupportedMetadata, match=reason):
        page_shape({'First': 0, 'Rows': 50, 'GroupType': 'Group 1'}, payload)


def test_l9_group_initialization_keeps_identity_and_page_budgets_closed():
    from coretax_l9_pagination import page_shape, plan
    q = {'First': 0, 'Rows': 50, 'GroupType': 'Group 1'}
    with pytest.raises(adapter.JsonSafetyError, match='identity'):
        page_shape(q, {'Data': [{'GroupType': 'Group 2'}], 'TotalRecords': adapter._CorporateNumber('1'), 'Index': None})
    assert plan(q, 183, 3) is None
    assert plan(q, 183, True) is None
    assert plan(q, 183, 0) is None
    assert [page['First'] for page in plan(q, 183, 4)] == [0, 50, 100, 150]



def _fallback_result(totals, *, missing_group2=False):
    tables = []
    for i, total in enumerate(totals):
        n = 0 if i == 1 and missing_group2 else total
        tables.append({'name': f'Tabel {i+1}', 'source_structure': l9_slice.l9_grid_structure(i),
                       'complete': True, 'source_total': n, 'body_row_count': n,
                       'rows': [['SYNTHETIC']] * n + [['TOTAL']], 'footer': [['TOTAL']]})
    return {'capture_complete': True, 'sections': [{'name': 'L9', 'tables': tables}],
            'errors': [], 'attachments': []}


@pytest.mark.parametrize('defect', ['valid', 'stale', 'missing', 'duplicate', 'foreign', 'footer'])
def test_l9_fallback_reconciles_owned_group_not_dom_zero_or_total_sum(defect):
    counts = SharedOffsetFixture.totals
    expected = {name: count for (name, _), count in zip(l9_slice.L9_GRIDS, counts, strict=True)}
    result = _fallback_result(counts, missing_group2=defect == 'stale')
    tables = result['sections'][0]['tables']
    if defect == 'missing':
        tables.pop(1)
    elif defect == 'duplicate':
        tables.append(deepcopy(tables[1]))
    elif defect == 'foreign':
        tables[1]['source_structure'] = l9_slice.l9_grid_structure(2)
    elif defect == 'footer':
        tables[1]['rows'] = tables[1]['footer']
    # A different presentation order is not a different grid identity.
    tables.reverse()
    driver._reconcile_l9_dom(result, expected)
    assert result['capture_complete'] is (defect == 'valid')
    assert bool(result['errors']) is (defect != 'valid')


def test_actual_l9_stale_group_cannot_publish_complete_dom_fallback(
        browser, tmp_path, monkeypatch, shared_catalog_contract):
    fixture = SharedOffsetFixture(browser, monkeypatch, shared_catalog_contract)
    original_adapt = adapter.adapt_corporate_detail
    def refuse_later(*args, **kwargs):
        result = original_adapt(*args, **kwargs)
        assert result['eligible']
        return {**result, 'eligible': False, 'reason': 'synthetic_later_form_refusal'}
    monkeypatch.setattr(adapter, 'adapt_corporate_detail', refuse_later)
    calls = []
    def fallback(page, **kwargs):
        calls.append(kwargs)
        return _fallback_result(fixture.totals, missing_group2=True)
    monkeypatch.setattr(driver, 'capture_detail', fallback)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
                JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")
            result = driver._hybrid_detail(page, fixture.record, corpus.SCOPE, tmp_path, capture, 100, None)
            assert len(calls) == 1
            totals = calls[0]['l9_expected_totals']
            assert list(totals.values()) == fixture.totals
            assert result['detail_source']['used'] == 'dom'
            assert result['detail_source']['capture']['complete']
            assert not result['capture_complete']
            assert result['sections'][0]['tables'][1]['complete'] is False
            assert [e['object'] for e in result['errors']] == [l9_slice.L9_GRIDS[1][0]]
            # Same originals also prove the contradiction on held replay.
            held_record = {**fixture.record, 'detail_url': ROUTE}
            held = checkpoint_bodies(tmp_path, result['detail_source']['capture'], held_record, corpus.SCOPE)
            checked = {}
            assert list(driver._track_l9_original_totals(held, held_record, corpus.SCOPE, ROUTE, checked)) == held
            assert checked == totals
    finally:
        fixture.close()


@pytest.mark.parametrize('mode', ['first', 'size', 'unavailable', 'foreign'])
def test_owned_l9_dom_recovery_uses_only_inspected_read_controls(browser, mode):
    page = browser.new_page()
    try:
        first = ('<button class="p-paginator-first" onclick="resetGroup()">First</button>'
                 if mode == 'first' else '<button class="p-paginator-first" disabled>First</button>')
        dropdown = ('<div class="p-paginator-rpp-options"><span class="p-dropdown-label">50</span>'
                    '<button class="p-dropdown-trigger" onclick="showSizes()">Size</button></div>'
                    if mode == 'size' else '')
        page.set_content('<div class="p-tabview-panel"><rshshr-citr-l9-form><p-accordiontab>'
            '<span class="p-accordion-header-text">HARTA BERWUJUD</span><p-panel>'
            '<span class="p-panel-title">KELOMPOK 2</span><rshshr-citr-l9-form-grid1>'
            '<p-table><table><tbody></tbody></table><div class="p-paginator">'
            + first + dropdown + '</div></p-table></rshshr-citr-l9-form-grid1></p-panel>'
            '</p-accordiontab></rshshr-citr-l9-form></div><script>'
            'window.resetCount=0;function resetGroup(){resetCount++;document.querySelector("tbody").insertRow().insertCell().textContent="SYNTHETIC";}'
            'function showSizes(){const ul=document.createElement("ul");ul.className="p-dropdown-items";'
            'const li=document.createElement("li");li.textContent="10";ul.append(li);document.body.append(ul);'
            'li.onclick=()=>{ul.remove();resetGroup();};}</script>')
        structure = l9_slice.l9_grid_structure(0 if mode == 'foreign' else 1)
        assert driver._recover_l9_dom_table(page, page.locator('table'), structure, None) is (mode in ('first','size'))
        assert page.evaluate('window.resetCount') == (1 if mode in ('first','size') else 0)
    finally:
        page.close()



@pytest.mark.parametrize('total,reported,expected', [
    (0,'absent',True),(0,0,True),(0,None,False),(0,1,False),
    (1,'absent',False),(1,1,True),(1,0,False),(1,True,False)])
def test_l9_missing_dom_total_only_admitted_for_verified_empty_group(total,reported,expected):
    table={'complete':True,'body_row_count':total,'rows':[['SYNTHETIC']]*total+[['TOTAL']],
           'footer':[['TOTAL']]}
    if reported!='absent':
        table['source_total']=reported
    assert driver._l9_dom_count_matches(table,total) is expected
    table['rows'].insert(0,['UNEXPECTED'])
    assert not driver._l9_dom_count_matches(table,total)


@pytest.mark.parametrize('mode',['recovery-error','retry-error','structure-error','stop','valid','unavailable'])
def test_l9_recovery_preserves_partial_evidence_and_stop(monkeypatch,mode):
    from types import SimpleNamespace
    from playwright.sync_api import Error
    structure=l9_slice.l9_grid_structure(1)
    captured={'complete':True,'body_row_count':0,'source_total':0,'rows':[],'footer':[],
              'source_structure':structure}
    retry={**captured,'body_row_count':1,'source_total':1,'rows':[['SYNTHETIC']]}
    def recover(*args):
        if mode=='recovery-error':
            raise Error('synthetic detached owner')
        if mode=='stop':
            raise driver.CaptureCancelled()
        return mode!='unavailable'
    def read(*args,**kwargs):
        if mode=='retry-error':
            raise Error('synthetic closed page')
        return retry
    def evaluate(*args):
        if mode=='structure-error':
            raise Error('synthetic detached table')
        return structure
    monkeypatch.setattr(driver,'_recover_l9_dom_table',recover)
    monkeypatch.setattr(driver,'capture_table',read)
    def run():
        return driver._retry_l9_dom_table(None,SimpleNamespace(evaluate=evaluate),structure,
                                          captured,1,1,1000,None,500)
    if mode=='stop':
        with pytest.raises(driver.CaptureCancelled):
            run()
    elif mode=='valid':
        assert run() is retry and retry['complete']
    else:
        assert run() is captured and not captured['complete'] and captured['rows']==[]


def test_l9_original_total_contradiction_is_fatal_not_overwritten():
    from test_corporate_l9_projection import ROUTE
    from coretax_l9_pagination import QUERY_KEYS
    name,url=l9_slice.L9_GRIDS[1]
    query={'ReturnSheetRecordId':corpus.RECORD_ID,'First':0,'Rows':50,'GroupType':'Group 2',
           'SortField':'','SortOrder':1,'Filters':[],'LanguageId':'id-ID'}
    assert set(query)==QUERY_KEYS
    ctx={'url':url,'method':'POST','status':200,'frame_url':ROUTE,'record_id':corpus.RECORD_ID,
         'scope':list(corpus.SCOPE),'request_json':query}
    first={'context':ctx,'body':corpus.wire({'IsSuccessful':True,'Payload':{
        'Data':[{}],'TotalRecords':1,'Index':None}}).encode()}
    second={'context':ctx,'body':corpus.wire({'IsSuccessful':True,'Payload':{
        'Data':[{},{}],'TotalRecords':2,'Index':None}}).encode()}
    totals={}
    with pytest.raises(adapter.JsonSafetyError,match='total changed'):
        list(driver._track_l9_original_totals([first,second],{'record_id':corpus.RECORD_ID},
                                             corpus.SCOPE,ROUTE,totals))
    assert totals=={name:1}
