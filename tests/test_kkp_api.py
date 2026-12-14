"""Exercise KKP creation through Coretax's working-paper API with synthetic data only."""
from collections import Counter
import json
from types import SimpleNamespace

import pytest

from support_isolated_browser import browser as browser, context as context
from support_kkp_api import (
    CASE_ID, CASE_URL, PERIODS, TAXPAYER_ID, TAXPAYER_NAME, TAXPAYER_TIN, FakeApi, case_payload, reference,
    reference_item, server_row,
)
from spt_desktop import kkp_api
from spt_desktop.kkp_api import (
    REFERENCE_TYPES, KkpApi, build_catalog, case_id_from_url, catalog_entries, dgt_code, parse_case,
    parse_reference, read_api_catalog, run_api_batch,
)
from spt_desktop.kkp_plan import KkpRefused, parse_input, preview_digest

_FRAME = ('https://coretax.intranet.pajak.go.id/case-components-working-paper/id-ID/working-paper/'
          'closing-conference/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa?componentId=cccccccc-cccc-cccc-cccc-cccccccccccc')


def _job(**changes):
    payload = {'url': CASE_URL, 'start': '2025-01', 'end': '2025-02', 'taxes': ['ppn'],
               'choices': {'ppn': {'worksheet': 'Kertas Kerja Pajak Pertambahan Nilai',
                                   'tax_objects': ['PPN untuk Penyerahan Dalam Negeri']}}}
    payload.update(changes)
    return parse_input({key: value for key, value in payload.items() if value is not None})


def _run(api, job, *, confirm=True, choices=None):
    packets, progress = [], []

    def request(packet):
        packets.append(packet)
        if packet['step'] == 'confirm':
            return {'confirm': confirm, 'digest': preview_digest(packet)}
        if packet['step'] == 'tax_objects':
            return {'options': (choices or {}).get('tax_objects', packet['options'][:1])}
        return {'option': (choices or {}).get(packet['step'], packet['options'][0])}

    run_api_batch(api, job, request, lambda: None, lambda done, total: progress.append((done, total)))
    return packets, progress


def test_dgt_code_matches_coretax_interceptor_vectors():
    # Vectors computed by the X-DGT-CODE function verified against live Coretax headers.
    assert dgt_code('{}') == 'TwIAAA=='
    assert dgt_code(json.dumps({'CaseAggregateIdentifier': CASE_ID}, separators=(',', ':'))) == 'BQsAAA=='
    assert dgt_code('{"Name":"Pajak Penghasilan Pasal 4 Ayat (2) Final \u00e9"}') == '8DYAAA=='


def test_catalog_follows_form_filters_and_normalizes_captions():
    catalog = build_catalog(parse_reference(reference(), REFERENCE_TYPES), ('pph21', 'unifikasi', 'ppn', 'dolar'))
    assert catalog['pph21'].code == 'ICT_WITR' and catalog['pph21'].currency == 'IDR'
    assert catalog['dolar'].currency == 'USD'
    assert catalog_entries(catalog) == {
        # The expired worksheet and the worksheet without objects are not offered.
        'pph21': {'Kertas Kerja Pemotongan Pajak': ['Pajak Penghasilan Pasal 21', 'Pajak Penghasilan Pasal 26']},
        'unifikasi': {'Kertas Kerja Pemotongan Pajak': ['Pajak Penghasilan Pasal 26', 'Pajak Penghasilan Pasal 23']},
        'ppn': {'Kertas Kerja Pajak Pertambahan Nilai': ['PPN untuk Penyerahan Dalam Negeri',
                                                         'PPN Impor Barang Kena Pajak'],
                'Kertas Kerja Pajak Penjualan atas Barang Mewah': [
                    'Pajak Penjualan atas Barang Mewah dari Impor Barang Kena Pajak']},
        'dolar': {'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa': [
            'Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa']},
    }


