"""Opt-in native L3-B acquisition and unchanged original-packet custody."""
import json

import pytest

import coretax
import coretax_browser as driver
import coretax_corporate
import coretax_corporate_projection_l3 as l3_slice
import coretax_l3b_native as pilot
from coretax_json import JsonSafetyError, _UnsupportedMetadata, adapt_corporate_detail
from coretax_json_capture import DetailJsonCapture, _l3b_guard_check, checkpoint_bodies
from l3_observer_fixture import Fixture, ASSET
from test_corporate_l3_native import DETAIL, GRID, request
from test_corporate_l3_projection import LABELS, inputs
from test_corporate_l3_observer import open_selected
from test_json_hybrid_native import browser as browser
import support_json_corpus as corpus


def wire(payload):
    return json.dumps({'IsSuccessful': True, 'Payload': payload}).encode()


def fixture_rows(total):
    row = inputs()[1][0]['data'][0]
    return [{**row, 'RecordId': f'synthetic-{i}', 'Name': f' SYNTHETIC\tNAME {i} ',
             'TaxType': 'ARTICLE23', 'WithholdingSlipsNumber': f'SLIP-{i}'}
            for i in range(total)]


@pytest.mark.parametrize('total,cap,expected', [(0, 1, 1), (12, 2, 2), (4654, 1000, 466),
                                               (4654, 465, None), (5001, 1000, None)])
def test_plan_derives_only_first_and_preserves_historical_v1(total, cap, expected):
    seed = request(0)
    plan = pilot.native_l3b_plan(seed, total, seed['ReturnSheetRecordId'], '2025', cap)
    if expected is None:
        assert plan is None
    else:
        assert len(plan) == expected
        assert plan == [{**seed, 'First': 10 * i} for i in range(expected)]
    assert seed == request(0)


@pytest.mark.parametrize('change', [{'First': 10}, {'Rows': 500}, {'SortOrder': -1},
    {'Filters': [{'field': 'Name'}]}, {'LanguageId': 'en-US'}, {'PeriodYear': '2024'},
    {'ReturnSheetRecordId': 'wrong'}, {'Extra': True}])
def test_unobserved_or_changed_query_never_plans_dispatch(change):
    seed = request(0)
    assert pilot.native_l3b_plan({**seed, **change}, 12, seed['ReturnSheetRecordId'], '2025', 20) is None


def test_native_probe_policy_prefers_100_then_50():
    assert pilot._NATIVE_PREFERRED_PAGE_SIZE == 100
    assert pilot._NATIVE_FALLBACK_PROBE_SIZES == (50,)
    assert pilot._NATIVE_PROBE_SIZES == (100, 50)


@pytest.mark.parametrize('defect', ['duplicate', 'missing', 'changed_total', 'order', 'unknown_label'])
def test_page_admission_refuses_corrupt_or_ambiguous_records(defect):
    raw = fixture_rows(12)
    if defect == 'duplicate':
        raw[10]['RecordId'] = raw[0]['RecordId']
    elif defect == 'missing':
        raw.pop()
    elif defect == 'order':
        raw[10]['WithholdingSlipsDate'] = '2025-11-30'
    elif defect == 'unknown_label':
        raw[10]['TaxType'] = 'UNREVIEWED'
    labels = LABELS['TAX_TYPE_BY_OTHER_PARTIES']
    _, keys, date = pilot.native_l3b_rows(wire({'Data': raw[:10], 'TotalRecords': 12}),
                                          request(0), 12, labels, set(), None)
    original = keys.copy()
    with pytest.raises(_UnsupportedMetadata):
        pilot.native_l3b_rows(wire({'Data': raw[10:], 'TotalRecords': 13 if defect == 'changed_total' else 12}),
                             request(10), 12, labels, keys, date)
    assert keys == original


