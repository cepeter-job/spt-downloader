"""L10-A populated original packets -> adapter -> held replay -> workbook."""
from copy import deepcopy
from hashlib import sha256
import html
import importlib
import json

import pytest
from openpyxl import load_workbook

import coretax
import coretax_build_pins
import coretax_corporate as observer
import coretax_corporate_projection as projection
import coretax_corporate_projection_l10a as l10a_slice
import coretax_json as adapter
from coretax_json_capture import DetailJsonCapture, checkpoint_bodies
from l1d_observer_fixture import Fixture as BaseFixture, ASSET
import support_json_corpus as corpus
import support_corporate_native as shared
from test_corporate_l10a_projection import (
    FRAME, GRID, ROOT, grid_packet, observed, owned, request, row, selected,
)
from test_corporate_l3_observer import open_selected
from test_json_hybrid_native import browser as browser
from conftest import pin_override

KINDS = tuple(l10a_slice.L10A_LABELS.values())
URLS = {kind: adapter.ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind for kind in KINDS}
OWNER = 'rshshr-citr-l10a-form-grid1'
CHAIN = ['rshshr-citr-l10a-form', OWNER, 'ui-grid', 'p-table', 'table']


def envelope():
    form = corpus.current_form()
    form['MainFormData']['IsTransactionWithRelated'] = 1
    return shared.envelope(form, extra={'IsTransactionWithRelated': 1})


def catalog(kind):
    code = 'IDN' if kind == 'COUNTRY_CODE' else '01'
    return shared.catalog(kind, [
        (code, 'Z SYNTHETIC ' + kind),
        (code, 'A SYNTHETIC ' + kind),
    ])


def marker(pins=None):
    return {'kind': 'corporate-l10a-populated-v1',
        'builds': dict(projection.L10A_BUILD_DIGESTS if pins is None else pins), 'route': FRAME,
        'locale': 'id-ID', 'timezone': 'Asia/Jakarta', 'references': [
            {'endpoint': URLS[kind], 'method': 'GET', 'sequences': [index]}
            for index, kind in enumerate(KINDS, 3)],
        'tables': [{'component': OWNER, 'headers': list(l10a_slice.L10A_HEADERS),
                    'footer_spans': [], 'source_structure': {'form': 'L10-A', 'owner_chain': CHAIN,
                                                          'header_controls': ['PeriodYear', 'CollectorTin']}}],
        'visibility_binding': 'current-induk-enabled-v1'}


def packets(rows=None, value=None, *, page_offsets=None, page_size=10):
    rows = [row(), row()] if rows is None else rows
    if page_offsets is None:
        page_offsets = range(0, max(1, len(rows)), page_size)
    first, *remaining = page_offsets
    raw = [owned(corpus.packet(envelope() if value is None else value)),
           grid_packet(rows[first:first + page_size], sequence=2, total=len(rows),
                       query={**request(first), 'Rows': page_size})]
    for index, kind in enumerate(KINDS, 3):
        item = owned(corpus.packet({'IsSuccessful': True, 'Payload': catalog(kind)}, index,
                                  endpoint=URLS[kind]))
        item['context'].update(method='GET', request_json=None)
        raw.append(item)
    next_sequence = raw[-1]['context']['sequence'] + 1
    for sequence, offset in enumerate(remaining, start=next_sequence):
        raw.append(grid_packet(rows[offset:offset + page_size], sequence,
                               total=len(rows), query={**request(offset), 'Rows': page_size}))
    provider = {'kind': 'corporate-reference-providers-v1', 'attempt': corpus.ATTEMPT,
        'record_id': corpus.RECORD_ID, 'source_url': corpus.LIST_URL, 'detail_url': FRAME,
        'builds': dict(projection.L10A_BUILD_DIGESTS)}
    for item in raw:
        item['context'].update(corporate_reference_providers=deepcopy(provider), clock_interval={
            'attempt': corpus.ATTEMPT, 'start_ms': 1800000000000, 'end_ms': 1800000000100,
            'timezone': 'Asia/Jakarta'})
    return raw


def adapt(raw=None, forms=None):
    return adapter.adapt_corporate_detail(packets() if raw is None else raw, selected(),
                                         corpus.SCOPE, observed(marker()) if forms is None else forms)


def observed_grid_packets(raw):
    forms = observed(marker())
    grid_queries = [item['context']['request_json'] for item in raw if item['context']['url'] == GRID]
    forms[-1]['grids'][0]['pages'] = [
        {'request_json': deepcopy(query), 'offset': query['First']} for query in grid_queries]
    return forms


def test_positive_populated_original_adapter_uses_descriptions_not_codes_or_iterator_order():
    raw = packets()
    before = deepcopy(raw)
    result = adapt(list(reversed(raw)))
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert raw == before
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    body = section['tables'][0]['rows']
    assert section['fields'] == [
        {'group': 'HEADER', 'field': 'PeriodYear', 'label': 'Tahun Pajak', 'value': '2025'},
        {'group': 'HEADER', 'field': 'CollectorTin', 'label': 'Nomor Identitas WP', 'value': corpus.NPWP}]
    assert section['projection_complete'] is False
    assert section['projection_reason'] == 'l10a_header_slots_omitted'
    assert body[0] == body[1]
    assert [body[0][c] for c in (2, 3, 5, 7)] == [
        'A SYNTHETIC COUNTRY_CODE', '', 'A SYNTHETIC TRANSACTION_TYPE',
        'A SYNTHETIC PRICING_METHOD']
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L10-A')
    assert all(e['response_sequence'] == 2 for e in report['values'] if e['path'][0] == 'Data')
    assert all(e['path'] == [0, 'Details', 1, 'CodeDescription'] for e in report['values']
               if e.get('rule', '').startswith('reviewed-corporate-catalog-active-version:')
               and 'row' in e.get('destination', {}))


def test_absent_outer_transaction_flag_binds_through_the_current_induk_proof():
    """Live amendment shape: the outer payload omits IsTransactionWithRelated
    while MainFormData carries the enabled 1; the populated proof's
    visibility_binding admits it."""
    value = envelope()
    value['Payload'].pop('IsTransactionWithRelated')
    result = adapt(packets(value=value))
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    assert section['tables'][0]['body_row_count'] == 2


def test_absent_outer_transaction_flag_requires_the_visibility_binding():
    """Without the reviewed visibility binding an absent outer flag refuses."""
    value = envelope()
    value['Payload'].pop('IsTransactionWithRelated')
    proof = marker()
    proof.pop('visibility_binding')
    result = adapt(packets(value=value), observed(proof))
    assert not result['eligible']
    assert result['reason'] == 'unverified_corporate_l10a_binding'


def test_populated_row_accepts_index_and_null_action_metadata():
    """Live row shape: Index (0-based position) and Action (null) are optional
    metadata; unknown keys still refuse."""
    rows = [row(Index=0, Action=None), row(Index=1, Action=None)]
    result = adapt(packets(rows=rows))
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    assert section['tables'][0]['body_row_count'] == 2


