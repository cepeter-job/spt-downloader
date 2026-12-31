"""Opt-in Masa/PPh21 direct missing-page acquisition retains original custody."""
from copy import deepcopy
import hashlib
import html
import json
from pathlib import Path
import re
import time
from types import MethodType, SimpleNamespace

import pytest
from playwright.sync_api import Error as PlaywrightError

import coretax
import coretax_browser as driver
import coretax_masa_observer as masa_observer
import coretax_pph21_observer as pph21_observer
from coretax_json import ORIGIN, JsonSafetyError, _UnsupportedMetadata
from coretax_json_capture import (
    DetailJsonCapture,
    _masa_api_families,
    _masa_fetch_pages,
    _masa_grid_roles,
    _masa_plan,
    _masa_probe,
    _masa_probe_matches,
    _masa_probe_query,
    _masa_prepare_plan,
    _masa_reviewed_grid_query,
    checkpoint_bodies,
)
from coretax_masa_json import adapt_masa_detail
from masa_json_fixtures import FOREIGN, RECORD, SCOPE, packet, selected
from masa_observer_fixture import ASSETS, BUILD, FORMS as MASA_FORMS, FRAME as MASA_FRAME, MAIN, Fixture as MasaFixture
from masa_projection_fixture import native_case as ppn_native_case
from support.pph21_observer_fixture import (
    ARTICLE,
    BUILD as PPH21_BUILD,
    FRAME as PPH21_FRAME,
    GRID_API_URL,
    GRIDS as PPH21_GRIDS,
    PRIMARY_URL as PPH21_PRIMARY,
    Fixture as Pph21Fixture,
)
from spt_desktop import diagnostics
from support_masa_native import browser as browser, exported
from support_templates import run_for
from test_diagnostics import records as diagnostic_records
from test_pph21_template import export as export_pph21
from support.unifikasi_observer_fixture import NativeFixture as UnifikasiNativeFixture


class _OwnedBrowser:
    def __init__(self, browser_instance):
        self._browser = browser_instance

    def new_context(self, **kwargs):
        context = self._browser.new_context(service_workers='block', **kwargs)
        context._spt_financial_route_policy = 'service_workers_blocked'
        return context


def prepare_token(page):
    page.evaluate("""() => sessionStorage.setItem('cats-angular-clientuser:synthetic',
        JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}))""")


def pin_masa(monkeypatch):
    from conftest import pin_override
    digest = hashlib.sha256(BUILD).hexdigest()
    pin_override(monkeypatch, {MAIN: digest, **{url: digest for url in ASSETS.values()}})
    monkeypatch.setattr(masa_observer, '_auto_refresh_build_pins', lambda *a, **kw: None)


def pin_pph21(monkeypatch):
    from conftest import pin_override
    digest = hashlib.sha256(PPH21_BUILD).hexdigest()
    pin_override(monkeypatch, {MAIN: digest, ARTICLE: digest})
    monkeypatch.setattr(pph21_observer, '_auto_refresh_build_pins', lambda *a, **kw: None)


def workbook_values(book):
    return {
        sheet: [[cell.value for cell in row] for row in book[sheet].iter_rows()]
        for sheet in book.sheetnames
    }


def assert_saved_workbook_parity(direct_book, passive_book):
    """Compare reopened workbooks; assert explicit per-sheet dimensions first."""
    direct_values = workbook_values(direct_book)
    passive_values = workbook_values(passive_book)
    assert list(direct_values) == list(passive_values)
    direct_counts = {
        sheet: (len(rows), max((len(row) for row in rows), default=0))
        for sheet, rows in direct_values.items()
    }
    passive_counts = {
        sheet: (len(rows), max((len(row) for row in rows), default=0))
        for sheet, rows in passive_values.items()
    }
    # Explicit row/column counts before any cell/zip comparison so a missing or
    # extra exported row is reported with the sheet and both counts.
    assert direct_counts == passive_counts, (direct_counts, passive_counts)
    diffs = []
    for sheet in direct_values:
        direct_rows = direct_values[sheet]
        passive_rows = passive_values[sheet]
        assert len(direct_rows) == len(passive_rows), sheet
        for row_index, (direct_row, passive_row) in enumerate(zip(direct_rows, passive_rows)):
            assert len(direct_row) == len(passive_row), (
                sheet, row_index, len(direct_row), len(passive_row))
            for column, (direct_cell, passive_cell) in enumerate(zip(direct_row, passive_row)):
                if direct_cell != passive_cell:
                    diffs.append((sheet, row_index, column, direct_cell, passive_cell))
    assert diffs == []
    return direct_counts


def _table_html(shape):
    headers = ''.join('<th>' + html.escape(label) + '</th>' for label in shape['headers'])
    footer = ''.join(
        '<tr>' + ''.join('<td colspan="' + str(span) + '">DOM-FOOTER-TRAP</td>' for span in row) + '</tr>'
        for row in shape['footer_spans']
    )
    return ('<table><thead><tr>' + headers + '</tr></thead>'
            '<tbody><tr><td>DOM-BODY-TRAP</td></tr></tbody>'
            + ('<tfoot>' + footer + '</tfoot>' if footer else '') + '</table>')


_DIRECT_MASA_SCRIPT = r"""
window.forbiddenClicks=0;window.valueReads=0;window.turnClicks=0;
function forbidden(){window.forbiddenClicks++;}
function send(endpoint,body){return fetch(cfg.prefix+endpoint,{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)});}
function load(g){const c=JSON.parse(g.dataset.config);
    const total=c.total, rows=c.rows, shown=c.markerTotal!==undefined?c.markerTotal:total;
    const start=total===0?0:c.first+1, end=Math.min(c.first+rows,total);
    g.querySelector('.p-paginator-current').textContent='Showing '+start+' to '+end+' of '+shown;
    g.querySelector('.p-paginator-prev').disabled=c.first===0;
    g.querySelector('.p-paginator-next').disabled=c.first+rows>=total;
    if(cfg.defect==='missing-request')return;
    const sortField=cfg.defect==='unreviewed-query'?'Name':'';
    const filters=cfg.defect==='filtered'?[{Field:'X'}]:[];
    const body={ReturnSheetRecordId:cfg.record,First:c.first,Rows:rows,Filters:filters,SortField:sortField,SortOrder:1,LanguageId:'id-ID'};
    if(c.endpoint.indexOf('/loadndvat/')!==-1)body.IsNormalVAT=true;
    return send(c.endpoint,body).catch(()=>{delete g.dataset.loaded;});}
function turn(button,sign){window.turnClicks++;const g=button.closest('p-table'),c=JSON.parse(g.dataset.config);c.first+=sign*c.rows;g.dataset.config=JSON.stringify(c);load(g);}
function footer(g){const c=JSON.parse(g.dataset.config);
    if(c.endpoint!=='/loadndvat/lc-grid')return;
    return send('/loadndvat/lc-grid/footer',{ReturnSheetRecordId:cfg.record,IsNormalVAT:true});}
function show(i){document.querySelectorAll('[data-main-panel]').forEach((p,j)=>{
    p.style.display=i===j?'block':'none';if(i===j)p.querySelectorAll('p-table').forEach(g=>{if(!g.dataset.loaded){g.dataset.loaded='1';load(g);footer(g);}});
});}
window.primaryDone=false;send(cfg.primary,{RecordId:cfg.record,OnManualClick:false}).finally(()=>window.primaryDone=true);
for(const property of ['value','checked'])Object.defineProperty(HTMLInputElement.prototype,property,{get(){window.valueReads++;throw Error('DOM values are forbidden');}});
"""


class DirectPpnFixture(MasaFixture):
    def __init__(self, browser_instance, *, total=25, size=10, seed_first=0, defect=None,
                 locale='id-ID', timezone='Asia/Jakarta'):
        self.native = ppn_native_case('PPN', populated=True)
        self.total, self.size, self.seed_first = total, size, seed_first
        self.direct_defect = defect
        self.direct = []
        self.requests = []
        self.la2_url = ORIGIN + '/returnsheet/api/loadndvat/la2-grid'
        self.rows_by_url = {}
        for packet in self.native['packets']:
            url = packet['context']['url']
            if '/loadndvat/' in url and not url.endswith('/footer'):
                data = json.loads(packet['body'])['Payload']['Data']
                if url == self.la2_url and data:
                    template = data[0]
                    self.rows_by_url[url] = [
                        {**deepcopy(template), 'Name': f'SYNTHETIC BUYER {i}',
                         'DocumentNumber': f'0000{i:03d}',
                         'TaxBase': (str(1200 + i)
                                     if self.direct_defect == 'probe-prefix-type-str-num'
                                     else 1200 + i)}
                        for i in range(total)
                    ]
                else:
                    self.rows_by_url[url] = []
        super().__init__(_OwnedBrowser(browser_instance), 'PPN', defect=defect if defect in (
            'filtered', 'unreviewed-query', 'foreign-request', 'missing-request') else None,
            locale=locale, timezone=timezone)
        self.record = deepcopy(self.native['record'])

    def shape(self, suffix):
        return next(t for f in self.native['forms'] for t in f['tables'] if t['name'] == suffix)

    def _probe_defect_reply(self, rows, q, total):
        if q['Rows'] != 100:
            return None
        if self.direct_defect == 'probe-short':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:10], 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['Name'] = 'SYNTHETIC CHANGED BUYER'
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix-type-num-str':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['TaxBase'] = str(changed[0]['TaxBase'])
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix-type-str-num':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['TaxBase'] = int(changed[0]['TaxBase'])
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-unsupported-shape':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total, 'Index': 1}}
        if self.direct_defect == 'probe-changed-total-bad-shape':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total + 1, 'Index': 1}}
        return None

    def route(self, route):
        req = route.request
        url = req.url
        if '/prefillreturnsheet/nvat' in url:
            return route.fulfill(content_type='application/json', body=self.native['packets'][0]['body'])
        if url.endswith('/loadndvat/lc-grid/footer'):
            packet = next(p for p in self.native['packets'] if p['context']['url'] == url)
            return route.fulfill(content_type='application/json', body=packet['body'])
        if '/loadndvat/' in url and url.endswith('-grid'):
            self.requests.append((url, req.method))
            q = req.post_data_json
            rows = self.rows_by_url[url]
            total = len(rows)
            if req.header_value('authorization') is not None:
                self.direct.append((url, q['First']))
                if self.direct_defect == 'http':
                    return route.fulfill(status=503, content_type='application/json', body='{}')
                if self.direct_defect == 'auth':
                    return route.fulfill(status=403, content_type='application/json', body='{}')
                if self.direct_defect == 'changed-total':
                    return route.fulfill(content_type='application/json', body=json.dumps({
                        'IsSuccessful': True,
                        'Payload': {'Data': rows[q['First']:q['First'] + q['Rows']],
                                    'TotalRecords': total + 1, 'Index': None},
                    }))
                if self.direct_defect == 'short':
                    sliced = rows[q['First']:q['First'] + q['Rows']]
                    return route.fulfill(content_type='application/json', body=json.dumps({
                        'IsSuccessful': True,
                        'Payload': {'Data': sliced[:-1], 'TotalRecords': total, 'Index': None},
                    }))
                probe_reply = self._probe_defect_reply(rows, q, total)
                if probe_reply is not None:
                    return route.fulfill(
                        content_type='application/json', body=json.dumps(probe_reply))
            return route.fulfill(content_type='application/json', body=json.dumps({
                'IsSuccessful': True,
                'Payload': {'Data': rows[q['First']:q['First'] + q['Rows']],
                            'TotalRecords': total, 'Index': None},
            }))
        return super().route(route)

    def table(self, selector, grid, group):
        shape = self.shape(grid)
        grid_total = self.total if grid == 'la2' else 0
        grid_first = self.seed_first if grid == 'la2' else 0
        grid_rows = self.size if grid == 'la2' else 10
        cfg = {'endpoint': '/loadndvat/' + grid + '-grid', 'first': grid_first,
               'rows': grid_rows, 'total': grid_total}
        if self.direct_defect == 'marker-mismatch' and grid == 'la2':
            cfg['markerTotal'] = grid_total + 5
        config = html.escape(json.dumps(cfg), quote=True)
        heading = shape['group'] or group
        return ('<p-panel><div class="p-panel-header"><span class="p-panel-title">' + html.escape(heading)
                + '</span></div><div class="p-panel-content"><' + selector + '><p-table data-config="' + config + '">'
                + _table_html(shape)
                + '<p-paginator><div class="p-paginator"><p-dropdown style="display:block">' + str(grid_rows) + '</p-dropdown>'
                '<span class="p-paginator-current"></span>'
                '<button class="p-paginator-prev" onclick="turn(this,-1)">Previous</button>'
                '<button class="p-paginator-next" onclick="turn(this,1)">Next</button></div></p-paginator>'
                '</p-table></' + selector + '></div></p-panel>')

    def document(self):
        tabs, panels = [], []
        induk_html = (
            '<div><label for="f0">SYNTHETIC EXPORT</label>'
            '<input id="f0" formcontrolname="ExportOfTangibleGoods" value="DOM-INPUT-TRAP" readonly></div>'
            '<p-accordion><h3 class="p-accordion-header-text">'
            'VIII. PEMUNGUTAN PPN ATAU PPN DAN PPNBM OLEH PIHAK LAIN</h3>'
            '<div class="p-accordion-content">'
            '<div><label for="f1">Jumlah PPN dan PPnBM yang dipungut</label><label>PPN (Rupiah)</label>'
            '<input id="f1" formcontrolname="TotalVATandSTLGCollectedByOtherPartiesVAT" value="DOM-INPUT-TRAP" readonly></div>'
            '<div class="row"><div class="col-md-5"><table><tr><td>LAYOUT-LABEL-TABLE</td></tr></table></div></div>'
            '<button onclick="forbidden()">Submit</button></div></p-accordion>'
        )
        for index, (name, selector, grids) in enumerate(MASA_FORMS['PPN']):
            tabs.append(f'<li><a role="tab" href="#" aria-controls="p{index}" onclick="show({index});return false">{name}</a></li>')
            content = induk_html if name == 'INDUK' else ''.join(self.table(*grid) for grid in grids)
            if selector:
                content = '<' + selector + '>' + content + '</' + selector + '>'
            panels.append(
                f'<div data-main-panel class="p-tabview-panel" id="p{index}" '
                f'style="display:{"block" if index == 0 else "none"}">{content}</div>'
            )
        config = {
            'record': FOREIGN if self.direct_defect == 'foreign-identity' else RECORD,
            'prefix': ORIGIN + '/returnsheet/api',
            'defect': self.direct_defect,
            'primary': '/prefillreturnsheet/nvat',
        }
        return ('<html><head><link rel="icon" href="data:,"><style>p-table,p-panel,p-accordion{display:block}</style>'
                '<script src="' + MAIN + '"></script><script src="' + ASSETS['PPN'] + '"></script></head>'
                '<body><div class="main-content"><div class="p-tabview"><ul class="p-tabview-nav">' + ''.join(tabs)
                + '</ul><div class="p-tabview-panels">' + ''.join(panels) + '</div></div></div>'
                '<script>const cfg=' + json.dumps(config) + ';' + _DIRECT_MASA_SCRIPT + '</script></body></html>')


class DirectUnifikasiFixture(UnifikasiNativeFixture):
    def __init__(self, browser_instance, *, totals=None, firsts=None, defect=None):
        self.totals = totals or {
            'list-i-bpu': 0, 'list-i-bpnr': 12, 'list-ii-sp': 25, 'list-ii-cy': 7, 'attachment-i': 12,
        }
        self.firsts = firsts or {
            'list-i-bpu': 0, 'list-i-bpnr': 10, 'list-ii-sp': 0, 'list-ii-cy': 0, 'attachment-i': 10,
        }
        self.direct_defect = defect
        self.direct = []
        self.requests = []
        super().__init__(_OwnedBrowser(browser_instance), 'PPh Unifikasi', defect=defect if defect in (
            'unreviewed-query', 'filtered') else None)

    def _probe_defect_reply(self, rows, q, total):
        if self.direct_defect == 'probe-short':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:10], 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['TaxBase'] = 999999
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix-type-num-str':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['TaxBase'] = str(changed[0]['TaxBase'])
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix-type-str-num':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['TaxBase'] = int(changed[0]['TaxBase'])
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-unsupported-shape':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total, 'Index': 1}}
        if self.direct_defect == 'probe-changed-total-bad-shape':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total + 1, 'Index': 1}}
        if self.direct_defect == 'probe-unsuccessful':
            return {'IsSuccessful': False}
        if self.direct_defect == 'probe-unsuccessful-changed-total':
            return {'IsSuccessful': False, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total + 1, 'Index': None}}
        if self.direct_defect == 'probe-unsuccessful-changed-total-bad-shape':
            return {'IsSuccessful': False, 'Payload': {
                'Data': 'unsupported', 'TotalRecords': total + 1, 'Index': 1}}
        return None

    def route(self, route):
        req = route.request
        url = req.url
        if '/loadwtr/' in url and url.endswith('-grid'):
            self.requests.append((url, req.method))
            suffix = url.rsplit('/', 1)[-1].removesuffix('-grid')
            source = next(p for p in self.native['packets'] if p['context']['url'] == url)
            base_row = json.loads(source['body'])['Payload']['Data'][0]
            total = self.totals[suffix]
            rows = [{**deepcopy(base_row), 'TaxBase': (
                str(1200 + i) if self.direct_defect == 'probe-prefix-type-str-num'
                else 1200 + i)} for i in range(total)]
            q = req.post_data_json
            if (self.direct_defect == 'failed-seed' and suffix == 'attachment-i'
                    and req.header_value('authorization') is None
                    and not getattr(self, 'seed_failed', False)):
                self.seed_failed = True
                return route.abort()
            if req.header_value('authorization') is not None:
                self.direct.append((suffix, q['First']))
                if self.direct_defect == 'auth':
                    return route.fulfill(status=403, content_type='application/json', body='{}')
                if self.direct_defect == 'changed-total':
                    return self.json(route, {'IsSuccessful': True, 'Payload': {
                        'Data': rows[q['First']:q['First'] + q['Rows']],
                        'TotalRecords': total + 1, 'Index': None,
                    }})
                if self.direct_defect == 'short':
                    sliced = rows[q['First']:q['First'] + q['Rows']]
                    return self.json(route, {'IsSuccessful': True, 'Payload': {
                        'Data': sliced[:-1], 'TotalRecords': total, 'Index': None,
                    }})
                if q['Rows'] == 100:
                    probe_reply = self._probe_defect_reply(rows, q, total)
                    if probe_reply is not None:
                        return self.json(route, probe_reply)
            return self.json(route, {'IsSuccessful': True, 'Payload': {
                'Data': rows[q['First']:q['First'] + q['Rows']],
                'TotalRecords': total, 'Index': None,
            }})
        return super().route(route)

    def table(self, selector, suffix, group):
        original = super().table(selector, suffix, group)
        cfg = {'endpoint': '/loadwtr/' + suffix + '-grid', 'first': self.firsts[suffix],
               'rows': 10, 'total': self.totals[suffix]}
        escaped = html.escape(json.dumps(cfg), quote=True)
        updated = re.sub(r'data-config="[^"]*"', lambda _: f'data-config="{escaped}"', original, count=1)
        return updated.replace('onclick="turn(this,-10)"', 'onclick="turn(this,-1)"').replace(
            'onclick="turn(this,10)"', 'onclick="turn(this,1)"')

    def document(self):
        doc = super().document()
        marker = '<script>const cfg='
        head, tail = doc.split(marker, 1)
        cfg_json = tail.split(';', 1)[0]
        traps = '''
for(const node of document.querySelectorAll('tbody td,tfoot td,.p-dropdown-label')){
 for(const property of ['textContent','innerText']) Object.defineProperty(node,property,{get(){window.valueReads++;throw Error('DOM business values forbidden');}});
}
'''
        return head + marker + cfg_json + ';' + _DIRECT_MASA_SCRIPT + traps + '</script></body></html>'