class ApiFixture(Fixture):
    def __init__(self, browser, monkeypatch, mode, *, total=12, initial_size=10, initial_offset=0):
        self.api_mode = mode
        self.direct = []
        self.total, self.initial_size, self.initial_offset = total, initial_size, initial_offset
        super().__init__(browser, monkeypatch, initial_grid_offset=initial_offset)
        self.source_rows = fixture_rows(total)
        self.grid_raw = {offset: wire({'Data': self.source_rows[offset:offset+10], 'TotalRecords': total})
                         for offset in range(0, total, 10)}
        self.initial_raw = wire({'Data': self.source_rows[initial_offset:initial_offset+initial_size],
                                 'TotalRecords': total, 'Index': None})

    def _maybe_fulfill_large_page(self, route, query):
        """Fulfill a Rows>10 direct/probe page; False lets the size-10 path handle it."""
        if query['Rows'] <= 10:
            return False
        if (self.api_mode in ('probe_100_bad', 'retain_offset_probe_100_bad')
                and query['Rows'] == 100 and query['First'] == 0):
            # A rejected probe: same rows, but a total that cannot
            # match the verified seed's paged total.
            route.fulfill(content_type='application/json',
                body=wire({'Data': self.source_rows[:100], 'TotalRecords': 999}))
            return True
        if self.api_mode == 'probe_all_bad':
            route.fulfill(content_type='application/json',
                body=wire({'Data': self.source_rows[query['First']:query['First'] + query['Rows']],
                           'TotalRecords': 999}))
            return True
        # A verified probe may ask for a larger page; keep the first rows and total.
        rows = self.source_rows[query['First']:query['First'] + query['Rows']]
        route.fulfill(content_type='application/json',
                      body=wire({'Data': rows, 'TotalRecords': self.total}))
        return True

    def route(self, route):
        req = route.request
        if req.url == GRID and req.header_value('authorization') is not None:
            self.direct.append(req.post_data_json['First'])
            if self.api_mode == 'http':
                return route.fulfill(status=503, content_type='application/json',
                                     body=wire(None))
            if self.api_mode in ('auth', 'auth_binding'):
                route.fulfill(status=403, content_type='application/json', body=wire(None))
                if self.api_mode == 'auth_binding':
                    req.frame.page.evaluate(
                        "history.pushState({}, '', '/returnsheets/id-ID/synthetic-binding-changed')")
                return
            if self.api_mode == 'duplicate':
                rows = [self.source_rows[0], self.source_rows[11]]
                return route.fulfill(content_type='application/json',
                                     body=wire({'Data': rows, 'TotalRecords': 12}))
            query = req.post_data_json
            if self._maybe_fulfill_large_page(route, query):
                return
            # The size-10 direct path only reads the page beyond the seed.
            return route.fulfill(content_type='application/json', body=self.grid_raw[query['First']])
        if req.url == GRID and self.initial_size != 10:
            query = req.post_data_json
            self.requests.append((req.url, req.method))
            if query == {**request(self.initial_offset), 'Rows': self.initial_size}:
                return route.fulfill(content_type='application/json', body=self.initial_raw)
            assert query == request(query['First'])
            return route.fulfill(content_type='application/json', body=self.grid_raw[query['First']])
        return super().route(route)

    def prepare(self, page):
        labels = LABELS['TAX_TYPE_BY_OTHER_PARTIES']
        rows = pilot._payload(wire(self.source_rows))
        display = [pilot.project_l3_domestic_row(row, i, labels)[0] for i, row in enumerate(rows, 1)]
        for row in display:
            row[1] = pilot._project_dom_name(row[1])
            row[3] = 'ARTICLE23'
        if self.api_mode == 'seed_mismatch':
            display[0][1] = 'SYNTHETIC OTHER'
        if self.api_mode == 'footer_mismatch':
            amount = '51'
        else:
            amount = '50'
        page.evaluate("""({rows, url, request, amount, initialSize, mode}) => {
            sessionStorage.setItem('cats-angular-clientuser:synthetic',
              JSON.stringify({token_type:'Bearer',access_token:'synthetic-fixture'}));
            window.l3Turns = [];
            window.l3Queries = [];
            let size=initialSize;
            window.moveL3 = async first => {
              window.l3Turns.push(first);
              window.l3Queries.push([size,first]);
              await (await fetch(url,{method:'POST',headers:{'Content-Type':'application/json'},
                body:JSON.stringify({...request,First:first,Rows:size})})).json();
              const grid=document.querySelector('rshshr-citr-l3-grid2');
              const body=grid.querySelector('tbody');body.replaceChildren();
              for(const values of rows.slice(first,first+size)){
                const row=body.insertRow();
                for(const value of values)row.insertCell().textContent=value;
              }
              const marker=grid.querySelector('.p-paginator-current');
              marker.textContent='Showing '+(first+1)+' of '+rows.length+' entries';
              if(!grid.querySelector('.p-paginator-rpp-options')){
                const div=document.createElement('div');div.className='p-paginator-rpp-options';
                const label=document.createElement('span');label.className='p-dropdown-label';
                label.textContent=String(size);div.append(label);marker.after(div);
                if(initialSize!==10){
                  const trigger=document.createElement('button');trigger.className='p-dropdown-trigger';
                  trigger.textContent='Size';div.append(trigger);
                  trigger.onclick=()=>{
                    const list=document.createElement('ul');list.className='p-dropdown-items';
                    const option=document.createElement('li');
                    option.textContent=mode==='missing_option'?'25':'10';list.append(option);div.append(list);
                    option.onclick=()=>{
                      list.remove();size=10;
                      if(mode==='stale_seed'){label.textContent='10';return;}
                      if(mode==='wrong_seed'){size=initialSize;window.moveL3(first);return;}
                      window.moveL3(mode==='retain_offset'||mode==='retain_offset_probe_100_bad'?first:0);
                    };
                  };
                  const button=document.createElement('button');button.className='p-paginator-first';
                  button.textContent='First';button.onclick=()=>window.moveL3(0);marker.before(button);
                }
              }
              grid.querySelector('.p-dropdown-label').textContent=String(size);
              const firstButton=grid.querySelector('.p-paginator-first');
              if(firstButton)firstButton.disabled=first===0;
              grid.querySelector('.p-paginator-prev').disabled=first===0;
              grid.querySelector('.p-paginator-next').disabled=first+size>=rows.length;
              const foot=grid.querySelector('tfoot').rows;
              const values=[['TOTAL',amount,'40',''],['KREDIT PAJAK LUAR NEGERI','','1',''],
                ['JUMLAH KREDIT PAJAK','','41','']];
              for(let i=0;i<3;i++)for(let j=0;j<4;j++)foot[i].cells[j].textContent=values[i][j];
              window.l3Done=true;
            };
        }""", {'rows': display, 'url': GRID, 'request': request(0), 'amount': amount,
                   'initialSize': self.initial_size, 'mode': self.api_mode})


@pytest.mark.parametrize('mode', ['ok', 'seed_mismatch', 'footer_mismatch', 'http', 'duplicate', 'auth'])
def test_owned_api_first_captures_original_packets_without_dom_page_turn(
        browser, monkeypatch, tmp_path, mode):
    fixture = ApiFixture(browser, monkeypatch, mode)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                approved_digest=fixture.pins[ASSET])
            manifest = capture.drain()
            assert page.evaluate('window.l3Turns') == [0]
            assert fixture.unexpected == []
            if mode == 'auth':
                assert forms is None and 'authorization-rejected' in manifest['reasons']
            elif mode == 'ok':
                assert forms is not None and manifest['complete']
                # Small grids keep the observed 10-row plan: seed then one tail page.
                assert fixture.direct == [10]
                assert forms[1]['projection']['kind'] == 'corporate-l3-v1'
                packets = list(capture.iter_bodies())
                assert [p['context']['request_json']['First'] for p in packets if p['context']['url'] == GRID] == [0, 10]
                for packet in packets:
                    if packet['context']['url'] == GRID:
                        assert packet['body'] == fixture.grid_raw[packet['context']['request_json']['First']]
                result = adapt_corporate_detail(iter(packets), fixture.record, corpus.SCOPE, forms)
                assert result['eligible'] and result['coverage']['complete'], result['reason']
                fixture.record['detail_url'] = DETAIL
                replay = adapt_corporate_detail(checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE),
                                                fixture.record, corpus.SCOPE, forms)
                assert replay['sections'] == result['sections']
                section, = [s for s in result['sections'] if s['name'] == 'L3']
                assert section['tables'][1]['body_row_count'] == 12
                assert section['tables'][1]['rows'][0][1] == fixture.source_rows[0]['Name']
            else:
                assert forms is None
                # 503 is retryable: the one tail read is attempted up to three times.
                expected = {'seed_mismatch': [], 'footer_mismatch': [], 'http': [10, 10, 10]}
                assert fixture.direct == expected.get(mode, [10])
                result = adapt_corporate_detail(capture.iter_bodies(), fixture.record, corpus.SCOPE, [])
                assert not result['eligible']
    finally:
        fixture.close()


