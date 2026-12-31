"""L4 direct page acquisition retains the existing original-packet contracts."""
import pytest

import coretax_corporate as observer
import coretax_json as adapter
from coretax_json_capture import DetailJsonCapture, checkpoint_bodies
from l4_observer_fixture import Fixture as L4Fixture, ASSET
import support_json_corpus as corpus
from test_corporate_l1d_native import DETAIL
from test_corporate_l4_projection import ROW
from test_corporate_l11a_observer import open_selected
from test_json_hybrid_native import browser as browser

GRID = observer.ORIGIN + '/returnsheet/api/loadcit/l4-table-a-grid'


def prepare(page):
    page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
        JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")


class DirectL4(L4Fixture):
    def __init__(self, browser, monkeypatch, *, total=31, seed_first=0, defect=None):
        self.total, self.direct_defect, self.direct = total, defect, []
        self.direct_queries = []
        self.seed_first = seed_first
        super().__init__(browser, monkeypatch, defect=defect)
        self.grid_raw = {}
        for first in range(0, total, 10):
            count = min(10, total - first)
            self.grid_raw[first] = corpus.wire({'IsSuccessful': True, 'Payload': {
                'TotalRecords': total, 'Data': [ROW] * count, 'Index': None}}).encode('utf-8')

    def document(self):
        source = super().document()
        assert "window.l4Started=true;moveL4(0);" in source
        source = source.replace("window.l4Started=true;moveL4(0);",
                                f"window.l4Started=true;moveL4({self.seed_first});")
        if self.direct_defect == 'unreviewed-query':
            source = source.replace(';req.First=first;', ';req.First=first;req.SortField="Name";')
        return source

    def route(self, route):
        req = route.request
        if req.url == GRID and req.header_value('authorization') is not None:
            query = req.post_data_json
            self.requests.append((req.url, req.method))
            self.direct.append(query['First'])
            self.direct_queries.append(query)
            if self.direct_defect == 'http':
                return route.fulfill(status=503, content_type='application/json', body='{}')
            if self.direct_defect == 'auth':
                return route.fulfill(status=403, content_type='application/json', body='{}')
            if self.direct_defect == 'changed-total':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'TotalRecords': self.total + 1,
                        'Data': [ROW] * 10, 'Index': None}}))
            if self.direct_defect == 'changed-total-bad-shape':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'TotalRecords': self.total + 1,
                        'Data': 'SYNTHETIC UNSUPPORTED SHAPE', 'Extra': True}}))
            if self.direct_defect == 'short':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'TotalRecords': self.total,
                        'Data': [ROW] * 9, 'Index': None}}))
            if self.direct_defect == 'probe-short' and query['Rows'] == 100:
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'TotalRecords': self.total,
                        'Data': [ROW] * 9, 'Index': None}}))
            if self.direct_defect == 'probe-prefix' and query['Rows'] == 100:
                rows = [{**ROW, 'Name': 'SYNTHETIC CHANGED PREFIX'}]
                rows += [ROW] * (min(query['Rows'], self.total) - 1)
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'TotalRecords': self.total,
                        'Data': rows, 'Index': None}}))
            first = query['First']
            count = 0 if first >= self.total else min(query['Rows'], self.total - first)
            return route.fulfill(content_type='application/json', body=corpus.wire({
                'IsSuccessful': True, 'Payload': {'TotalRecords': self.total,
                    'Data': [ROW] * count, 'Index': None}}))
        if req.url == GRID and self.direct_defect == 'unreviewed-query':
            self.requests.append((req.url, req.method))
            return route.fulfill(content_type='application/json',
                                 body=self.grid_raw[req.post_data_json['First']])
        return super().route(route)