@pytest.mark.parametrize('change', ['duplicate_object', 'missing_currency', 'missing_type', 'bad_parameters'])
def test_catalog_refuses_ambiguous_or_malformed_reference_data(change):
    data = reference()
    if change == 'duplicate_object':
        data[2]['Details'].append(reference_item('WP_VAT_TOT09', 'PPN  untuk Penyerahan Dalam Negeri',
                                                 {'WorkingPaperTypeCode': 'WP_VAT', 'TaxReturnTypes': ['VAT_VATR']}))
    elif change == 'missing_currency':
        data[0]['Details'][1]['ParameterData'] = json.dumps({})
    elif change == 'missing_type':
        data.pop()
    else:
        data[1]['Details'][0]['ParameterData'] = '[not json'
    with pytest.raises(KkpRefused, match='^catalog$'):
        build_catalog(parse_reference(data, REFERENCE_TYPES), ('ppn',))


def test_settings_refresh_reads_reference_data_without_any_write():
    api = FakeApi()
    job = parse_input({'url': CASE_URL, 'start': '2025-01', 'end': '2025-02', 'taxes': ['unifikasi', 'rupiah'],
                       'catalog_refresh': True})
    assert read_api_catalog(api, job) == {
        'rupiah': {'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa': [
            'Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa']},
        'unifikasi': {'Kertas Kerja Pemotongan Pajak': ['Pajak Penghasilan Pasal 26', 'Pajak Penghasilan Pasal 23']},
    }
    assert api.calls == ['reference'] and not api.creates and not api.dispatch_attempted