@pytest.mark.parametrize('mode', ['dom', 'json-only'])
def test_api_first_cli_requires_json_first(mode, capsys):
    with pytest.raises(SystemExit) as error:
        coretax._main(['--spt-badan-only', '--detail-source', mode, '--l3b-api-first'])
    assert error.value.code == 2
    assert '--l3b-api-first requires fresh' in capsys.readouterr().err


def test_retired_dom_pilot_flag_rejected_with_migration_notice(capsys):
    with pytest.raises(SystemExit) as error:
        coretax._main(['--pilot-l3b-direct-api'])
    assert error.value.code == 2
    message = capsys.readouterr().err
    assert '--pilot-l3b-direct-api is retired' in message
    assert '--l3b-api-first' in message
    assert 'different capture path, not an alias' in message


@pytest.mark.parametrize('mode', ['seed_mismatch', 'footer_mismatch', 'http', 'duplicate', 'auth'])
def test_api_first_failure_uses_whole_return_dom_or_stops(
        browser, monkeypatch, tmp_path, mode):
    fixture = ApiFixture(browser, monkeypatch, mode)
    calls = []
    dom_sections = [{'name': 'DOM fixture', 'tables': []}]

    def dom(page, **kwargs):
        calls.append((page, kwargs))
        return {'sections': dom_sections, 'capture_complete': True,
                'attachments': [], 'errors': []}

    monkeypatch.setattr(driver, 'capture_detail', dom)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            if mode == 'auth':
                with pytest.raises(JsonSafetyError, match='authorization'):
                    driver._hybrid_detail(page, fixture.record, corpus.SCOPE, tmp_path,
                                          capture, 100, None)
                assert not calls
            else:
                result = driver._hybrid_detail(page, fixture.record, corpus.SCOPE, tmp_path,
                                               capture, 100, None)
                assert result['sections'] is dom_sections
                assert result['detail_source']['used'] == 'dom'
                assert result['capture_complete']
                assert len(calls) == 1
                assert calls[0][0] is page and calls[0][1]['record'] is fixture.record
            assert fixture.unexpected == []
    finally:
        fixture.close()


def test_owned_api_first_cleanup_warning_preserves_result(browser, monkeypatch, tmp_path):
    from playwright.sync_api import ElementHandle
    from spt_desktop import diagnostics

    fixture = ApiFixture(browser, monkeypatch, 'ok')
    real_dispose = ElementHandle.dispose
    secret = 'SYNTHETIC PRIVATE DRIVER MESSAGE'
    attempts = []

    def dispose(handle):
        if handle.evaluate("(e) => e.tagName === 'TABLE' && !!e.closest('rshshr-citr-l3-grid2')"):
            attempts.append(True)
            real_dispose(handle)
            raise RuntimeError(secret)
        return real_dispose(handle)

    monkeypatch.setattr(ElementHandle, 'dispose', dispose)
    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                                   tmp_path, l3b_api_first=True) as capture:
                page = open_selected(fixture, capture)
                fixture.prepare(page)
                forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                    approved_digest=fixture.pins[ASSET])
                manifest = capture.drain()
                assert forms is not None and manifest['complete']
            assert log.flush()
        assert attempts == [True]
        events = [json.loads(line) for path in (tmp_path / 'log' / 'logs').glob('diag-*.jsonl')
                  for line in path.read_text(encoding='utf-8').splitlines()]
        warnings = [event for event in events
                    if event['event'] == 'corporate.l3b_native_cleanup_failed']
        assert len(warnings) == 1
        assert secret not in json.dumps(events)
    finally:
        fixture.close()


@pytest.mark.parametrize('mode,initial_offset,expected,gate', [
    ('reset', 4500, [[500,4500],[10,0]], 'page_plan'),
    ('retain_offset', 4500, [[500,4500],[10,4500],[10,0]], 'page_plan'),
    ('missing_option', 4500, [[500,4500]], 'size_option'),
    ('stale_seed', 4500, [[500,4500]], 'size_response'),
    ('wrong_seed', 4500, [[500,4500],[500,4500]], 'size_response'),
])
def test_live_pagination_initialization_shape(browser, monkeypatch, tmp_path,
                                              mode, initial_offset, expected, gate):
    from spt_desktop import diagnostics
    from test_diagnostics import records

    fixture = ApiFixture(browser, monkeypatch, mode, total=4654, initial_size=500,
                         initial_offset=initial_offset)
    if mode == 'stale_seed':
        import time
        original = DetailJsonCapture._initialize_l3b_paginator

        def short_reset(self, owner, initial, total, deadline, check_cancel, bound):
            return original(self, owner, initial, total, min(deadline, time.monotonic()+2),
                            check_cancel, bound)

        monkeypatch.setattr(DetailJsonCapture, '_initialize_l3b_paginator', short_reset)
    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                                   tmp_path, l3b_api_first=True) as capture:
                page = open_selected(fixture, capture)
                fixture.prepare(page)
                # Exercise the actual 500/4500 state reset without issuing
                # 465 synthetic RPCs in every CI variant. The full large
                # original-packet replay is independently tested below.
                forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                    approved_digest=fixture.pins[ASSET], max_pages=1)
                manifest = capture.drain()
                assert forms is None and manifest['complete']
                assert page.evaluate('window.l3Queries') == expected
                assert fixture.direct == []
                assert fixture.unexpected == []
            assert log.flush()
        events = records(tmp_path / 'log')
        acquisition, = [e for e in events if e['event'] == 'corporate.l3b_native_acquisition']
        assert acquisition['l3b_native_gate'] == gate
        states = [e for e in events if e['event'] == 'corporate.l3b_native_pagination']
        assert states[0]['page_rows'] == 500 and states[0]['l3b_native_offset'] == 4500
        if gate == 'page_plan':
            assert states[-1]['page_rows'] == 10 and states[-1]['l3b_native_offset'] == 0
    finally:
        fixture.close()