class DirectPph21Fixture(Pph21Fixture):
    def __init__(self, browser_instance, *, totals=None, firsts=None, size=10, defect=None, branch_summary=False):
        self.size = size
        self.totals = totals or {
            'l1a': 25, 'l1b-bpa1': 0, 'l1b-bpa2': 12,
            'l2-bpa1': 7, 'l2-bpa2': 12, 'l3-bp21': 12, 'l3-bp26': 12,
        }
        self.firsts = firsts or {
            'l1a': 0, 'l1b-bpa1': 0, 'l1b-bpa2': 10,
            'l2-bpa1': 0, 'l2-bpa2': 10, 'l3-bp21': 0, 'l3-bp26': 10,
        }
        self.direct_defect = defect
        self.direct = []
        self.requests = []
        super().__init__(
            _OwnedBrowser(browser_instance),
            defect='invalid-group' if defect == 'wrong-group' else None,
            native=True,
            branch_summary=branch_summary,
        )

    def _probe_defect_reply(self, rows, q, total):
        if self.direct_defect == 'probe-short':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:10], 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['GrossIncome'] = 999999
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix-type-num-str':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['GrossIncome'] = str(changed[0]['GrossIncome'])
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-prefix-type-str-num':
            changed = deepcopy(rows[:q['Rows']])
            changed[0]['GrossIncome'] = int(changed[0]['GrossIncome'])
            return {'IsSuccessful': True, 'Payload': {
                'Data': changed, 'TotalRecords': total, 'Index': None}}
        if self.direct_defect == 'probe-unsupported-shape':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total, 'Index': 1}}
        if self.direct_defect == 'probe-changed-total-bad-shape':
            return {'IsSuccessful': True, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total + 1, 'Index': 1}}
        if self.direct_defect == 'probe-unsuccessful':
            return {'IsSuccessful': False}
        if self.direct_defect == 'probe-unsuccessful-changed-total':
            return {'IsSuccessful': False, 'Payload': {
                'Data': rows[:q['Rows']], 'TotalRecords': total + 1, 'Index': None}}
        if self.direct_defect == 'probe-unsuccessful-changed-total-bad-shape':
            return {'IsSuccessful': False, 'Payload': {
                'Data': 'unsupported', 'TotalRecords': total + 1, 'Index': 1}}
        return None

    def route(self, route):
        req = route.request
        url = req.url
        if req.method == 'POST' and url in {GRID_API_URL + name + '-grid' for name in PPH21_GRIDS}:
            self.requests.append((url, req.method))
            suffix = url.rsplit('/', 1)[-1].removesuffix('-grid')
            base_row = json.loads(self.source_packets[url])['Payload']['Data'][0]
            total = self.totals[suffix]
            rows = [{**deepcopy(base_row), 'GrossIncome': (
                str(1200 + i) if self.direct_defect == 'probe-prefix-type-str-num'
                else 1200 + i)} for i in range(total)]
            q = req.post_data_json
            if req.header_value('authorization') is not None:
                self.direct.append((suffix, q['First']))
                if self.direct_defect == 'auth':
                    return route.fulfill(status=403, content_type='application/json', body='{}')
                if self.direct_defect == 'changed-total':
                    return route.fulfill(content_type='application/json', body=json.dumps({
                        'IsSuccessful': True,
                        'Payload': {'Data': rows[q['First']:q['First'] + q['Rows']],
                                    'TotalRecords': total + 1, 'Index': None},
                    }))
                if self.direct_defect == 'short':
                    sliced = rows[q['First']:q['First'] + q['Rows']]
                    return route.fulfill(content_type='application/json', body=json.dumps({
                        'IsSuccessful': True,
                        'Payload': {'Data': sliced[:-1], 'TotalRecords': total, 'Index': None},
                    }))
                if q['Rows'] == 100:
                    probe_reply = self._probe_defect_reply(rows, q, total)
                    if probe_reply is not None:
                        return route.fulfill(
                            content_type='application/json', body=json.dumps(probe_reply))
            return route.fulfill(content_type='application/json', body=json.dumps({
                'IsSuccessful': True,
                'Payload': {'Data': rows[q['First']:q['First'] + q['Rows']],
                            'TotalRecords': total, 'Index': None},
            }))
        return super().route(route)

    def table(self, suffix, form, group):
        original = super().table(suffix, form, group)
        cfg = {'endpoint': GRID_API_URL + suffix + '-grid', 'first': self.firsts[suffix],
               'rows': self.size, 'total': self.totals[suffix]}
        escaped = html.escape(json.dumps(cfg), quote=True)
        return re.sub(r'data-config="[^"]*"', lambda _: f'data-config="{escaped}"', original, count=1)

    def document(self):
        doc = super().document()
        sort_expr = "'Name'" if self.direct_defect == 'unreviewed-query' else "''"
        old_load = (
            "g.querySelector('.p-paginator-current').textContent='Showing '+(c.first+1)+' to '+Math.min(c.first+10,12)+' of 12';\n"
            " g.querySelector('.p-paginator-prev').disabled=c.first===0;g.querySelector('.p-paginator-next').disabled=c.first+10>=12;\n"
            " if(cfg.defect==='missing-request')return;\n"
            " return send(c.endpoint,{ReturnSheetRecordId:cfg.record,First:c.first,Rows:10,Filters:[],SortField:'',SortOrder:1});}"
        )
        assert old_load in doc
        doc = doc.replace('window.forbiddenClicks=0;window.valueReads=0;',
                          'window.forbiddenClicks=0;window.valueReads=0;window.turnClicks=0;')
        doc = doc.replace(
            old_load,
            "const start=c.total===0?0:c.first+1,end=Math.min(c.first+c.rows,c.total);\n"
            " g.querySelector('.p-paginator-current').textContent='Showing '+start+' to '+end+' of '+c.total;\n"
            " g.querySelector('.p-paginator-prev').disabled=c.first===0;g.querySelector('.p-paginator-next').disabled=c.first+c.rows>=c.total;\n"
            " if(cfg.defect==='missing-request')return;\n"
            f" return send(c.endpoint,{{ReturnSheetRecordId:cfg.record,First:c.first,Rows:c.rows,Filters:[],SortField:{sort_expr},SortOrder:1,LanguageId:'id-ID'}});}}",
        )
        doc = doc.replace(
            'function turn(button,delta){',
            'function turn(button,delta){window.turnClicks++;',
        )
        return doc


def _run_masa_capture(fixture, frame_url, tmp_path, *, masa_api_first):
    observed = {}
    tax = fixture.record['meta']['Jenis Pajak']
    observer_mod = pph21_observer if tax == 'PPh Pasal 21/26' else masa_observer
    observer_name = 'observe_pph21_forms' if tax == 'PPh Pasal 21/26' else 'observe_masa_forms'
    original_observe = getattr(observer_mod, observer_name)

    def wrapped(*args, **kwargs):
        forms = original_observe(*args, **kwargs)
        observed['forms'] = forms
        return forms

    setattr(observer_mod, observer_name, wrapped)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first=masa_api_first) as capture:
            fixture.page.goto(frame_url)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            result = driver._hybrid_detail(fixture.page, fixture.record, SCOPE, tmp_path, capture, 50, None)
            return result, capture.drain(), observed.get('forms')
    finally:
        setattr(observer_mod, observer_name, original_observe)


@pytest.mark.parametrize('total,size,seed_first,expected,expected_pages', [
    (0, 10, 0, [], 1),
    (7, 10, 0, [], 1),
    (25, 10, 0, [0], 1),
    (12, 10, 10, [0], 2),
    (63, 50, 0, [50], 2),
])
def test_ppn_direct_acquires_only_missing_offsets_and_matches_passive_workbook(
        browser, tmp_path, monkeypatch, total, size, seed_first, expected, expected_pages):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    diag_root = tmp_path / 'diag'
    direct_dir = tmp_path / 'direct'
    direct_dir.mkdir()
    fixture = DirectPpnFixture(browser, total=total, size=size, seed_first=seed_first)
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(fixture, MASA_FRAME, direct_dir, masa_api_first='ppn')
            assert log.flush()
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.page.evaluate('window.turnClicks') == 0
        assert fixture.page.evaluate('window.valueReads') == 0
        assert fixture.page.evaluate('window.forbiddenClicks') == 0
        assert fixture.unexpected == []
        la2_direct = [first for url, first in fixture.direct if url == fixture.la2_url]
        assert la2_direct == expected
        assert [url for url, _ in fixture.direct if url != fixture.la2_url] == []
        assert fixture.requests.count((fixture.la2_url, 'POST')) == 1 + len(expected)
        a2 = next(s for s in result['sections'] if s['name'] == 'A-2')['tables'][0]
        assert a2['body_row_count'] == total
        assert [row[3] for row in a2['rows'][:total]] == [f'0000{i:03d}' for i in range(total)]
        fixture.record['detail_url'] = MASA_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['coverage']['complete']
        assert replayed['sections'] == result['sections']
        events = [row for row in diagnostic_records(diag_root) if row['event'] == 'masa.ppn_direct_acquisition']
        assert manifest['masa_direct'] == {
            'enabled': True,
            'last_gate': 'verified',
            'attempted_endpoints': 6,
            'quarantined_endpoints': 0,
            'quarantine_reason': None,
            'reacquire_attempted_endpoints': 0,
            'reacquired_endpoints': 0,
            'completed_endpoints': 6,
            'pages': sum(event['pages'] for event in events),
            'total': sum(event['total'] for event in events),
        }
        assert len(events) == 6
        assert all(e['status'] == 'COMPLETE' and e['masa_direct_gate'] == 'verified' for e in events)
        assert result['detail_source']['source_reason'] == 'native_verified'
        detail_event = next(row for row in diagnostic_records(diag_root)
                            if row['event'] == 'detail.source')
        assert detail_event['masa_direct_attempted_endpoints'] == 6
        assert detail_event['masa_direct_pages'] == sum(event['pages'] for event in events)
        assert detail_event['masa_direct_total'] == sum(event['total'] for event in events)
        a2_event = next(e for e in events if e['table_ordinal'] == 2)
        assert a2_event['pages'] == expected_pages and a2_event['total'] == total

        if (total, size, seed_first) in ((25, 10, 0), (12, 10, 10)):
            passive_dir = tmp_path / 'passive'
            passive_dir.mkdir()
            passive = DirectPpnFixture(browser, total=total, size=size, seed_first=seed_first)
            try:
                passive_result, _, _ = _run_masa_capture(passive, MASA_FRAME, passive_dir, masa_api_first=False)
                assert passive_result['detail_source']['used'] == 'json'
                assert passive.page.evaluate('window.turnClicks') > 0
                assert passive.direct == []
                assert result['sections'] == passive_result['sections']
                direct_book = exported(tmp_path / 'xlsx-direct', 'PPN', result['sections'])
                passive_book = exported(tmp_path / 'xlsx-passive', 'PPN', passive_result['sections'])
                try:
                    assert workbook_values(direct_book) == workbook_values(passive_book)
                    assert direct_book['INDUK']['G75'].value == 35
                finally:
                    direct_book.close()
                    passive_book.close()
            finally:
                passive.context.close()
    finally:
        fixture.context.close()