def test_populated_row_rejects_mismatched_index_or_unknown_metadata():
    for rows in ([row(Index=1, Action=None)], [row(Index=0, Action='delete')],
                 [row(Index=0, Action=None, Extra=1)],
                 [row(Index=False)], [row(Index='0')], [row(Index=None)],
                 [row(Index=corpus.Number('-0'))], [row(Index=corpus.Number('0.0'))]):
        result = adapt(packets(rows=rows))
        assert not result['eligible']
        assert result['reason'] == 'unsupported_corporate_l10a_row'


@pytest.mark.parametrize(('indexes', 'eligible'), [
    pytest.param((0,) * 12, True, id='constant-zero'),
    pytest.param((*range(10), 0, 1), True, id='page-position'),
    pytest.param((0,) * 11 + (1,), False, id='mixed'),
    pytest.param((*range(10), None, None), True, id='page-position-with-absent'),
    pytest.param((0,) * 10 + (None, None), False, id='constant-zero-with-absent'),
])
def test_populated_index_profiles_cover_the_whole_grid(indexes, eligible):
    names = ['SYNTHETIC FIRST'] + ['SYNTHETIC DUPLICATE'] * (len(indexes) - 3) + ['SYNTHETIC LAST'] * 2
    rows = [row(Name=name) for name in names]
    for source_row, index in zip(rows, indexes, strict=True):
        if index is not None:
            source_row['Index'] = index
    raw = packets(rows)
    before = deepcopy(raw)

    result = adapt(list(reversed(raw)), observed_grid_packets(raw))
    assert raw == before
    if not eligible:
        assert not result['eligible'] and result['sections'] == []
        assert result['reason'] == 'unsupported_corporate_l10a_row'
    else:
        assert result['eligible'] and result['coverage']['complete'], result['reason']
        section = next(s for s in result['sections'] if s['name'] == 'L10-A')
        table, = section['tables']
        assert table['complete'] and table['body_row_count'] == table['source_total'] == len(names)
        assert [values[0] for values in table['rows']] == names


def test_populated_grid_rejects_an_empty_trailing_page():
    raw = packets([row(Index=index) for index in range(10)], page_offsets=(0, 10))
    result = adapt(raw, observed_grid_packets(raw))
    assert not result['eligible'] and result['sections'] == []
    assert result['reason'] == 'unverified_corporate_l10a_complete_pages'


@pytest.mark.parametrize('defect', ['catalog', 'provider', 'main-pin', 'locale', 'timezone', 'owner',
    'headers', 'footer', 'chain', 'header-structure', 'header-source', 'induk-order', 'outer-flag', 'current-flag', 'missing-previous',
    'invalid-previous', 'extra-request', 'source-root'])
def test_populated_missing_source_proof_retains_whole_record_fallback(defect):
    raw, forms = packets(), observed(marker())
    proof = forms[-1]['projection']
    if defect == 'catalog':
        raw.pop(); proof['references'].pop()
    elif defect == 'provider':
        for item in raw: item['context'].pop('corporate_reference_providers')
    elif defect == 'main-pin': proof['builds'][projection.MAIN_SOURCE] = '0' * 64
    elif defect in ('locale', 'timezone'): proof[defect] = 'SYNTHETIC UNSUPPORTED'
    elif defect == 'owner': proof['tables'][0]['component'] = 'synthetic-foreign-grid'
    elif defect == 'headers': proof['tables'][0]['headers'].reverse()
    elif defect == 'footer': proof['tables'][0]['footer_spans'] = [[9]]
    elif defect == 'chain': proof['tables'][0]['source_structure']['owner_chain'] = CHAIN[:-1]
    elif defect == 'header-structure': proof['tables'][0]['source_structure']['header_controls'] = []
    elif defect == 'induk-order': forms.reverse()
    elif defect == 'extra-request':
        for query in (forms[-1]['grids'][0]['pages'][0]['request_json'], raw[1]['context']['request_json']):
            query['SYNTHETIC'] = False
    else:
        value = envelope()
        if defect == 'outer-flag': value['Payload']['IsTransactionWithRelated'] = True
        elif defect == 'header-source': del value['Payload']['TIN']
        elif defect == 'missing-previous': del value['Payload']['PreviousFormData']
        elif defect == 'invalid-previous': value['Payload']['PreviousFormData'] = 'SYNTHETIC INVALID JSON'
        else:
            form = json.loads(value['Payload']['CurrentFormData'])
            if defect == 'current-flag': form['MainFormData']['IsTransactionWithRelated'] = 0
            else: form[ROOT] = {'Body': []}
            value['Payload']['CurrentFormData'] = corpus.wire(form)
        raw = packets(value=value)
    result = adapt(raw, forms)
    assert not result['eligible'] and result['sections'] == []


@pytest.mark.parametrize('defect', ['mixed-provider', 'mixed-attempt', 'clock', 'snapshot',
                                   'foreign-id', 'missing-request', 'bool-offset'])
def test_known_packet_contradiction_remains_fatal_before_populated_semantics(defect):
    raw, forms = packets(), observed(marker())
    if defect == 'mixed-provider': raw[1]['context'].pop('corporate_reference_providers')
    elif defect == 'mixed-attempt': raw[1]['context']['attempt'] = 'b' * 32
    elif defect == 'clock': raw[1]['context']['clock_interval']['end_ms'] += 1
    elif defect == 'foreign-id': raw[1]['context']['record_id'] = corpus.FOREIGN_ID
    elif defect == 'missing-request': forms[-1]['grids'][0]['pages'] = []
    elif defect == 'bool-offset': forms[-1]['grids'][0]['pages'][0]['offset'] = False
    else:
        changed = packets([row(TransactionValue=corpus.Number('999'))])[1]
        changed['context']['sequence'] = 9
        changed['context']['relative_path'] = changed['context']['relative_path'].replace('0002.json', '0009.json')
        raw.append(changed)
    with pytest.raises(adapter.JsonSafetyError): adapt(raw, forms)