def test_reset_then_native_capture_and_replay(browser, monkeypatch, tmp_path):
    fixture = ApiFixture(browser, monkeypatch, 'reset', initial_size=500)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                approved_digest=fixture.pins[ASSET])
            manifest = capture.drain()
            assert forms is not None and manifest['complete']
            assert page.evaluate('window.l3Queries') == [[500,0],[10,0]]
            assert fixture.direct == [10]
            assert forms[1]['projection']['pagination_initialization'] == [{**request(0), 'Rows':500}]
            original = list(capture.iter_bodies())
            assert len([p for p in original if p['context']['url'] == GRID]) == 3
            result = adapt_corporate_detail(iter(original), fixture.record, corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            fixture.record['detail_url'] = DETAIL
            replay = adapt_corporate_detail(checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE),
                                            fixture.record, corpus.SCOPE, forms)
            assert replay['sections'] == result['sections']
            assert replay['provenance'] == result['provenance']
            assert fixture.unexpected == []
    finally:
        fixture.close()


def test_retain_offset_completes_rejected_100_adopted_50_replay(
        browser, monkeypatch, tmp_path):
    from spt_desktop import diagnostics
    from test_diagnostics import records

    fixture = ApiFixture(browser, monkeypatch, 'retain_offset_probe_100_bad',
                         total=4654, initial_size=500, initial_offset=4500)
    # Pacing is not under test; avoid 93 real sleeps in this full fixture.
    monkeypatch.setattr('coretax_json_capture._sleep', lambda _seconds: None)
    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                                   corpus.SCOPE, tmp_path, l3b_api_first=True) as capture:
                page = open_selected(fixture, capture)
                fixture.prepare(page)
                forms = coretax_corporate.observe_forms(
                    page, fixture.record, corpus.SCOPE, capture,
                    approved_digest=fixture.pins[ASSET])
                manifest = capture.drain()
                assert forms is not None and manifest['complete'], manifest.get('reasons')
                assert page.evaluate('window.l3Queries') == [[500,4500],[10,4500],[10,0]]
                assert fixture.direct == [0, 0] + list(range(50, 4654, 50))
                assert fixture.unexpected == []
                proof = forms[1]['projection']
                assert proof['pagination_initialization'] == [
                    {**request(0), 'Rows': 10},
                    {**request(4500), 'Rows': 500},
                    request(4500)]
                assert proof['rejected_probes'] == [{**request(0), 'Rows': 100}]
                original = list(capture.iter_bodies())
                retained = [p for p in original if p['context']['url'] == GRID
                            and p['context']['request_json']['First'] == 4500]
                assert len(retained) == 3
                assert {(p['context']['request_json']['Rows'], p['body'])
                        for p in retained} == {
                    (500, wire({'Data': fixture.source_rows[4500:5000],
                                'TotalRecords': 4654, 'Index': None})),
                    (10, wire({'Data': fixture.source_rows[4500:4510],
                               'TotalRecords': 4654})),
                    (50, wire({'Data': fixture.source_rows[4500:4550],
                               'TotalRecords': 4654})),
                }
                result = adapt_corporate_detail(iter(original), fixture.record,
                                                corpus.SCOPE, forms)
                assert result['eligible'] and result['coverage']['complete'], result['reason']
                section, = [s for s in result['sections'] if s['name'] == 'L3']
                assert section['tables'][1]['body_row_count'] == 4654
                assert section['tables'][1]['rows'][4500][6] == 'SLIP-4500'
                fixture.record['detail_url'] = DETAIL
                replay = adapt_corporate_detail(
                    checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE),
                    fixture.record, corpus.SCOPE, forms)
                assert replay['sections'] == result['sections']
                assert replay['provenance'] == result['provenance']
            assert log.flush()
        events = records(tmp_path / 'log')
        acquisition, = [e for e in events if e['event'] == 'corporate.l3b_native_acquisition']
        assert acquisition['status'] == 'COMPLETE'
        assert acquisition['l3b_native_gate'] == 'verified'
        states = [e for e in events if e['event'] == 'corporate.l3b_native_pagination']
        assert states[0]['page_rows'] == 500 and states[0]['l3b_native_offset'] == 4500
        assert states[-1]['page_rows'] == 10 and states[-1]['l3b_native_offset'] == 0
    finally:
        fixture.close()


def test_l3b_api_progress_reports_verified_pages_only(browser, monkeypatch, tmp_path, capsys):
    from spt_desktop import diagnostics
    from spt_desktop.controller import parse_event
    from spt_desktop.event_messages import annotate_message
    from spt_desktop.events import Progress
    from spt_desktop.ui_state import begin_export, reduce_export
    from test_diagnostics import records
    fixture = ApiFixture(browser, monkeypatch, 'ok')
    attachment_events = []
    progress = Progress('job-a', attachment_events.append)

    def on_attachment_progress(label, done, total, verified=None, *, mode=None):
        progress.attachment(label, done, total, verified, mode=mode)

    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                                   tmp_path, l3b_api_first=True,
                                   on_attachment_progress=on_attachment_progress) as capture:
                page = open_selected(fixture, capture)
                fixture.prepare(page)
                forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                    approved_digest=fixture.pins[ASSET])
                assert forms is not None and capture.drain()['complete']
            assert log.flush()
        progress = [e for e in records(tmp_path / 'log') if e['event'] == 'corporate.l3b_api_progress']
        assert [(e['pages'], e['total'], e['percent']) for e in progress] == [(1,2,50.0),(2,2,100.0)]
        assert [(e['attachment_done'], e['attachment_total'], e['attachment_mode'])
                for e in attachment_events] == [(1, 2, 'direct_api'), (2, 2, 'direct_api')]
        coded = [annotate_message(event, 'export') for event in attachment_events]
        assert [event['message_code'] for event in coded] == ['progress.attachment', 'progress.attachment']
        state = begin_export('job-a', '0000000000000001', '2025')
        for event in coded:
            parsed = parse_event(json.dumps(event), 'job-a')
            assert parsed is not None
            state = reduce_export(state, parsed, controller_active=True)
        assert state.attachment is not None
        assert (state.attachment.done, state.attachment.total, state.attachment.mode) == (2, 2, 'direct_api')
        output = capsys.readouterr().out
        assert 'L3-B API: 1/2 pages (50.0%)' in output
        assert 'L3-B API: 2/2 pages (100.0%)' in output
        assert 'SYNTHETIC' not in output
    finally:
        fixture.close()


