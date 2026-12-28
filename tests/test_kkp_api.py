"""Exercise KKP creation through Coretax's working-paper API with synthetic data only."""
from collections import Counter
from copy import deepcopy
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
    api = FakeApi(rows=[server_row('01012025'), server_row('03032025')])
    job = _job(end='2025-03')
    packets, progress = _run(api, job)
    confirm, = packets
    assert [(row['period'], row['exists']) for row in confirm['rows']] == [('Januari 2025', True),
                                                                          ('Februari 2025', False),
                                                                          ('Maret 2025', True)]
    assert confirm['tin_suffix'] == TAXPAYER_TIN[-4:] and confirm['process'] == 'Pemeriksaan'
    assert progress == [(1, 3), (2, 3), (3, 3)]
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
    assert api.calls == ['case', 'reference', 'period', 'list', 'case', 'list', 'create', 'list']
    assert ('kkp.api_result', {'operation': 'kkp', 'kkp_api_owner_id': 'preserved'}) in events

    # Running the same batch again creates nothing.
    api.calls.clear()
    packets, progress = _run(api, job)
    assert all(row['exists'] for row in packets[0]['rows']) and len(api.creates) == 1
    assert api.calls == ['case', 'reference', 'period', 'list', 'list']
    assert progress == [(3, 3)]


@pytest.mark.parametrize(('change_on_list', 'reason', 'progress', 'writes'), [
    (None, None, [1, 2, 3], ['01012025', '03032025']),
    (3, 'result', [], ['01012025']),
    (4, 'inventory_changed', [1], ['01012025']),
])
def test_batch_checks_existing_rows_on_both_sides_of_each_create(change_on_list, reason, progress, writes):
    api = FakeApi(rows=[server_row('02022025')])
    verified = []

    def drift(fake):
        if fake.calls.count('list') == change_on_list:
            fake.server[:] = [row for row in fake.server if row['BaseData']['TaxPeriod'] != '02022025']

    api.on_list = drift

    def run():
        run_api_batch(api, _job(end='2025-03'), lambda packet: {'confirm': True, 'digest': preview_digest(packet)},
                      lambda: None, lambda done, _: verified.append(done))

    if reason is None:
        run()
        assert api.calls[4:] == ['case', 'list', 'create', 'list', 'case', 'list', 'create', 'list']
    else:
        with pytest.raises(KkpRefused, match=f'^{reason}$'):
            run()
    assert verified == progress
    assert [item['BaseData']['TaxPeriod'] for item in api.creates] == writes


@pytest.mark.parametrize(('scenario', 'reason'), [
    ('unchanged', None),
    ('removed', 'inventory_changed'),
    ('session_ended', 'api_token'),
    ('stopped', 'stopped'),
])
def test_all_existing_batch_verifies_once_after_confirmation(scenario, reason):
    api = FakeApi(rows=[server_row('01012025'), server_row('02022025')])
    verified = []
    stopped = False

    def observe_list(fake):
        nonlocal stopped
        if fake.calls.count('list') != 2:
            return
        if scenario == 'removed':
            fake.server.pop()
        elif scenario == 'session_ended':
            raise KkpRefused('api_token')
        elif scenario == 'stopped':
            stopped = True

    def check_cancel():
        if stopped:
            raise KkpRefused('stopped')

    def confirm(packet):
        assert api.calls.count('list') == 1
        assert all(row['exists'] for row in packet['rows'])
        return {'confirm': True, 'digest': preview_digest(packet)}

    api.on_list = observe_list
    if reason is None:
        run_api_batch(api, _job(), confirm, check_cancel, lambda done, _: verified.append(done))
        assert verified == [2]
    else:
        with pytest.raises(KkpRefused, match=f'^{reason}$'):
            run_api_batch(api, _job(), confirm, check_cancel, lambda *_: pytest.fail('reported completion'))
    assert api.calls == ['case', 'reference', 'period', 'list', 'list']
    assert not api.creates and not api.contexts


def test_first_create_saves_the_default_working_paper_context_once():
    api = FakeApi(case=case_payload(client={}))
    _run(api, _job())
    assert len(api.creates) == 2 and api.contexts == [True]
    context_index = api.calls.index('context')
    assert api.calls[context_index + 1:context_index + 4] == ['case', 'list', 'create']


@pytest.mark.parametrize(('required', 'last_exists', 'changed_plan', 'expected_creates'), [
    (2, True, False, ['03032025']),
    (2, False, False, None),
    (1, False, False, ['02022025', '03032025']),
    (1, False, True, None),
])
def test_manual_retry_reconciles_required_rows_before_fresh_confirmation(
        required, last_exists, changed_plan, expected_creates):
    original = FakeApi(rows=[server_row('01012025')], create_mode='rejected')
    previews = []

    def confirm(packet):
        previews.append(packet)
        return {'confirm': True, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match='^create_rejected$'):
        run_api_batch(original, _job(end='2025-03'), confirm, lambda: None, lambda *_: None)
    previous, = previews
    plan_digest = '0' * 64 if changed_plan else previous['plan_digest']
    api = FakeApi(rows=original.server + ([server_row('02022025')] if last_exists else []))
    retry = _job(end='2025-03', retry={'plan_digest': plan_digest, 'required_existing': required})

    def review_again(packet):
        assert not api.creates
        assert [row['exists'] for row in packet['rows']] == [True, last_exists, False]
        return confirm(packet)

    if expected_creates is None:
        with pytest.raises(KkpRefused, match='^retry_unverified$'):
            run_api_batch(api, retry, review_again, lambda: None, lambda *_: None)
        assert not api.creates and len(previews) == 1
    else:
        run_api_batch(api, retry, review_again, lambda: None, lambda *_: None)
        assert len(previews) == 2
        assert [write['BaseData']['TaxPeriod'] for write in api.creates] == expected_creates