class Fixture(BaseFixture):
    def __init__(self, browser, monkeypatch, *, defect=None, literal_string=False, page_size=10):
        self.reference_raw = {URLS[kind]: corpus.wire({'IsSuccessful': True, 'Payload': catalog(kind)})
                              for kind in KINDS}
        values = [corpus.Number('1234.56'), None, corpus.Number('-0'), corpus.Number('-0.25'),
                  corpus.Number('-1234.5'), '1234.50' if literal_string else corpus.Number('1234.56'),
                  *([corpus.Number('12')] * 4)]
        self.rows = [row(TransactionValue=value) for value in values]
        self.rows += [deepcopy(self.rows[0]), row(Country=None, RelationshipCode=None,
            TypeOfTransaction=None, PricingMethod=None, TransactionValue=None)]
        self.page_size = page_size
        if page_size == 50:
            self.rows = [row(Name=f'SYNTHETIC {i}') for i in range(31)]
        for source_row in self.rows:
            source_row['Index'] = 0
        super().__init__(browser, monkeypatch, defect=defect)
        self.raw = corpus.wire(envelope()).encode()
        pin_override(monkeypatch, dict(self.pins))
        monkeypatch.setattr(adapter, 'load_build_pins', lambda: dict(self.pins))
        monkeypatch.setattr(coretax_build_pins, 'load_build_pins', lambda: dict(self.pins))

    def route(self, route):
        req = route.request
        if req.url in self.reference_raw:
            self.requests.append((req.url, req.method))
            assert req.method == 'GET' and req.post_data is None
            if self.defect == 'failed-pricing' and req.url == URLS['PRICING_METHOD']:
                return route.fulfill(status=500, content_type='application/json', body='{}')
            if self.defect == 'failed-envelope' and req.url == URLS['PRICING_METHOD']:
                return route.fulfill(content_type='application/json', body='{"IsSuccessful":false,"Payload":null}')
            if self.defect == 'country-html' and req.url == URLS['COUNTRY_CODE']:
                return route.fulfill(content_type='text/html', body='<p>Synthetic non-catalog response</p>')
            if self.defect == 'failed-transaction' and req.url == URLS['TRANSACTION_TYPE']:
                return route.fulfill(status=500, content_type='application/json', body='{}')
            if self.defect == 'oversize-pricing' and req.url == URLS['PRICING_METHOD']:
                return route.fulfill(content_type='application/json', body=json.dumps({'padding': 'x' * 2000}))
            return route.fulfill(content_type='application/json', body=self.reference_raw[req.url])
        if req.url == GRID:
            self.requests.append((req.url, req.method))
            query = req.post_data_json
            assert query == {**request(query['First']), 'Rows': self.page_size}
            assert query['First'] in range(0, len(self.rows), self.page_size)
            first = query['First']
            return route.fulfill(content_type='application/json', body=corpus.wire({
                'IsSuccessful': True, 'Payload': {'Data': self.rows[first:first + self.page_size],
                    'TotalRecords': len(self.rows), 'Index': None}}))
        return super().route(route)

    def detail(self):
        headers = ''.join('<th>' + html.escape(v) + '</th>' for v in l10a_slice.L10A_HEADERS)
        body = '<tr>' + '<td>SYNTHETIC DOM BAIT<input value="SECRET BAIT"></td>' * 9 + '</tr>'
        form = ('<rshshr-citr-l10a-form><form><p-panel><label aria-label="Tax Year">Tahun Pajak</label>'
            '<input type="text" formcontrolname="PeriodYear" disabled>'
            '<label aria-label="TIN">Nomor Identitas WP</label>'
            '<input type="text" formcontrolname="CollectorTin" disabled></p-panel></form><'
            + OWNER + '><ui-grid><p-table><table><thead><tr>')
        form += headers + '</tr></thead><tbody>' + body * 10 + '</tbody></table>'
        form += ('<div class="p-paginator"><button class="p-paginator-prev" disabled onclick="moveA(0)">Previous</button>'
            '<span class="p-paginator-current">1 of 2</span><button class="p-paginator-next" onclick="moveA(10)">Next</button>'
            '</div></p-table></ui-grid></' + OWNER + '></rshshr-citr-l10a-form>')
        if self.page_size == 50:
            form = form.replace('1 of 2', '1 of 1').replace(
                'class="p-paginator-next" onclick=', 'class="p-paginator-next" disabled onclick=')
        if self.defect == 'header': form = form.replace('NPWP/TIN', 'SYNTHETIC WRONG HEADER')
        if self.defect == 'header-control': form = form.replace('formcontrolname="CollectorTin"', 'formcontrolname="SYNTHETIC"')
        if self.defect == 'owner': form = form.replace('<ui-grid>', '<synthetic-foreign-grid>').replace('</ui-grid>', '</synthetic-foreign-grid>')
        tabs = ''.join('<li><a role="tab" aria-controls="panel-' + str(i) + '" href="#" onclick="show('
            + str(i) + ');return false">' + name + '</a></li>' for i, name in enumerate(('Induk', 'L10-A')))
        return ('<rshshr-corporate-income-tax-return><div class="main-content"><div class="p-tabview">'
            '<ul class="p-tabview-nav">' + tabs + '</ul><div class="p-tabview-panels">'
            '<div class="p-tabview-panel" id="panel-0"><rshshr-citr-main-form>SYNTHETIC STRUCTURE</rshshr-citr-main-form></div>'
            '<div class="p-tabview-panel" id="panel-1" style="display:none">' + form
            + '</div></div></div></div></rshshr-corporate-income-tax-return>')

    def document(self):
        base = super().document().replace('</head>', '<style>rshshr-citr-l10a-form,' + OWNER
            + ',ui-grid{display:block}</style></head>')
        base = base.replace('!e.target.closest("a[role=tab]"))window.forbiddenClicks++;',
            '!e.target.closest("a[role=tab]")&&!e.target.closest(".p-paginator button"))window.forbiddenClicks++;')
        omitted = {'cached-pricing': ('PRICING_METHOD',),
                   'cached-two': ('TRANSACTION_TYPE', 'PRICING_METHOD'),
                   'failed-pricing': ('TRANSACTION_TYPE', 'PRICING_METHOD'),
                   'failed-envelope': ('PRICING_METHOD',),
                   'country-html': ('PRICING_METHOD',),
                   'failed-transaction': ('TRANSACTION_TYPE',),
                   'owner-replaced': ('PRICING_METHOD',),
                   'oversize-pricing': ('PRICING_METHOD',),
                   'late-duplicate': ('PRICING_METHOD',),
                   'catalog-stop': ('PRICING_METHOD',),
                   'catalog': ('COUNTRY_CODE',)}.get(self.defect, ())
        refs = [url for url in self.reference_raw if url not in {URLS[kind] for kind in omitted}]
        script = ('<script>let startedA=false;const oldShowA=window.show;window.show=function(i){oldShowA(i);'
            'if(i===1&&!startedA){startedA=true;moveA(0);' + json.dumps(refs)
            + '.forEach(url=>fetch(url).then(r=>r.json()));}};function moveA(first){const q='
            + json.dumps({**request(), 'Rows': self.page_size}) + ';q.First=first;return fetch(' + json.dumps(GRID)
            + ',{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(q)})'
            '.then(r=>r.json()).then(()=>{const g=document.querySelector("' + OWNER + '");'
            'g.querySelector(".p-paginator-current").textContent=first===0?"1 of 2":"2 of 2";'
            'g.querySelector(".p-paginator-prev").disabled=first===0;g.querySelector(".p-paginator-next").disabled=first!==0;});}</script>')
        if self.page_size == 50:
            script = script.replace('first===0?"1 of 2":"2 of 2"', '"1 of 1"').replace(
                'disabled=first!==0;', 'disabled=true;')
        if self.defect == 'catalog-stop':
            script += ('<script>window.l10aCatalogPending=false;window.l10aCatalogAborted=false;'
                'const l10aFetch=window.fetch;window.fetch=(url,options)=>url==='
                + json.dumps(URLS['PRICING_METHOD']) + '&&options?.signal?new Promise((resolve,reject)=>{'
                'window.l10aCatalogPending=true;options.signal.addEventListener("abort",()=>{'
                'window.l10aCatalogAborted=true;reject(Error("synthetic"));},{once:true});'
                '}):l10aFetch(url,options);</script>')
        return base.replace('</body>', script + '</body>')