def test_l3b_api_progress_is_silent_without_opt_in(browser, monkeypatch, tmp_path):
    fixture = ApiFixture(browser, monkeypatch, 'ok')
    attachment_events = []
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=False,
                               on_attachment_progress=lambda *a, **k: attachment_events.append((a, k))) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                approved_digest=fixture.pins[ASSET])
        assert attachment_events == []
    finally:
        fixture.close()


def test_l3b_api_stop_after_verified_page_keeps_partial_packets(
        browser, monkeypatch, tmp_path):
    from playwright.sync_api import ElementHandle
    from spt_desktop import diagnostics
    from test_diagnostics import records

    fixture = ApiFixture(browser, monkeypatch, 'ok', total=30)
    attachment_events = []
    real_dispose = ElementHandle.dispose
    disposed = []

    def dispose(handle):
        if handle.evaluate("(e) => e.tagName === 'TABLE' && !!e.closest('rshshr-citr-l3-grid2')"):
            disposed.append(True)
        return real_dispose(handle)

    monkeypatch.setattr(ElementHandle, 'dispose', dispose)
    verified, stopped = [], []
    real_rows = pilot.native_l3b_rows

    def rows(*args):
        result = real_rows(*args)
        verified.append(args[1]['First'])
        if len(verified) == 2:
            stopped.append(True)
        return result

    monkeypatch.setattr(pilot, 'native_l3b_rows', rows)

    def stop():
        if stopped:
            raise driver.CaptureCancelled('SYNTHETIC STOP AFTER VERIFIED PAGE')

    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with pytest.raises(driver.CaptureCancelled):
                with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                                       corpus.SCOPE, tmp_path, l3b_api_first=True,
                                       on_attachment_progress=lambda label, done, total,
                                       verified=None, *, mode=None: attachment_events.append(
                                           (label, done, total, verified, mode))) as capture:
                    page = open_selected(fixture, capture)
                    fixture.prepare(page)
                    coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE,
                        capture, approved_digest=fixture.pins[ASSET], check_cancel=stop)
            assert log.flush()
        assert verified == [0, 10]
        assert attachment_events == [('L3-B', 1, 3, None, 'direct_api')]
        assert fixture.direct == [10]
        assert disposed == [True]
        assert not list(tmp_path.rglob('manifest.json'))
        assert capture._result is None and capture._component_document is None
        descriptors = [item for item in capture._responses if item['url'] == GRID]
        assert [item['request_json']['First'] for item in descriptors] == [0, 10]
        for item in capture._responses:
            path = tmp_path / item['relative_path']
            assert path.is_file()
        for item in descriptors:
            raw = (tmp_path / item['relative_path']).read_bytes()
            assert raw == fixture.grid_raw[item['request_json']['First']]
        assert fixture.unexpected == []
        events = records(tmp_path / 'log')
        acquisition, = [e for e in events if e['event'] == 'corporate.l3b_native_acquisition']
        assert acquisition['status'] == 'PARTIAL'
        assert acquisition['l3b_native_gate'] == 'page_guard'
        assert acquisition['pages'] == 2
        progress = [e for e in events if e['event'] == 'corporate.l3b_api_progress']
        assert [(e['pages'], e['total']) for e in progress] == [(1, 3)]
    finally:
        fixture.close()


def test_l3b_api_deadline_between_pages_falls_back_whole_return(
        browser, monkeypatch, tmp_path):
    import time
    from types import SimpleNamespace
    from spt_desktop import diagnostics
    from test_diagnostics import records

    fixture = ApiFixture(browser, monkeypatch, 'ok', total=30)
    attachment_events = []
    offset = [0.0]
    monkeypatch.setattr(
        'coretax_json_capture.time',
        SimpleNamespace(monotonic=lambda: time.monotonic() + offset[0]))
    verified = []
    real_rows = pilot.native_l3b_rows

    def rows(*args):
        result = real_rows(*args)
        verified.append(args[1]['First'])
        if len(verified) == 2:
            offset[0] += 1000
        return result

    monkeypatch.setattr(pilot, 'native_l3b_rows', rows)
    calls = []
    dom_sections = [{'name': 'DOM fixture', 'tables': []}]

    def dom(page, **kwargs):
        calls.append((page, kwargs))
        return {'sections': dom_sections, 'capture_complete': True,
                'attachments': [], 'errors': []}

    monkeypatch.setattr(driver, 'capture_detail', dom)
    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                                   corpus.SCOPE, tmp_path, l3b_api_first=True,
                                   on_attachment_progress=lambda label, done, total,
                                   verified=None, *, mode=None: attachment_events.append(
                                       (label, done, total, verified, mode))) as capture:
                page = open_selected(fixture, capture)
                fixture.prepare(page)
                result = driver._hybrid_detail(page, fixture.record, corpus.SCOPE,
                                               tmp_path, capture, 100, None)
                assert result['sections'] is dom_sections
                assert result['detail_source']['used'] == 'dom'
                assert result['capture_complete']
                dom_progress = calls[0][1].get('on_l3b_dom_progress')
                assert callable(dom_progress)
                dom_progress(3)
            assert log.flush()
        assert verified == [0, 10]
        assert attachment_events == [('L3-B', 1, 3, None, 'direct_api'),
                                     ('L3-B', 0, None, None, 'fallback'),
                                     ('L3-B', 3, None, None, 'dom')]
        assert fixture.direct == [10]
        assert len(calls) == 1 and calls[0][0] is page
        assert calls[0][1]['record'] is fixture.record
        assert fixture.unexpected == []
        events = records(tmp_path / 'log')
        acquisition, = [e for e in events if e['event'] == 'corporate.l3b_native_acquisition']
        assert acquisition['status'] == 'PARTIAL'
        assert acquisition['l3b_native_gate'] == 'page_guard'
        assert acquisition['pages'] == 2
    finally:
        fixture.close()