def test_ppn_direct_cross_page_size_global_ordinal_workbook_parity(
        browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = DirectPpnFixture(browser, total=25, size=50, seed_first=0)
    passive = DirectPpnFixture(browser, total=25, size=10, seed_first=0)
    try:
        result, _, _ = _run_masa_capture(fixture, MASA_FRAME, direct_dir, masa_api_first='ppn')
        passive_result, _, _ = _run_masa_capture(passive, MASA_FRAME, passive_dir, masa_api_first=False)
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert passive_result['detail_source']['used'] == 'json'
        assert fixture.page.evaluate('window.turnClicks') == 0
        assert passive.page.evaluate('window.turnClicks') > 0
        direct_a2 = next(s for s in result['sections'] if s['name'] == 'A-2')['tables'][0]
        passive_a2 = next(s for s in passive_result['sections'] if s['name'] == 'A-2')['tables'][0]
        assert direct_a2['body_row_count'] == passive_a2['body_row_count'] == 25
        direct_body = direct_a2['rows'][:direct_a2['body_row_count']]
        passive_body = passive_a2['rows'][:passive_a2['body_row_count']]
        # Global request-offset ordinal: one 50-row API page and 10-row natural
        # pages both number 1..25 continuously, so the No. column now matches.
        expected_no = [str(i) for i in range(1, 26)]
        assert [row[0] for row in direct_body] == expected_no
        assert [row[0] for row in passive_body] == expected_no
        assert [row[1:] for row in direct_body] == [row[1:] for row in passive_body]
        direct_book = exported(tmp_path / 'xlsx-direct', 'PPN', result['sections'])
        passive_book = exported(tmp_path / 'xlsx-passive', 'PPN', passive_result['sections'])
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()
    finally:
        fixture.context.close()
        passive.context.close()


def test_ppn_direct_probe_rows100_multipage_matches_passive_workbook(
        browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    direct = DirectPpnFixture(browser, total=115, size=10, seed_first=0)
    passive = DirectPpnFixture(browser, total=115, size=10, seed_first=0)
    diag_root = tmp_path / 'diag'
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(
                direct, MASA_FRAME, direct_dir, masa_api_first='ppn')
            assert log.flush()
        passive_result, _, _ = _run_masa_capture(
            passive, MASA_FRAME, passive_dir, masa_api_first=False)
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert passive_result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert direct.page.evaluate('window.turnClicks') == 0
        assert passive.page.evaluate('window.turnClicks') > 0
        assert direct.direct == [(direct.la2_url, 0), (direct.la2_url, 100)]
        assert direct.requests.count((direct.la2_url, 'POST')) == 3
        a2 = next(s for s in result['sections'] if s['name'] == 'A-2')['tables'][0]
        assert a2['body_row_count'] == 115
        assert [row[0] for row in a2['rows'][:115]] == [str(i) for i in range(1, 116)]
        assert [row[3] for row in a2['rows'][:115]] == [f'0000{i:03d}' for i in range(115)]
        binding = next(form for form in observed_forms if form['name'] == 'A-2')
        pages = binding['tables'][0]['pages']
        assert [page['request_json']['Rows'] for page in pages] == [100, 100]
        assert [page['request_json']['First'] for page in pages] == [0, 100]
        direct.record['detail_url'] = MASA_FRAME
        held = checkpoint_bodies(direct_dir, manifest, direct.record, SCOPE)
        replayed = adapt_masa_detail(
            held, record=direct.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']
        direct_book = exported(tmp_path / 'xlsx-direct', 'PPN', result['sections'])
        passive_book = exported(tmp_path / 'xlsx-passive', 'PPN', passive_result['sections'])
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()
        events = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'masa.ppn_direct_acquisition']
        a2_event = next(event for event in events if event['table_ordinal'] == 2)
        assert a2_event['pages'] == 2 and a2_event['total'] == 115
        assert a2_event['status'] == 'COMPLETE' and a2_event['masa_direct_gate'] == 'verified'
    finally:
        direct.context.close()
        passive.context.close()


@pytest.mark.parametrize('defect', [
    'probe-short', 'probe-prefix', 'probe-prefix-type-num-str',
    'probe-prefix-type-str-num', 'probe-unsupported-shape'])
def test_ppn_direct_probe_rejection_falls_back_to_seed_size(
        browser, tmp_path, monkeypatch, defect):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    diag_root = tmp_path / 'diag'
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = DirectPpnFixture(browser, total=25, size=10, seed_first=0, defect=defect)
    passive = None
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(
                fixture, MASA_FRAME, direct_dir, masa_api_first='ppn')
            assert log.flush()
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.direct == [
            (fixture.la2_url, 0), (fixture.la2_url, 10), (fixture.la2_url, 20)]
        assert fixture.requests.count((fixture.la2_url, 'POST')) == 4
        assert fixture.page.evaluate('window.turnClicks') == 0
        a2 = next(s for s in result['sections'] if s['name'] == 'A-2')['tables'][0]
        assert a2['body_row_count'] == 25
        assert [row[0] for row in a2['rows'][:25]] == [str(i) for i in range(1, 26)]
        binding = next(form for form in observed_forms if form['name'] == 'A-2')
        pages = binding['tables'][0]['pages']
        assert [page['request_json']['Rows'] for page in pages] == [10, 10, 10]
        assert [page['request_json']['First'] for page in pages] == [0, 10, 20]
        fixture.record['detail_url'] = MASA_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(
            held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']
        passive = DirectPpnFixture(browser, total=25, size=10, seed_first=0, defect=defect)
        passive_result, _, _ = _run_masa_capture(
            passive, MASA_FRAME, passive_dir, masa_api_first=False)
        assert passive_result['detail_source']['used'] == 'json'
        assert result['sections'] == passive_result['sections']
        direct_book = exported(tmp_path / 'xlsx-direct', 'PPN', result['sections'])
        passive_book = exported(tmp_path / 'xlsx-passive', 'PPN', passive_result['sections'])
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()
        events = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'masa.ppn_direct_acquisition']
        a2_event = next(event for event in events if event['table_ordinal'] == 2)
        assert a2_event['pages'] == 3 and a2_event['total'] == 25
        assert a2_event['status'] == 'COMPLETE' and a2_event['masa_direct_gate'] == 'verified'
    finally:
        fixture.context.close()
        if passive is not None:
            passive.context.close()


def test_masa_ppn_probe_helpers_and_rejection_guards(monkeypatch):
    seed = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10, 'Filters': [],
            'SortField': '', 'SortOrder': 1, 'LanguageId': 'id-ID', 'IsNormalVAT': True}
    ppn_endpoint = ORIGIN + '/returnsheet/api/loadndvat/la2-grid'
    probe = _masa_probe_query(
        seed, RECORD, 25, endpoint=ppn_endpoint, ppn_normal_vat=True)
    assert probe == {**seed, 'Rows': 100}
    assert _masa_probe_query(
        seed, RECORD, 10, endpoint=ppn_endpoint, ppn_normal_vat=True) is None
    assert _masa_probe_query(
        seed, RECORD, 25, endpoint=ppn_endpoint, ppn_normal_vat=False) is None
    assert _masa_probe_query(
        {**seed, 'First': 10}, RECORD, 25, endpoint=ppn_endpoint,
        ppn_normal_vat=True) is None
    assert _masa_probe_query(
        {**seed, 'Rows': 50}, RECORD, 25, endpoint=ppn_endpoint,
        ppn_normal_vat=True) is None

    def wire(rows, total=25, **extra):
        payload = {'Data': rows, 'TotalRecords': total, 'Index': None}
        payload.update(extra)
        return json.dumps({'IsSuccessful': True, 'Payload': payload}).encode()

    seed_rows = [{'Name': f'SYNTHETIC {index}', 'TaxBase': 1200 + index}
                 for index in range(10)]
    probe_rows = [{'Name': f'SYNTHETIC {index}', 'TaxBase': 1200 + index}
                  for index in range(25)]
    text_seed_rows = [{**row, 'TaxBase': str(row['TaxBase'])} for row in seed_rows]
    text_probe_rows = [{**row, 'TaxBase': str(row['TaxBase'])} for row in probe_rows]
    seed_raw = wire(seed_rows)
    assert _masa_probe_matches(wire(probe_rows), seed_raw, probe, 25) is True
    assert _masa_probe_matches(wire(text_probe_rows), seed_raw, probe, 25) is False
    assert _masa_probe_matches(
        wire(probe_rows), wire(text_seed_rows), probe, 25) is False
    reordered_probe = [{'TaxBase': row['TaxBase'], 'Name': row['Name']}
                       for row in probe_rows]
    assert _masa_probe_matches(wire(reordered_probe), seed_raw, probe, 25) is True
    nested_seed = [{'Name': row['Name'], 'Meta': {
        'A': [row['TaxBase'], 'x'], 'B': index % 2 == 0}}
        for index, row in enumerate(seed_rows)]
    nested_probe = [{'Name': row['Name'], 'Meta': {
        'B': index % 2 == 0, 'A': [row['TaxBase'], 'x']}}
        for index, row in enumerate(probe_rows)]
    assert _masa_probe_matches(
        wire(nested_probe), wire(nested_seed), probe, 25) is True
    nested_bad = deepcopy(nested_probe)
    nested_bad[0]['Meta']['A'][0] = str(nested_bad[0]['Meta']['A'][0])
    assert _masa_probe_matches(
        wire(nested_bad), wire(nested_seed), probe, 25) is False
    assert _masa_probe_matches(wire(probe_rows[:5]), seed_raw, probe, 25) is False
    assert _masa_probe_matches(
        wire([{'Name': 'SYNTHETIC CHANGED'}, *probe_rows[1:]]), seed_raw, probe, 25) is False
    assert _masa_probe_matches(b'{"IsSuccessful":false}', seed_raw, probe, 25) is False
    assert _masa_probe_matches(
        wire(probe_rows, Index=1), seed_raw, probe, 25) is False
    assert _masa_probe_matches(
        wire(probe_rows, Extra=1), seed_raw, probe, 25) is False
    assert _masa_probe_matches(
        wire(probe_rows, total='25', Index=1), seed_raw, probe, 25) is False
    with pytest.raises(JsonSafetyError):
        _masa_probe_matches(wire(probe_rows, total=26), seed_raw, probe, 25)
    with pytest.raises(JsonSafetyError):
        _masa_probe_matches(
            wire(probe_rows, total=26, Index=1), seed_raw, probe, 25)
    with pytest.raises(JsonSafetyError):
        _masa_probe_matches(
            wire(probe_rows, total='25'), seed_raw, probe, 25)

    fake = SimpleNamespace(_seen=1, _limits={'responses': 2})
    assert _masa_plan(fake, seed, 25, 10, 50) is None
    assert _masa_plan(fake, seed, 25, 10, 2) is None
    fake._seen, fake._limits = 1, {'responses': 3}
    assert _masa_plan(fake, seed, 25, 10, 50, extra=1) is None
    seed_plan = _masa_plan(fake, seed, 25, 10, 50)
    assert [query['First'] for query in seed_plan] == [0, 10, 20]
    assert _masa_prepare_plan(
        fake, ORIGIN + '/returnsheet/api/loadndvat/la2-grid', seed, seed_raw, 25, 50,
        True, RECORD, 1, {'table': 'synthetic'}, lambda: True,
        lambda *args: pytest.fail('budget-refused probe must not dispatch'),
        time.monotonic() + 30, None, lambda value: None) == (seed, seed_plan, seed_plan)
    fake._seen, fake._limits, fake._masa_ignored_pages = 0, {'responses': 10}, {}
    offset_seed = {**seed, 'First': 10}
    offset_plan = _masa_plan(fake, offset_seed, 25, 10, 50)
    assert _masa_prepare_plan(
        fake, ORIGIN + '/returnsheet/api/loadndvat/la2-grid', offset_seed, seed_raw, 25, 50,
        True, RECORD, 1, {'table': 'synthetic'}, lambda: True,
        lambda *args: pytest.fail('non-zero seed must not probe'),
        time.monotonic() + 30, None, lambda value: None) == (
            offset_seed, offset_plan, offset_plan)
    endpoint = ppn_endpoint
    probe_plan = _masa_plan(fake, probe, 25, 100, 50, extra=1)
    original_probe = _masa_probe
    for outcome, sequence, expected in [
        ('adopted', None, (probe, probe_plan, [seed, *probe_plan])),
        ('rejected', 7, (seed, seed_plan, [seed, probe, *seed_plan[1:]])),
        ('rejected', None, None),
    ]:
        fake._masa_ignored_pages = {}
        monkeypatch.setattr('coretax_json_capture._masa_probe',
                            lambda *args, _o=outcome, _s=sequence: (_o, _s))
        result = _masa_prepare_plan(
            fake, endpoint, seed, seed_raw, 25, 50, True, RECORD, 3,
            {'table': 'synthetic'}, lambda: True, lambda *args: None,
            time.monotonic() + 30, None, lambda value: None)
        assert result == expected
        if outcome == 'adopted':
            assert fake._masa_ignored_pages == {endpoint: {3}}
        elif sequence is not None:
            assert fake._masa_ignored_pages == {endpoint: {7}}
    monkeypatch.setattr('coretax_json_capture._masa_probe', original_probe)

    reasons, gates, observations = [], [], []
    capture = SimpleNamespace(
        _seen=0, _cancel=lambda callback: None, _reason=reasons.append,
        _l3b_take_packet=lambda *args, **kwargs: None,
        request_observations=lambda: observations,
    )

    def run_probe(reply, deadline=time.monotonic() + 30):
        gates.clear()
        return _masa_probe(
            capture, ORIGIN + '/returnsheet/api/loadndvat/la2-grid', probe, seed_raw, 25,
            {'table': 'synthetic'}, lambda: True,
            lambda *args: reply, deadline, None, gates.append)

    assert _masa_probe(
        capture, endpoint, probe, seed_raw, 25, {'table': 'synthetic'}, lambda: False,
        lambda *args: pytest.fail('unbound probe must not dispatch'),
        time.monotonic() + 30, None, gates.append) == ('stop', None)
    assert run_probe({'status': 200, 'raw': '{}'}, time.monotonic() - 1) == ('stop', None)
    assert gates[-1] == 'budget'
    assert run_probe({'status': 403}) == ('stop', None)
    assert reasons == ['authorization-rejected'] and gates[-1] == 'page_auth'
    assert run_probe({'status': 503}) == ('stop', None)
    assert run_probe({'status': 200, 'raw': '{"IsSuccessful":true}'}) == ('stop', None)
    clock = [0.0]
    monkeypatch.setattr(
        'coretax_json_capture.time', SimpleNamespace(monotonic=lambda: clock[0]))
    def expiring_packet(*args, **kwargs):
        clock[0] = 11.0
        return None
    capture._l3b_take_packet = expiring_packet
    assert _masa_probe(
        capture, endpoint, probe, seed_raw, 25, {'table': 'synthetic'}, lambda: True,
        lambda *args: {'status': 200, 'raw': '{}'}, 10, None, gates.append) == ('stop', None)
    assert gates[-1] == 'budget'
    monkeypatch.setattr('coretax_json_capture.time', time)
    capture._l3b_take_packet = lambda *args, **kwargs: wire(probe_rows)
    with pytest.raises(JsonSafetyError):
        run_probe({'status': 200, 'raw': wire(probe_rows).decode() + ' '})
    capture._l3b_take_packet = lambda *args, **kwargs: wire(probe_rows[:5])
    assert run_probe({'status': 200, 'raw': wire(probe_rows[:5]).decode()}) == ('stop', None)
    observations.append({'url': endpoint, 'method': 'POST', 'sequence': 1,
                         'request_json': probe, 'status': 200})
    assert run_probe({'status': 200, 'raw': wire(probe_rows[:5]).decode()}) == ('rejected', 1)
    from spt_desktop.diagnostics import _safe_fields
    assert _safe_fields({'masa_direct_gate': 'page_size_probe'}) == {
        'masa_direct_gate': 'page_size_probe'}


def test_ppn_direct_probe_rejected_sequence_is_excluded_from_pages():
    from coretax_json_capture import _masa_probe_sequence
    endpoint = ORIGIN + '/returnsheet/api/loadndvat/la2-grid'
    query = {'First': 0, 'Rows': 100, 'Filters': []}
    observation = {'url': endpoint, 'method': 'POST', 'sequence': 2,
                   'request_json': query, 'status': 200}
    capture = SimpleNamespace(request_observations=lambda: [observation])
    assert _masa_probe_sequence(capture, endpoint, query, 1) == 2
    assert _masa_probe_sequence(capture, endpoint, query, 2) is None
    observation['status'] = 500
    assert _masa_probe_sequence(capture, endpoint, query, 1) is None


@pytest.mark.parametrize('defect', [
    'http', 'auth', 'changed-total', 'short', 'page-cap',
    'unreviewed-query', 'filtered', 'marker-mismatch', 'foreign-identity', 'metadata-drift', 'cancel',
])
def test_ppn_direct_refusals_and_fatal_safety_boundaries(browser, tmp_path, monkeypatch, defect):
    pin_masa(monkeypatch)
    fixture = DirectPpnFixture(browser, total=25, size=10, seed_first=0, defect=defect)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='ppn') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)

            cancel_calls = 0
            def stop():
                nonlocal cancel_calls
                cancel_calls += 1
                if defect == 'cancel' and cancel_calls >= 5:
                    raise driver.CaptureCancelled('SYNTHETIC STOP')

            if defect == 'metadata-drift':
                real_acquire = capture.acquire_masa_grid
                def drift(table, record, endpoint, *args, **kwargs):
                    ok = real_acquire(table, record, endpoint, *args, **kwargs)
                    if ok and endpoint == fixture.la2_url:
                        table.locator('thead th').first.evaluate('(th) => { th.textContent = "DRIFTED"; }')
                    return ok
                monkeypatch.setattr(capture, 'acquire_masa_grid', drift)

            def observe():
                return masa_observer.observe_masa_forms(
                    fixture.page, fixture.record, SCOPE, capture,
                    max_pages=1 if defect == 'page-cap' else 50,
                    check_cancel=stop if defect == 'cancel' else None,
                )

            if defect == 'cancel':
                with pytest.raises(driver.CaptureCancelled):
                    observe()
                return
            if defect in ('auth', 'changed-total', 'foreign-identity'):
                with pytest.raises(JsonSafetyError):
                    observe()
                assert fixture.page.evaluate('window.turnClicks') == 0
                return
            assert observe() is None
            assert fixture.page.evaluate('window.turnClicks') == 0
            assert fixture.page.evaluate('window.forbiddenClicks') == 0
            if defect in ('page-cap', 'unreviewed-query', 'filtered', 'marker-mismatch'):
                assert fixture.direct == []
            else:
                assert fixture.direct
    finally:
        fixture.context.close()


def test_ppn_probe_changed_total_with_bad_shape_is_fatal(browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    fixture = DirectPpnFixture(
        browser, total=25, size=10, seed_first=0,
        defect='probe-changed-total-bad-shape')
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='ppn') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            with pytest.raises(JsonSafetyError):
                masa_observer.observe_masa_forms(
                    fixture.page, fixture.record, SCOPE, capture, max_pages=50)
            assert fixture.page.evaluate('window.turnClicks') == 0
            assert fixture.direct == [(fixture.la2_url, 0)]
    finally:
        fixture.context.close()


def test_masa_unifikasi_probe_helpers_and_rejection_guards(monkeypatch):
    seed = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10, 'Filters': [],
            'SortField': '', 'SortOrder': 1, 'LanguageId': 'id-ID'}
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/list-ii-sp-grid'
    probe = _masa_probe_query(seed, RECORD, 25, endpoint=endpoint, ppn_normal_vat=False)
    assert probe == {**seed, 'Rows': 100}
    assert _masa_probe_query(seed, RECORD, 10, endpoint=endpoint, ppn_normal_vat=False) is None
    assert _masa_probe_query(seed, RECORD, '25', endpoint=endpoint, ppn_normal_vat=False) is None
    assert _masa_probe_query(
        {**seed, 'First': 10}, RECORD, 25, endpoint=endpoint, ppn_normal_vat=False) is None
    assert _masa_probe_query(
        {**seed, 'Rows': 50}, RECORD, 25, endpoint=endpoint, ppn_normal_vat=False) is None
    assert _masa_probe_query(
        seed, RECORD, 25, endpoint=endpoint, ppn_normal_vat=True) is None
    pph21_endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/l1a-grid'
    assert _masa_probe_query(
        seed, RECORD, 25, endpoint=pph21_endpoint, ppn_normal_vat=False) == {
            **seed, 'Rows': 100}
    assert _masa_probe_query(
        seed, RECORD, 25, endpoint=pph21_endpoint, ppn_normal_vat=True) is None
    for unreviewed in (
        ORIGIN + '/returnsheet/api/loadarticle2126/branchid-summary-grid',
        ORIGIN + '/returnsheet/api/loadarticle2126/not-reviewed-grid',
    ):
        assert _masa_probe_query(
            seed, RECORD, 25, endpoint=unreviewed, ppn_normal_vat=False) is None
    assert _masa_probe_query(
        seed, RECORD, 25,
        endpoint=ORIGIN + '/returnsheet/api/loadndvat/la2-grid',
        ppn_normal_vat=False) is None

    seed_rows = [{'Name': f'SYNTHETIC {index}', 'TaxBase': 1200 + index}
                 for index in range(10)]
    probe_rows = [{'Name': f'SYNTHETIC {index}', 'TaxBase': 1200 + index}
                  for index in range(25)]

    def wire(rows, total=25, **extra):
        payload = {'Data': rows, 'TotalRecords': total, 'Index': None}
        payload.update(extra)
        return json.dumps({'IsSuccessful': True, 'Payload': payload}).encode()

    seed_raw = wire(seed_rows)
    assert _masa_probe_matches(wire(probe_rows), seed_raw, probe, 25) is True
    assert _masa_probe_matches(wire(probe_rows[:5]), seed_raw, probe, 25) is False
    assert _masa_probe_matches(
        wire([{**probe_rows[0], 'TaxBase': str(probe_rows[0]['TaxBase'])},
              *probe_rows[1:]]), seed_raw, probe, 25) is False
    assert _masa_probe_matches(b'{"IsSuccessful":false}', seed_raw, probe, 25) is False
    with pytest.raises(JsonSafetyError):
        _masa_probe_matches(wire(probe_rows, total=26), seed_raw, probe, 25)
    for unsupported in (
        b'{"IsSuccessful":false,"Payload":{"TotalRecords":26,"Data":[]}}',
        b'{"IsSuccessful":false,"Payload":{"TotalRecords":26,"Data":"unsupported","Index":1}}',
    ):
        with pytest.raises(JsonSafetyError):
            _masa_probe_matches(unsupported, seed_raw, probe, 25)

    fake = SimpleNamespace(_seen=0, _limits={'responses': 10}, _masa_ignored_pages={})
    seed_plan = _masa_plan(fake, seed, 25, 10, 50)
    probe_plan = _masa_plan(fake, probe, 25, 100, 50, extra=1)
    calls = []

    def adopted_probe(*args):
        calls.append((args[1], args[2]))
        return 'adopted', None

    monkeypatch.setattr('coretax_json_capture._masa_probe', adopted_probe)
    assert _masa_prepare_plan(
        fake, endpoint, seed, seed_raw, 25, 50, False, RECORD, 3,
        {'table': 'synthetic'}, lambda: True, lambda *args: None,
        time.monotonic() + 30, None, lambda value: None) == (
            probe, probe_plan, [seed, *probe_plan])
    assert calls == [(endpoint, probe)]
    assert fake._masa_ignored_pages == {endpoint: {3}}

    calls.clear()
    fake._masa_ignored_pages = {}
    assert _masa_prepare_plan(
        fake, pph21_endpoint, seed, seed_raw, 25, 50, False, RECORD, 3,
        {'table': 'synthetic'}, lambda: True, lambda *args: None,
        time.monotonic() + 30, None, lambda value: None) == (
            probe, probe_plan, [seed, *probe_plan])
    assert calls == [(pph21_endpoint, probe)]
    assert fake._masa_ignored_pages == {pph21_endpoint: {3}}

    monkeypatch.setattr(
        'coretax_json_capture._masa_probe',
        lambda *args: pytest.fail('unreviewed endpoints must not probe'))
    fake._masa_ignored_pages = {}
    assert _masa_prepare_plan(
        fake, ORIGIN + '/returnsheet/api/loadndvat/la2-grid', seed, seed_raw, 25, 50, False, RECORD, 3,
        {'table': 'synthetic'}, lambda: True, lambda *args: None,
        time.monotonic() + 30, None, lambda value: None) == (
            seed, seed_plan, seed_plan)

    reasons, gates = [], []
    capture = SimpleNamespace(
        _seen=0, _cancel=lambda callback: None, _reason=reasons.append,
        _l3b_take_packet=lambda *args, **kwargs: wire(probe_rows),
        request_observations=lambda: [],
    )
    with pytest.raises(JsonSafetyError):
        _masa_probe(
            capture, endpoint, probe, seed_raw, 25, {'table': 'synthetic'},
            lambda: True, lambda *args: {'status': 200, 'raw': wire(probe_rows).decode() + ' '},
            time.monotonic() + 30, None, gates.append)
    assert gates[-1] == 'page_size_probe'
    capture._l3b_take_packet = lambda *args, **kwargs: None
    assert _masa_probe(
        capture, endpoint, probe, seed_raw, 25, {'table': 'synthetic'},
        lambda: True, lambda *args: {'status': 403}, time.monotonic() + 30,
        None, gates.append) == ('stop', None)
    assert reasons == ['authorization-rejected'] and gates[-1] == 'page_auth'