@pytest.mark.parametrize('total,seed_first,expected', [
    (12, 0, [0]), (12, 10, [0]), (31, 0, [0]), (115, 0, [0, 100]),
])
def test_l4_direct_uses_seed_once_and_original_replay(
        browser, tmp_path, monkeypatch, total, seed_first, expected):
    fixture = DirectL4(browser, monkeypatch, total=total, seed_first=seed_first)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path,
                               l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            prepare(page)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            original = list(capture.iter_bodies())
            assert fixture.direct == expected
            assert fixture.requests.count((GRID, 'POST')) == 1 + len(expected)
            if total >= 100:
                assert [q['Rows'] for q in fixture.direct_queries] == [100, 100]
            result = adapter.adapt_corporate_detail(original, fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            section = next(s for s in result['sections'] if s['name'] == 'L4')
            assert section['tables'][0]['body_row_count'] == total
            fixture.record['detail_url'] = DETAIL
            held = checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held, fixture.record, corpus.SCOPE, forms) == result
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.unexpected == []
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', [
    'http', 'auth', 'changed-total', 'changed-total-bad-shape', 'short', 'page-cap',
    'unreviewed-query', 'missing-period',
])
def test_l4_direct_refusal_never_claims_native(browser, tmp_path, monkeypatch, defect):
    fixture = DirectL4(browser, monkeypatch, total=31, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path,
                               l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            prepare(page)
            if defect == 'missing-period':
                fixture.record['source_fields'].pop('TaxPeriodCode')

            def observe():
                return observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                    approved_digest=fixture.pins[ASSET], max_pages=1 if defect == 'page-cap' else 1000)

            if defect in ('changed-total', 'changed-total-bad-shape'):
                with pytest.raises(adapter.JsonSafetyError, match='total changed'):
                    observe()
                return
            assert observe() is None
            manifest = capture.drain()
            if defect == 'auth':
                assert 'authorization-rejected' in manifest['reasons']
            expected = {
                'http': [0], 'auth': [0], 'short': [0, 10],
            }.get(defect, [])
            assert fixture.direct == expected
            assert page.evaluate('window.forbiddenClicks') == 0
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', ['probe-short', 'probe-prefix'])
def test_l4_probe_rejection_falls_back_to_seed_size(
        browser, tmp_path, monkeypatch, defect):
    fixture = DirectL4(browser, monkeypatch, total=31, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path,
                               l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            prepare(page)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            manifest = capture.drain()
            assert manifest['complete']
            assert fixture.direct == [0, 10, 20, 30]
            assert fixture.requests.count((GRID, 'POST')) == 5
            original = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(original, fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            section = next(s for s in result['sections'] if s['name'] == 'L4')
            assert section['tables'][0]['body_row_count'] == 31
            fixture.record['detail_url'] = DETAIL
            held = checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE)
            assert adapter.adapt_corporate_detail(held, fixture.record, corpus.SCOPE, forms) == result
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.unexpected == []
    finally:
        fixture.close()


def test_probe_matching_requires_exact_typed_prefix_and_fatal_changed_total():
    from coretax_json_capture import (
        _grid_exact_match, _l9_group_probe_matches, _reviewed_grid_probe_matches)
    from coretax_json import _UnsupportedMetadata

    def wire(rows, total, *, extra=None, data_override=None):
        payload = {'TotalRecords': total,
                   'Data': rows if data_override is None else data_override, 'Index': None}
        if extra is not None:
            payload = {**payload, **extra}
        return corpus.wire({'IsSuccessful': True, 'Payload': payload}).encode('utf-8')

    query = {'First': 0, 'Rows': 100}
    seed_rows = [{'v': True}, {'nested': [1, '2']}]
    probe_rows = [{'v': True}, {'nested': [1, '2']}, {'last': 'SYNTHETIC'}]
    seed_raw = wire(seed_rows, 3)
    assert _reviewed_grid_probe_matches(wire(probe_rows, 3), seed_raw, query, 3, GRID)
    assert not _reviewed_grid_probe_matches(
        wire([{'v': 1}, *probe_rows[1:]], 3), seed_raw, query, 3, GRID)
    assert not _reviewed_grid_probe_matches(
        wire([{'v': True}, {'nested': ['1', 2]}, probe_rows[2]], 3),
        seed_raw, query, 3, GRID)
    assert not _reviewed_grid_probe_matches(
        wire([probe_rows[1], probe_rows[0], probe_rows[2]], 3), seed_raw, query, 3, GRID)
    assert not _reviewed_grid_probe_matches(
        wire(probe_rows, 3, data_override='SYNTHETIC UNSUPPORTED'),
        seed_raw, query, 3, GRID)
    with pytest.raises(adapter.JsonSafetyError, match='total changed'):
        _reviewed_grid_probe_matches(
            wire(probe_rows, 4, extra={'Extra': 'SYNTHETIC'}, data_override='bad'),
            seed_raw, query, 3, GRID)
    with pytest.raises(_UnsupportedMetadata):
        from coretax_json_capture import _reviewed_grid_page_total
        _reviewed_grid_page_total(
            GRID, query, wire(probe_rows, 3, data_override='bad'), 3)

    l9_query = {'ReturnSheetRecordId': corpus.RECORD_ID, 'GroupType': 'Group 1',
                'First': 0, 'Rows': 100, 'SortField': '', 'SortOrder': 1,
                'Filters': [], 'LanguageId': 'id-ID'}
    l9_rows = [{'GroupType': 'Group 1', 'v': True}, {'GroupType': 'Group 1', 'v': 2},
               {'GroupType': 'Group 1', 'v': 3}]
    l9_seed = wire(l9_rows[:2], 3)
    assert _l9_group_probe_matches(wire(l9_rows, 3), l9_seed, l9_query, 3)
    assert not _l9_group_probe_matches(
        wire([{**l9_rows[0], 'v': 1}, *l9_rows[1:]], 3), l9_seed, l9_query, 3)
    with pytest.raises(adapter.JsonSafetyError, match='total changed'):
        _l9_group_probe_matches(
            wire(l9_rows, 4, data_override='bad', extra={'Extra': 'SYNTHETIC'}),
            l9_seed, l9_query, 3)
    assert _grid_exact_match({'a': 1, 'b': [True]}, {'b': [True], 'a': 1})