def test_hybrid_detail_early_tab_refusal_emits_no_l3b_fallback_reset(
        browser, monkeypatch, tmp_path):
    fixture = ApiFixture(browser, monkeypatch, 'ok')
    attachment_events = []
    sentinel = {'name': 'SYNTHETIC DOM SENTINEL'}
    dom_calls = []

    def dom(*args, **kwargs):
        dom_calls.append(True)
        assert kwargs.get('on_l3b_dom_progress') is None
        return {'sections': [sentinel], 'capture_complete': True,
                'attachments': [], 'errors': []}

    def refuse_earlier_tab(ctx):
        return {'reason': 'panel_unavailable'}

    monkeypatch.setattr(coretax_corporate, '_observe_form_induk', refuse_earlier_tab)
    monkeypatch.setattr(driver, 'capture_detail', dom)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                               corpus.SCOPE, tmp_path, l3b_api_first=True,
                               on_attachment_progress=lambda label, done, total,
                               verified=None, *, mode=None: attachment_events.append(
                                   (label, done, total, verified, mode))) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            result = driver._hybrid_detail(page, fixture.record, corpus.SCOPE,
                                           tmp_path, capture, 100, None)
            assert result['sections'] == [sentinel]
            assert result['detail_source']['used'] == 'dom'
            assert result['capture_complete']
            assert capture._l3b_api_attempted is False
            assert capture._l3b_api_progress_reported is False
        assert attachment_events == []
        assert dom_calls == [True]
        assert fixture.direct == []
        assert fixture.unexpected == []
    finally:
        fixture.close()


def test_hybrid_detail_stop_during_l3b_emits_no_fallback_reset(
        browser, monkeypatch, tmp_path):
    fixture = ApiFixture(browser, monkeypatch, 'ok', total=30)
    attachment_events = []
    verified, stopped = [], []
    real_rows = pilot.native_l3b_rows
    dom_calls = []

    def rows(*args):
        result = real_rows(*args)
        verified.append(args[1]['First'])
        if len(verified) == 2:
            stopped.append(True)
        return result

    def stop():
        if stopped:
            raise driver.CaptureCancelled('SYNTHETIC STOP AFTER PROGRESS')

    def dom(*args, **kwargs):
        dom_calls.append(True)
        pytest.fail('Stop must not fall back to DOM')

    monkeypatch.setattr(pilot, 'native_l3b_rows', rows)
    monkeypatch.setattr(driver, 'capture_detail', dom)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                               corpus.SCOPE, tmp_path, l3b_api_first=True,
                               on_attachment_progress=lambda label, done, total,
                               verified=None, *, mode=None: attachment_events.append(
                                   (label, done, total, verified, mode))) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            with pytest.raises(driver.CaptureCancelled, match='SYNTHETIC STOP AFTER PROGRESS'):
                driver._hybrid_detail(page, fixture.record, corpus.SCOPE,
                                      tmp_path, capture, 100, stop)
            assert capture._l3b_api_attempted
            assert capture._l3b_api_progress_reported
        assert attachment_events == [('L3-B', 1, 3, None, 'direct_api')]
        assert dom_calls == []
        assert fixture.direct == [10]
        assert fixture.unexpected == []
    finally:
        fixture.close()


def test_hybrid_detail_strict_refusal_emits_no_fallback_reset(
        browser, monkeypatch, tmp_path):
    import time
    from types import SimpleNamespace

    fixture = ApiFixture(browser, monkeypatch, 'ok', total=30)
    attachment_events = []
    offset = [0.0]
    verified = []
    real_rows = pilot.native_l3b_rows
    dom_calls = []

    monkeypatch.setattr(
        'coretax_json_capture.time',
        SimpleNamespace(monotonic=lambda: time.monotonic() + offset[0]))

    def rows(*args):
        result = real_rows(*args)
        verified.append(args[1]['First'])
        if len(verified) == 2:
            offset[0] += 1000
        return result

    def dom(*args, **kwargs):
        dom_calls.append(True)
        pytest.fail('json-only must not fall back to DOM')

    monkeypatch.setattr(pilot, 'native_l3b_rows', rows)
    monkeypatch.setattr(driver, 'capture_detail', dom)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                               corpus.SCOPE, tmp_path, l3b_api_first=True,
                               on_attachment_progress=lambda label, done, total,
                               verified=None, *, mode=None: attachment_events.append(
                                   (label, done, total, verified, mode))) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            result = driver._hybrid_detail(page, fixture.record, corpus.SCOPE,
                                           tmp_path, capture, 100, None,
                                           detail_source='json-only')
            assert result['detail_source']['used'] == 'none'
            assert result['capture_complete'] is False
            assert capture._l3b_api_attempted
            assert capture._l3b_api_progress_reported
        assert attachment_events == [('L3-B', 1, 3, None, 'direct_api')]
        assert dom_calls == []
        assert fixture.direct == [10]
        assert fixture.unexpected == []
    finally:
        fixture.close()


def test_l3b_api_measured_eta_over_budget_abandons_native_path(browser, monkeypatch, tmp_path):
    """SCR-1: slow pages trigger an early ETA abort instead of burning the budget."""
    from time import monotonic
    from types import SimpleNamespace
    from spt_desktop import diagnostics
    from test_diagnostics import records

    fixture = ApiFixture(browser, monkeypatch, 'ok', total=80)
    real_send = driver.send_with_retry
    offset = [0.0]
    monkeypatch.setattr(
        'coretax_json_capture.time',
        SimpleNamespace(monotonic=lambda: monotonic() + offset[0]))

    def slow_send(fetch, request, **kwargs):
        offset[0] += 4.0  # Each paced read consumes 4 s of the capture budget.
        return real_send(fetch, request, **kwargs)

    monkeypatch.setattr('coretax_portal_request.send_with_retry', slow_send)
    monkeypatch.setattr(pilot, '_NATIVE_CAPTURE_SECONDS', 20.0)
    dom_sections = [{'name': 'DOM fixture', 'tables': []}]

    def dom(page, **kwargs):
        return {'sections': dom_sections, 'capture_complete': True,
                'attachments': [], 'errors': []}

    monkeypatch.setattr(driver, 'capture_detail', dom)
    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                                   corpus.SCOPE, tmp_path, l3b_api_first=True) as capture:
                page = open_selected(fixture, capture)
                fixture.prepare(page)
                result = driver._hybrid_detail(page, fixture.record, corpus.SCOPE,
                                               tmp_path, capture, 100, None)
                assert result['sections'] is dom_sections
                assert result['capture_complete']
            assert log.flush()
        # Five measured pages project an ETA past the remaining budget.
        assert fixture.direct == [10, 20, 30, 40]
        events = records(tmp_path / 'log')
        acquisition, = [e for e in events if e['event'] == 'corporate.l3b_native_acquisition']
        assert acquisition['status'] == 'PARTIAL'
        assert acquisition['l3b_native_gate'] == 'eta_exceeded'
        assert acquisition['pages'] == 5
        assert fixture.unexpected == []
    finally:
        fixture.close()