def test_unifikasi_direct_handles_empty_partial_and_multipage_with_workbook_parity(
        browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    diag_root = tmp_path / 'diag'
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = DirectUnifikasiFixture(browser)
    passive = DirectUnifikasiFixture(browser)
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(fixture, MASA_FRAME, direct_dir, masa_api_first='unifikasi')
            assert log.flush()
        passive_result, _, _ = _run_masa_capture(passive, MASA_FRAME, passive_dir, masa_api_first=False)
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert passive_result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.page.evaluate('window.turnClicks') == 0
        assert passive.page.evaluate('window.turnClicks') > 0
        assert fixture.page.evaluate('window.valueReads') == 0
        assert fixture.page.evaluate('window.forbiddenClicks') == 0
        assert fixture.unexpected == []
        assert fixture.direct == [
            ('list-i-bpnr', 0),
            ('list-ii-sp', 0),
            ('attachment-i', 0),
        ]
        # Induk tree remains intact in browser without direct pagination.
        assert result['sections'][0]['tables'][0]['name'] == 'income-taxes'
        assert result['sections'] == passive_result['sections']
        fixture.record['detail_url'] = MASA_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']
        direct_book = exported(tmp_path / 'xlsx-direct', 'PPh Unifikasi', result['sections'])
        passive_book = exported(tmp_path / 'xlsx-passive', 'PPh Unifikasi', passive_result['sections'])
        try:
            assert workbook_values(direct_book) == workbook_values(passive_book)
        finally:
            direct_book.close()
            passive_book.close()
        events = [row for row in diagnostic_records(diag_root) if row['event'] == 'masa.unifikasi_direct_acquisition']
        assert len(events) == 5
        assert all(e['status'] == 'COMPLETE' and e['masa_direct_gate'] == 'verified' for e in events)
        assert [e['total'] for e in events] == [0, 12, 25, 7, 12]
    finally:
        fixture.context.close()
        passive.context.close()


@pytest.mark.parametrize('defect', ['auth', 'changed-total', 'short', 'unreviewed-query'])
def test_unifikasi_direct_refusals_and_fatal_guards(browser, tmp_path, monkeypatch, defect):
    pin_masa(monkeypatch)
    fixture = DirectUnifikasiFixture(browser, defect=defect)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='unifikasi') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)

            def observe():
                return masa_observer.observe_masa_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=50)

            if defect in ('auth', 'changed-total'):
                with pytest.raises(JsonSafetyError):
                    observe()
                return
            assert observe() is None
            assert fixture.page.evaluate('window.turnClicks') == 0
            if defect == 'unreviewed-query':
                assert fixture.direct == []
            else:
                assert fixture.direct
    finally:
        fixture.context.close()


def _unifikasi_single_target_fixture(browser, *, defect=None, total=115):
    totals = {'list-i-bpu': 0, 'list-i-bpnr': 0, 'list-ii-sp': total,
              'list-ii-cy': 0, 'attachment-i': 0}
    firsts = {name: 0 for name in totals}
    return DirectUnifikasiFixture(
        browser, totals=totals, firsts=firsts, defect=defect)