def test_live_choices_are_requested_from_reference_catalog():
    api = FakeApi()
    packets, _ = _run(api, _job(choices=None, end='2025-01'),
                      choices={'worksheet': 'Kertas Kerja Pajak Pertambahan Nilai',
                               'tax_objects': ['PPN untuk Penyerahan Dalam Negeri', 'PPN Impor Barang Kena Pajak']})
    assert [packet['step'] for packet in packets] == ['worksheet', 'tax_objects', 'confirm']
    assert packets[0]['options'] == ['Kertas Kerja Pajak Pertambahan Nilai',
                                     'Kertas Kerja Pajak Penjualan atas Barang Mewah']
    assert [payload['BaseData']['TaxObjectType'] for payload in api.creates] == ['WP_VAT_TOT01', 'WP_VAT_TOT02']


@pytest.mark.parametrize(('kind', 'worksheet_index', 'count'), [
    ('unifikasi', 0, 8), ('pph21', 0, 3), ('ppn', 0, 6), ('ppn', 1, 9),
])
@pytest.mark.parametrize('upfront', [True, False])
def test_all_masa_objects_resolve_to_unique_rows_with_explicit_consent(
        tmp_path, monkeypatch, kind, worksheet_index, count, upfront):
    from spt_desktop.kkp_catalog import load_catalog
    from spt_desktop.kkp_plan import TAXES

    worksheet, objects = list(load_catalog(tmp_path)[kind].items())[worksheet_index]
    assert len(objects) == count
    tax_code = {'unifikasi': 'ICT_WTR', 'pph21': 'ICT_WITR', 'ppn': 'VAT_VATR'}[kind]
    data = reference()
    # Synthetic codes with real bundled captions; no assumed production codes.
    data[1]['Details'] = [reference_item('WP_SYNTH', worksheet, {'TaxReturnTypeCodeList': [tax_code]})]
    codes = {obj: f'WP_SYNTH_TOT{i:02}' for i, obj in enumerate(objects)}
    data[2]['Details'] = [
        reference_item(code, obj, {'WorkingPaperTypeCode': 'WP_SYNTH', 'TaxReturnTypes': [tax_code]})
        for obj, code in codes.items()
    ]
    api = FakeApi()

    def read_reference():
        api.calls.append('reference')
        return parse_reference(data, REFERENCE_TYPES)

    monkeypatch.setattr(api, 'read_reference', read_reference)
    job = _job(taxes=[kind], choices={kind: {'worksheet': worksheet, 'tax_objects': objects}} if upfront else None)
    expected = [(month, obj) for month in ('Januari 2025', 'Februari 2025') for obj in objects]

    def request(packet, confirm):
        if packet['step'] == 'tax_objects':
            assert packet['tax'] == TAXES[kind] and packet['options'] == objects
            return {'options': objects}
        assert packet['step'] == 'confirm'
        assert not api.creates or all(row['exists'] for row in packet['rows'])
        assert [(row['period'], row['tax_object']) for row in packet['rows']] == expected
        assert all(row['worksheet'] == worksheet and row['tax'] == TAXES[kind] for row in packet['rows'])
        return {'confirm': confirm, 'digest': preview_digest(packet)}

    with pytest.raises(KkpRefused, match='^consent$'):
        run_api_batch(api, job, lambda packet: request(packet, False), lambda: None, lambda *_: None)
    assert not api.creates and not api.contexts and not api.dispatch_attempted

    run_api_batch(api, job, lambda packet: request(packet, True), lambda: None, lambda *_: None)
    expected_codes = [(period, codes[obj]) for period in ('01012025', '02022025') for obj in objects]
    assert [(payload['BaseData']['TaxPeriod'], payload['BaseData']['TaxObjectType'])
            for payload in api.creates] == expected_codes
    assert len(api.creates) == 2 * count and len(set(expected_codes)) == 2 * count
    # Same exact batch is now existing; no additional writes.
    run_api_batch(api, job, lambda packet: request(packet, True), lambda: None, lambda *_: None)
    assert len(api.creates) == 2 * count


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
    (FakeApi, lambda: _job(taxes=['rupiah'], start='2025-11', end='2026-01', choices={
        'rupiah': {'worksheet': 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',
                   'tax_objects': ['Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa']}}), 'period'),
])
def test_unreviewed_case_or_inventory_is_refused_before_consent(api, job, reason):
    fake = api()
    with pytest.raises(KkpRefused, match=f'^{reason}$'):
        run_api_batch(fake, job(), lambda packet: pytest.fail('reached consent'), lambda: None,
                      lambda *_: pytest.fail('verified a row'))
    assert not fake.creates