def test_l3b_api_stop_survives_owner_cleanup_failure(browser, monkeypatch, tmp_path):
    from playwright.sync_api import ElementHandle
    from spt_desktop import diagnostics
    from test_diagnostics import records

    fixture = ApiFixture(browser, monkeypatch, 'ok')
    real_dispose = ElementHandle.dispose

    def dispose(handle):
        if handle.evaluate("(e) => e.tagName === 'TABLE' && !!e.closest('rshshr-citr-l3-grid2')"):
            real_dispose(handle)
            raise RuntimeError('SYNTHETIC PRIVATE CLEANUP FAILURE')
        return real_dispose(handle)

    monkeypatch.setattr(ElementHandle, 'dispose', dispose)
    verified, stopped = [], []
    real_rows = pilot.native_l3b_rows

    def rows(*args):
        result = real_rows(*args)
        verified.append(args[1]['First'])
        if len(verified) == 2:
            stopped.append(True)
        return result

    monkeypatch.setattr(pilot, 'native_l3b_rows', rows)

    def stop():
        if stopped:
            raise driver.CaptureCancelled('SYNTHETIC STOP AFTER LAST VERIFIED PAGE')

    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with pytest.raises(driver.CaptureCancelled, match='SYNTHETIC STOP'):
                with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                                       corpus.SCOPE, tmp_path, l3b_api_first=True) as capture:
                    page = open_selected(fixture, capture)
                    fixture.prepare(page)
                    coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE,
                        capture, approved_digest=fixture.pins[ASSET], check_cancel=stop)
            assert log.flush()
        assert verified == [0, 10] and fixture.direct == [10]
        assert not list(tmp_path.rglob('manifest.json'))
        assert capture._result is None
        events = records(tmp_path / 'log')
        acquisition, = [e for e in events if e['event'] == 'corporate.l3b_native_acquisition']
        assert acquisition['status'] == 'PARTIAL'
        assert acquisition['l3b_native_gate'] == 'final_snapshot'
        assert acquisition['pages'] == 2
        warning, = [e for e in events if e['event'] == 'corporate.l3b_native_cleanup_failed']
        assert warning['level'] == 'WARNING'
        assert 'SYNTHETIC PRIVATE CLEANUP FAILURE' not in json.dumps(events)
        assert fixture.unexpected == []
    finally:
        fixture.close()


def test_l3b_api_budget_exhausted_after_guard_skips_transport_and_recheck(
        browser, monkeypatch, tmp_path):
    import time
    from types import SimpleNamespace
    from spt_desktop import diagnostics
    from test_diagnostics import records

    fixture = ApiFixture(browser, monkeypatch, 'ok', total=30)
    offset = [0.0]
    monkeypatch.setattr(
        'coretax_json_capture.time',
        SimpleNamespace(monotonic=lambda: time.monotonic() + offset[0]))
    verified, late = [], []
    exhausted = []
    real_rows = pilot.native_l3b_rows

    def rows(*args):
        result = real_rows(*args)
        verified.append(args[1]['First'])
        return result

    monkeypatch.setattr(pilot, 'native_l3b_rows', rows)
    real_guard = _l3b_guard_check

    def guard(*args, **kwargs):
        if exhausted:
            late.append(True)
        result = real_guard(*args, **kwargs)
        if result and len(verified) == 2 and not exhausted:
            exhausted.append(True)
            offset[0] += 1000
        return result

    monkeypatch.setattr('coretax_json_capture._l3b_guard_check', guard)
    try:
        with diagnostics.session(tmp_path / 'log', 'cli') as log:
            with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                                   corpus.SCOPE, tmp_path, l3b_api_first=True) as capture:
                page = open_selected(fixture, capture)
                fixture.prepare(page)
                forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE,
                    capture, approved_digest=fixture.pins[ASSET])
            assert log.flush()
        assert forms is None
        assert verified == [0, 10]
        assert fixture.direct == [10]
        assert late == []
        assert fixture.unexpected == []
        events = records(tmp_path / 'log')
        acquisition, = [e for e in events if e['event'] == 'corporate.l3b_native_acquisition']
        assert acquisition['status'] == 'PARTIAL'
        assert acquisition['l3b_native_gate'] == 'page_guard'
        assert acquisition['pages'] == 2
    finally:
        fixture.close()


def test_l3b_api_auth_rejection_keeps_refusal_when_binding_changes(
        browser, monkeypatch, tmp_path):
    fixture = ApiFixture(browser, monkeypatch, 'auth_binding', total=30)
    real_guard = _l3b_guard_check
    post_auth_guards = []

    def guard(*args, **kwargs):
        if 'authorization-rejected' in args[0]._reasons:
            post_auth_guards.append(True)
        return real_guard(*args, **kwargs)

    monkeypatch.setattr('coretax_json_capture._l3b_guard_check', guard)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                               corpus.SCOPE, tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE,
                capture, approved_digest=fixture.pins[ASSET])
            assert forms is None
            assert 'authorization-rejected' in capture._reasons
            assert post_auth_guards == []
        assert fixture.direct == [10]
        assert fixture.unexpected == []
    finally:
        fixture.close()