def test_unifikasi_direct_probe_rows100_multipage_matches_passive_workbook(
        browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = _unifikasi_single_target_fixture(browser, total=115)
    passive = _unifikasi_single_target_fixture(browser, total=115)
    diag_root = tmp_path / 'diag'
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/list-ii-sp-grid'
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(
                fixture, MASA_FRAME, direct_dir, masa_api_first='unifikasi')
            assert log.flush()
        passive_result, _, _ = _run_masa_capture(
            passive, MASA_FRAME, passive_dir, masa_api_first=False)
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert passive_result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.page.evaluate('window.turnClicks') == 0
        assert passive.page.evaluate('window.turnClicks') > 0
        assert fixture.direct == [('list-ii-sp', 0), ('list-ii-sp', 100)]
        assert fixture.requests.count((endpoint, 'POST')) == 3
        binding = next(
            table for form in observed_forms for table in form['tables']
            if table['name'] == 'list-ii-sp')
        pages = binding['pages']
        assert [page['request_json']['Rows'] for page in pages] == [100, 100]
        assert [page['request_json']['First'] for page in pages] == [0, 100]
        fixture.record['detail_url'] = MASA_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(
            held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']
        assert result['sections'] == passive_result['sections']
        direct_book = exported(tmp_path / 'xlsx-direct', 'PPh Unifikasi', result['sections'])
        passive_book = exported(tmp_path / 'xlsx-passive', 'PPh Unifikasi', passive_result['sections'])
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()
        events = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'masa.unifikasi_direct_acquisition']
        event = next(row for row in events if row['total'] == 115)
        assert event['pages'] == 2
        assert event['status'] == 'COMPLETE' and event['masa_direct_gate'] == 'verified'
    finally:
        fixture.context.close()
        passive.context.close()


@pytest.mark.parametrize('defect', [
    'probe-short', 'probe-prefix', 'probe-prefix-type-num-str',
    'probe-prefix-type-str-num', 'probe-unsupported-shape', 'probe-unsuccessful'])
def test_unifikasi_direct_probe_rejection_falls_back_to_seed_size(
        browser, tmp_path, monkeypatch, defect):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    diag_root = tmp_path / 'diag'
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = _unifikasi_single_target_fixture(browser, defect=defect, total=25)
    passive = None
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/list-ii-sp-grid'
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(
                fixture, MASA_FRAME, direct_dir, masa_api_first='unifikasi')
            assert log.flush()
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.direct == [
            ('list-ii-sp', 0), ('list-ii-sp', 10), ('list-ii-sp', 20)]
        assert fixture.requests.count((endpoint, 'POST')) == 4
        assert fixture.page.evaluate('window.turnClicks') == 0
        binding = next(
            table for form in observed_forms for table in form['tables']
            if table['name'] == 'list-ii-sp')
        pages = binding['pages']
        assert [page['request_json']['Rows'] for page in pages] == [10, 10, 10]
        assert [page['request_json']['First'] for page in pages] == [0, 10, 20]
        fixture.record['detail_url'] = MASA_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(
            held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']
        passive = _unifikasi_single_target_fixture(browser, defect=defect, total=25)
        passive_result, _, _ = _run_masa_capture(
            passive, MASA_FRAME, passive_dir, masa_api_first=False)
        assert passive_result['detail_source']['used'] == 'json'
        assert result['sections'] == passive_result['sections']
        direct_book = exported(tmp_path / 'xlsx-direct', 'PPh Unifikasi', result['sections'])
        passive_book = exported(tmp_path / 'xlsx-passive', 'PPh Unifikasi', passive_result['sections'])
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()
        events = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'masa.unifikasi_direct_acquisition']
        event = next(row for row in events if row['total'] == 25)
        assert event['pages'] == 3
        assert event['status'] == 'COMPLETE' and event['masa_direct_gate'] == 'verified'
    finally:
        fixture.context.close()
        if passive is not None:
            passive.context.close()


def _rejected_unifikasi_probe_capture(browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    fixture = _unifikasi_single_target_fixture(
        browser, defect='probe-unsuccessful', total=25)
    direct_dir = tmp_path / 'direct'
    direct_dir.mkdir()
    result, manifest, observed_forms = _run_masa_capture(
        fixture, MASA_FRAME, direct_dir, masa_api_first='unifikasi')
    fixture.record['detail_url'] = MASA_FRAME
    held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
    return fixture, result, held, observed_forms


def _packet_at_request(packets, endpoint, rows, first):
    return next(
        item for item in packets
        if item['context']['url'] == endpoint
        and (item['context'].get('request_json') or {}).get('Rows') == rows
        and (item['context'].get('request_json') or {}).get('First') == first)


def _replace_packet_body(item, body):
    return {**item, 'body': body, 'context': {
        **item['context'],
        'bytes': len(body),
        'sha256': hashlib.sha256(body).hexdigest(),
    }}


def _replace_probe_packets(packets, endpoint, *, body=None, **context_changes):
    replaced = []
    for item in packets:
        request = item['context'].get('request_json') or {}
        if (item['context']['url'] == endpoint
                and request.get('Rows') == 100 and request.get('First') == 0):
            updated = {**item, 'context': {**item['context'], **context_changes}}
            replaced.append(_replace_packet_body(updated, body) if body is not None else updated)
        else:
            replaced.append(item)
    return replaced


def _replace_canonical_page(packets, endpoint, first, body):
    replaced = []
    for item in packets:
        request = item['context'].get('request_json') or {}
        if (item['context']['url'] == endpoint
                and request.get('Rows') == 10 and request.get('First') == first):
            replaced.append(_replace_packet_body(item, body))
        else:
            replaced.append(item)
    return replaced


def _replace_grid_request_body(packets, endpoint, rows, first, body):
    replaced = []
    for item in packets:
        request = item['context'].get('request_json') or {}
        if (item['context']['url'] == endpoint
                and request.get('Rows') == rows and request.get('First') == first):
            replaced.append(_replace_packet_body(item, body))
        else:
            replaced.append(item)
    return replaced


def _duplicate_seed_packets(held, observed_forms, endpoint):
    seed = _packet_at_request(held, endpoint, 10, 0)
    duplicate_sequence = max(item['context']['sequence'] for item in held) + 10
    duplicate = {**seed, 'context': {
        **seed['context'],
        'sequence': duplicate_sequence,
        'relative_path': seed['context']['relative_path'].rsplit('-', 1)[0]
        + f'-{duplicate_sequence:04d}.json',
    }}
    forms = deepcopy(observed_forms)
    for form in forms:
        for table in form.get('tables') or []:
            if table.get('endpoint') == endpoint:
                page = next(page for page in table['pages']
                            if page['request_json'].get('First') == 0
                            and page['request_json'].get('Rows') == 10)
                page['sequences'].append(duplicate_sequence)
    return [*held, duplicate], forms


def _pph21_probe_rejection_case():
    from support.pph21_projection_fixture import TAX, case as pph21_case
    record, bodies, forms = pph21_case()
    form = next(item for item in forms if item['name'] == 'L-IA')
    table = form['tables'][0]
    endpoint = table['endpoint']
    old = [item for item in bodies if item['context']['url'] == endpoint]
    row = json.loads(old[0]['body'])['Payload']['Data'][0]
    bodies = [item for item in bodies if item['context']['url'] != endpoint]
    base = old[0]['context']['request_json']
    pages = []
    for first, count, sequence in ((0, 10, 100), (10, 10, 102), (20, 5, 103)):
        request = {**base, 'First': first, 'Rows': 10}
        item = packet(TAX, {
            'Data': [deepcopy(row) for _ in range(count)], 'TotalRecords': 25,
        }, sequence=sequence, request=request)
        item['context']['url'] = endpoint
        bodies.append(item)
        pages.append({'offset': first, 'request_json': request, 'sequences': [sequence]})
    probe = packet(
        TAX, {}, sequence=101, request={**base, 'First': 0, 'Rows': 100}, successful=False)
    probe['context']['url'] = endpoint
    table.update(source_total=25, pages=pages)
    return record, bodies, forms, probe


def test_unifikasi_rejected_probe_replay_custody_and_canonical_failure(
        browser, tmp_path, monkeypatch):
    fixture, result, held, observed_forms = _rejected_unifikasi_probe_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/list-ii-sp-grid'
    try:
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert _packet_at_request(held, endpoint, 100, 0)['body'] == b'{"IsSuccessful": false}'
        for packets in (held, list(reversed(held))):
            replayed = adapt_masa_detail(
                packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
            assert replayed['eligible'] and replayed['sections'] == result['sections']
        tampered = _replace_canonical_page(
            held, endpoint, 10, b'{"IsSuccessful": false}')
        refused = adapt_masa_detail(
            tampered, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert not refused['eligible'] and 'failed_masa_grid_response' in refused['reason']
    finally:
        fixture.context.close()


def test_unifikasi_rejected_probe_replay_uses_chronology_and_query_identity(
        browser, tmp_path, monkeypatch):
    fixture, _result, held, observed_forms = _rejected_unifikasi_probe_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/list-ii-sp-grid'
    try:
        probe_request = _packet_at_request(
            held, endpoint, 100, 0)['context']['request_json']
        wrong_type = _replace_probe_packets(
            held, endpoint, request_json={**probe_request, 'SortOrder': True})
        refused_type = adapt_masa_detail(
            list(reversed(wrong_type)), record=fixture.record,
            scope=SCOPE, observed_forms=observed_forms)
        assert not refused_type['eligible']
        assert 'failed_masa_grid_response' in refused_type['reason']

        late_sequence = max(item['context']['sequence'] for item in held) + 20
        late = _replace_probe_packets(held, endpoint, sequence=late_sequence)
        refused_late = adapt_masa_detail(
            list(reversed(late)), record=fixture.record,
            scope=SCOPE, observed_forms=observed_forms)
        assert not refused_late['eligible']
        assert 'failed_masa_grid_response' in refused_late['reason']

        duplicate_held, duplicate_forms = _duplicate_seed_packets(
            held, observed_forms, endpoint)
        refused_duplicate = adapt_masa_detail(
            list(reversed(duplicate_held)), record=fixture.record,
            scope=SCOPE, observed_forms=duplicate_forms)
        assert not refused_duplicate['eligible']
        assert 'failed_masa_grid_response' in refused_duplicate['reason']
    finally:
        fixture.context.close()


def test_unifikasi_extra_probe_replay_total_validation_controls(
        browser, tmp_path, monkeypatch):
    fixture, result, held, observed_forms = _rejected_unifikasi_probe_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/list-ii-sp-grid'
    try:
        same_total = json.dumps({
            'IsSuccessful': True,
            'Payload': {'Data': [], 'TotalRecords': 25, 'Index': 1},
        }).encode()
        accepted = adapt_masa_detail(
            list(reversed(_replace_probe_packets(held, endpoint, body=same_total))),
            record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert accepted['eligible'] and accepted['sections'] == result['sections']

        changed_total = json.dumps({
            'IsSuccessful': True,
            'Payload': {'Data': [], 'TotalRecords': 26, 'Index': 1},
        }).encode()
        with pytest.raises(JsonSafetyError):
            adapt_masa_detail(
                list(reversed(_replace_probe_packets(held, endpoint, body=changed_total))),
                record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
    finally:
        fixture.context.close()


def _adopted_unifikasi_rows100_capture(browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    fixture = _unifikasi_single_target_fixture(browser, total=115)
    direct_dir = tmp_path / 'adopted'
    direct_dir.mkdir()
    result, manifest, observed_forms = _run_masa_capture(
        fixture, MASA_FRAME, direct_dir, masa_api_first='unifikasi')
    fixture.record['detail_url'] = MASA_FRAME
    held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
    return fixture, result, held, observed_forms


def test_unifikasi_adopted_probe_replay_reconciles_retained_seed(
        browser, tmp_path, monkeypatch):
    fixture, result, held, observed_forms = _adopted_unifikasi_rows100_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/list-ii-sp-grid'
    try:
        seed = _packet_at_request(held, endpoint, 10, 0)
        assert json.loads(seed['body'])['Payload']['TotalRecords'] == 115
        for packets in (held, list(reversed(held))):
            replayed = adapt_masa_detail(
                packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
            assert replayed['eligible'] and replayed['sections'] == result['sections']

        natural = [item for item in held if item is not seed]
        natural_replay = adapt_masa_detail(
            natural, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert natural_replay['eligible'] and natural_replay['sections'] == result['sections']

        changed = json.loads(seed['body'])
        changed['Payload']['TotalRecords'] = 116
        changed_packets = _replace_grid_request_body(
            held, endpoint, 10, 0, json.dumps(changed).encode())
        for packets in (changed_packets, list(reversed(changed_packets))):
            with pytest.raises(JsonSafetyError):
                adapt_masa_detail(
                    packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)

        typed = json.loads(seed['body'])
        typed_row = typed['Payload']['Data'][0]
        typed_row['TaxBase'] = str(typed_row['TaxBase'])
        typed_packets = _replace_grid_request_body(
            held, endpoint, 10, 0, json.dumps(typed).encode())
        for packets in (typed_packets, list(reversed(typed_packets))):
            refused = adapt_masa_detail(
                packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
            assert not refused['eligible']
            assert 'unbound_masa_source_response' in refused['reason']
    finally:
        fixture.context.close()


def test_pph21_rejected_probe_replay_exempts_reviewed_endpoint(monkeypatch):
    record, bodies, forms, probe = _pph21_probe_rejection_case()
    base = adapt_masa_detail(
        bodies, record=record, scope=SCOPE, observed_forms=forms)
    assert base['eligible'], base['reason']
    for packets in ([*bodies, probe], [probe, *bodies]):
        replayed = adapt_masa_detail(
            packets, record=record, scope=SCOPE, observed_forms=forms)
        assert replayed['eligible'] and replayed['sections'] == base['sections']


def _pph21_single_target_fixture(browser, *, defect=None, total=115):
    totals = {name: 0 for name in PPH21_GRIDS}
    totals['l1a'] = total
    firsts = {name: 0 for name in PPH21_GRIDS}
    return DirectPph21Fixture(
        browser, totals=totals, firsts=firsts, defect=defect)


def test_pph21_direct_probe_rows100_multipage_matches_passive_workbook(
        browser, tmp_path, monkeypatch):
    pin_pph21(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = _pph21_single_target_fixture(browser, total=115)
    passive = _pph21_single_target_fixture(browser, total=115)
    diag_root = tmp_path / 'diag'
    endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/l1a-grid'
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(
                fixture, PPH21_FRAME, direct_dir, masa_api_first='pph21')
            assert log.flush()
        passive_result, _, _ = _run_masa_capture(
            passive, PPH21_FRAME, passive_dir, masa_api_first=False)
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert passive_result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.page.evaluate('window.turnClicks') == 0
        assert passive.page.evaluate('window.turnClicks') > 0
        assert fixture.direct == [('l1a', 0), ('l1a', 100)]
        assert fixture.requests.count((endpoint, 'POST')) == 3
        binding = next(
            table for form in observed_forms for table in form['tables']
            if table['name'] == 'l1a')
        pages = binding['pages']
        assert [page['request_json']['Rows'] for page in pages] == [100, 100]
        assert [page['request_json']['First'] for page in pages] == [0, 100]
        fixture.record['detail_url'] = PPH21_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(
            held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']
        assert result['sections'] == passive_result['sections']
        direct_book = export_pph21(
            run_for(result['sections'], key=fixture.record['record_id']), tmp_path / 'xlsx-direct')
        passive_book = export_pph21(
            run_for(passive_result['sections'], key=passive.record['record_id']), tmp_path / 'xlsx-passive')
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()
        events = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'pph21.direct_acquisition']
        event = next(row for row in events if row['total'] == 115)
        assert event['pages'] == 2
        assert event['status'] == 'COMPLETE' and event['masa_direct_gate'] == 'verified'
    finally:
        fixture.context.close()
        passive.context.close()


@pytest.mark.parametrize('defect', [
    'probe-short', 'probe-prefix', 'probe-prefix-type-num-str',
    'probe-prefix-type-str-num', 'probe-unsupported-shape', 'probe-unsuccessful'])
def test_pph21_direct_probe_rejection_falls_back_to_seed_size(
        browser, tmp_path, monkeypatch, defect):
    pin_pph21(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    diag_root = tmp_path / 'diag'
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = _pph21_single_target_fixture(browser, defect=defect, total=25)
    passive = None
    endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/l1a-grid'
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(
                fixture, PPH21_FRAME, direct_dir, masa_api_first='pph21')
            assert log.flush()
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.direct == [('l1a', 0), ('l1a', 10), ('l1a', 20)]
        assert fixture.requests.count((endpoint, 'POST')) == 4
        assert fixture.page.evaluate('window.turnClicks') == 0
        binding = next(
            table for form in observed_forms for table in form['tables']
            if table['name'] == 'l1a')
        pages = binding['pages']
        assert [page['request_json']['Rows'] for page in pages] == [10, 10, 10]
        assert [page['request_json']['First'] for page in pages] == [0, 10, 20]
        fixture.record['detail_url'] = PPH21_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(
            held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']
        passive = _pph21_single_target_fixture(browser, defect=defect, total=25)
        passive_result, _, _ = _run_masa_capture(
            passive, PPH21_FRAME, passive_dir, masa_api_first=False)
        assert passive_result['detail_source']['used'] == 'json'
        assert result['sections'] == passive_result['sections']
        direct_book = export_pph21(
            run_for(result['sections'], key=fixture.record['record_id']), tmp_path / 'xlsx-direct')
        passive_book = export_pph21(
            run_for(passive_result['sections'], key=passive.record['record_id']), tmp_path / 'xlsx-passive')
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()
        events = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'pph21.direct_acquisition']
        event = next(row for row in events if row['total'] == 25)
        assert event['pages'] == 3
        assert event['status'] == 'COMPLETE' and event['masa_direct_gate'] == 'verified'
    finally:
        fixture.context.close()
        if passive is not None:
            passive.context.close()


def _rejected_pph21_probe_capture(browser, tmp_path, monkeypatch):
    pin_pph21(monkeypatch)
    fixture = _pph21_single_target_fixture(
        browser, defect='probe-unsuccessful', total=25)
    direct_dir = tmp_path / 'direct'
    direct_dir.mkdir()
    result, manifest, observed_forms = _run_masa_capture(
        fixture, PPH21_FRAME, direct_dir, masa_api_first='pph21')
    fixture.record['detail_url'] = PPH21_FRAME
    held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
    return fixture, result, held, observed_forms


def test_pph21_rejected_probe_replay_custody_and_canonical_failure(
        browser, tmp_path, monkeypatch):
    fixture, result, held, observed_forms = _rejected_pph21_probe_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/l1a-grid'
    try:
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert _packet_at_request(held, endpoint, 100, 0)['body'] == b'{"IsSuccessful": false}'
        for packets in (held, list(reversed(held))):
            replayed = adapt_masa_detail(
                packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
            assert replayed['eligible'] and replayed['sections'] == result['sections']
        tampered = _replace_canonical_page(
            held, endpoint, 10, b'{"IsSuccessful": false}')
        refused = adapt_masa_detail(
            tampered, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert not refused['eligible'] and 'failed_masa_grid_response' in refused['reason']
    finally:
        fixture.context.close()


def test_pph21_rejected_probe_replay_uses_chronology_and_query_identity(
        browser, tmp_path, monkeypatch):
    fixture, _result, held, observed_forms = _rejected_pph21_probe_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/l1a-grid'
    try:
        probe_request = _packet_at_request(
            held, endpoint, 100, 0)['context']['request_json']
        wrong_type = _replace_probe_packets(
            held, endpoint, request_json={**probe_request, 'SortOrder': True})
        refused_type = adapt_masa_detail(
            list(reversed(wrong_type)), record=fixture.record,
            scope=SCOPE, observed_forms=observed_forms)
        assert not refused_type['eligible']
        assert 'failed_masa_grid_response' in refused_type['reason']

        late_sequence = max(item['context']['sequence'] for item in held) + 20
        late = _replace_probe_packets(held, endpoint, sequence=late_sequence)
        refused_late = adapt_masa_detail(
            list(reversed(late)), record=fixture.record,
            scope=SCOPE, observed_forms=observed_forms)
        assert not refused_late['eligible']
        assert 'failed_masa_grid_response' in refused_late['reason']

        duplicate_held, duplicate_forms = _duplicate_seed_packets(
            held, observed_forms, endpoint)
        refused_duplicate = adapt_masa_detail(
            list(reversed(duplicate_held)), record=fixture.record,
            scope=SCOPE, observed_forms=duplicate_forms)
        assert not refused_duplicate['eligible']
        assert 'failed_masa_grid_response' in refused_duplicate['reason']
    finally:
        fixture.context.close()


def test_pph21_extra_probe_replay_total_validation_controls(
        browser, tmp_path, monkeypatch):
    fixture, result, held, observed_forms = _rejected_pph21_probe_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/l1a-grid'
    try:
        same_total = json.dumps({
            'IsSuccessful': True,
            'Payload': {'Data': [], 'TotalRecords': 25, 'Index': 1},
        }).encode()
        accepted = adapt_masa_detail(
            list(reversed(_replace_probe_packets(held, endpoint, body=same_total))),
            record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert accepted['eligible'] and accepted['sections'] == result['sections']

        changed_total = json.dumps({
            'IsSuccessful': True,
            'Payload': {'Data': [], 'TotalRecords': 26, 'Index': 1},
        }).encode()
        with pytest.raises(JsonSafetyError):
            adapt_masa_detail(
                list(reversed(_replace_probe_packets(held, endpoint, body=changed_total))),
                record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
    finally:
        fixture.context.close()


def _adopted_pph21_rows100_capture(browser, tmp_path, monkeypatch):
    pin_pph21(monkeypatch)
    fixture = _pph21_single_target_fixture(browser, total=115)
    direct_dir = tmp_path / 'adopted'
    direct_dir.mkdir()
    result, manifest, observed_forms = _run_masa_capture(
        fixture, PPH21_FRAME, direct_dir, masa_api_first='pph21')
    fixture.record['detail_url'] = PPH21_FRAME
    held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
    return fixture, result, held, observed_forms


def test_pph21_adopted_probe_replay_reconciles_retained_seed(
        browser, tmp_path, monkeypatch):
    fixture, result, held, observed_forms = _adopted_pph21_rows100_capture(
        browser, tmp_path, monkeypatch)
    endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/l1a-grid'
    try:
        seed = _packet_at_request(held, endpoint, 10, 0)
        assert json.loads(seed['body'])['Payload']['TotalRecords'] == 115
        for packets in (held, list(reversed(held))):
            replayed = adapt_masa_detail(
                packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
            assert replayed['eligible'] and replayed['sections'] == result['sections']

        natural = [item for item in held if item is not seed]
        natural_replay = adapt_masa_detail(
            natural, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert natural_replay['eligible'] and natural_replay['sections'] == result['sections']

        changed = json.loads(seed['body'])
        changed['Payload']['TotalRecords'] = 116
        changed_packets = _replace_grid_request_body(
            held, endpoint, 10, 0, json.dumps(changed).encode())
        for packets in (changed_packets, list(reversed(changed_packets))):
            with pytest.raises(JsonSafetyError):
                adapt_masa_detail(
                    packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)

        typed = json.loads(seed['body'])
        typed_row = typed['Payload']['Data'][0]
        typed_row['GrossIncome'] = str(typed_row['GrossIncome'])
        typed_packets = _replace_grid_request_body(
            held, endpoint, 10, 0, json.dumps(typed).encode())
        for packets in (typed_packets, list(reversed(typed_packets))):
            refused = adapt_masa_detail(
                packets, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
            assert not refused['eligible']
            assert 'unbound_masa_source_response' in refused['reason']
    finally:
        fixture.context.close()


@pytest.mark.parametrize('defect', [
    'probe-unsuccessful-changed-total',
    'probe-unsuccessful-changed-total-bad-shape',
])
def test_pph21_unsuccessful_probe_changed_total_is_fatal(
        browser, tmp_path, monkeypatch, defect):
    pin_pph21(monkeypatch)
    fixture = _pph21_single_target_fixture(browser, defect=defect, total=25)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='pph21') as capture:
            fixture.page.goto(PPH21_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            with pytest.raises(JsonSafetyError):
                pph21_observer.observe_pph21_forms(
                    fixture.page, fixture.record, SCOPE, capture, max_pages=50)
            assert fixture.page.evaluate('window.turnClicks') == 0
            assert fixture.direct == [('l1a', 0)]
    finally:
        fixture.context.close()


@pytest.mark.parametrize('defect', ['auth', 'probe-changed-total-bad-shape'])
def test_pph21_probe_auth_and_changed_total_with_bad_shape_are_fatal(
        browser, tmp_path, monkeypatch, defect):
    pin_pph21(monkeypatch)
    fixture = _pph21_single_target_fixture(browser, defect=defect, total=25)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='pph21') as capture:
            fixture.page.goto(PPH21_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            with pytest.raises(JsonSafetyError):
                pph21_observer.observe_pph21_forms(
                    fixture.page, fixture.record, SCOPE, capture, max_pages=50)
            assert fixture.page.evaluate('window.turnClicks') == 0
            assert fixture.direct == [('l1a', 0)]
    finally:
        fixture.context.close()


@pytest.mark.parametrize('defect', [
    'probe-unsuccessful-changed-total',
    'probe-unsuccessful-changed-total-bad-shape',
])
def test_unifikasi_unsuccessful_probe_changed_total_is_fatal(
        browser, tmp_path, monkeypatch, defect):
    pin_masa(monkeypatch)
    fixture = _unifikasi_single_target_fixture(browser, defect=defect, total=25)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='unifikasi') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            with pytest.raises(JsonSafetyError):
                masa_observer.observe_masa_forms(
                    fixture.page, fixture.record, SCOPE, capture, max_pages=50)
            assert fixture.page.evaluate('window.turnClicks') == 0
            assert fixture.direct == [('list-ii-sp', 0)]
    finally:
        fixture.context.close()


@pytest.mark.parametrize('defect', ['auth', 'probe-changed-total-bad-shape'])
def test_unifikasi_probe_auth_and_changed_total_with_bad_shape_are_fatal(
        browser, tmp_path, monkeypatch, defect):
    pin_masa(monkeypatch)
    fixture = _unifikasi_single_target_fixture(browser, defect=defect, total=25)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='unifikasi') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            with pytest.raises(JsonSafetyError):
                masa_observer.observe_masa_forms(
                    fixture.page, fixture.record, SCOPE, capture, max_pages=50)
            assert fixture.page.evaluate('window.turnClicks') == 0
            assert fixture.direct == [('list-ii-sp', 0)]
    finally:
        fixture.context.close()


def test_unifikasi_failed_seed_reacquired_by_tab_reentry(browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    diag_root = tmp_path / 'diag'
    fixture = DirectUnifikasiFixture(browser, defect='failed-seed')
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, _forms = _run_masa_capture(
                fixture, MASA_FRAME, tmp_path, masa_api_first='unifikasi')
            assert log.flush()
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert manifest['complete'] and 'request-failed' not in manifest['reasons']
        assert fixture.seed_failed
        assert fixture.page.evaluate('window.turnClicks') == 0
        events = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'masa.seed_reacquired']
        assert [e['masa_seed_reacquire'] for e in events] == ['reacquired']
        failed = [row for row in diagnostic_records(diag_root)
                  if row['event'] == 'json.request_failed']
        assert [e['failed_endpoint_role'] for e in failed] == ['unifikasi_attachment_i']
    finally:
        fixture.context.close()


def test_unifikasi_recovery_ownership_refusal_reaches_detail_source(browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: {
        'sections': [{'name': 'DOM', 'fields': [], 'tables': [], 'text': ''}],
        'capture_complete': True, 'attachments': [], 'errors': []})
    diag_root = tmp_path / 'diag'
    fixture = DirectUnifikasiFixture(browser, defect='failed-seed')
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='unifikasi') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            monkeypatch.setattr(capture, 'wait_masa_seed',
                                lambda endpoint, **kwargs: True)
            with diagnostics.session(diag_root, 'worker') as log:
                result = driver._hybrid_detail(
                    fixture.page, fixture.record, SCOPE, tmp_path, capture, 50, None)
                manifest = capture.drain()
                assert log.flush()
        assert result['detail_source']['used'] == 'dom'
        assert manifest['masa_direct']['last_gate'] == 'recovery_ownership'
        assert manifest['masa_direct']['attempted_endpoints'] >= 1
        rows = diagnostic_records(diag_root)
        direct = [row for row in rows
                  if row['event'] == 'masa.unifikasi_direct_acquisition']
        assert any(row.get('masa_direct_gate') == 'recovery_ownership' for row in direct)
        source = [row for row in rows if row['event'] == 'detail.source']
        assert source[-1]['masa_direct_gate'] == 'recovery_ownership'
        assert (source[-1]['masa_direct_attempted_endpoints']
                == manifest['masa_direct']['attempted_endpoints'])
    finally:
        fixture.context.close()


@pytest.mark.parametrize('observer_mod,endpoint', [
    (masa_observer, ORIGIN + '/returnsheet/api/loadndvat/la2-grid'),
    (pph21_observer, GRID_API_URL + 'l1a-grid'),
])
def test_masa_reacquire_and_retry_share_one_absolute_deadline(
        monkeypatch, observer_mod, endpoint):
    calls = []

    def reacquire(page, view, tab, name, record, capture, ep, deadline, check_cancel):
        calls.append((ep, deadline))
        return True

    monkeypatch.setattr(masa_observer, '_reacquire_failed_seed', reacquire)
    acquired = []

    def acquire_masa_grid(*args):
        acquired.append(args[5])
        return True

    capture = SimpleNamespace(acquire_masa_grid=acquire_masa_grid)
    now = time.monotonic()
    grid_deadline = now + 30
    tab_deadline = now + 240
    result = observer_mod._acquire_or_reacquire(
        None, None, None, 'INDUK', None, capture, None, endpoint,
        10, None, grid_deadline, tab_deadline)
    assert result is True
    assert calls == [(endpoint, grid_deadline)]
    assert acquired == [grid_deadline]


def test_masa_fetch_progress_reports_each_verified_missing_page_once(monkeypatch):
    endpoint = ORIGIN + '/returnsheet/api/loadndvat/la1-grid'
    seed = {'First': 0, 'Rows': 10, 'Filters': []}
    queries = [seed, {**seed, 'First': 10}, {**seed, 'First': 20}]
    monkeypatch.setattr('coretax_json_capture._masa_grid_page_total', lambda *args: 25)
    capture = SimpleNamespace(
        _seen=0,
        _cancel=lambda check_cancel: None,
        _l3b_take_packet=lambda *args, **kwargs: b'raw-packet',
    )
    reports = []
    pages_seen = []

    ok, pages = _masa_fetch_pages(
        capture, endpoint, queries, seed, {'table': 'synthetic'}, 25,
        bound=lambda: True,
        guarded_evaluate=lambda script, arg: {'status': 200, 'raw': 'raw-packet'},
        deadline=time.monotonic() + 30, check_cancel=None,
        set_gate=lambda gate: None, set_pages=pages_seen.append,
        report_progress=lambda page_count, page_total: reports.append((page_count, page_total)))

    assert ok is True
    assert pages == 3
    assert pages_seen == [2, 3]
    assert reports == [(2, 3), (3, 3)]


def test_masa_fallback_reset_routes_to_masa_reporter_only():
    calls = []
    capture = SimpleNamespace(
        masa_api_first=True,
        l3b_api_first=False,
        report_masa_attachment_fallback=lambda: calls.append('masa'),
        report_attachment_fallback=lambda: calls.append('l3b'),
    )

    driver._report_attachment_fallback(capture, False, True)
    assert calls == ['masa']

    capture.masa_api_first = False
    driver._report_attachment_fallback(capture, False, True)
    assert calls == ['masa']

    driver._report_attachment_fallback(capture, True, False)
    assert calls == ['masa']

    capture.masa_api_first = True

    def stop():
        raise KeyboardInterrupt

    with pytest.raises(KeyboardInterrupt):
        driver._report_attachment_fallback(capture, False, True, stop)
    assert calls == ['masa']


def test_masa_fallback_progress_never_returns_l3b_dom_reporter():
    capture = SimpleNamespace(
        masa_api_first=True,
        l3b_api_first=False,
        report_masa_attachment_fallback=lambda: None,
        report_attachment_dom_progress=lambda pages: None,
    )
    assert driver._attachment_fallback_progress(capture, False, True) is None
    assert driver._attachment_fallback_progress(capture, False, False) is None
    corporate = SimpleNamespace(
        l3b_api_first=True,
        _l3b_api_attempted=True,
        report_attachment_fallback=lambda: None,
        report_attachment_dom_progress=lambda pages: None,
    )
    assert callable(driver._attachment_fallback_progress(corporate, True))


class _DeadlineTab:
    def __init__(self):
        self.clicks = []
        self.attributes = {'aria-controls': 'p1', 'href': '#p1'}
        self.on_attribute = None

    def get_attribute(self, name, timeout=None):
        if self.on_attribute is not None:
            self.on_attribute(name)
        return self.attributes[name]

    def inner_text(self, timeout=None):
        return 'INDUK'

    def click(self, timeout=None):
        self.clicks.append(timeout)


def test_native_panel_reacquire_deadline_caps_click_and_wait(monkeypatch):
    page = SimpleNamespace(url=MASA_FRAME)
    owner = SimpleNamespace(dispose=lambda: None)
    panel = SimpleNamespace(evaluate=lambda js, arg, timeout=None: True)
    view = SimpleNamespace(
        locator=lambda selector: SimpleNamespace(count=lambda: 1),
        element_handle=lambda timeout=None: owner,
    )
    record = {'list_url': MASA_FRAME, 'record_id': RECORD}

    expired = _DeadlineTab()
    assert masa_observer._native_panel(
        page, view, expired, 'INDUK', record, None, deadline=time.monotonic() - 1) is None
    assert expired.clicks == []

    stopped = _DeadlineTab()

    def stop():
        raise driver.CaptureCancelled('SYNTHETIC STOP')

    with pytest.raises(driver.CaptureCancelled):
        masa_observer._native_panel(
            page, view, stopped, 'INDUK', record, stop, deadline=time.monotonic() + 10)
    assert stopped.clicks == []

    wait_calls = []
    panel_deadlines = []

    def wait_idle(page, settle=True, timeout_ms=None):
        wait_calls.append(timeout_ms)

    def wait_panel(view, tab, caption, check_cancel, initial_panel_id=None, deadline=None):
        panel_deadlines.append(deadline)
        return panel

    monkeypatch.setattr(driver, 'wait_idle', wait_idle)
    monkeypatch.setattr(driver, '_wait_tab_panel', wait_panel)
    monkeypatch.setattr(driver, 'verify_detail_url', lambda *args, **kwargs: None)
    monkeypatch.setattr(driver, 'list_taxpayer_id', lambda url: '0000000000000001')

    deadline = time.monotonic() + 0.2
    tab = _DeadlineTab()
    result = masa_observer._native_panel(
        page, view, tab, 'INDUK', record, None, deadline=deadline)
    assert result is panel
    assert len(tab.clicks) == 1 and 0 < tab.clicks[0] <= 200
    assert wait_calls and 0 < wait_calls[0] <= 200
    assert panel_deadlines == [deadline]


def test_native_panel_deadline_crossing_between_reads_skips_click(monkeypatch):
    page = SimpleNamespace(url=MASA_FRAME)
    owner = SimpleNamespace(dispose=lambda: None)
    view = SimpleNamespace(
        locator=lambda selector: SimpleNamespace(count=lambda: 1),
        element_handle=lambda timeout=None: owner,
    )
    record = {'list_url': MASA_FRAME, 'record_id': RECORD}
    clock = [1000.0]
    deadline = 1005.0
    monkeypatch.setattr('coretax_corporate.time.monotonic', lambda: clock[0])
    tab = _DeadlineTab()

    def advance_after_first_read(name):
        if name == 'aria-controls':
            clock[0] = deadline + 1

    tab.on_attribute = advance_after_first_read
    assert masa_observer._native_panel(
        page, view, tab, 'INDUK', record, None, deadline=deadline) is None
    assert tab.clicks == []


def test_native_panel_stop_during_attribute_read_skips_click():
    page = SimpleNamespace(url=MASA_FRAME)
    owner = SimpleNamespace(dispose=lambda: None)
    view = SimpleNamespace(
        locator=lambda selector: SimpleNamespace(count=lambda: 1),
        element_handle=lambda timeout=None: owner,
    )
    record = {'list_url': MASA_FRAME, 'record_id': RECORD}
    cancelled = False

    def check_cancel():
        if cancelled:
            raise driver.CaptureCancelled('SYNTHETIC STOP')

    tab = _DeadlineTab()

    def stop_after_attribute_read(name):
        nonlocal cancelled
        cancelled = True

    tab.on_attribute = stop_after_attribute_read
    with pytest.raises(driver.CaptureCancelled):
        masa_observer._native_panel(
            page, view, tab, 'INDUK', record, check_cancel,
            deadline=time.monotonic() + 10)
    assert tab.clicks == []


def test_native_panel_stop_during_before_click_skips_click():
    page = SimpleNamespace(url=MASA_FRAME)
    owner = SimpleNamespace(dispose=lambda: None)
    view = SimpleNamespace(
        locator=lambda selector: SimpleNamespace(count=lambda: 1),
        element_handle=lambda timeout=None: owner,
    )
    record = {'list_url': MASA_FRAME, 'record_id': RECORD}
    cancelled = False

    def check_cancel():
        if cancelled:
            raise driver.CaptureCancelled('SYNTHETIC STOP')

    tab = _DeadlineTab()

    def before_click():
        nonlocal cancelled
        cancelled = True

    with pytest.raises(driver.CaptureCancelled):
        masa_observer._native_panel(
            page, view, tab, 'INDUK', record, check_cancel,
            deadline=time.monotonic() + 10, before_click=before_click)
    assert tab.clicks == []


@pytest.mark.parametrize('advance_at', ['before_click', 'count', 'evaluate'])
def test_native_panel_deadline_refreshed_before_click_handle_and_return(monkeypatch, advance_at):
    page = SimpleNamespace(url=MASA_FRAME)
    clock = [1000.0]
    deadline = 1005.0
    monkeypatch.setattr('coretax_corporate.time.monotonic', lambda: clock[0])
    wait_calls = []
    monkeypatch.setattr(driver, 'wait_idle', lambda *a, **k: wait_calls.append(k.get('timeout_ms')))
    monkeypatch.setattr(driver, '_wait_tab_panel', lambda *a, **k: panel)
    monkeypatch.setattr(driver, 'verify_detail_url', lambda *a, **k: None)
    monkeypatch.setattr(driver, 'list_taxpayer_id', lambda url: '0000000000000001')
    handle_calls = []
    owner = SimpleNamespace(dispose=lambda: None)

    def element_handle(timeout=None):
        handle_calls.append(timeout)
        return owner

    def count():
        if advance_at == 'count':
            clock[0] = deadline + 1
        return 1

    def evaluate(js, arg, timeout=None):
        if advance_at == 'evaluate':
            clock[0] = deadline + 1
        return True

    def before_click():
        if advance_at == 'before_click':
            clock[0] = deadline + 1

    panel = SimpleNamespace(evaluate=evaluate)
    view = SimpleNamespace(
        locator=lambda selector: SimpleNamespace(count=count),
        element_handle=element_handle,
    )
    record = {'list_url': MASA_FRAME, 'record_id': RECORD}
    tab = _DeadlineTab()
    result = masa_observer._native_panel(
        page, view, tab, 'INDUK', record, None, deadline=deadline,
        before_click=before_click)
    assert result is None
    if advance_at == 'before_click':
        assert tab.clicks == []
        assert wait_calls == []
        assert handle_calls == []
    else:
        assert tab.clicks == [5000]
        assert wait_calls == [5000]
        if advance_at == 'count':
            assert handle_calls == []
        else:
            assert handle_calls == [5000]


def test_reacquire_watermark_ignores_spontaneous_seed_before_click(monkeypatch, tmp_path):
    page = SimpleNamespace(url=MASA_FRAME)
    owner = SimpleNamespace(dispose=lambda: None)
    panel = SimpleNamespace(evaluate=lambda js, arg, timeout=None: True)
    view = SimpleNamespace(
        locator=lambda selector: SimpleNamespace(count=lambda: 1),
        element_handle=lambda timeout=None: owner,
    )
    record = {'list_url': MASA_FRAME, 'record_id': RECORD}
    endpoint = ORIGIN + '/returnsheet/api/loadwtr/attachment-i-grid'
    post = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10, 'Filters': []}
    obs = [
        {'url': endpoint, 'method': 'POST', 'sequence': 1, 'status': None,
         'frame_url': MASA_FRAME, 'request_json': post},
    ]
    monkeypatch.setattr(driver, 'wait_idle', lambda *a, **k: None)
    monkeypatch.setattr(driver, '_wait_tab_panel', lambda *a, **k: panel)
    monkeypatch.setattr(driver, 'verify_detail_url', lambda *a, **k: None)
    monkeypatch.setattr(driver, 'list_taxpayer_id', lambda url: '0000000000000001')

    wait_calls = []
    begin_calls = []

    def request_observations():
        return list(obs)

    def pending(ep):
        return True

    def begin(ep):
        begin_calls.append(ep)
        return True

    def wait_seed(ep, *, after_sequence, deadline, check_cancel=None):
        wait_calls.append(after_sequence)
        return any(item['sequence'] > after_sequence
                    and item['status'] == 200
                    and item['sequence'] != 1
                    for item in obs)

    def acquire_spy(*args, **kwargs):
        pytest.fail('direct acquisition after stale pre-click seed')

    capture = SimpleNamespace(
        masa_seed_reacquire_pending=pending,
        begin_masa_seed_reacquire=begin,
        request_observations=request_observations,
        wait_masa_seed=wait_seed,
        masa_failed_seed_sequences=lambda ep: {1},
        acquire_masa_grid=acquire_spy,
        _reasons=[],
        _result=None,
    )
    tab = _DeadlineTab()
    pumped = [False]

    def on_attribute(name):
        if name == 'aria-controls' and not pumped[0]:
            pumped[0] = True
            obs.append({'url': endpoint, 'method': 'POST', 'sequence': 2, 'status': 200,
                        'frame_url': MASA_FRAME, 'request_json': post})

    tab.on_attribute = on_attribute
    with diagnostics.session(tmp_path / 'diag', 'worker') as log:
        acquired = masa_observer._acquire_or_reacquire(
            page, view, tab, 'INDUK', record, capture, None, endpoint, 10, None,
            time.monotonic() + 30, time.monotonic() + 240)
        assert log.flush()
    assert acquired is False
    assert begin_calls == [endpoint]
    assert wait_calls == [2]
    assert len(tab.clicks) == 1 and tab.clicks[0] > 0
    assert [item['sequence'] for item in obs] == [1, 2]


@pytest.mark.parametrize('branch_summary', [False, True])
def test_pph21_direct_binds_each_group_and_matches_passive_workbook(
        browser, tmp_path, monkeypatch, branch_summary):
    pin_pph21(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    diag_root = tmp_path / 'diag'
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    fixture = DirectPph21Fixture(browser, branch_summary=branch_summary)
    passive = DirectPph21Fixture(browser, branch_summary=branch_summary)
    try:
        with diagnostics.session(diag_root, 'worker') as log:
            result, manifest, observed_forms = _run_masa_capture(fixture, PPH21_FRAME, direct_dir, masa_api_first='pph21')
            assert log.flush()
        passive_result, _, _ = _run_masa_capture(passive, PPH21_FRAME, passive_dir, masa_api_first=False)
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert passive_result['detail_source']['used'] == 'json'
        assert manifest['complete']
        assert fixture.page.evaluate('window.turnClicks') == 0
        assert passive.page.evaluate('window.turnClicks') > 0
        assert fixture.page.evaluate('window.valueReads') == 0
        assert fixture.page.evaluate('window.forbiddenClicks') == 0
        assert fixture.unexpected == []
        assert fixture.direct == [
            ('l1a', 0),
            ('l1b-bpa2', 0),
            ('l2-bpa2', 0),
            ('l3-bp21', 0),
            ('l3-bp26', 0),
        ]
        # Induk prefill (onManualClick=false) and optional Branch ID Summary stay untouched.
        primary_events = [e for e in result['detail_source']['json']['events'] if e['url'] == PPH21_PRIMARY]
        assert len(primary_events) == 1 and primary_events[0]['request_json']['onManualClick'] is False
        assert result['sections'] == passive_result['sections']
        fixture.record['detail_url'] = PPH21_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        assert replayed['eligible'] and replayed['sections'] == result['sections']

        direct_book = export_pph21(run_for(result['sections'], key=fixture.record['record_id']), tmp_path / 'xlsx-direct')
        passive_book = export_pph21(run_for(passive_result['sections'], key=passive.record['record_id']), tmp_path / 'xlsx-passive')
        try:
            assert workbook_values(direct_book) == workbook_values(passive_book)
        finally:
            direct_book.close()
            passive_book.close()

        events = [row for row in diagnostic_records(diag_root) if row['event'] == 'pph21.direct_acquisition']
        assert len(events) == 7
        assert all(e['status'] == 'COMPLETE' and e['masa_direct_gate'] == 'verified' for e in events)
        assert [e['table_ordinal'] for e in events] == [1, 2, 3, 4, 5, 6, 7]
        assert [e['total'] for e in events] == [25, 0, 12, 7, 12, 12, 12]
    finally:
        fixture.context.close()
        passive.context.close()


def test_pph21_old_projected_page_local_checkpoint_reused_without_reprojection(
        browser, tmp_path, monkeypatch):
    # Scope A historical reuse: an old completed job checkpoint keeps its stored
    # page-local ordinals. read_detail_checkpoint verifies raw evidence custody
    # but returns the saved non-Corporate sections as-is; it must not reproject
    # or renormalize stored history to the new global request-offset ordinal.
    pin_pph21(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    direct_dir = tmp_path / 'direct'
    direct_dir.mkdir()
    fixture = DirectPph21Fixture(browser)
    try:
        result, manifest, _ = _run_masa_capture(
            fixture, PPH21_FRAME, direct_dir, masa_api_first='pph21')
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert manifest['complete']
        # l1a total 25 adopts the reviewed Rows=100 probe at First=0.
        assert ('l1a', 0) in fixture.direct and ('l1a', 10) not in fixture.direct
        l1a = next(t for s in result['sections']
                   for t in s.get('tables', []) if t.get('name') == 'l1a')
        assert l1a['body_row_count'] == 25
        assert [row[0] for row in l1a['rows'][:25]] == [str(i) for i in range(1, 26)]

        # Build the old stored projection in the private tmp job file. The raw
        # returns/json evidence and manifest are the real captured tree and stay
        # untouched; only the synthetic saved sections carry historical
        # page-local numbering (each 10-row source page restarts at 1).
        old_sections = deepcopy(result['sections'])
        old_l1a = next(t for s in old_sections
                       for t in s.get('tables', []) if t.get('name') == 'l1a')
        old_body = old_l1a['rows'][:old_l1a['body_row_count']]
        page_local = ([str(i) for i in range(1, 11)]
                      + [str(i) for i in range(1, 11)]
                      + [str(i) for i in range(1, 6)])
        assert len(old_body) == len(page_local) == 25
        for row, ordinal in zip(old_body, page_local):
            row[0] = ordinal

        old_record = deepcopy(fixture.record)
        old_record.update(deepcopy(result))
        # Custody identity is bound to the inventory record and captured frame.
        old_record['record_id'] = fixture.record['record_id']
        old_record['list_url'] = fixture.record['list_url']
        old_record['sections'] = old_sections
        old_record['detail_url'] = PPH21_FRAME
        old_record['capture_complete'] = True
        old_record['scope'] = list(SCOPE)

        checkpoint = direct_dir / 'returns' / '0001.json'
        checkpoint.parent.mkdir(parents=True, exist_ok=True)
        payload = json.dumps(old_record, ensure_ascii=False, indent=2).encode('utf-8')
        checkpoint.write_bytes(payload)

        restored = driver.read_detail_checkpoint(
            checkpoint, old_record, SCOPE, detail_source='json-first')

        # Reuse is read-only: reopening never rewrites or renormalizes the file.
        assert checkpoint.read_bytes() == payload
        assert restored['capture_complete'] is True
        assert restored['detail_source']['used'] == 'json'
        assert restored['sections'] == old_sections
        restored_l1a = next(t for s in restored['sections']
                            for t in s.get('tables', []) if t.get('name') == 'l1a')
        restored_body = restored_l1a['rows'][:restored_l1a['body_row_count']]
        # Second source page keeps its historical page-local restart at 1. The
        # fresh global projection numbers this row 11, but stored history is not
        # rewritten or reprojected on checkpoint reuse.
        assert restored_body[10][0] == '1'
        assert [row[0] for row in restored_body] == page_local
    finally:
        fixture.context.close()


def test_pph21_direct_cross_page_size_global_ordinal_saved_reopened_parity(
        browser, tmp_path, monkeypatch):
    pin_pph21(monkeypatch)
    monkeypatch.setattr(driver, 'capture_detail', lambda *a, **kw: pytest.fail('Unexpected DOM fallback'))
    direct_dir = tmp_path / 'direct'
    passive_dir = tmp_path / 'passive'
    direct_dir.mkdir()
    passive_dir.mkdir()
    zero_firsts = {suffix: 0 for suffix in PPH21_GRIDS}
    # One large 50-row direct/natural page versus the reviewed 10-row DOM pages;
    # both arms must project the same continuous global ordinal and workbook.
    fixture = DirectPph21Fixture(browser, size=50, firsts=zero_firsts)
    passive = DirectPph21Fixture(browser, firsts=zero_firsts)
    try:
        result, manifest, observed_forms = _run_masa_capture(
            fixture, PPH21_FRAME, direct_dir, masa_api_first='pph21')
        passive_result, _, _ = _run_masa_capture(
            passive, PPH21_FRAME, passive_dir, masa_api_first=False)
        assert result['capture_complete'] and result['detail_source']['used'] == 'json'
        assert passive_result['detail_source']['used'] == 'json'
        assert fixture.page.evaluate('window.turnClicks') == 0
        assert passive.page.evaluate('window.turnClicks') > 0

        def l1a_body(sections):
            table = next(t for s in sections for t in s.get('tables', []) if t.get('name') == 'l1a')
            return table, table['rows'][:table['body_row_count']]

        direct_table, direct_body = l1a_body(result['sections'])
        passive_table, passive_body = l1a_body(passive_result['sections'])
        assert direct_table['body_row_count'] == passive_table['body_row_count'] == 25
        expected_no = [str(i) for i in range(1, 26)]
        assert [row[0] for row in direct_body] == expected_no
        assert [row[0] for row in passive_body] == expected_no
        assert [row[1:] for row in direct_body] == [row[1:] for row in passive_body]

        # Exported to disk, closed and reopened from the published xlsx, not compared in memory.
        direct_book = export_pph21(
            run_for(result['sections'], key=fixture.record['record_id']), tmp_path / 'xlsx-direct')
        passive_book = export_pph21(
            run_for(passive_result['sections'], key=passive.record['record_id']), tmp_path / 'xlsx-passive')
        try:
            assert_saved_workbook_parity(direct_book, passive_book)
        finally:
            direct_book.close()
            passive_book.close()

        # Historical checkpoint replay is read-only: original private evidence
        # bytes (including portal sequence/source values) are retained and never
        # rewritten or renormalized to the new global ordinal. Re-projection is
        # global but writes no evidence back to the checkpoint tree.
        def tree_hashes(root):
            root = Path(root)
            return {str(path.relative_to(root)): hashlib.sha256(path.read_bytes()).hexdigest()
                    for path in root.rglob('*') if path.is_file()}

        before = tree_hashes(direct_dir)
        fixture.record['detail_url'] = PPH21_FRAME
        held = checkpoint_bodies(direct_dir, manifest, fixture.record, SCOPE)
        replayed = adapt_masa_detail(
            held, record=fixture.record, scope=SCOPE, observed_forms=observed_forms)
        after = tree_hashes(direct_dir)
        assert after == before
        assert replayed['eligible'] and replayed['sections'] == result['sections']
    finally:
        fixture.context.close()
        passive.context.close()


@pytest.mark.parametrize('defect', ['auth', 'changed-total', 'short', 'unreviewed-query', 'wrong-group', 'metadata-drift'])
def test_pph21_direct_refusals_and_fatal_guards(browser, tmp_path, monkeypatch, defect):
    pin_pph21(monkeypatch)
    fixture = DirectPph21Fixture(browser, defect=defect)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='pph21') as capture:
            fixture.page.goto(PPH21_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)

            if defect == 'metadata-drift':
                real_acquire = capture.acquire_masa_grid
                def drift(table, *args, **kwargs):
                    ok = real_acquire(table, *args, **kwargs)
                    if ok:
                        table.locator('thead th').first.evaluate('(th) => { th.textContent = "DRIFTED"; }')
                    return ok
                monkeypatch.setattr(capture, 'acquire_masa_grid', drift)

            def observe():
                return pph21_observer.observe_pph21_forms(fixture.page, fixture.record, SCOPE, capture, max_pages=50)

            if defect in ('auth', 'changed-total'):
                with pytest.raises(JsonSafetyError):
                    observe()
                return
            assert observe() is None
            assert fixture.page.evaluate('window.turnClicks') == 0
            if defect == 'unreviewed-query':
                assert fixture.direct == []
            elif defect == 'wrong-group':
                # L-IA passes before L-IB/BPA2 refuses at group verification before any BPA2 dispatch.
                assert all(suffix != 'l1b-bpa2' for suffix, _ in fixture.direct)
            else:
                assert fixture.direct
    finally:
        fixture.context.close()


def test_masa_api_first_family_scoping_keeps_other_families_passive(browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    fixture = DirectUnifikasiFixture(browser)
    try:
        result, _, _ = _run_masa_capture(fixture, MASA_FRAME, tmp_path, masa_api_first='ppn')
        assert result['detail_source']['used'] == 'json'
        assert fixture.direct == []
        assert fixture.page.evaluate('window.turnClicks') > 0
    finally:
        fixture.context.close()


def test_masa_api_families_and_roles_validation():
    assert _masa_api_families(False) == frozenset()
    assert _masa_api_families(None) == frozenset()
    assert _masa_api_families(True) == frozenset({'PPN', 'PPh Unifikasi', 'PPh Pasal 21/26'})
    assert _masa_api_families('all') == frozenset({'PPN', 'PPh Unifikasi', 'PPh Pasal 21/26'})
    assert _masa_api_families('ppn') == frozenset({'PPN'})
    assert _masa_api_families('unifikasi') == frozenset({'PPh Unifikasi'})
    assert _masa_api_families('pph21') == frozenset({'PPh Pasal 21/26'})
    assert _masa_api_families(['ppn', 'PPh Pasal 21/26']) == frozenset({'PPN', 'PPh Pasal 21/26'})
    for invalid in ('badan', ['ppn', 'unknown'], [123], 42):
        with pytest.raises(ValueError, match='Unsupported Masa direct-grid family'):
            _masa_api_families(invalid)
    roles = _masa_grid_roles()
    assert len(roles) == 18
    assert sum(1 for tax, _ in roles if tax == 'PPN') == 6
    assert sum(1 for tax, _ in roles if tax == 'PPh Unifikasi') == 5
    assert sum(1 for tax, _ in roles if tax == 'PPh Pasal 21/26') == 7
    assert ('PPN', ORIGIN + '/returnsheet/api/loadndvat/lc-grid/footer') not in roles
    assert ('PPh Pasal 21/26', ORIGIN + '/returnsheet/api/loadarticle2126/branchid-summary-grid') not in roles


def test_masa_reviewed_grid_query_validation():
    base = {'ReturnSheetRecordId': RECORD, 'First': 0, 'Rows': 10, 'Filters': []}
    assert _masa_reviewed_grid_query(base, RECORD) == base
    full = {**base, 'SortField': '', 'SortOrder': 1, 'LanguageId': 'id-ID'}
    assert _masa_reviewed_grid_query(full, RECORD) == full
    with pytest.raises(JsonSafetyError, match='different selected return'):
        _masa_reviewed_grid_query({**base, 'ReturnSheetRecordId': FOREIGN}, RECORD)
    with pytest.raises(JsonSafetyError, match='different selected return'):
        _masa_reviewed_grid_query({**base, 'ReturnSheetRecordId': 123}, RECORD)
    for bad in (
        'not-a-dict',
        {'First': 0, 'Rows': 10, 'Filters': []},
        {**base, 'ExtraKey': True},
        {**base, 'Filters': [{'Field': 'X'}]},
        {**base, 'First': -10},
        {**base, 'First': True},
        {**base, 'First': 5},
        {**base, 'Rows': 15},
        {**base, 'Rows': True},
        {**base, 'SortField': 'Name'},
        {**base, 'SortOrder': -1},
        {**base, 'SortOrder': True},
        {**base, 'LanguageId': 'en-US'},
    ):
        with pytest.raises(_UnsupportedMetadata, match='unsupported_direct_masa_grid_query'):
            _masa_reviewed_grid_query(bad, RECORD)

    # Live PPN loadndvat seeds carry the portal Normal-VAT kind flag. It is
    # admitted only on PPN loadndvat as literal true; Unifikasi/PPh21 and
    # false/non-boolean values stay refused.
    ppn_seed = {**base, 'IsNormalVAT': True}
    assert _masa_reviewed_grid_query(base, RECORD, ppn_normal_vat=True) == base
    assert _masa_reviewed_grid_query(ppn_seed, RECORD, ppn_normal_vat=True) == ppn_seed
    for refused in (
        {**base, 'IsNormalVAT': False},
        {**base, 'IsNormalVAT': 'true'},
        {**base, 'IsNormalVAT': 1},
    ):
        with pytest.raises(_UnsupportedMetadata, match='unsupported_direct_masa_grid_query'):
            _masa_reviewed_grid_query(refused, RECORD, ppn_normal_vat=True)
    with pytest.raises(_UnsupportedMetadata, match='unsupported_direct_masa_grid_query'):
        _masa_reviewed_grid_query(ppn_seed, RECORD)


@pytest.mark.parametrize('argv,expected_err', [
    (['--detail-source', 'dom', '--masa-api-first'], '--masa-api-first requires fresh'),
    (['--detail-source', 'json-only', '--spt-badan-only', '--masa-api-first'], '--masa-api-first requires fresh'),
    (['--detail-source', 'json-first', '--spt-badan-only', '--masa-api-first'], '--masa-api-first requires fresh'),
    (['--detail-source', 'json-first', '--inventory-only', '--masa-api-first', 'ppn'], '--masa-api-first requires fresh'),
    (['--detail-source', 'json-first', '--reuse-browser', 'http://127.0.0.1:9235', '--masa-api-first'], '--masa-api-first requires fresh'),
    (['--detail-source', 'json-first', '--reset-build-pins', '--masa-api-first'], '--masa-api-first requires fresh'),
    (['--mpn-only', '--detail-source', 'json-first', '--masa-api-first'], '--mpn-only requires a fresh'),
])
def test_cli_masa_api_first_rejects_incompatible_modes(capsys, argv, expected_err):
    with pytest.raises(SystemExit) as exc:
        coretax._main(argv)
    assert exc.value.code == 2
    assert expected_err in capsys.readouterr().err


def test_cli_masa_api_first_rejects_from_json_and_resume(tmp_path, capsys):
    for flag in ('--from-json', '--resume'):
        with pytest.raises(SystemExit) as exc:
            coretax._main(['--detail-source', 'json-first', flag, str(tmp_path), '--masa-api-first'])
        assert exc.value.code == 2
        assert '--masa-api-first requires fresh' in capsys.readouterr().err


def test_cli_masa_api_first_and_no_flag_conflict(capsys):
    with pytest.raises(SystemExit) as exc:
        coretax._main(['--detail-source', 'json-first', '--masa-api-first', '--no-masa-api-first'])
    assert exc.value.code == 2
    assert '--masa-api-first and --no-masa-api-first cannot be combined' in capsys.readouterr().err


@pytest.mark.parametrize('overrides,expected', [
    ({}, 'all'),
    ({'no_masa_api_first': True}, None),
    ({'masa_api_first': 'ppn'}, 'ppn'),
    ({'detail_source': 'dom'}, None),
    ({'spt_badan_only': True}, None),
    ({'mpn_only': True}, None),
    ({'inventory_only': True}, None),
    ({'from_json': Path('run.json')}, None),
    ({'resume': Path('out')}, None),
    ({'reuse_browser': 'http://127.0.0.1:9235'}, None),
    ({'reset_build_pins': True}, None),
])
def test_cli_masa_api_first_default_resolution(overrides, expected):
    args = SimpleNamespace(
        masa_api_first=None, no_masa_api_first=False, detail_source='json-first',
        spt_badan_only=False, mpn_only=False, inventory_only=False,
        from_json=None, resume=None, reuse_browser=None, reset_build_pins=False,
    )
    for key, value in overrides.items():
        setattr(args, key, value)
    assert coretax._resolve_masa_api_first(args) == expected


@pytest.mark.parametrize('cli_args,expected_option', [
    ([], 'all'),
    (['--masa-api-first'], 'all'),
    (['--masa-api-first', 'ppn'], 'ppn'),
    (['--masa-api-first', 'unifikasi'], 'unifikasi'),
    (['--masa-api-first', 'pph21'], 'pph21'),
    (['--masa-api-first', 'all'], 'all'),
    (['--no-masa-api-first'], None),
])
def test_cli_masa_api_first_forwards_selected_family_to_collect_details(
        tmp_path, monkeypatch, cli_args, expected_option):
    from support_browser_protocol import SignalSource

    inv = {
        'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
        'taxpayer_name': 'Synthetic company',
        'records': [{'record_id': RECORD, 'key': 'k1', 'meta': {'Jenis Pajak': 'PPN'}}],
        'sources': [], 'audit': [], 'errors': [], 'inventory_complete': True,
        'scope_description': 'Synthetic submitted SPT',
    }
    captured = {}

    def make_inventory(page, npwp, year, basis, folder, **kwargs):
        Path(folder).mkdir(parents=True, exist_ok=True)
        (Path(folder) / 'inventory.json').write_text(json.dumps(inv), encoding='utf-8')
        return inv

    def make_details(page, run, folder, **kwargs):
        captured['detail_source'] = kwargs['detail_source']
        captured['masa_api_first'] = kwargs.get('masa_api_first')
        run['records'][0]['capture_complete'] = True
        run['complete'] = True

    page = SimpleNamespace(set_viewport_size=lambda _: None, is_closed=lambda: False, close=lambda: None)
    context = SignalSource()
    context.new_page = lambda: page
    context.close = lambda: None

    class Driver:
        def __enter__(self):
            return SimpleNamespace(chromium=SimpleNamespace(launch_persistent_context=lambda *a, **kw: context))

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(coretax, 'sync_playwright', lambda: Driver())
    monkeypatch.setattr(coretax, 'system_ca_manager', lambda mgr: mgr)
    monkeypatch.setattr(coretax, 'authenticate', lambda *a: None)
    monkeypatch.setattr(coretax, 'collect_inventory', make_inventory)
    monkeypatch.setattr(coretax, 'collect_details', make_details)
    monkeypatch.setattr(coretax, 'require_mpn', lambda *a, **kw: None)
    monkeypatch.setattr(coretax, 'collect_mpn', lambda *a, **kw: None)
    monkeypatch.setattr(coretax, 'save_output', lambda run, folder: (
        run.__setitem__('output_files', ['resume.xlsx']) or (Path(folder) / 'resume.xlsx')))
    code = coretax._main([
        '--npwp', inv['npwp'], '--year', '2025', '--output', str(tmp_path / 'out'),
        '--detail-source', 'json-first', '--non-interactive', *cli_args,
    ])
    assert code == 0
    assert captured == {'detail_source': 'json-first', 'masa_api_first': expected_option}


def _protocol_initial_observations(defect, seed, observation):
    obs = [observation(seed, 1)]
    if defect not in ('ambiguous', 'failed-seed', 'pre-reentry-replacement'):
        return obs
    failed_seed = defect in ('failed-seed', 'pre-reentry-replacement')
    obs[0] = observation(seed, 1, status=None if failed_seed else 200)
    obs.append(observation(seed, 2))
    return obs


def _assert_masa_seed_recovery_result(defect, counters, fake, endpoint, reasons):
    if defect == 'pre-reentry-replacement':
        assert counters['dispatch'] == 0
        assert fake._masa_consumed_seeds == {}
        assert fake._masa_completed_endpoints == set()
        assert fake._masa_seed_reacquire_attempted == set()
        assert reasons == []
    if defect == 'failed-seed':
        assert fake._masa_consumed_seeds == {endpoint: {1}}
        assert fake._masa_completed_endpoints == {endpoint}
        assert fake._masa_reacquired_sequences == {endpoint: 2}


def _protocol_stop_requested(defect, counters):
    if defect == 'driver-stop':
        return bool(counters['dispatch'])
    if defect == 'payload-stop':
        return bool(counters.get('payload_ready'))
    if defect == 'seed-plan-stop':
        return ('marker_base' in counters
                and counters['cancel'] >= counters['marker_base'] + 2)
    return False


def _expected_protocol_masa_progress(defect):
    if defect == 'grouped-marker':
        return [('PPN', page, 25, None, 'direct_api') for page in range(1, 26)]
    if defect in ('cleanup', 'failed-seed', 'final-owner', 'extra-request', 'rows-drift',
                  'inventory-method', 'inventory-frame', 'inventory-status'):
        return [('PPN', 1, 2, None, 'direct_api'), ('PPN', 2, 2, None, 'direct_api')]
    if defect == 'between-pages':
        return [('PPN', 1, 3, None, 'direct_api')]
    if defect in ('subms-deadline', 'pre-dispatch-owner', 'http-error', 'auth-401',
                  'direct-missing', 'bytes', 'driver-stop', 'driver-binding',
                  'stale-transport', 'payload-stop'):
        return [('PPN', 1, 2, None, 'direct_api')]
    return []


def _protocol_guard_value(defect, counters, clock):
    counters['guard'] += 1
    if defect == 'stale-document':
        raise PlaywrightError('synthetic stale document')
    if defect in ('locale', 'timezone'):
        return defect
    if defect == 'subms-deadline' and counters['guard'] == 3:
        clock[0] = 29.9999
    return counters['guard'] != {'guard': 1, 'pre-dispatch-owner': 3, 'final-owner': 5}.get(defect)


def _protocol_record_request(defect, q, obs, observation, route):
    if defect == 'rows-drift':
        obs.append(observation({**q, 'Rows': q['Rows'] + 10}, len(obs) + 1))
    elif defect == 'inventory-method':
        obs.append(observation(q, len(obs) + 1, method='GET'))
    elif defect == 'inventory-frame':
        obs.append(observation(q, len(obs) + 1, frame_url=route + '/other'))
    elif defect == 'inventory-status':
        obs.append(observation(q, len(obs) + 1, status=500))
    else:
        obs.append(observation(q, len(obs) + 1))


def _protocol_marker_value(defect, total, clock, counters):
    if defect == 'marker-none':
        return None
    if defect == 'marker-unparsed':
        clock[0] += 2.0
        return 'unknown marker'
    if defect == 'marker-mismatch':
        clock[0] += 0.6
        return f'Showing 1 to 50 of {total + 1}'
    if defect == 'marker-deadline':
        clock[0] = 31.0
        return 'Showing 0 to 0 of 0'
    if defect == 'grouped-marker':
        return f'Showing 1 to {min(50, total)} of 1.234'
    if defect == 'driver-error':
        return f'Showing 1 to {min(50, total)} of {total + 1}'
    if defect == 'seed-plan-stop':
        counters['marker_base'] = counters['cancel']
    return f'Showing 1 to {min(50, total)} of {total}'


def _protocol_capture_fake(defect, endpoint, route, obs, reasons, masa_reports,
                           page, evaluate, verify, stop, take):
    fake = SimpleNamespace(
        masa_api_first=defect != 'disabled',
        _result={} if defect == 'prior-result' else None,
        _reasons=reasons,
        _bound_url=route,
        record_id='other' if defect == 'record-identity' else RECORD,
        _bound=page,
        context=SimpleNamespace(_spt_financial_route_policy=None if defect == 'no-sw-policy' else 'service_workers_blocked'),
        _masa_document=None if defect == 'no-document' else SimpleNamespace(evaluate=evaluate),
        _seen=1024 if defect == 'response-budget' else len(obs),
        _limits={'responses': 1024},
        _verify_binding=verify,
        _cancel=stop,
        request_observations=lambda: list(obs),
        _l3b_take_packet=take,
        _reason=reasons.append,
        _masa_failed_seeds={endpoint: {1}} if defect in (
            'failed-seed', 'pre-reentry-replacement') else {},
        _masa_consumed_seeds={},
        _masa_completed_endpoints=set(),
        _masa_direct_sequences={},
        _masa_reacquired_sequences={endpoint: 2} if defect == 'failed-seed' else {},
        _masa_seed_reacquire_attempted={endpoint} if defect == 'failed-seed' else set(),
        _masa_dispatch_active=0,
        _masa_direct_attempted=set(),
        _masa_direct_attempt_pages={},
        _masa_direct_attempt_totals={},
        on_attachment_progress=lambda label, done, total, verified=None, *, mode=None:
            masa_reports.append((label, done, total, verified, mode)),
        _masa_progress_label=None,
        _masa_progress_reported=False,
        _masa_fallback_reported=False,
    )
    fake._note_masa_direct_attempt = MethodType(
        DetailJsonCapture._note_masa_direct_attempt, fake)
    fake._record_masa_direct_result = MethodType(
        DetailJsonCapture._record_masa_direct_result, fake)
    fake._notify_attachment_progress = MethodType(
        DetailJsonCapture._notify_attachment_progress, fake)
    fake.report_masa_grid_progress = MethodType(
        DetailJsonCapture.report_masa_grid_progress, fake)
    fake.report_masa_attachment_fallback = MethodType(
        DetailJsonCapture.report_masa_attachment_fallback, fake)
    return fake


@pytest.mark.parametrize('defect', [
    'unknown-endpoint', 'cross-tax-endpoint', 'disabled', 'no-document', 'no-sw-policy',
    'no-owner', 'deadline', 'guard', 'ambiguous', 'identity', 'non-str-identity', 'method',
    'bad-frame', 'bad-status', 'seed-missing', 'payload', 'empty-null', 'non-dict-row',
    'overflow', 'marker-none', 'marker-unparsed', 'marker-mismatch', 'marker-deadline',
    'response-budget', 'pre-dispatch-owner', 'subms-deadline', 'http-error', 'auth-401',
    'direct-missing', 'bytes', 'final-owner', 'extra-request', 'cleanup', 'driver-error',
    'driver-stop', 'driver-binding', 'between-pages', 'record-identity', 'binding',
    'prior-result', 'prior-reason', 'locale', 'timezone', 'stale-document', 'stale-transport',
    'rows-drift', 'inventory-method', 'inventory-frame', 'inventory-status', 'grouped-marker',
    'failed-seed', 'pre-reentry-replacement', 'payload-stop', 'seed-plan-stop',
])
def test_acquire_masa_grid_protocol_refusals_and_original_byte_gate(monkeypatch, tmp_path, defect):
    """Fast protocol doubles cover every refusal boundary of acquire_masa_grid."""
    record = selected('PPN')
    route = MASA_FRAME
    endpoint = (
        ORIGIN + '/returnsheet/api/loadndvat/synthetic-unknown-grid' if defect == 'unknown-endpoint'
        else ORIGIN + '/returnsheet/api/loadwtr/list-i-bpu-grid' if defect == 'cross-tax-endpoint'
        else ORIGIN + '/returnsheet/api/loadndvat/la2-grid'
    )
    seed = {
        'ReturnSheetRecordId': FOREIGN if defect == 'identity' else (999 if defect == 'non-str-identity' else RECORD),
        'First': 100 if defect == 'overflow' else 0,
        'Rows': 50,
        'Filters': [],
        'SortField': '',
        'SortOrder': 1,
        'LanguageId': 'id-ID',
    }
    total = 0 if defect == 'empty-null' else (
        113 if defect == 'between-pages' else (1234 if defect == 'grouped-marker' else 63))
    clock = [0.0]

    def fake_monotonic():
        return clock[0]

    if defect in ('between-pages', 'marker-mismatch', 'marker-unparsed', 'marker-deadline', 'subms-deadline'):
        monkeypatch.setattr('coretax_json_capture.time', SimpleNamespace(monotonic=fake_monotonic))

    def wire(first):
        if defect == 'empty-null':
            data = None
        elif defect == 'non-dict-row':
            data = ['bad-row'] * min(50, total - first)
        else:
            data = [{}] * max(0, min(50, total - first))
        payload = {'Data': data, 'TotalRecords': total, 'Index': 1 if defect == 'payload' else None}
        return json.dumps({'IsSuccessful': True, 'Payload': payload}).encode()

    def observation(q, sequence, **overrides):
        item = {
            'url': endpoint,
            'method': 'GET' if defect == 'method' else 'POST',
            'frame_url': route + '/other' if defect == 'bad-frame' else route,
            'sequence': sequence,
            'request_json': q,
            'status': 500 if defect == 'bad-status' else 200,
        }
        item.update(overrides)
        return item

    obs = _protocol_initial_observations(defect, seed, observation)
    counters = {'guard': 0, 'dispatch': 0, 'dispose': 0, 'take': 0, 'cancel': 0}
    masa_reports = []
    reasons = ['prior'] if defect == 'prior-reason' else []

    def dispose():
        counters['dispose'] += 1
        if defect == 'cleanup':
            raise RuntimeError('synthetic cleanup')

    def evaluate(js, spec):
        if '.p-paginator-current' in js:
            return _protocol_marker_value(defect, total, clock, counters)
        if not js.startswith('async'):
            return _protocol_guard_value(defect, counters, clock)
        counters['dispatch'] += 1
        if defect == 'stale-transport':
            raise PlaywrightError('synthetic stale document')
        if defect in ('driver-stop', 'driver-binding'):
            raise PlaywrightError('synthetic driver failure')
        if defect == 'auth-401':
            return {'status': 401}
        if defect == 'http-error':
            return {'status': 503}
        q = spec['body']
        _protocol_record_request(defect, q, obs, observation, route)
        fake._seen += 1
        if defect == 'extra-request':
            obs.append(observation(q, len(obs) + 1))
        raw = wire(q['First']).decode()
        return {'status': 200, 'raw': raw + ' ' if defect == 'bytes' else raw}

    def take(url, q, method, deadline, check_cancel, *, after):
        counters['take'] += 1
        if defect == 'seed-missing' and q == seed or defect == 'direct-missing' and q != seed:
            return None
        if defect == 'between-pages' and q != seed:
            clock[0] = 31.0
        if defect == 'payload-stop' and counters['take'] >= 2:
            counters['payload_ready'] = True
        return wire(q['First'])

    def stop(*args):
        counters['cancel'] += 1
        if _protocol_stop_requested(defect, counters):
            raise KeyboardInterrupt

    def verify():
        if defect == 'driver-binding' and counters['dispatch']:
            raise JsonSafetyError('synthetic document changed')

    def wait(ms):
        if defect == 'driver-error':
            raise PlaywrightError('synthetic driver failure')

    page = SimpleNamespace(wait_for_timeout=wait)
    fake = _protocol_capture_fake(defect, endpoint, route, obs, reasons, masa_reports,
                                   page, evaluate, verify, stop, take)
    table = SimpleNamespace(
        page=page if defect != 'binding' else SimpleNamespace(),
        element_handle=lambda **kw: None if defect == 'no-owner' else SimpleNamespace(dispose=dispose),
    )

    def acquire():
        return DetailJsonCapture.acquire_masa_grid(
            fake, table, record, endpoint, 1000, None,
            (clock[0] if defect in ('between-pages', 'marker-mismatch', 'marker-unparsed', 'marker-deadline', 'subms-deadline')
             else time.monotonic()) + (-1 if defect == 'deadline' else 30),
        )

    diag_root = tmp_path / 'diag'
    with diagnostics.session(diag_root, 'worker') as log:
        if defect in ('driver-stop', 'payload-stop', 'seed-plan-stop'):
            with pytest.raises(KeyboardInterrupt):
                acquire()
        elif defect in ('identity', 'non-str-identity', 'bytes', 'driver-binding'):
            with pytest.raises(JsonSafetyError):
                acquire()
        else:
            acquired = acquire()
            assert acquired is (defect in ('cleanup', 'grouped-marker', 'failed-seed'))
            assert fake._masa_dispatch_active == 0
            _assert_masa_seed_recovery_result(defect, counters, fake, endpoint, reasons)
        assert log.flush()

    if defect == 'auth-401':
        assert 'authorization-rejected' in reasons
    assert counters['dispose'] == (0 if defect in (
        'unknown-endpoint', 'cross-tax-endpoint', 'disabled', 'no-document', 'no-sw-policy', 'no-owner',
        'record-identity', 'binding', 'prior-result', 'prior-reason',
    ) else 1)
    expected_dispatch = 24 if defect == 'grouped-marker' else (1 if defect in (
        'http-error', 'auth-401', 'direct-missing', 'bytes', 'final-owner', 'extra-request',
        'cleanup', 'driver-stop', 'driver-binding', 'stale-transport', 'between-pages',
        'rows-drift', 'inventory-method', 'inventory-frame', 'inventory-status', 'failed-seed',
        'payload-stop',
    ) else 0)
    assert counters['dispatch'] == expected_dispatch
    assert masa_reports == _expected_protocol_masa_progress(defect)
    neutral = defect in ('unknown-endpoint', 'cross-tax-endpoint')
    event_name = 'masa.direct_acquisition_refused' if neutral else 'masa.ppn_direct_acquisition'
    emitted = [row for row in diagnostic_records(diag_root) if row['event'] == event_name]
    assert len(emitted) == 1
    assert 'SYNTHETIC' not in str(emitted[0])
    assert emitted[0]['masa_direct_role'] == ('unresolved' if neutral else 'ppn')
    expected_gate = {
        'unknown-endpoint': 'endpoint_role', 'cross-tax-endpoint': 'endpoint_role',
        'disabled': 'family_opt_in', 'no-document': 'document', 'no-sw-policy': 'route_policy',
        'no-owner': 'owner', 'deadline': 'budget', 'guard': 'guard', 'ambiguous': 'initial_request',
        'identity': 'initial_request', 'non-str-identity': 'initial_request', 'method': 'initial_request',
        'bad-frame': 'initial_request', 'bad-status': 'initial_request', 'seed-missing': 'initial_packet',
        'payload': 'initial_payload', 'empty-null': 'initial_payload', 'non-dict-row': 'initial_payload',
        'overflow': 'initial_payload', 'marker-none': 'marker_total', 'marker-unparsed': 'marker_total',
        'marker-mismatch': 'marker_total', 'marker-deadline': 'marker_total',
        'response-budget': 'page_plan', 'pre-dispatch-owner': 'page_guard',
        'subms-deadline': 'budget', 'http-error': 'page_transport', 'auth-401': 'page_auth',
        'direct-missing': 'page_packet', 'bytes': 'page_packet', 'final-owner': 'final_guard',
        'extra-request': 'request_inventory', 'rows-drift': 'request_inventory',
        'inventory-method': 'request_inventory', 'inventory-frame': 'request_inventory',
        'inventory-status': 'request_inventory', 'cleanup': 'verified', 'driver-error': 'driver_error',
        'driver-stop': 'stale_document', 'driver-binding': 'stale_document', 'between-pages': 'budget',
        'record-identity': 'record_identity', 'binding': 'binding', 'prior-result': 'session',
        'prior-reason': 'session', 'locale': 'locale', 'timezone': 'timezone',
        'stale-document': 'stale_document', 'stale-transport': 'stale_document',
        'grouped-marker': 'verified', 'failed-seed': 'verified',
        'pre-reentry-replacement': 'initial_request', 'payload-stop': 'page_payload',
        'seed-plan-stop': 'page_plan',
    }[defect]
    assert emitted[0]['masa_direct_gate'] == expected_gate
    if defect == 'cleanup':
        assert any(row['event'] == 'masa.direct_grid_cleanup_failed' for row in diagnostic_records(diag_root))


@pytest.mark.parametrize('locale,timezone,gate', [
    ('en-US', 'Asia/Jakarta', 'locale'),
    ('id-ID', 'UTC', 'timezone'),
])
def test_ppn_direct_locale_timezone_guard_refusal(browser, tmp_path, monkeypatch, locale, timezone, gate):
    pin_masa(monkeypatch)
    fixture = DirectPpnFixture(browser, total=25, size=10, seed_first=0,
                               locale=locale, timezone=timezone)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='ppn') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            diag_root = tmp_path / 'diag'
            with diagnostics.session(diag_root, 'worker') as log:
                assert masa_observer.observe_masa_forms(
                    fixture.page, fixture.record, SCOPE, capture, max_pages=50) is None
                assert log.flush()
            assert fixture.direct == []
            assert fixture.page.evaluate('window.turnClicks') == 0
            events = [row for row in diagnostic_records(diag_root)
                      if row['event'] == 'masa.ppn_direct_acquisition']
            assert len(events) == 1
            assert events[0]['masa_direct_gate'] == gate
            gates = [row['masa_observer_gate'] for row in diagnostic_records(diag_root)
                     if row['event'] == 'masa.observer_gate']
            assert gates == [gate]
    finally:
        fixture.context.close()


def test_unifikasi_direct_second_grid_budget_gate_and_deadline_reset(browser, tmp_path, monkeypatch):
    pin_masa(monkeypatch)
    fixture = DirectUnifikasiFixture(browser)
    try:
        fixture.page.goto(fixture.record['list_url'])
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, SCOPE, tmp_path,
                               masa_api_first='unifikasi') as capture:
            fixture.page.goto(MASA_FRAME)
            prepare_token(fixture.page)
            capture.bind_detail_page(fixture.page)
            fixture.page.wait_for_function('window.primaryDone===true', timeout=5000)
            deadlines = []
            real_acquire = capture.acquire_masa_grid

            def wrapped(table, record, endpoint, max_pages, check_cancel, deadline):
                deadlines.append(deadline)
                if endpoint.endswith('/list-i-bpnr-grid'):
                    capture._masa_last_gate = 'budget'
                    return False
                return real_acquire(table, record, endpoint, max_pages, check_cancel, deadline)

            monkeypatch.setattr(capture, 'acquire_masa_grid', wrapped)
            diag_root = tmp_path / 'diag'
            with diagnostics.session(diag_root, 'worker') as log:
                assert masa_observer.observe_masa_forms(
                    fixture.page, fixture.record, SCOPE, capture, max_pages=50) is None
                assert log.flush()
            assert len(deadlines) == 2
            assert deadlines[1] > deadlines[0]
            assert 0 < deadlines[1] - deadlines[0] < 5
            gates = [row['masa_observer_gate'] for row in diagnostic_records(diag_root)
                     if row['event'] == 'masa.observer_gate']
            assert gates == ['budget']
            events = [row for row in diagnostic_records(diag_root)
                      if row['event'] == 'masa.unifikasi_direct_acquisition']
            assert len(events) == 1 and events[0]['masa_direct_gate'] == 'verified'
    finally:
        fixture.context.close()


@pytest.mark.parametrize('text,expected', [
    ('Showing 1 to 50 of 1.234', 1234),
    ('Menampilkan 1 sampai 50 dari 1.234', 1234),
    ('Showing 1 to 50 of 1,234', 1234),
    ('Showing 1 to 50 of 1234', 1234),
    ('Showing 1 to 50 of 1.23', None),
    ('Showing 1 to 50 of 1.234.', None),
    ('unknown marker', None),
    (None, None),
])
def test_paginator_total_parses_grouped_numbers(text, expected):
    from coretax_json import _paginator_total
    assert _paginator_total(text) == expected


def test_bind_detail_page_reprobes_masa_document_on_rebind(tmp_path):
    record = selected('PPN')
    disposed = []
    docs = [SimpleNamespace(dispose=lambda: disposed.append(1)),
            SimpleNamespace(dispose=lambda: disposed.append(2))]

    class FakeContext:
        def on(self, event, callback):
            pass

        def remove_listener(self, event, callback):
            pass

    ctx = FakeContext()
    page = SimpleNamespace(
        context=ctx,
        url=MASA_FRAME,
        is_closed=lambda: False,
        opener=lambda: None,
        evaluate=lambda *a, **kw: None,
        evaluate_handle=lambda *a, **kw: docs.pop(0),
    )
    with DetailJsonCapture(ctx, page, record, SCOPE, tmp_path, masa_api_first='ppn') as cap:
        cap.bind_detail_page(page)
        first = cap._masa_document
        cap.bind_detail_page(page)
        second = cap._masa_document
        assert first is not second
        assert disposed == [1]
    assert disposed == [1, 2]


def test_bind_detail_page_handles_masa_document_probe_failure_and_close_disposes(tmp_path):
    record = selected('PPN')
    disposed = []
    fake_doc = SimpleNamespace(dispose=lambda: disposed.append(True))

    class FakeContext:
        def on(self, event, callback):
            pass

        def remove_listener(self, event, callback):
            pass

    ctx = FakeContext()
    fail_page = SimpleNamespace(
        context=ctx,
        url=MASA_FRAME,
        is_closed=lambda: False,
        opener=lambda: None,
        evaluate=lambda *a, **kw: None,
        evaluate_handle=lambda *a, **kw: (_ for _ in ()).throw(PlaywrightError('synthetic probe failure')),
    )
    fail_dir = tmp_path / 'fail'
    ok_dir = tmp_path / 'ok'
    fail_dir.mkdir()
    ok_dir.mkdir()
    with DetailJsonCapture(ctx, fail_page, record, SCOPE, fail_dir, masa_api_first='ppn') as cap:
        cap.bind_detail_page(fail_page)
        assert cap._masa_document is None

    ok_page = SimpleNamespace(
        context=ctx,
        url=MASA_FRAME,
        is_closed=lambda: False,
        opener=lambda: None,
        evaluate=lambda *a, **kw: None,
        evaluate_handle=lambda *a, **kw: fake_doc,
    )
    with DetailJsonCapture(ctx, ok_page, record, SCOPE, ok_dir, masa_api_first='ppn') as cap:
        cap.bind_detail_page(ok_page)
        assert cap._masa_document is fake_doc
    assert disposed == [True]


def test_collect_details_forwards_masa_api_first_in_json_first(tmp_path, monkeypatch):
    from support_json_hybrid import Scenario

    case = Scenario(tmp_path, monkeypatch, tax_kind='PPN')
    disposed = []
    case.page.popup.evaluate_handle = lambda *a, **kw: SimpleNamespace(dispose=lambda: disposed.append(True))
    seen = []

    def fake_observe(page, record, scope, capture, **kwargs):
        seen.append(capture.masa_api_first)
        return None

    monkeypatch.setattr(masa_observer, 'observe_masa_forms', fake_observe)
    result = driver.collect_details(
        case.page, case.run, case.folder,
        detail_source='json-first', masa_api_first='ppn', check_cancel=case.cancel,
    )
    assert result['complete']
    assert seen == [True]
    assert disposed == [True]
    case.assert_closed()