@pytest.mark.parametrize('literal_string', [False, True])
def test_real_populated_observer_capture_held_replay_and_reopened_workbook(browser, tmp_path, monkeypatch, literal_string):
    fixture = Fixture(browser, monkeypatch, literal_string=literal_string)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture, approved_digest=fixture.pins[ASSET])
            assert forms is not None
            binding = next(f for f in forms if f['name'] == 'L10-A')
            assert binding['projection']['kind'] == 'corporate-l10a-populated-v1'
            saved = capture.drain()
            assert saved['complete'] and saved['corporate_reference_providers']['builds'] == fixture.pins
            raw = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(raw, fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            fixture.record['detail_url'] = FRAME
            replay = adapter.adapt_corporate_detail(checkpoint_bodies(tmp_path, saved, fixture.record, corpus.SCOPE),
                                                   fixture.record, corpus.SCOPE, forms)
            assert replay['sections'] == result['sections'] and replay['provenance'] == result['provenance']
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            proof = next(p for p in result['provenance']['projections'] if p['form'] == 'L10-A')
            duplicate = [e for e in proof['values'] if e['path'] == ['Data', 0, 'Name']]
            assert len(duplicate) == 2 and len({e['response_sequence'] for e in duplicate}) == 2
        fixture.record.update(capture_complete=True, sections=result['sections'])
        run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'inventory_complete': True,
               'complete': True, 'errors': [], 'records': [fixture.record]}
        coretax.save_output(run, tmp_path / 'export')
        coretax.verify_outputs(run, tmp_path / 'export')
        name, = [n for n in run['output_files'] if n != 'resume.xlsx']
        book = load_workbook(tmp_path / 'export' / name)
        try:
            sheet = book['L10-A']
            assert sheet.max_row == 16
            assert sheet['A5'].value == sheet['A15'].value == 'SYNTHETIC RELATED PARTY'
            assert sheet['B5'].value == '0000000000000002'
            assert [sheet.cell(5, c).value for c in (3, 4, 6, 8)] == [
                'A SYNTHETIC COUNTRY_CODE', None, 'A SYNTHETIC TRANSACTION_TYPE',
                'A SYNTHETIC PRICING_METHOD']
            assert sheet['G5'].value == 1235 and sheet['G6'].value is None
            assert sheet['G7'].value == sheet['G8'].value == 0 and sheet['G9'].value == -1235
            assert sheet['G10'].value == ('1234.50' if literal_string else 1235)
            assert 'Rp' in sheet['G5'].number_format and '0.00' not in sheet['G5'].number_format
            assert all(sheet.cell(16, c).value is None for c in (3, 4, 6, 7, 8))
            assert sheet['A1'].value == 'Tahun Pajak' and sheet['I1'].value == '2025'
            assert sheet['A2'].value == 'Nomor Identitas WP' and sheet['I2'].data_type == 's'
        finally:
            book.close()
        mapping = next(r for r in run['template_mapping'] if r['form'] == 'L10-A')
        assert mapping['complete'] is (not literal_string)
        assert mapping['unmapped_fields'] == 0 and mapping['mapped_native_header_fields'] == 2
        assert 'derived_reason' not in mapping
        assert mapping['unmapped_tables'] == mapping['unmapped_rows'] == (1 if literal_string else 0)
        resume = load_workbook(tmp_path / 'export' / 'resume.xlsx')
        try:
            assert not any('L10-A diproyeksikan sebagian' in str(cell.value)
                       for values in resume['Audit'] for cell in values)
        finally:
            resume.close()
        assert fixture.unexpected == []
        assert fixture.requests.count((GRID, 'POST')) == 2
        assert all(fixture.requests.count((url, 'GET')) == 1 for url in URLS.values())
    finally:
        fixture.close()