@pytest.mark.parametrize('mode,reads,rejected_sizes', [
    ('ok', [(0, 10), (0, 100), (100, 100)], []),
    ('probe_100_bad', [(0, 10), (0, 50), (50, 50), (100, 50)], [100]),
    ('probe_all_bad', [(0, 10)] + [(first, 10) for first in range(10, 120, 10)], [100, 50]),
])
def test_native_probe_adoption_fallback_and_replay(browser, monkeypatch, tmp_path,
                                                   mode, reads, rejected_sizes):
    """End-to-end probe promotion: an adopted 100/50 plan keeps original
    custody and replays; a failed probe falls back (100→50, 100→10) and stays
    rejected negative evidence, never a published page or dependency."""
    fixture = ApiFixture(browser, monkeypatch, mode, total=120)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE,
                               tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            forms = coretax_corporate.observe_forms(page, fixture.record, corpus.SCOPE, capture,
                approved_digest=fixture.pins[ASSET])
            manifest = capture.drain()
            assert forms is not None and manifest['complete'], manifest.get('reasons')
            assert fixture.unexpected == []
            # Every direct read in dispatch order: each rejected probe read,
            # then the adopted plan's tail pages.
            assert fixture.direct == [0] * len(rejected_sizes) + [
                first for first, _ in reads[1:]]
            proof = forms[1]['projection']
            # An adopted plan keeps the seed as the single explicit
            # dependency; a whole-return 10-row fallback publishes with no
            # dependency and the failed probes stay rejected negative
            # evidence.
            adopted_plan = any(rows != 10 for _, rows in reads)
            assert proof['pagination_initialization'] == (
                [{**request(0), 'Rows': 10}] if adopted_plan else [])
            assert proof['rejected_probes'] == [
                {**request(0), 'Rows': size} for size in rejected_sizes]
            # Original custody: one captured packet per dispatched read, each
            # byte-equal to the fixture's wire body for its query. A rejected
            # probe's unconsumed reply is drain-captured after the taken reads.
            packets = [p for p in capture.iter_bodies() if p['context']['url'] == GRID]
            assert [(p['context']['request_json']['First'],
                     p['context']['request_json']['Rows']) for p in packets] == (
                reads + [(0, size) for size in rejected_sizes])
            for packet in packets:
                query = packet['context']['request_json']
                expected_total = 999 if query['Rows'] != 10 and query['First'] == 0 and (
                    query['Rows'] in rejected_sizes) else 120
                assert packet['body'] == wire({'Data': fixture.source_rows[
                    query['First']:query['First'] + query['Rows']],
                    'TotalRecords': expected_total})
            result = adapt_corporate_detail(iter(capture.iter_bodies()), fixture.record,
                                            corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            section, = [s for s in result['sections'] if s['name'] == 'L3']
            assert section['tables'][1]['body_row_count'] == 120
            fixture.record['detail_url'] = DETAIL
            replay = adapt_corporate_detail(
                checkpoint_bodies(tmp_path, manifest, fixture.record, corpus.SCOPE),
                fixture.record, corpus.SCOPE, forms)
            assert replay['sections'] == result['sections']
            assert replay['provenance'] == result['provenance']
    finally:
        fixture.close()


def test_post_seed_legacy_packet_fails_adapter_and_checkpoint_validation(
        browser, monkeypatch, tmp_path):
    # Live shape: the persistent paginator leaves a 50-row packet at First 50,
    # then resets to the 10-row seed and adopts the 100-row probe plan. The
    # adapter and final DTO contract both require that legacy packet to
    # precede the seed; a saved binding with the reverse order is refused.
    fixture = ApiFixture(browser, monkeypatch, 'ok', total=120,
                         initial_size=50, initial_offset=50)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                               corpus.SCOPE, tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            forms = coretax_corporate.observe_forms(
                page, fixture.record, corpus.SCOPE, capture,
                approved_digest=fixture.pins[ASSET])
            manifest = capture.drain()
            assert forms is not None and manifest['complete'], manifest.get('reasons')
            proof = forms[1]['projection']
            assert len(proof['pagination_initialization']) == 2
            assert [query['Rows'] for query in proof['pagination_initialization']] == [10, 50]
            result = adapt_corporate_detail(iter(capture.iter_bodies()), fixture.record,
                                            corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            assert driver._reviewed_corporate_field_contracts_complete(
                forms=forms, decoded=result)
            contract = result['provenance']['field_contracts']['L3']
            receipts = contract['pagination_initialization']
            events = result['provenance']['events']
            by_sequence = {event['sequence']: event for event in events}
            seed_receipt, legacy_receipt = receipts
            assert legacy_receipt['sequence'] < seed_receipt['sequence']
            seed_event = by_sequence[seed_receipt['sequence']]
            legacy_event = by_sequence[legacy_receipt['sequence']]
            seed_event['sequence'], legacy_event['sequence'] = (
                legacy_receipt['sequence'], seed_receipt['sequence'])
            seed_receipt['sequence'], legacy_receipt['sequence'] = (
                seed_event['sequence'], legacy_event['sequence'])
            assert not driver._reviewed_corporate_field_contracts_complete(
                forms=forms, decoded=result)
    finally:
        fixture.close()


def test_seed_must_precede_every_adopted_page_in_saved_contract(
        browser, monkeypatch, tmp_path):
    # Saved contract replay must compare the seed with the earliest adopted
    # page, not only the offset-zero page. Keep all other bindings intact and
    # move the seed and offset-zero page after a retained tail page.
    fixture = ApiFixture(browser, monkeypatch, 'ok', total=120)
    try:
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record,
                               corpus.SCOPE, tmp_path, l3b_api_first=True) as capture:
            page = open_selected(fixture, capture)
            fixture.prepare(page)
            forms = coretax_corporate.observe_forms(
                page, fixture.record, corpus.SCOPE, capture,
                approved_digest=fixture.pins[ASSET])
            manifest = capture.drain()
            assert forms is not None and manifest['complete'], manifest.get('reasons')
            result = adapt_corporate_detail(iter(capture.iter_bodies()), fixture.record,
                                            corpus.SCOPE, forms)
            assert result['eligible'] and result['coverage']['complete'], result['reason']
            assert driver._reviewed_corporate_field_contracts_complete(
                forms=forms, decoded=result)
            contract = result['provenance']['field_contracts']['L3']
            assert len(contract['pages']) == 2
            report = next(item for item in result['provenance']['projections']
                          if item['form'] == 'L3')
            events = result['provenance']['events']
            receipt = contract['pagination_initialization'][0]
            seed_event = next(event for event in events
                              if event['sequence'] == receipt['sequence'])
            old_page_zero = contract['pages'][0]['sequence']
            page_zero_event = next(event for event in events
                                   if event['sequence'] == old_page_zero)
            latest = max([event['sequence'] for event in events]
                         + [page['sequence'] for page in contract['pages']])
            new_seed, new_page_zero = latest + 10, latest + 11
            seed_event['sequence'] = new_seed
            receipt['sequence'] = new_seed
            page_zero_event['sequence'] = new_page_zero
            contract['pages'][0]['sequence'] = new_page_zero
            count = contract['ledger'][0]['count']
            for entry in report['values'][:count]:
                if entry.get('response_sequence') == old_page_zero:
                    entry['response_sequence'] = new_page_zero
            contract['ledger'][0]['digest'] = l3_slice._l3_stream_digest(
                report['values'][:count])
            assert not driver._reviewed_corporate_field_contracts_complete(
                forms=forms, decoded=result)
    finally:
        fixture.close()