_FISCAL_CAPTION = 'Oktober 2024 - September 2025'
_FISCAL_CHOICES = {
    'rupiah': {'worksheet': 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',
               'tax_objects': ['Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa']},
    'dolar': {'worksheet': 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',
              'tax_objects': ['Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa']},
    'pph21': {'worksheet': 'Kertas Kerja Pemotongan Pajak', 'tax_objects': ['Pajak Penghasilan Pasal 21']},
    'unifikasi': {'worksheet': 'Kertas Kerja Pemotongan Pajak', 'tax_objects': ['Pajak Penghasilan Pasal 23']},
    'ppn': {'worksheet': 'Kertas Kerja Pajak Pertambahan Nilai',
            'tax_objects': ['PPN untuk Penyerahan Dalam Negeri']},
}


def _fiscal_job(taxes=None):
    taxes = list(_FISCAL_CHOICES) if taxes is None else taxes
    return _job(start='2024-10', end='2025-09', taxes=taxes,
                choices={kind: _FISCAL_CHOICES[kind] for kind in taxes})


def _fiscal_months():
    return [(f'{month:02}{month:02}{year}', f'{kkp_api.MONTHS[month - 1]} {year}')
            for year, months in ((2024, range(10, 13)), (2025, range(1, 10))) for month in months]


@pytest.mark.parametrize('anchor', [2024, 2025])
def test_twelve_month_fiscal_batch_preserves_one_badan_span_and_all_months(anchor):
    code = f'1009{anchor}'
    months = _fiscal_months()
    # Source reference decides the fiscal code; the other candidate describes
    # a different fiscal year and must never be substituted.
    other = 2025 if anchor == 2024 else 2024
    wrong_caption = 'Oktober 2025 - September 2026' if anchor == 2024 else 'Oktober 2023 - September 2024'
    api = FakeApi(periods=[reference_item(code, _FISCAL_CAPTION),
                           reference_item(f'1009{other}', wrong_caption),
                           *(reference_item(c, caption) for c, caption in months)])
    job = _fiscal_job()
    packets, progress = _run(api, job)
    confirm, = packets
    assert [row['period'] for row in confirm['rows']] == [_FISCAL_CAPTION] * 2 + [caption for _, caption in months] * 3
    assert len(api.creates) == 38 and progress[-1] == (38, 38)
    assert [payload['BaseData']['TaxPeriod'] for payload in api.creates] == [code] * 2 + [c for c, _ in months] * 3
    assert [payload['BaseData']['Currency'] for payload in api.creates[:2]] == ['IDR', 'USD']
    packets, _ = _run(api, job)
    assert all(row['exists'] for row in packets[0]['rows']) and len(api.creates) == 38
    listed = kkp_api.read_api_inventory(api)
    assert sum(row['period'] == _FISCAL_CAPTION for row in listed) == 2


@pytest.mark.parametrize('scenario', ['missing', 'wrong_caption', 'ambiguous', 'duplicate', 'expired'])
def test_fiscal_reference_refusal_precedes_confirmation_and_writes(scenario):
    entry = reference_item('10092024', _FISCAL_CAPTION)
    entries = {
        'missing': [],
        'wrong_caption': [reference_item('10092024', 'Oktober 2023 - September 2024')],
        'ambiguous': [entry, reference_item('10092025', _FISCAL_CAPTION)],
        'duplicate': [entry, entry],
        'expired': [reference_item('10092024', _FISCAL_CAPTION, valid_to='2001-01-01T00:00:00')],
    }[scenario]
    api = FakeApi(periods=entries)
    with pytest.raises(KkpRefused, match='^period$'):
        run_api_batch(api, _fiscal_job(['rupiah']), lambda _: pytest.fail('reached confirmation'),
                      lambda: None, lambda *_: pytest.fail('verified a row'))
    assert not api.creates and not api.contexts and not api.dispatch_attempted


def test_fiscal_deletion_preview_uses_reference_caption_before_consent():
    api = FakeApi(rows=[server_row('10092025', tax='ICT_RCITR', worksheet='WP_CIT', tax_object='WP_CIT_TOT01')],
                  periods=[reference_item('10092025', _FISCAL_CAPTION)],
                  case={**case_payload(), 'Closed': False})

    def decline(packet):
        assert packet['rows'][0]['period'] == _FISCAL_CAPTION
        return {'delete_indices': [0], 'digest': preview_digest(packet), 'confirm': False}

    assert kkp_api.run_api_deletion(api, decline, lambda: None) == 0
    assert len(api.server) == 1 and not api.dispatch_attempted


@pytest.mark.parametrize('scenario', ['unrequested', 'duplicate', 'wrong_caption', 'missing'])
@pytest.mark.parametrize('operation', ['inventory', 'delete'])
def test_fiscal_display_refuses_unverified_reference_before_consent(scenario, operation, monkeypatch):
    entry = reference_item('10092025', _FISCAL_CAPTION)
    entries = {
        'unrequested': [reference_item('10092024', _FISCAL_CAPTION)],
        'duplicate': [entry, entry],
        'wrong_caption': [reference_item('10092025', 'Oktober 2025 - September 2027')],
        'missing': [],
    }[scenario]
    api = FakeApi(rows=[server_row('10092025', tax='ICT_RCITR', worksheet='WP_CIT',
                                   tax_object='WP_CIT_TOT01')],
                  case={**case_payload(), 'Closed': False})
    monkeypatch.setattr(api, 'read_periods', lambda codes: parse_reference(
        [{'ReferenceDataType': 'PERIOD', 'Details': entries}], ('PERIOD',))['PERIOD'])
    with pytest.raises(KkpRefused, match='^period$'):
        if operation == 'inventory':
            kkp_api.read_api_inventory(api)
        else:
            kkp_api.run_api_deletion(api, lambda _: pytest.fail('reached confirmation'), lambda: None)
    assert len(api.server) == 1 and not api.dispatch_attempted and not api.creates