@pytest.mark.parametrize(('defect', 'acquired'), [
    ('cached-pricing', ('PRICING_METHOD',)),
    ('cached-two', ('TRANSACTION_TYPE', 'PRICING_METHOD')),
    ('failed-pricing', ()),
    ('failed-envelope', ()),
    ('country-html', ()),
    ('failed-transaction', ()),
    ('owner-replaced', ()),
    ('oversize-pricing', ()),
    ('late-duplicate', ()),
])
def test_owned_l10a_catalog_acquisition_and_replay(browser, tmp_path, monkeypatch, defect, acquired):
    if defect == 'owner-replaced':
        acquire = DetailJsonCapture.acquire_l10a_catalogs

        def replace_owner(capture, form, **kwargs):
            form.evaluate('form => form.replaceWith(form.cloneNode(true))')
            return acquire(capture, form, **kwargs)

        monkeypatch.setattr(DetailJsonCapture, 'acquire_l10a_catalogs', replace_owner)
    if defect == 'oversize-pricing':
        monkeypatch.setattr('coretax_json_capture.L10A_CATALOG_MAX_BYTES', 1000)
    fixture = Fixture(browser, monkeypatch, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture, approved_digest=fixture.pins[ASSET])
            assert forms is not None
            binding = next(f for f in forms if f['name'] == 'L10-A')
            if defect == 'late-duplicate':
                page.evaluate('url => fetch(url).then(response => response.json())', URLS['PRICING_METHOD'])
            if defect == 'failed-transaction':
                # L10-C calls this helper for the same singleton later in the attempt.
                observer._reacquire_reference_observations(page, capture, [URLS['TRANSACTION_TYPE']], None)
            saved = capture.drain()
            if defect == 'oversize-pricing':
                assert all(item['url'] != URLS['PRICING_METHOD'] for item in saved['responses'])
            providers = saved['corporate_reference_providers']
            claim = providers.get('l10a_acquisition', {})
            receipt = claim.get('responses', {})
            assert set(receipt) == {URLS[kind] for kind in acquired}
            if receipt:
                country, = [x for x in saved['responses'] if x['url'] == URLS['COUNTRY_CODE']]
                assert country['sequence'] == claim['country_sequence'] < min(receipt.values())
            for url, sequence in receipt.items():
                descriptor, = [item for item in saved['responses'] if item['url'] == url]
                assert descriptor['sequence'] == sequence and descriptor['status'] == 200
            held = checkpoint_bodies(tmp_path, saved, fixture.record, corpus.SCOPE)
            result = adapter.adapt_corporate_detail(held, fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] == bool(acquired), result['reason']
            if acquired:
                assert binding['projection']['kind'] == 'corporate-l10a-reacquired-v1'
                proof = next(p for p in result['provenance']['projections'] if p['form'] == 'L10-A')
                assert proof['kind'] == 'corporate-l10a-reacquired-v1'
                assert _table_contract_complete(result, forms)
                assert {x['response_sequence'] for x in proof['values']} >= set(receipt.values())
                assert result == adapter.adapt_corporate_detail(capture.iter_bodies(), fixture.record, corpus.SCOPE, forms)
                passive = deepcopy(forms)
                next(f for f in passive if f['name'] == 'L10-A')['projection']['kind'] = 'corporate-l10a-populated-v1'
                downgraded = adapter.adapt_corporate_detail(held, fixture.record, corpus.SCOPE, passive)
                assert not downgraded['eligible']
                rebound = deepcopy(held)
                other_seq = max(x['context']['sequence'] for x in rebound if x['context']['url'] == GRID)
                assert other_seq > claim['country_sequence']
                for packet in rebound:
                    packet['context']['corporate_reference_providers']['l10a_acquisition']['responses'][
                        URLS[acquired[-1]]] = other_seq
                with pytest.raises(adapter.JsonSafetyError, match='L10-A acquired response'):
                    adapter.adapt_corporate_detail(rebound, fixture.record, corpus.SCOPE, forms)
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
        assert fixture.unexpected == []
        expected_pricing = {'country-html': 0, 'owner-replaced': 0, 'late-duplicate': 2}.get(defect, 1)
        assert fixture.requests.count((URLS['PRICING_METHOD'], 'GET')) == expected_pricing
        assert all(fixture.requests.count((URLS[kind], 'GET')) == 1 for kind in ('COUNTRY_CODE', 'TRANSACTION_TYPE'))
        if acquired:
            path = tmp_path / saved['manifest']
            changed = json.loads(path.read_bytes())
            changed['corporate_reference_providers']['l10a_acquisition']['responses'][URLS[acquired[-1]]] = other_seq
            altered = json.dumps(changed).encode('utf8')
            path.write_bytes(altered)
            rebound_capture = {**changed, 'manifest': saved['manifest'], 'manifest_sha256': sha256(altered).hexdigest()}
            with pytest.raises(adapter.JsonSafetyError, match='L10-A acquired response'):
                checkpoint_bodies(tmp_path, rebound_capture, fixture.record, corpus.SCOPE)
            duplicate = {**saved, 'responses': deepcopy(saved['responses'])}
            next(item for item in duplicate['responses'] if item['url'] == GRID)['sequence'] = claim['country_sequence']
            altered = json.dumps({k: v for k, v in duplicate.items()
                                 if k not in ('manifest', 'manifest_sha256')}).encode('utf8')
            path.write_bytes(altered)
            duplicate['manifest_sha256'] = sha256(altered).hexdigest()
            with pytest.raises(adapter.JsonSafetyError, match='L10-A acquired response'):
                checkpoint_bodies(tmp_path, duplicate, fixture.record, corpus.SCOPE)
    finally:
        fixture.close()


@pytest.mark.parametrize('defect', ['catalog', 'header', 'header-control', 'owner', 'vendor-pin'])
def test_real_missing_dependency_never_offers_populated_permission(browser, tmp_path, monkeypatch, defect):
    fixture = Fixture(browser, monkeypatch, defect=defect)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture, approved_digest=fixture.pins[ASSET])
            saved = capture.drain()
            if forms is not None:
                binding = next(f for f in forms if f['name'] == 'L10-A')
                assert binding.get('projection', {}).get('kind') != 'corporate-l10a-populated-v1'
                result = adapter.adapt_corporate_detail(capture.iter_bodies(), fixture.record, corpus.SCOPE, forms)
                assert not result['eligible']
            assert saved['complete']
            assert fixture.unexpected == []
            if defect == 'catalog':
                assert (URLS['COUNTRY_CODE'], 'GET') not in fixture.requests
    finally:
        fixture.close()


@pytest.mark.parametrize('missing_populated_predicates', [False, True])
def test_empty_original_grid_remains_valid_when_stronger_catalogs_are_available(missing_populated_predicates):
    value = envelope()
    if missing_populated_predicates:
        value['Payload'].pop('IsTransactionWithRelated')
        value['Payload'].pop('PreviousFormData')
        form = json.loads(value['Payload']['CurrentFormData'])
        form['MainFormData'].pop('IsTransactionWithRelated')
        value['Payload']['CurrentFormData'] = corpus.wire(form)
    result = adapt(packets(rows=[], value=value))
    assert result['eligible'], result['reason']
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    assert section['tables'][0]['rows'] == []
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L10-A')
    assert report['kind'] == 'corporate-l10a-empty-v1'
    assert report['offered_kind'] == 'corporate-l10a-populated-v1'
    assert _table_contract_complete(result, observed(marker()))


def test_submitted_predecessor_and_last_submitted_data_cannot_overwrite_original_grid_rows():
    value = envelope()
    value['Payload']['PreviousFormData'] = corpus.wire({ROOT: {'Name': 'SYNTHETIC PREVIOUS BAIT'}})
    value['Payload']['LastSubmittedFormData'] = corpus.wire({ROOT: {'Name': 'SYNTHETIC LAST BAIT'}})
    result = adapt(packets(value=value))
    assert result['eligible'], result['reason']
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    assert [r[0] for r in section['tables'][0]['rows']] == ['SYNTHETIC RELATED PARTY'] * 2


def test_populated_grid_minimum_successful_sequence_does_not_follow_iterator_order():
    raw = packets()
    repeated = deepcopy(raw[1])
    repeated['context']['sequence'] = 9
    repeated['context']['relative_path'] = repeated['context']['relative_path'].replace('0002.json', '0009.json')
    result = adapt([repeated, *reversed(raw)])
    assert result['eligible'], result['reason']
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L10-A')
    assert {e['response_sequence'] for e in report['values'] if e['path'][0] == 'Data'} == {2}


