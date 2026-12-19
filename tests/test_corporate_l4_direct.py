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
            self.direct.append(req.post_data_json['First'])
            if self.direct_defect == 'http':
                return route.fulfill(status=503, content_type='application/json', body='{}')
            if self.direct_defect == 'auth':
                return route.fulfill(status=403, content_type='application/json', body='{}')
            if self.direct_defect == 'changed-total':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'TotalRecords': self.total + 1,
                        'Data': [ROW] * 10, 'Index': None}}))
            if self.direct_defect == 'short':
                return route.fulfill(content_type='application/json', body=corpus.wire({
                    'IsSuccessful': True, 'Payload': {'TotalRecords': self.total,
                        'Data': [ROW] * 9, 'Index': None}}))
        if req.url == GRID and self.direct_defect == 'unreviewed-query':
            self.requests.append((req.url, req.method))
            return route.fulfill(content_type='application/json',
                                 body=self.grid_raw[req.post_data_json['First']])
        return super().route(route)


@pytest.mark.parametrize('total,seed_first,expected', [
    (12, 0, [10]), (12, 10, [0]), (31, 0, [10, 20, 30]),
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
    'http', 'auth', 'changed-total', 'short', 'page-cap', 'unreviewed-query', 'missing-period',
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

            if defect == 'changed-total':
                with pytest.raises(adapter.JsonSafetyError, match='total changed'):
                    observe()
                return
            assert observe() is None
            manifest = capture.drain()
            if defect == 'auth':
                assert 'authorization-rejected' in manifest['reasons']
            assert fixture.direct == (
                [] if defect in ('page-cap', 'unreviewed-query', 'missing-period') else [10])
            assert page.evaluate('window.forbiddenClicks') == 0
    finally:
        fixture.close()