def test_delete_excludes_malformed_period_before_consent():
    api = FakeApi(rows=[server_row('bad period')], case={**case_payload(), 'Closed': False})
    with pytest.raises(KkpRefused, match='^delete_empty$'):
        kkp_api.run_api_deletion(api, lambda _: pytest.fail('reached confirmation'), lambda: None)
    assert len(api.server) == 1 and not api.dispatch_attempted and not api.creates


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
    api = KkpApi(portal, lambda: None, CASE_ID)
    api._combined_reads = False  # Frame-only legacy fixture, not a bound portal.
    api._combined_writes = False
    return api


def _stall_callback_api(monkeypatch, on_stall):
    monkeypatch.setattr(kkp_api.diagnostics, "record", lambda *args, **kwargs: None)
    portal = SimpleNamespace(
        guard=lambda: None,
        frame=SimpleNamespace(evaluate=lambda script, request: {
            "status": 200,
            "json": {"IsSuccessful": True, "Payload": {}},
        }),
    )
    api = KkpApi(portal, lambda: None, CASE_ID, on_stall=on_stall)
    api._combined_reads = False
    api._combined_writes = False
    return api


def test_kkp_stall_callback_fires_for_matched_stall(monkeypatch):
    calls = []
    api = _stall_callback_api(monkeypatch, lambda: calls.append(1))
    monkeypatch.setattr(kkp_api, "stall_fields", lambda timings: {"kkp_renderer_stall": True})

    outcome, status, document = api._call("case", {})

    assert outcome == "ok" and status == 200 and document["IsSuccessful"] is True
    assert calls == [1]


def test_kkp_stall_callback_skipped_without_stall(monkeypatch):
    calls = []
    api = _stall_callback_api(monkeypatch, lambda: calls.append(1))
    monkeypatch.setattr(kkp_api, "stall_fields", lambda timings: {})

    api._call("case", {})

    assert calls == []


def test_kkp_stall_callback_failure_does_not_change_api_result(monkeypatch):
    def fail_callback():
        raise RuntimeError("presentation failure")

    api = _stall_callback_api(monkeypatch, fail_callback)
    monkeypatch.setattr(kkp_api, "stall_fields", lambda timings: {"kkp_renderer_stall": True})

    outcome, status, _ = api._call("case", {})

    assert outcome == "ok" and status == 200


_TOKEN = {'token_type': 'Bearer', 'access_token': 'synthetic-access-token', 'expires_at': 4102444800}


@pytest.mark.parametrize(('scenario', 'reason'), [
    ('recovered', None),
    ('context_already_present', None),
    ('timed_out_again', 'api_unavailable'),
    ('inventory_changed', 'inventory_changed'),
    ('session_lost', 'api_token'),
    ('stopped', 'stopped'),
    ('transport_recovered', None),
    ('transport_twice', 'api_unavailable'),
    ('transport_then_timeout', 'api_unavailable'),
    ('transport_inventory_changed', 'inventory_changed'),
    ('transport_stopped', 'stopped'),
    ('post_create_timeout', 'api_unavailable'),
    ('post_create_transport', 'api_unavailable'),
])
def test_pre_create_list_retries_only_transient_read_failure(context, monkeypatch, scenario, reason):
    _serve(context, [], {})
    page = context.new_page()
    api = _api(page, _TOKEN)
    monkeypatch.setattr(kkp_api, '_CALL_MS', 20)
    context_already_present = scenario == 'context_already_present'
    initial_case = case_payload() if context_already_present else case_payload(client={})
    job = _job(end='2025-01')
    catalog = build_catalog(parse_reference(reference(), REFERENCE_TYPES), job.taxes)
    planned = kkp_api.plan_rows(job, catalog, lambda _: pytest.fail('unexpected prompt'), FakeApi().read_periods)
    created = server_row('01012025')

    requests = [('case', initial_case)]
    if not context_already_present:
        requests.extend([('list', []), ('context', None), ('case', case_payload())])
    if scenario.startswith('post_create_'):
        requests.extend([('list', []), ('create', None), ('list', scenario.removeprefix('post_create_'))])
    else:
        requests.append(('list', 'transport' if scenario.startswith('transport_') else 'timeout'))
    if reason is None:
        requests.extend([('list', []), ('create', None), ('list', [created])])
    elif scenario in ('timed_out_again', 'transport_then_timeout'):
        requests.append(('list', 'timeout'))
    elif scenario == 'transport_twice':
        requests.append(('list', 'transport'))
    elif scenario in ('inventory_changed', 'transport_inventory_changed'):
        requests.append(('list', [created]))

    paths = [kkp_api._ROUTES[route][1] for route, _ in requests]
    page.evaluate("""({paths, responses, loseSession}) => {
        window.kkpRequestPaths = [];
        window.fetch = async (path, {signal}) => {
            const index = window.kkpRequestPaths.length;
            window.kkpRequestPaths.push(path);
            if (path !== paths[index]) throw new Error('Unexpected request');
            const payload = responses[index];
            if (payload === 'transport') throw new TypeError('Synthetic network error');
            if (payload === 'timeout') {
                return new Promise((_, reject) => signal.addEventListener('abort', () => {
                    if (loseSession) sessionStorage.clear();
                    reject(signal.reason);
                }, {once: true}));
            }
            return Response.json({IsSuccessful: true, Payload: payload});
        };
    }""", {'paths': paths, 'responses': [payload for _, payload in requests],
           'loseSession': scenario == 'session_lost'})

    calls = []

    def record(event, **fields):
        if event == 'kkp.api_call':
            calls.append((fields['kkp_api_route'], fields['kkp_api_outcome']))

    def check_cancel():
        if ((scenario == 'stopped' and ('list', 'timeout') in calls)
                or (scenario == 'transport_stopped' and ('list', 'transport') in calls)):
            raise KkpRefused('stopped')

    monkeypatch.setattr(kkp_api.diagnostics, 'record', record)
    api.check_cancel = check_cancel
    verified = []

    def run():
        kkp_api.execute_api_batch(api, planned, Counter(), parse_case(initial_case), True,
                                  check_cancel, verified.append)

    if reason is None:
        run()
        assert verified == [1]
    else:
        with pytest.raises(KkpRefused, match=f'^{reason}$'):
            run()
        assert not verified

    expected_calls = [(route, payload if isinstance(payload, str) else 'ok') for route, payload in requests]
    if scenario == 'session_lost':
        expected_calls.append(('list', 'token'))
    assert calls == expected_calls
    sent = page.evaluate('window.kkpRequestPaths')
    assert sent == paths
    expected_creates = 1 if reason is None or scenario.startswith('post_create_') else 0
    assert sent.count(kkp_api._ROUTES['create'][1]) == expected_creates
    assert api.dispatch_attempted is bool(expected_creates)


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