def test_one_shot_stop_from_populated_provider_is_not_demoted(browser, tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled
    fixture = Fixture(browser, monkeypatch)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            def stop(**kwargs):
                raise CaptureCancelled()
            monkeypatch.setattr(capture, 'observe_corporate_reference_providers', stop)
            with pytest.raises(CaptureCancelled):
                observer.observe_forms(page, fixture.record, corpus.SCOPE, capture, approved_digest=fixture.pins[ASSET])
    finally:
        fixture.close()


def test_l10a_stop_aborts_pending_catalog_without_sealing(browser, tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled
    fixture = Fixture(browser, monkeypatch, defect='catalog-stop')
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)

            def stop():
                if page.evaluate('window.l10aCatalogPending && !window.l10aCatalogAborted'):
                    raise CaptureCancelled()

            with pytest.raises(CaptureCancelled):
                observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                       approved_digest=fixture.pins[ASSET], check_cancel=stop)
            assert page.evaluate('window.l10aCatalogAborted') is True
            assert not list(tmp_path.rglob('manifest.json'))
    finally:
        fixture.close()


def _table_contract_complete(result, forms):
    browser_api = importlib.import_module('coretax_browser')
    return browser_api._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


def _populated_contract_case():
    raw = packets(rows=[row()] * 11)
    forms = observed_grid_packets(raw)
    result = adapt(raw, forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert _table_contract_complete(result, forms)
    return result, forms


@pytest.mark.parametrize('defect', [
    'missing-contract', 'unknown-kind', 'missing-row', 'short-column', 'changed-cell',
    'duplicate-row', 'missing-header', 'wrong-header', 'wrong-headers', 'missing-table',
    'duplicate-table', 'missing-cell-evidence', 'all-grid-sequences-changed',
    'wrong-header-sequence', 'missing-header-evidence', 'missing-reference-evidence',
    'missing-catalog-inventory', 'missing-predicate', 'changed-root', 'missing-page',
    'wrong-page-query', 'consistent-short-total', 'missing-coverage',
    'duplicate-report', 'duplicate-section', 'missing-contract-page', 'wrong-contract-version',
    'wrong-contract-sequence',
])
def test_l10a_final_contract_rejects_incomplete_populated_dto(defect):
    result, forms = _populated_contract_case()
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    table = section['tables'][0]
    reports = result['provenance']['projections']
    report = next(p for p in reports if p['form'] == 'L10-A')
    values = report['values']
    if defect == 'missing-contract':
        result['provenance'].pop('field_contracts')
    elif defect == 'unknown-kind':
        report['kind'] = 'unreviewed'
    elif defect == 'missing-row':
        table['rows'].pop()
    elif defect == 'short-column':
        table['rows'][0].pop()
    elif defect == 'changed-cell':
        table['rows'][0][0] = 'SYNTHETIC CHANGED'
    elif defect == 'duplicate-row':
        table['rows'].append(deepcopy(table['rows'][0]))
    elif defect == 'missing-header':
        section['fields'].pop()
    elif defect == 'wrong-header':
        section['fields'][0]['value'] = '2026'
    elif defect == 'wrong-headers':
        table['headers'].reverse()
    elif defect == 'missing-table':
        section['tables'].clear()
    elif defect == 'duplicate-table':
        section['tables'].append(deepcopy(table))
    elif defect == 'missing-cell-evidence':
        values.pop(0)
    elif defect == 'all-grid-sequences-changed':
        for value in values:
            if value['path'][0] in ('Data', 'TotalRecords', 'Index'):
                value['response_sequence'] = result['provenance']['primary_sequence']
    elif defect == 'wrong-header-sequence':
        values[-1]['response_sequence'] = 2
    elif defect == 'missing-header-evidence':
        values.pop()
    elif defect == 'missing-reference-evidence':
        values.remove(next(v for v in values if v.get('rule', '').startswith(
            'reviewed-corporate-catalog-active-version:') and 'row' in v.get('destination', {})))
    elif defect == 'missing-catalog-inventory':
        values.remove(next(v for v in values if 'reference' in v.get('destination', {})))
    elif defect == 'missing-predicate':
        values.remove(next(v for v in values if v.get('rule') == 'retained-original-submitted-grid-predicate'))
    elif defect == 'changed-root':
        report['source_root']['response_sequence'] = 2
    elif defect == 'missing-page':
        report['grid_requests'].pop()
    elif defect == 'wrong-page-query':
        report['grid_requests'][1]['First'] = 9
    elif defect == 'consistent-short-total':
        table['rows'].pop()
        table['source_total'] = table['body_row_count'] = 10
        grid = next(g for g in result['coverage']['grids'] if g['name'] == l10a_slice.L10A_GRID_NAME)
        grid['total'] = grid['received'] = 10
    elif defect == 'missing-coverage':
        result['coverage']['grids'].clear()
    elif defect == 'duplicate-report':
        reports.append(deepcopy(report))
    elif defect == 'duplicate-section':
        result['sections'].append(deepcopy(section))
    elif defect == 'missing-contract-page':
        result['provenance']['field_contracts']['L10-A']['pages'].pop()
    elif defect == 'wrong-contract-version':
        result['provenance']['field_contracts']['L10-A']['version'] = 2
    elif defect == 'wrong-contract-sequence':
        result['provenance']['field_contracts']['L10-A']['pages'][0]['sequence'] = 99
    assert not _table_contract_complete(result, forms)


@pytest.mark.parametrize('mode,used', [('json-first', 'dom'), ('json-only', 'none')])
@pytest.mark.parametrize('defect', ['missing-row', 'missing-header', 'missing-contract', 'wrong-sequence'])
def test_l10a_final_contract_preserves_whole_return_dispatch(monkeypatch, mode, used, defect):
    browser_api = importlib.import_module('coretax_browser')
    result, forms = _populated_contract_case()
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L10-A')
    if defect == 'missing-row':
        section['tables'][0]['rows'].pop()
    elif defect == 'missing-header':
        section['fields'].pop()
    elif defect == 'missing-contract':
        result['provenance'].pop('field_contracts')
    else:
        for entry in report['values']:
            if entry['path'][0] == 'Data':
                entry['response_sequence'] = 99
    assert browser_api._corporate_contract_complete(forms=forms, decoded=result)
    assert not adapter.has_audit_dump_tables(result['sections'], provenance=result['provenance'])

    record = selected()
    held_url = corpus.held_detail_url(record)
    page = corpus.HeldDetailPage(held_url)

    class Capture:
        def request_observations(self):
            return []

        def drain(self, **kwargs):
            return {'complete': True, 'reasons': [], 'detail_url': held_url}

        def iter_bodies(self, **kwargs):
            return iter(())

    dom_calls, events = [], []
    sentinel = {'name': 'DOM SENTINEL'}

    def dom(*args, **kwargs):
        dom_calls.append(True)
        return {'sections': [sentinel], 'capture_complete': True, 'attachments': [], 'errors': []}

    def unexpected_financial(*args, **kwargs):
        pytest.fail('Incomplete L10-A reached native publication')

    monkeypatch.setattr(browser_api, 'observe_corporate_forms', lambda *args, **kwargs: forms)
    monkeypatch.setattr(adapter, 'adapt_corporate_detail', lambda *args, **kwargs: result)
    monkeypatch.setattr(browser_api, 'capture_detail', dom)
    monkeypatch.setattr(browser_api, 'capture_financial_detail', unexpected_financial)
    monkeypatch.setattr(browser_api.diagnostics, 'record', lambda event, **kwargs: events.append((event, kwargs)))
    actual = browser_api._hybrid_detail(page, record, corpus.SCOPE, None, Capture(), 1, None,
                                        detail_source=mode)
    audit = actual['detail_source']
    assert audit['used'] == used and audit['coverage']['complete'] is True
    assert audit['projection']['complete'] is False
    assert dom_calls == ([True] if mode == 'json-first' else [])
    assert actual['sections'] == ([sentinel] if mode == 'json-first' else [])
    assert actual['capture_complete'] is (mode == 'json-first')
    assert any(event == 'detail.source' and data.get('source_reason') == 'projection_incomplete'
               for event, data in events)


def test_l10a_contract_preserves_duplicate_rows_and_original_sequence_selection():
    result, forms = _populated_contract_case()
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    table = section['tables'][0]
    assert len(table['rows']) == 11 and len({tuple(r) for r in table['rows']}) == 1
    contract = result['provenance']['field_contracts']['L10-A']
    assert [page['rows'] for page in contract['pages']] == [10, 1]
    assert [page['query']['First'] for page in contract['pages']] == [0, 10]
    assert _table_contract_complete(result, forms)


@pytest.mark.parametrize('enabled', [False, True])
def test_l10a_unknown_or_unprojected_form_contract_is_not_admitted_when_enabled(enabled):
    result, forms = _populated_contract_case()
    result['provenance']['projections'] = [p for p in result['provenance']['projections'] if p['form'] != 'L10-A']
    result['provenance']['field_contracts'].pop('L10-A')
    forms[-1]['disabled'] = not enabled
    assert _table_contract_complete(result, forms) is (not enabled)


def test_l10a_contract_preserves_nonidentical_row_order():
    raw = packets(rows=[row(Name='SYNTHETIC FIRST'), row(Name='SYNTHETIC SECOND')])
    forms = observed_grid_packets(raw)
    result = adapt(raw, forms)
    assert _table_contract_complete(result, forms)
    table = next(s for s in result['sections'] if s['name'] == 'L10-A')['tables'][0]
    table['rows'].reverse()
    assert not _table_contract_complete(result, forms)



@pytest.mark.parametrize('total,size', [(0, 50), (31, 50), (63, 50), (31, 10),
                                        (63, 100), (125, 100)])
def test_l10a_observed_page_size_original_packets_and_final_contract(total, size):
    raw = packets([row(Name=f'SYNTHETIC {i}', Index=0) for i in range(total)], page_size=size)
    forms = observed_grid_packets(raw)
    before = deepcopy(raw)
    result = adapt(list(reversed(raw)), forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert _table_contract_complete(result, forms)
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    assert [r[0] for r in section['tables'][0]['rows']] == [f'SYNTHETIC {i}' for i in range(total)]
    pages = result['provenance']['field_contracts']['L10-A']['pages']
    assert [p['query']['Rows'] for p in pages] == [size] * len(pages)
    assert [p['rows'] for p in pages] == [min(size, total-offset) for offset in range(0,max(1,total),size)]
    assert raw == before
    replay = adapt(raw, forms)
    assert replay['sections'] == result['sections']
    assert replay['provenance']['field_contracts'] == result['provenance']['field_contracts']
    assert sorted(replay['provenance']['events'], key=lambda e:e['sequence']) == sorted(
        result['provenance']['events'], key=lambda e:e['sequence'])
    forms[-1]['grids'][0]['pages'][0]['request_json']['Rows'] = 10 if size != 10 else 50
    assert not _table_contract_complete(result, forms)


@pytest.mark.parametrize('change', [{'Rows': 20}, {'Rows': 500}, {'Rows': True},
    {'Rows': 50.0}, {'SortField': 'Name'}, {'SortOrder': -1}, {'Filters': [{'field': 'Name'}]},
    {'LanguageId': 'en-US'}])
def test_l10a_page_size_does_not_authorize_other_query_changes(change):
    raw = packets([row()] * 31, page_size=50)
    raw[1]['context']['request_json'].update(change)
    result = adapt(raw, observed_grid_packets(raw))
    assert not result['eligible']


def test_l10a_mixed_page_sizes_refused_even_when_total_coverage_is_complete():
    raw = packets([row()] * 60, page_size=50)
    raw[-1]['context']['request_json']['Rows'] = 10
    result = adapt(raw, observed_grid_packets(raw))
    assert not result['eligible']


def _extra_grid_packet(source, sequence, payload, query):
    item = owned(corpus.packet({'IsSuccessful': True, 'Payload': payload}, sequence,
                               endpoint=GRID, request=query))
    item['context'].update({
        name: deepcopy(source['context'][name])
        for name in ('corporate_reference_providers', 'clock_interval')})
    return item


@pytest.mark.parametrize('reverse', [False, True])
def test_l10a_ignored_probe_packet_stays_in_events_not_projection(reverse):
    raw = packets([row(Name=f'SYNTHETIC {i}', Index=0) for i in range(25)], page_size=10)
    forms = observed_grid_packets(raw)
    probe_query = {**request(0), 'Rows': 100}
    probe = _extra_grid_packet(raw[1], 99, {
        'TotalRecords': 25, 'Data': [], 'Index': None}, probe_query)
    bodies = raw + [probe]
    result = adapt(list(reversed(bodies)) if reverse else bodies, forms)
    assert result['eligible'] and _table_contract_complete(result, forms), result['reason']
    contract = result['provenance']['field_contracts']['L10-A']
    assert [page['query']['Rows'] for page in contract['pages']] == [10, 10, 10]
    assert any(event['sequence'] == 99 and event['request_json'] == probe_query
               for event in result['provenance']['events'])
    section = next(s for s in result['sections'] if s['name'] == 'L10-A')
    assert section['tables'][0]['body_row_count'] == 25

    duplicate = _extra_grid_packet(raw[1], 100, {
        'TotalRecords': 25, 'Data': [], 'Index': None}, probe_query)
    refused = adapt(raw + [probe, duplicate], forms)
    assert not refused['eligible'] and 'unbound_corporate_source_response' in refused['reason']
    unexpected = _extra_grid_packet(raw[1], 101, {
        'TotalRecords': 25, 'Data': [], 'Index': None},
        {**request(0), 'Rows': 100, 'SortField': 'Name'})
    assert not adapt(raw + [unexpected], forms)['eligible']


@pytest.mark.parametrize('reverse', [False, True])
@pytest.mark.parametrize('unsupported_data', [False, True])
def test_l10a_ignored_probe_rejects_changed_total_in_any_order(reverse, unsupported_data):
    raw = packets([row(Name=f'SYNTHETIC {i}', Index=0) for i in range(25)], page_size=10)
    forms = observed_grid_packets(raw)
    probe_query = {**request(0), 'Rows': 100}
    probe_payload = {
        'TotalRecords': 26,
        'Data': 'SYNTHETIC UNSUPPORTED SHAPE' if unsupported_data else [],
        'Index': None}
    if unsupported_data:
        probe_payload['Extra'] = True
    probe = _extra_grid_packet(raw[1], 99, probe_payload, probe_query)
    bodies = raw + [probe]
    with pytest.raises(adapter.JsonSafetyError, match='declared counts disagree'):
        adapt(list(reversed(bodies)) if reverse else bodies, forms)


@pytest.mark.parametrize('reverse', [False, True])
def test_l10a_adopted_rows100_canonical_pages_accept_one_ignored_seed(reverse):
    raw = packets([row(Name=f'SYNTHETIC {i}', Index=0) for i in range(25)], page_size=100)
    forms = observed_grid_packets(raw)
    seed_query = {**request(0), 'Rows': 10}
    seed = _extra_grid_packet(raw[1], 99, {
        'TotalRecords': 25, 'Data': [row(Name=f'SYNTHETIC {i}', Index=0)
                                     for i in range(10)], 'Index': None}, seed_query)
    bodies = raw + [seed]
    result = adapt(list(reversed(bodies)) if reverse else bodies, forms)
    assert result['eligible'] and _table_contract_complete(result, forms), result['reason']
    contract = result['provenance']['field_contracts']['L10-A']
    assert [page['query']['Rows'] for page in contract['pages']] == [100]
    assert any(event['sequence'] == 99 and event['request_json'] == seed_query
               for event in result['provenance']['events'])
    second = _extra_grid_packet(raw[1], 100, {
        'TotalRecords': 25, 'Data': [], 'Index': None}, {**request(0), 'Rows': 50})
    assert not adapt(raw + [seed, second], forms)['eligible']


@pytest.mark.parametrize('reverse', [False, True])
def test_l10a_adopted_rows100_ignored_seed_requires_exact_prefix(reverse):
    rows = [row(Name=f'SYNTHETIC {i}', Index=0) for i in range(25)]
    raw = packets(rows, page_size=100)
    forms = observed_grid_packets(raw)
    changed = [row(Name=f'SYNTHETIC {i}', Index=0) for i in range(10)]
    changed[0] = row(Name='SYNTHETIC CHANGED PREFIX', Index=0)
    seed = _extra_grid_packet(raw[1], 99, {
        'TotalRecords': 25, 'Data': changed, 'Index': None},
        {**request(0), 'Rows': 10})
    bodies = raw + [seed]
    result = adapt(list(reversed(bodies)) if reverse else bodies, forms)
    assert not result['eligible']
    assert result['reason'] == 'unbound_corporate_source_response'
    assert not _table_contract_complete(result, forms)


@pytest.mark.parametrize('reverse', [False, True])
def test_l10a_adopted_rows100_ignored_seed_must_be_full(reverse):
    rows = [row(Name=f'SYNTHETIC {i}', Index=0) for i in range(25)]
    raw = packets(rows, page_size=100)
    forms = observed_grid_packets(raw)
    seed = _extra_grid_packet(raw[1], 99, {
        'TotalRecords': 25, 'Data': [row(Name=f'SYNTHETIC {i}', Index=0)
                                     for i in range(9)], 'Index': None},
        {**request(0), 'Rows': 10})
    bodies = raw + [seed]
    result = adapt(list(reversed(bodies)) if reverse else bodies, forms)
    assert not result['eligible']
    assert result['reason'] == 'unbound_corporate_source_response'
    assert not _table_contract_complete(result, forms)


def test_l10a_adopted_rows100_rejects_lone_short_seed_at_total():
    rows = [row(Name=f'SYNTHETIC {i}', Index=0) for i in range(25)]
    raw = packets(rows, page_size=100)
    forms = observed_grid_packets(raw)
    seed = _extra_grid_packet(raw[1], 99, {
        'TotalRecords': 25, 'Data': rows, 'Index': None},
        {**request(0), 'Rows': 50})
    result = adapt(raw + [seed], forms)
    assert not result['eligible']
    assert result['reason'] == 'unbound_corporate_source_response'
    assert not _table_contract_complete(result, forms)


@pytest.mark.parametrize(('total', 'page_size'), [(25, 50), (10, 10)])
def test_l10a_rejects_unsolicited_probe_for_single_page_seed(total, page_size):
    rows = [row(Name=f'SYNTHETIC {i}', Index=0) for i in range(total)]
    raw = packets(rows, page_size=page_size)
    forms = observed_grid_packets(raw)
    probe = _extra_grid_packet(raw[1], 99, {
        'TotalRecords': total, 'Data': rows, 'Index': None},
        {**request(0), 'Rows': 100})
    result = adapt(raw + [probe], forms)
    assert not result['eligible']
    assert result['reason'] == 'unbound_corporate_source_response'
    assert not _table_contract_complete(result, forms)



def test_observed_50_row_browser_custody_replay_and_workbook(browser, tmp_path, monkeypatch):
    fixture = Fixture(browser, monkeypatch, page_size=50)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            forms = observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                                           approved_digest=fixture.pins[ASSET])
            assert forms is not None
            binding = next(f for f in forms if f['name'] == 'L10-A')
            assert binding['grids'][0]['pages'] == [
                {'offset': 0, 'request_json': {**request(), 'Rows': 50}}]
            manifest = capture.drain()
            assert manifest['complete']
            original = list(capture.iter_bodies())
            result = adapter.adapt_corporate_detail(original, fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and _table_contract_complete(result, forms), result['reason']
            fixture.record['detail_url'] = FRAME
            held = checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE)
            assert held == original
            replay = adapter.adapt_corporate_detail(held, fixture.record, corpus.SCOPE, forms)
            assert replay == result and _table_contract_complete(replay, forms)
            assert page.evaluate('window.businessReads') == page.evaluate('window.forbiddenClicks') == 0
            assert fixture.requests.count((GRID, 'POST')) == 1
        fixture.record.update(capture_complete=True, sections=result['sections'])
        run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'inventory_complete': True,
               'complete': True, 'errors': [], 'records': [fixture.record]}
        coretax.save_output(run, tmp_path / 'export')
        coretax.verify_outputs(run, tmp_path / 'export')
        name, = [n for n in run['output_files'] if n != 'resume.xlsx']
        book = load_workbook(tmp_path / 'export' / name)
        try:
            sheet = book['L10-A']
            assert [sheet.cell(i, 1).value for i in range(5, 36)] == [f'SYNTHETIC {i}' for i in range(31)]
        finally:
            book.close()
        event = next(e for e in result['provenance']['events'] if e['url'] == GRID)
        event['request_json']['Rows'] = 10
        assert not _table_contract_complete(result, forms)
        assert fixture.unexpected == []
    finally:
        fixture.close()