def test_batch_skips_existing_row_creates_missing_row_once_and_reconciles_it(monkeypatch):
    events = []
    monkeypatch.setattr(kkp_api.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    api = FakeApi(rows=[server_row('01012025')])
    packets, progress = _run(api, _job())
    confirm, = packets
    assert [(row['period'], row['exists']) for row in confirm['rows']] == [('Januari 2025', True),
                                                                          ('Februari 2025', False)]
    assert confirm['tin_suffix'] == TAXPAYER_TIN[-4:] and confirm['process'] == 'Pemeriksaan'
    assert progress == [(1, 2), (2, 2)]
    payload, = api.creates
    assert payload['BaseData'] | {'RecordId': None} == {
        'RecordId': None, 'WorkingPaperType': 'WP_VAT', 'TaxObjectType': 'WP_VAT_TOT01', 'TaxPeriod': '02022025',
        'TaxReturnType': 'VAT_VATR', 'TaxObjectNumber': None, 'Currency': 'IDR',
        'TaxpayerAggregateIdentifier': TAXPAYER_ID, 'TaxpayerName': TAXPAYER_NAME, 'TaxpayerTin': TAXPAYER_TIN,
        'WorkingPaperStatus': 'CREATED', 'WorkingPaperData': '{}'}
    owner = payload['OwnerData']
    assert owner['BaseDataRecordId'] == payload['BaseData']['RecordId']
    assert owner | {'RecordId': None, 'BaseDataRecordId': None} == {
        'RecordId': None, 'BaseDataRecordId': None, 'Totals': {}, 'Sanctions': [], 'BusinessProcess': 'AUDIT',
        'WorkingPaperOwner': 'Audit', 'Comments': None, 'TaxAssessmentDocumentId': '',
        'WorkingPaperOwnerStatus': 'CREATED', 'CaseAggregateIdentifier': CASE_ID}
    assert payload['CaseAggregateIdentifier'] == CASE_ID
    # The existing context means the form's default context write is not needed.
    assert not api.contexts
    assert api.calls[:4] == ['case', 'reference', 'period', 'list']
    assert ('kkp.api_result', {'operation': 'kkp', 'kkp_api_owner_id': 'preserved'}) in events

    # Running the same batch again creates nothing.
    packets, _ = _run(api, _job())
    assert all(row['exists'] for row in packets[0]['rows']) and len(api.creates) == 1


def test_first_create_saves_the_default_working_paper_context_once():
    api = FakeApi(case=case_payload(client={}))
    _run(api, _job())
    assert len(api.creates) == 2 and api.contexts == [True]
    context_index = api.calls.index('context')
    assert api.calls[context_index + 1:context_index + 4] == ['case', 'list', 'create']


def test_live_choices_are_requested_from_reference_catalog():
    api = FakeApi()
    packets, _ = _run(api, _job(choices=None, end='2025-01'),
                      choices={'worksheet': 'Kertas Kerja Pajak Pertambahan Nilai',
                               'tax_objects': ['PPN untuk Penyerahan Dalam Negeri', 'PPN Impor Barang Kena Pajak']})
    assert [packet['step'] for packet in packets] == ['worksheet', 'tax_objects', 'confirm']
    assert packets[0]['options'] == ['Kertas Kerja Pajak Pertambahan Nilai',
                                     'Kertas Kerja Pajak Penjualan atas Barang Mewah']
    assert [payload['BaseData']['TaxObjectType'] for payload in api.creates] == ['WP_VAT_TOT01', 'WP_VAT_TOT02']


@pytest.mark.parametrize(('mode', 'reason', 'rows_after'), [
    ('rejected', 'create_rejected', 0),
    ('silent', 'result', 0),
    ('wrong_row', 'result', 1),
    ('uncertain_created', 'result', 1),
])
def test_create_without_exact_reconciliation_stops_without_retry(monkeypatch, mode, reason, rows_after):
    monkeypatch.setattr(kkp_api, '_RESULT_SECONDS', 0)
    api = FakeApi(create_mode=mode)
    progress = []
    with pytest.raises(KkpRefused, match=f'^{reason}$'):
        run_api_batch(api, _job(end='2025-01'), lambda packet: {'confirm': True, 'digest': preview_digest(packet)},
                      lambda: None, lambda done, total: progress.append(done))
    assert len(api.creates) == 1 and len(api.server) == rows_after
    assert progress == [] and api.dispatch_attempted


def test_server_replacing_the_owner_record_id_still_reconciles_the_exact_row(monkeypatch):
    events = []
    monkeypatch.setattr(kkp_api.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    api = FakeApi(create_mode='replaced')
    _run(api, _job(end='2025-01'))
    assert len(api.server) == 1
    assert ('kkp.api_result', {'operation': 'kkp', 'kkp_api_owner_id': 'replaced'}) in events


def test_inventory_change_after_preview_blocks_before_any_create():
    api = FakeApi()

    def drift(fake):
        if fake.calls.count('list') == 2:
            fake.server.append(server_row('03032025'))

    api.on_list = drift
    with pytest.raises(KkpRefused, match='^inventory_changed$') as refused:
        _run(api, _job())
    assert refused.value.inventory_stage == 'verification'
    assert not api.creates and not api.dispatch_attempted


@pytest.mark.parametrize(('change', 'reason'), [
    ({'MainTaxpayerIdentifier': 'cccccccc-cccc-cccc-cccc-cccccccccccc'}, 'case_taxpayer'),
    ({'MainTaxpayerTin': '0000000000000001'}, 'case_taxpayer'),
    ({'MainTaxpayerName': 'Another synthetic taxpayer'}, 'case_taxpayer'),
    ({'BusinessProcessCode': 'TAX_SUPERVISORY'}, 'case_process'),
    ({'Context': case_payload(client={'TIN': '0000000000000001'})['Context']}, 'case_taxpayer'),
])
def test_case_change_after_consent_blocks_before_any_write(change, reason):
    api = FakeApi(case=case_payload(client={}))

    def request(packet):
        api.case.update(change)
        return {'confirm': True, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match=f'^{reason}$'):
        run_api_batch(api, _job(), request, lambda: None, lambda *_: pytest.fail('verified a row'))
    assert not api.creates and not api.contexts and not api.dispatch_attempted


def test_case_change_between_rows_blocks_next_create():
    api = FakeApi()

    def change_case(fake):
        fake.case['MainTaxpayerTin'] = '0000000000000001'

    api.on_create = change_case
    with pytest.raises(KkpRefused, match='^case_taxpayer$'):
        _run(api, _job())
    assert len(api.creates) == 1 and len(api.server) == 1


def test_inventory_change_during_context_initialization_blocks_create(monkeypatch):
    api = FakeApi(case=case_payload(client={}))
    save_context = api.save_working_paper_context

    def initialize():
        save_context()
        api.server.append(server_row('01012025'))

    monkeypatch.setattr(api, 'save_working_paper_context', initialize)
    with pytest.raises(KkpRefused, match='^inventory_changed$'):
        _run(api, _job())
    assert api.contexts == [True] and not api.creates and not api.dispatch_attempted


def test_case_change_during_context_initialization_blocks_create(monkeypatch):
    api = FakeApi(case=case_payload(client={}))
    save_context = api.save_working_paper_context

    def initialize():
        save_context()
        api.case['MainTaxpayerTin'] = '0000000000000001'

    monkeypatch.setattr(api, 'save_working_paper_context', initialize)
    with pytest.raises(KkpRefused, match='^case_taxpayer$'):
        _run(api, _job())
    assert api.contexts == [True] and not api.creates


def test_context_initialization_without_visible_context_blocks_create(monkeypatch):
    api = FakeApi(case=case_payload(client={}))
    monkeypatch.setattr(api, 'save_working_paper_context', lambda: api.contexts.append(True))
    with pytest.raises(KkpRefused, match='^api_shape$'):
        _run(api, _job())
    assert api.contexts == [True] and not api.creates


def test_stop_after_the_pre_write_inventory_read_prevents_the_create():
    api = FakeApi()
    stopped = False

    def stop_on_verification_read(fake):
        nonlocal stopped
        stopped = fake.calls.count('list') == 2

    def check_cancel():
        if stopped:
            raise KkpRefused('stopped')

    api.on_list = stop_on_verification_read
    with pytest.raises(KkpRefused, match='^stopped$'):
        run_api_batch(api, _job(end='2025-01'), lambda packet: {'confirm': True, 'digest': preview_digest(packet)},
                      check_cancel, lambda *_: pytest.fail('verified a row after Stop'))
    assert not api.creates and not api.dispatch_attempted


def test_declined_consent_never_creates():
    api = FakeApi()
    with pytest.raises(KkpRefused, match='^consent$'):
        _run(api, _job(), confirm=False)
    assert not api.creates and 'list' in api.calls


@pytest.mark.parametrize(('api', 'job', 'reason'), [
    (lambda: FakeApi(case=case_payload(process='TAX_SUPERVISORY')), _job, 'case_process'),
    (lambda: FakeApi(case=case_payload(client={'TIN': json.dumps('0000000000000001')})), _job, 'case_taxpayer'),
    (lambda: FakeApi(rows=[server_row('01012025', taxpayer=('cccccccc-cccc-cccc-cccc-cccccccccccc',
                                                            '0000000000000001', 'Other'))]), _job, 'taxpayer'),
    (lambda: FakeApi(rows=[server_row('01012025'), server_row('01012025')]), _job, 'duplicate'),
    (lambda: FakeApi(rows=[server_row('01012025', process='TAX_SUPERVISORY')]), _job, 'grid_process'),
    (lambda: FakeApi(periods=[reference_item('01012025', 'Januari 2025')]), _job, 'period'),
    (lambda: FakeApi(periods=[reference_item('01012025', 'Jan 2025'), *PERIODS[1:]]), _job, 'period'),
    (FakeApi, lambda: _job(choices={'ppn': {'worksheet': 'Kertas Kerja Lama',
                                            'tax_objects': ['PPN untuk Penyerahan Dalam Negeri']}}), 'catalog_stale'),
    (FakeApi, lambda: _job(choices={'ppn': {'worksheet': 'Kertas Kerja Pajak Pertambahan Nilai',
                                            'tax_objects': ['Object disappeared']}}), 'catalog_stale'),
    (FakeApi, lambda: _job(taxes=['rupiah'], choices=None, start='2025-11', end='2026-01'), 'period'),
])
def test_unreviewed_case_or_inventory_is_refused_before_consent(api, job, reason):
    fake = api()
    with pytest.raises(KkpRefused, match=f'^{reason}$'):
        run_api_batch(fake, job(), lambda packet: pytest.fail('reached consent'), lambda: None,
                      lambda *_: pytest.fail('verified a row'))
    assert not fake.creates


def test_case_parser_rejects_malformed_taxpayer_and_context():
    with pytest.raises(KkpRefused, match='case_taxpayer'):
        parse_case({**case_payload(), 'MainTaxpayerTin': '12'})
    with pytest.raises(KkpRefused, match='api_shape'):
        parse_case({**case_payload(), 'Context': '{"Items": 1}'})
    assert parse_case({**case_payload(), 'Context': None}).has_working_paper_context is False
    assert case_id_from_url(CASE_URL) == CASE_ID
    with pytest.raises(KkpRefused, match='route'):
        case_id_from_url(CASE_URL + '/extra')


@pytest.mark.parametrize('keys', [('Client', 'Client'), ('Client', 'PORTAL_CLIENT'),
                                  ('PORTAL_CLIENT', 'PORTAL_CLIENT')])
def test_case_parser_refuses_ambiguous_client_context(keys):
    payload = case_payload()
    payload['Context'] = json.dumps({'Items': [
        {'Key': keys[0], 'Value': json.dumps({})},
        {'Key': keys[1], 'Value': json.dumps({'TIN': '0000000000000001'})},
    ]})
    with pytest.raises(KkpRefused, match='^api_shape$'):
        parse_case(payload)


def _serve(context, captured, responses):
    def route(handled):
        request = handled.request
        if request.url == _FRAME:
            handled.fulfill(content_type='text/html', body='<p>Synthetic working-paper frame</p>')
            return
        for path, body in responses.items():
            if request.url.startswith('https://coretax.intranet.pajak.go.id' + path):
                captured.append((request.method, request.url, request.headers, request.post_data))
                status, document = body
                handled.fulfill(status=status, content_type='application/json', body=json.dumps(document))
                return
        handled.abort()

    context.route('**/*', route)


def _api(page, token=None):
    page.goto(_FRAME)
    page.evaluate("""token => {
        document.cookie = 'selectedLanguage=id-ID';
        if (token) sessionStorage.setItem('cats-angular-clientuser:https://coretax.intranet.pajak.go.id/'
                                          + 'identityprovider:cats-angular-client', JSON.stringify(token));
    }""", token)
    portal = SimpleNamespace(frame=page.main_frame, page=page, guard=lambda: None)
    return KkpApi(portal, lambda: None, CASE_ID)


_TOKEN = {'token_type': 'Bearer', 'access_token': 'synthetic-access-token', 'expires_at': 4102444800}


def test_page_call_signs_body_and_never_returns_the_session_token(context):
    captured = []
    period_group = {'ReferenceDataType': 'PERIOD', 'Details': PERIODS}
    _serve(context, captured, {
        '/casecomponentsworkingpaper/api/workingpaper/getByCase': (200, {'IsSuccessful': True, 'Payload': [
            server_row('01012025')]}),
        '/referencedata/api/currentreferencedata/id-ID/PERIOD': (200, {'IsSuccessful': True,
                                                                       'Payload': [period_group]}),
    })
    page = context.new_page()
    api = _api(page, _TOKEN)
    rows = api.list_rows()
    assert sum(rows.values()) == 1 and next(iter(rows)).period == '01012025'
    method, url, headers, body = captured[0]
    assert (method, body) == ('POST', json.dumps({'CaseAggregateIdentifier': CASE_ID}, separators=(',', ':')))
    assert headers['authorization'] == 'Bearer synthetic-access-token'
    assert headers['x-dgt-code'] == 'BQsAAA==' == dgt_code(body)
    assert headers['request_from'] == _FRAME and headers['languageid'] == 'id-ID'
    # Only the requested PERIOD code leaves the page.
    assert [entry.code for entry in api.read_periods({'02022025'})] == ['02022025']
    assert 'x-dgt-code' not in captured[1][2] and captured[1][0] == 'GET'
    raw = page.main_frame.evaluate(kkp_api._CALL, {
        'origin': kkp_api.ORIGIN, 'tokenPrefix': 'cats-angular-clientuser:', 'method': 'POST',
        'path': '/casecomponentsworkingpaper/api/workingpaper/getByCase', 'body': {'CaseAggregateIdentifier': CASE_ID},
        'timeoutMs': 5000, 'maxChars': 100000, 'periodCodes': None})
    assert 'synthetic-access-token' not in json.dumps(raw)


@pytest.mark.parametrize(('token', 'status', 'document', 'reason'), [
    (None, 200, {'IsSuccessful': True, 'Payload': []}, 'api_token'),
    ({**_TOKEN, 'expires_at': 1}, 200, {'IsSuccessful': True, 'Payload': []}, 'api_token'),
    (_TOKEN, 500, {'IsSuccessful': False}, 'api_unavailable'),
    (_TOKEN, 200, {'IsSuccessful': False, 'Payload': None}, 'api_rejected'),
    (_TOKEN, 200, {'Payload': []}, 'api_unavailable'),
    (_TOKEN, 200, {'IsSuccessful': 'false'}, 'api_unavailable'),
])
def test_page_call_refuses_missing_session_and_unsuccessful_answers(context, token, status, document, reason):
    captured = []
    _serve(context, captured, {'/casecomponentsworkingpaper/api/workingpaper/getByCase': (status, document)})
    api = _api(context.new_page(), token)
    with pytest.raises(KkpRefused, match=f'^{reason}$'):
        api.list_rows()
    assert bool(captured) is (reason != 'api_token')


@pytest.mark.parametrize(('status', 'document', 'outcome'), [
    (200, {'IsSuccessful': True, 'Payload': None}, 'ok'),
    (200, {'IsSuccessful': False, 'Payload': None}, 'rejected'),
    (200, {}, 'uncertain'),
    (200, {'IsSuccessful': None}, 'uncertain'),
    (200, {'IsSuccessful': 0}, 'uncertain'),
    (200, {'IsSuccessful': 'false'}, 'uncertain'),
    (400, {'IsSuccessful': False}, 'rejected'),
    (502, {'IsSuccessful': False}, 'uncertain'),
])
def test_page_create_sends_once_and_classifies_the_answer(context, status, document, outcome):
    captured = []
    _serve(context, captured, {'/casecomponentsworkingpaper/api/workingpaper/create': (status, document)})
    api = _api(context.new_page(), _TOKEN)
    assert api.create({'CaseAggregateIdentifier': CASE_ID}) == outcome
    assert len(captured) == 1 and api.dispatch_attempted


def test_page_create_without_session_is_not_a_dispatch(context):
    captured = []
    _serve(context, captured, {'/casecomponentsworkingpaper/api/workingpaper/create': (200, {'IsSuccessful': True})})
    api = _api(context.new_page(), None)
    with pytest.raises(KkpRefused, match='^api_token$'):
        api.create({'CaseAggregateIdentifier': CASE_ID})
    assert not captured and not api.dispatch_attempted


def test_counter_inventory_is_compared_with_ids():
    first, second = server_row('01012025'), server_row('01012025')
    rows = kkp_api.parse_rows([first], CASE_ID)
    assert rows != kkp_api.parse_rows([second], CASE_ID)
    assert isinstance(rows, Counter)
    with pytest.raises(KkpRefused, match='case_binding'):
        kkp_api.parse_rows([{**first, 'OwnerData': {**first['OwnerData'], 'CaseAggregateIdentifier': 'other'}}],
                           CASE_ID)