@pytest.mark.parametrize(('scenario', 'reason', 'writes'), [
    ('verified', None, 1),
    ('read_timeout_then_recovered', None, 1),
    ('read_transport_then_recovered', None, 1),
    ('read_transport_twice', 'api_unavailable', 0),
    ('read_transport_then_timeout', 'api_unavailable', 0),
    ('read_transport_inventory_changed', 'inventory_changed', 0),
    ('read_transport_stopped', 'stopped', 0),
    ('post_delete_transport', 'api_unavailable', 1),
    ('declined', None, 0),
    ('wrong_digest', 'consent', 0),
    ('closed_case', 'delete_case_closed', 0),
    ('closed_after_confirmation', 'delete_case_closed', 0),
    ('approved_case', 'delete_ews_approved', 0),
    ('missing_context', 'delete_context_missing', 0),
    ('no_eligible_draft', 'delete_empty', 0),
    ('changed_before_delete', 'inventory_changed', 0),
    ('draft_edited_before_delete', 'inventory_changed', 0),
    ('session_lost', 'api_token', 0),
    ('stopped', 'stopped', 0),
    ('wrong_removal', 'result', 1),
    ('uncertain_response', 'delete_unacknowledged', 1),
    ('uncertain_without_removal', 'result', 1),
    ('rejected', 'delete_rejected', 1),
])
def test_single_draft_deletion_confirms_and_reconciles_owned_inventory(monkeypatch, scenario, reason, writes):
    selected = server_row('01012025')
    sibling = server_row('02022025')
    sibling['BaseData']['EwsStatusFlag'] = 'APPROVED'
    server = [selected, sibling]
    calls, delete_requests = [], []
    stopped = False
    clients = {'approved_case': {'WP_APPROVED_ON_EWS': 'true'}, 'missing_context': {}}
    case = case_payload(client=clients.get(scenario))
    case['Closed'] = scenario == 'closed_case'
    if scenario == 'no_eligible_draft':
        selected['BaseData']['WorkingPaperStatus'] = 'COMPLETED'
    monkeypatch.setattr(kkp_api, '_RESULT_SECONDS', 0)

    def check_cancel():
        if stopped:
            raise KkpRefused('stopped')

    def evaluate(_script, call):
        nonlocal stopped
        route = next(route for route, (_, path) in kkp_api._ROUTES.items() if path == call['path'])
        calls.append(route)
        if route == 'case':
            payload = case
        elif route == 'list':
            list_count = calls.count('list')
            if list_count == 2:
                if scenario == 'read_timeout_then_recovered':
                    return {'error': 'timeout'}
                if scenario.startswith('read_transport_'):
                    stopped = scenario == 'read_transport_stopped'
                    return {'error': 'transport'}
                if scenario == 'session_lost':
                    return {'error': 'token_expired'}
                if scenario == 'changed_before_delete':
                    selected['BaseData']['EwsStatusFlag'] = 'APPROVED'
                if scenario == 'draft_edited_before_delete':
                    selected['BaseData']['WorkingPaperData'] = '{"synthetic":true}'
                stopped = scenario == 'stopped'
            if list_count == 3:
                if scenario == 'read_transport_twice' or scenario == 'post_delete_transport':
                    return {'error': 'transport'}
                if scenario == 'read_transport_then_timeout':
                    return {'error': 'timeout'}
                if scenario == 'read_transport_inventory_changed':
                    selected['BaseData']['EwsStatusFlag'] = 'APPROVED'
            payload = server
        elif route == 'reference':
            payload = reference()
        elif route == 'delete':
            delete_requests.append((call['method'], call['path'], call['body']))
            if scenario == 'rejected':
                return {'status': 200, 'json': {'IsSuccessful': False}}
            if scenario == 'uncertain_without_removal':
                return {'error': 'transport'}
            server.remove(sibling if scenario == 'wrong_removal' else selected)
            if scenario == 'uncertain_response':
                return {'error': 'transport'}
            payload = None
        else:
            pytest.fail(f'unexpected KKP operation {route}')
        return {'status': 200, 'json': {'IsSuccessful': True, 'Payload': deepcopy(payload)}}

    frame = SimpleNamespace(evaluate=evaluate)
    api = KkpApi(SimpleNamespace(frame=frame, guard=lambda: None), check_cancel, CASE_ID)
    api._combined_reads = False  # Legacy fake; bound-portal tests cover combined RPCs.
    api._combined_writes = False

    def confirm(packet):
        assert not delete_requests
        assert packet['step'] == 'delete' and len(packet['rows']) == 1
        assert packet['rows'][0]['period'] == 'Januari 2025'
        assert packet['rows'][0]['owner_suffix'] == selected['OwnerData']['RecordId'][-8:]
        assert selected['OwnerData']['RecordId'] not in json.dumps(packet)
        if scenario == 'closed_after_confirmation':
            case['Closed'] = True
        return {'delete_indices': [0], 'digest': 'wrong' if scenario == 'wrong_digest' else preview_digest(packet),
                'confirm': scenario != 'declined'}

    events, verified = [], []
    monkeypatch.setattr(kkp_api.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    def run():
        return kkp_api.run_api_deletion(api, confirm, check_cancel,
                                        lambda done, total: verified.append((done, total)))
    if scenario == 'declined':
        assert run() == 0
        assert calls == ['case', 'list', 'reference'] and server == [selected, sibling]
    elif reason is None:
        assert run() == 1
        assert verified == [(1, 1)]
        assert server == [sibling]
        assert calls[-3:] == ['list', 'delete', 'list']
        assert calls.count('list') == (4 if scenario in ('read_timeout_then_recovered',
                                                        'read_transport_then_recovered') else 3)
    else:
        with pytest.raises(KkpRefused, match=f'^{reason}$'):
            run()
        assert not verified
        if scenario in ('read_transport_twice', 'read_transport_then_timeout',
                        'read_transport_inventory_changed', 'post_delete_transport'):
            assert calls.count('list') == 3
        if scenario == 'read_transport_stopped':
            assert calls.count('list') == 2
        if scenario in ('uncertain_response', 'post_delete_transport'):
            assert server == [sibling]
    if scenario not in ('closed_case', 'approved_case', 'missing_context'):
        summary, = [fields for event, fields in events if event == 'kkp.delete_candidates']
        eligible = 0 if scenario == 'no_eligible_draft' else 1
        assert summary == dict(operation='kkp', total=2, eligible=eligible, count=eligible, rejected=2 - eligible)
    assert len(delete_requests) == writes
    if writes:
        assert delete_requests == [('POST', '/casecomponentsworkingpaper/api/workingpaper/delete',
                                    {'OwnerDataRecordId': selected['OwnerData']['RecordId']})]


def test_delete_preview_includes_every_eligible_tax_and_counts_other_rows(tmp_path):
    rows = [
        server_row('01012025', tax='VAT_VATR', worksheet='WP_VAT', tax_object='WP_VAT_TOT01'),
        server_row('01012025', tax='ICT_WITR', worksheet='WP_WH', tax_object='WP_WH_TOT02'),
        server_row('01012025', tax='ICT_WTR', worksheet='WP_WH', tax_object='WP_WH_TOT03'),
        server_row('01122025', tax='ICT_RCITR', worksheet='WP_CIT', tax_object='WP_CIT_TOT01'),
    ]
    posted = server_row('02022025')
    posted['BaseData']['EwsStatusFlag'] = 'APPROVED'
    duplicate_a, duplicate_b = server_row('03032025'), server_row('03032025')
    baseline = kkp_api.parse_rows([*rows, posted, duplicate_a, duplicate_b], CASE_ID, for_delete=True)
    api = SimpleNamespace(
        read_case=lambda: kkp_api.parse_case({**case_payload(), 'Closed': False}),
        list_rows=lambda **kwargs: baseline,
        read_reference=lambda: kkp_api.parse_reference(reference(), kkp_api.REFERENCE_TYPES),
    )
    def decline(packet):
        assert len(packet['rows']) == 4
        assert {row['tax'] for row in packet['rows']} == {
            'SPT Masa PPh Pasal 21/26', 'SPT Masa PPN',
            'SPT Masa PPh Unifikasi', 'SPT PPh Badan Rupiah',
        }
        return {'delete_indices': [0], 'digest': preview_digest(packet), 'confirm': False}

    with kkp_api.diagnostics.session(tmp_path, 'worker', level='INFO') as log:
        assert kkp_api.run_api_deletion(api, decline, lambda: None) == 0
        assert log.flush()
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    summary, = [row for line in data.splitlines() if (row := json.loads(line))['event'] == 'kkp.delete_candidates']
    expected = dict(operation='kkp', total=7, eligible=4, count=6, rejected=3)
    assert {key: summary[key] for key in expected} == expected
    for item in baseline:
        assert item.owner_record_id not in data and item.base_record_id not in data


@pytest.mark.parametrize('scenario', ['all', 'subset', 'second_rejected', 'changed_before_second'])
def test_multi_delete_reconciles_each_selected_row_and_stops_on_uncertainty(monkeypatch, scenario):
    rows = [server_row(f'{month:02}{month:02}2025') for month in range(1, 5)]
    posted = server_row('05052025')
    posted['BaseData']['EwsStatusFlag'] = 'APPROVED'
    server = [*rows, posted]
    calls, verified = [], []

    def list_rows(**kwargs):
        return kkp_api.parse_rows(server, CASE_ID, for_delete=True)

    def delete(row):
        calls.append(row.owner_record_id)
        if scenario == 'second_rejected' and len(calls) == 2:
            return 'rejected'
        server[:] = [item for item in server if item['OwnerData']['RecordId'] != row.owner_record_id]
        return 'ok'

    api = SimpleNamespace(
        read_case=lambda: kkp_api.parse_case({**case_payload(), 'Closed': False}),
        list_rows=list_rows, delete=delete,
        read_reference=lambda: kkp_api.parse_reference(reference(), kkp_api.REFERENCE_TYPES),
    )
    selection = [3, 1] if scenario == 'subset' else list(range(4))

    def confirm(packet):
        assert len(packet['rows']) == 4 and not calls
        return {'delete_indices': selection, 'digest': preview_digest(packet), 'confirm': True}

    def on_verified(done, total):
        verified.append((done, total))
        if scenario == 'changed_before_second' and done == 1:
            rows[1]['BaseData']['WorkingPaperData'] = '{"synthetic":true}'

    if scenario in ('second_rejected', 'changed_before_second'):
        reason = 'delete_rejected' if scenario == 'second_rejected' else 'inventory_changed'
        with pytest.raises(KkpRefused, match=f'^{reason}$'):
            kkp_api.run_api_deletion(api, confirm, lambda: None, on_verified)
        expected_calls = [0, 1] if scenario == 'second_rejected' else [0]
        assert verified == [(1, 4)]
        assert server == [*rows[1:], posted]
    else:
        assert kkp_api.run_api_deletion(api, confirm, lambda: None, on_verified) == len(selection)
        expected_calls = sorted(selection)
        assert verified == [(i, len(selection)) for i in range(1, len(selection) + 1)]
        assert server == [row for i, row in enumerate(rows) if i not in selection] + [posted]
    assert calls == [rows[i]['OwnerData']['RecordId'] for i in expected_calls]


@pytest.mark.parametrize('recover', [True, False])
def test_second_delete_pre_dispatch_transport_preserves_verified_prefix(monkeypatch, recover):
    rows = [server_row(f'{month:02}{month:02}2025') for month in (1, 2)]
    server = list(rows)
    calls, writes, verified = [], [], []
    case = {**case_payload(), 'Closed': False}
    monkeypatch.setattr(kkp_api, '_RESULT_SECONDS', 0)

    def evaluate(_script, call):
        route = next(route for route, (_, path) in kkp_api._ROUTES.items() if path == call['path'])
        calls.append(route)
        if route == 'case':
            payload = case
        elif route == 'reference':
            payload = reference()
        elif route == 'list':
            count = calls.count('list')
            if count == 4 or (count == 5 and not recover):
                return {'error': 'transport'}
            payload = server
        elif route == 'delete':
            owner = call['body']['OwnerDataRecordId']
            writes.append(owner)
            server[:] = [row for row in server if row['OwnerData']['RecordId'] != owner]
            payload = None
        else:
            pytest.fail(f'unexpected KKP operation {route}')
        return {'status': 200, 'json': {'IsSuccessful': True, 'Payload': deepcopy(payload)}}

    frame = SimpleNamespace(evaluate=evaluate)
    api = KkpApi(SimpleNamespace(frame=frame, guard=lambda: None), lambda: None, CASE_ID)
    api._combined_reads = api._combined_writes = False

    def confirm(packet):
        assert len(packet['rows']) == 2 and not writes
        return {'delete_indices': [0, 1], 'digest': preview_digest(packet), 'confirm': True}

    def run():
        return kkp_api.run_api_deletion(api, confirm, lambda: None,
                                        lambda done, total: verified.append((done, total)))

    if recover:
        assert run() == 2
        assert verified == [(1, 2), (2, 2)]
        assert not server
    else:
        with pytest.raises(KkpRefused, match='^api_unavailable$'):
            run()
        assert verified == [(1, 2)]
        assert server == rows[1:]
    assert writes == [row['OwnerData']['RecordId'] for row in rows[:2 if recover else 1]]
    assert calls.count('list') == (6 if recover else 5)


def test_inventory_change_after_first_verified_create_blocks_second_create():
    api = FakeApi()
    verified = []

    def on_verified(done, total):
        verified.append((done, total))
        if done == 1:
            api.server.append(server_row('03032025'))

    with pytest.raises(KkpRefused, match='^inventory_changed$'):
        run_api_batch(api, _job(), lambda packet: {'confirm': True, 'digest': preview_digest(packet)},
                      lambda: None, on_verified)
    assert len(api.creates) == 1
    assert verified == [(1, 2)]


@pytest.mark.parametrize('for_delete', [False, True])
def test_api_profile_emits_bounded_timing_without_source_data(context, tmp_path, for_delete):
    captured = []
    _serve(context, captured, {
        '/casecomponentsworkingpaper/api/workingpaper/getByCase': (200, {
            'IsSuccessful': True, 'Payload': [server_row('01012025')]}),
    })
    api = _api(context.new_page(), _TOKEN)
    with kkp_api.diagnostics.session(tmp_path, 'worker', level='INFO') as log:
        rows = api.list_rows(for_delete=for_delete)
        assert log.flush()
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    events = [row for line in data.splitlines() if (row := json.loads(line))['event'] == 'kkp.profile']
    assert [row['kkp_profile_step'] for row in events] == [
        'guard_before', 'json_decode', 'guard_after', *(['fingerprint'] if for_delete else []), 'list_parse']
    assert all(row['kkp_api_route'] == 'list' and row['duration_ms'] >= 0 for row in events)
    assert events[-1]['count'] == 1
    if for_delete:
        assert events[-2]['count'] == 1
    row, = rows
    assert all(value not in data for value in (row.owner_record_id, row.base_record_id,
                                              TAXPAYER_ID, TAXPAYER_TIN, TAXPAYER_NAME, 'synthetic-access-token'))
    assert len(captured) == 1
    call, = [row for line in data.splitlines() if (row := json.loads(line))['event'] == 'kkp.api_call']
    for key in ('kkp_eval_ms', 'kkp_script_ms', 'kkp_fetch_headers_ms', 'kkp_fetch_body_ms',
                'kkp_fetch_ms', 'kkp_eval_residual_ms'):
        assert type(call[key]) in (int, float) and call[key] >= 0
    assert abs(call['kkp_eval_residual_ms'] - max(0, call['kkp_eval_ms'] - call['kkp_script_ms'])) <= 0.02
    assert call['kkp_visibility_start'] in ('visible', 'hidden')
    assert call['kkp_visibility_end'] in ('visible', 'hidden')
    assert type(call['kkp_focus_start']) is bool and type(call['kkp_focus_end']) is bool
    assert call['kkp_response_chars'] > 0
    assert call['kkp_resource_state'] in ('matched', 'missing', 'ambiguous', 'incomplete', 'unavailable')
    if call['kkp_resource_state'] == 'matched':
        assert all(call[key] >= 0 for key in (
            'kkp_resource_duration_ms', 'kkp_resource_ttfb_ms', 'kkp_resource_body_ms',
            'kkp_body_await_residual_ms', 'kkp_resource_encoded_bytes', 'kkp_resource_decoded_bytes'))


@pytest.mark.parametrize('refuse_at', ['before', 'after'])
def test_api_profile_records_guard_refusal_without_extra_dispatch(context, tmp_path, refuse_at):
    captured = []
    _serve(context, captured, {
        '/casecomponentsworkingpaper/api/workingpaper/getByCase': (200, {
            'IsSuccessful': True, 'Payload': [server_row('01012025')]}),
    })
    api = _api(context.new_page(), _TOKEN)
    guard_calls = 0

    def guard():
        nonlocal guard_calls
        guard_calls += 1
        if guard_calls == (1 if refuse_at == 'before' else 2):
            raise KkpRefused('frame_changed')

    api.portal.guard = guard
    with kkp_api.diagnostics.session(tmp_path, 'worker', level='INFO') as log:
        with pytest.raises(KkpRefused, match='^frame_changed$'):
            api.list_rows(for_delete=True)
        assert log.flush()
    data = '\n'.join(path.read_text(encoding='utf-8') for path in (tmp_path / 'logs').glob('diag-*.jsonl'))
    events = [row for line in data.splitlines() if (row := json.loads(line))['event'] == 'kkp.profile']
    expected = ['guard_before'] if refuse_at == 'before' else ['guard_before', 'json_decode', 'guard_after']
    assert [row['kkp_profile_step'] for row in events] == expected
    assert all(row['kkp_api_route'] == 'list' and row['duration_ms'] >= 0 for row in events)
    assert len(captured) == (0 if refuse_at == 'before' else 1)


@pytest.mark.parametrize('scenario', ['empty', 'existing', 'foreign_taxpayer', 'malformed_period'])
def test_read_api_inventory_includes_all_bound_rows_without_writes(scenario):
    from support_kkp_api import FakeApi

    rows = [] if scenario == 'empty' else [server_row('01012025'), server_row('02022025', process='OTHER')]
    if scenario == 'foreign_taxpayer':
        rows[1]['BaseData']['TaxpayerAggregateIdentifier'] = 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee'
    if scenario == 'malformed_period':
        rows[1]['BaseData']['TaxPeriod'] = 'bad period'
    api = FakeApi(rows=rows, case={**case_payload(), 'Closed': True})
    if scenario in ('foreign_taxpayer', 'malformed_period'):
        with pytest.raises(KkpRefused, match='taxpayer' if scenario == 'foreign_taxpayer' else 'api_shape'):
            kkp_api.read_api_inventory(api)
    else:
        result = kkp_api.read_api_inventory(api)
        assert len(result) == len(rows)
        if rows:
            assert [row['period'] for row in result] == ['Januari 2025', 'Februari 2025']
            assert all(row['tax'] == 'SPT Masa PPN' for row in result)
            serialized = json.dumps(result)
            assert all(row['OwnerData']['RecordId'] not in serialized for row in rows)
            assert TAXPAYER_TIN not in serialized
    assert api.calls == (['case', 'list', 'reference'] if scenario == 'existing' else ['case', 'list'])
    assert not api.creates and not api.contexts and not api.dispatch_attempted
