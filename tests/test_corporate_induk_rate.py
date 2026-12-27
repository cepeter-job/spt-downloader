"""D11 maps a unique passive rate option, never a guessed tax percentage."""
from copy import deepcopy
import json

import pytest
from openpyxl import load_workbook

import coretax
import coretax_browser as driver
import coretax_corporate_projection as projection
import coretax_corporate_projection_induk as induk_slice
import coretax_corporate_projection_l10c as l10c_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_induk_inactive import inactive_binding, inactive_source
from test_corporate_induk_submitted import packet, source, DETAIL
from test_corporate_l7_native import selected


ENDPOINT = adapter.CORPORATE_INDUK_REFERENCE_URLS['CIT_TAX_RATE']
ROWS = [
    {'Code': 'TX03', 'CodeDescription': 'SYNTHETIC FACILITY', 'ValidFrom': None, 'ValidTo': None,
     'ParameterData': '{"TaxRateValue":0}'},
    {'Code': 'TX01', 'CodeDescription': 'SYNTHETIC GENERAL', 'ValidFrom': None, 'ValidTo': None,
     'ParameterData': '{"TaxRateValue":22}'},
    {'Code': 'TX04', 'CodeDescription': 'SYNTHETIC OTHER', 'ValidFrom': None, 'ValidTo': None,
     'ParameterData': '{"TaxRateValue":0}'},
    {'Code': 'TX02', 'CodeDescription': 'SYNTHETIC SECOND', 'ValidFrom': None, 'ValidTo': None,
     'ParameterData': '{"TaxRateValue":19}'},
]


def inputs(monkeypatch, *, code='TX03', defect=None, inactive=False, legacy=False,
           live_validity=False, snapshots=2):
    builds = dict(projection.INDUK_RATE_BUILDS)
    if defect == 'rotated':
        builds[next(iter(builds))] = 'a' * 64
    monkeypatch.setattr(projection, '_current_urls', lambda: tuple(builds))
    monkeypatch.setattr(projection, '_corporate_pins',
                        lambda urls: {url: builds[url] for url in urls if url in builds})
    monkeypatch.setattr(adapter, '_current_corporate_reference_sources', lambda: tuple(builds))
    monkeypatch.setattr(adapter, 'load_build_pins', lambda: builds)
    forms = inactive_binding()
    proof = forms[0]['projection']
    proof['builds'] = deepcopy(builds)
    if not legacy:
        proof['kind'] = projection.INDUK_RATE_KIND
        proof['controls'].append('TaxRate')
    raw = [packet((inactive_source if inactive else source)(TaxRate=code))]
    record = selected()
    rows = deepcopy(ROWS)
    if live_validity:
        # Synthetic copy of the observed shape and wire order, not live data.
        rows = [rows[i] for i in (0, 2, 1, 3)]
        for row in rows:
            row.pop('ValidFrom')
            row.update(ReferenceDataType='CIT_TAX_RATE', CodeName='SYNTHETIC',
                       AppLanguageId='SYNTHETIC', ParameterDataList={})
        if defect == 'mixed-from':
            rows[0]['ValidFrom'] = None
        elif defect == 'dated-from':
            rows[0]['ValidFrom'] = '2025-01-01'
        elif defect == 'empty-from':
            rows[0]['ValidFrom'] = ''
        elif defect == 'boolean-from':
            rows[0]['ValidFrom'] = False
        elif defect == 'missing-to':
            rows[0].pop('ValidTo')
        elif defect == 'empty-to':
            rows[0]['ValidTo'] = ''
        elif defect == 'short':
            rows.pop()
    if defect == 'duplicate':
        rows.append(deepcopy(rows[0]))
    elif defect == 'dated':
        rows[0]['ValidTo'] = '2027-01-01'
    elif defect == 'missing-code':
        rows.pop(0)
    elif defect == 'prefixed':
        rows[0]['CodeDescription'] = '3.SYNTHETIC FACILITY'
    elif defect == 'wrong-type':
        rows[0]['CodeDescription'] = 123
    envelope = {'IsSuccessful': defect != 'failed',
                'Payload': [{'ReferenceDataType': 'CIT_TAX_RATE', 'Details': rows}]}
    if live_validity:
        envelope['Payload'][0]['Checksum'] = 'SYNTHETIC'
    if defect != 'absent':
        for seq in range(2, 2 + snapshots):
            item = corpus.packet(envelope, seq, endpoint=ENDPOINT, request=None,
                                 status=500 if defect == 'failed' else 200)
            item['context'].update(frame_url=DETAIL, method='GET', request_json=None)
            raw.append(item)
    if defect == 'changed-snapshot':
        altered = deepcopy(envelope)
        altered['Payload'][0]['Details'][0]['CodeDescription'] += ' CHANGED'
        raw[-1] = corpus.packet(altered, 3, endpoint=ENDPOINT, request=None)
        raw[-1]['context'].update(frame_url=DETAIL, method='GET', request_json=None)
    lifetime = raw[0]['context']['component_lifetime']
    clock = {'attempt': corpus.ATTEMPT, 'start_ms': 1800000000000,
             'end_ms': 1800000001000, 'timezone': 'Asia/Jakarta'}
    provider = {'kind': 'corporate-reference-providers-v1', 'attempt': corpus.ATTEMPT,
        'record_id': record['record_id'], 'source_url': record['list_url'],
        'detail_url': DETAIL, 'builds': deepcopy(builds)}
    for item in raw:
        item['context'].update(component_lifetime=deepcopy(lifetime), clock_interval=dict(clock))
        if defect != 'missing-provider':
            item['context']['corporate_reference_providers'] = deepcopy(provider)
    return raw, record, forms


def decode(raw, record, forms):
    before = deepcopy((raw, record, forms))
    result = adapter.adapt_corporate_detail(iter(raw), record, corpus.SCOPE, forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert (raw, record, forms) == before
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    section, = result['sections']
    report, = result['provenance']['projections']
    return result, section, report


@pytest.mark.parametrize(('code', 'description', 'index'), [
    ('TX01', 'SYNTHETIC GENERAL', 1), ('TX02', 'SYNTHETIC SECOND', 3),
    ('TX03', 'SYNTHETIC FACILITY', 0), ('TX04', 'SYNTHETIC OTHER', 2)])
def test_rate_is_original_option_not_parameter_percent(monkeypatch, code, description, index):
    raw, record, forms = inputs(monkeypatch, code=code)
    result, section, report = decode(raw, record, forms)
    assert section['fields'][-1] == {'group': 'D. PENGHITUNGAN PPh', 'field': 'TaxRate',
        'label': '11. Tarif Pajak *', 'value': code[-1] + '.' + description}
    assert section['projection_complete'] is False
    assert report['rate_source'] == {'sequence': 2, 'sequences': [2, 3],
        'sha256': raw[1]['context']['sha256'], 'index': index}
    assert report['values'][-3]['value'] == code
    assert [(v['response_sequence'], v['container'], v['path'], v['value']) for v in report['values'][-2:]] == [
        (2, ['Payload'], [0, 'Details', index, 'Code'], code),
        (2, ['Payload'], [0, 'Details', index, 'CodeDescription'], description)]
    assert result['provenance']['field_contracts']['Induk']['field_count'] == len(section['fields'])


@pytest.mark.parametrize('defect', ['absent', 'duplicate', 'dated', 'missing-code', 'prefixed',
                                    'wrong-type', 'failed', 'missing-provider'])
def test_unproved_rate_retains_old_partial_projection(monkeypatch, defect):
    raw, record, forms = inputs(monkeypatch, defect=defect)
    _, section, report = decode(raw, record, forms)
    assert report['rate_source'] is None
    assert not any(field['field'] == 'TaxRate' for field in section['fields'])
    assert section['projection_complete'] is False
    assert not any(e.get('source') == 'rate-catalog' for e in report['values'])


@pytest.mark.parametrize('code', [None, 'TX99', 3, True])
def test_unrecognized_original_control_does_not_guess(monkeypatch, code):
    raw, record, forms = inputs(monkeypatch, code=code)
    _, section, report = decode(raw, record, forms)
    assert report['rate_source'] is None
    assert not any(f['field'] == 'TaxRate' for f in section['fields'])


def test_changed_snapshot_remains_fatal(monkeypatch):
    raw, record, forms = inputs(monkeypatch, defect='changed-snapshot')
    with pytest.raises(adapter.JsonSafetyError):
        adapter.adapt_corporate_detail(iter(raw), record, corpus.SCOPE, forms)


def test_rotated_provider_cannot_claim_new_permission(monkeypatch):
    raw, record, forms = inputs(monkeypatch, defect='rotated')
    result = adapter.adapt_corporate_detail(iter(raw), record, corpus.SCOPE, forms)
    assert not result['eligible']


@pytest.mark.parametrize('inactive', [False, True])
def test_legacy_descriptor_and_existing_fields_unchanged(monkeypatch, inactive):
    raw, record, forms = inputs(monkeypatch, inactive=inactive)
    _, section, report = decode(raw, record, forms)
    old = deepcopy(forms)
    old[0]['projection']['kind'] = 'corporate-induk-submitted-v3'
    old[0]['projection']['controls'].pop()
    _, old_section, old_report = decode(raw, record, old)
    assert section['fields'][:-1] == old_section['fields']
    assert section['tables'] == old_section['tables']
    assert report['values'][:-3] == old_report['values']
    assert report['inactive_profile'] is old_report['inactive_profile']
    assert 'rate_source' not in old_report


@pytest.mark.parametrize('live_validity', [False, True])
def test_workbook_renders_description_without_prefix_and_preserves_final_amounts(
        tmp_path, monkeypatch, live_validity):
    raw, record, forms = inputs(monkeypatch, live_validity=live_validity)
    if live_validity:
        forms[0]['projection']['kind'] = projection.INDUK_LIVE_KIND
    _, section, _ = decode(raw, record, forms)
    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'inventory_complete': True,
           'complete': True, 'errors': [], 'records': [record]}
    before = deepcopy(section)
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    assert section == before
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    try:
        rows = {row[0].value: row[1] for row in book['Induk'].iter_rows() if row[0].value}
        assert rows['Tarif Pajak *'].value == 'SYNTHETIC FACILITY'
        assert rows['Tarif Pajak *'].data_type == 's'
        assert rows['PPh Terutang'].value == 123456
    finally:
        book.close()
    mapping, = [r for r in run['template_mapping'] if r['form'] == 'Induk']
    assert not mapping['complete'] and mapping['derived_reason'] == 'unprojected_induk_captions'


@pytest.mark.parametrize('defect', ['label', 'drop', 'code', 'path', 'sequence', 'snapshot', 'receipt'])
def test_independent_contract_rejects_mutated_rate_binding(monkeypatch, defect):
    raw, record, forms = inputs(monkeypatch)
    result, section, report = decode(raw, record, forms)
    if defect == 'label':
        section['fields'][-1]['value'] = '3.FABRICATED'
    elif defect == 'drop':
        section['fields'].pop()
    elif defect == 'code':
        report['values'][-3]['value'] = 'TX04'
    elif defect == 'path':
        report['values'][-1]['path'][2] = 1
    elif defect == 'sequence':
        report['values'][-1]['response_sequence'] = 3
    elif defect == 'snapshot':
        event = next(e for e in result['provenance']['events'] if e['sequence'] == 3)
        event['sha256'] = '0' * 64
    else:
        report['rate_source']['sequences'].pop()
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


@pytest.mark.parametrize(('code', 'index', 'description', 'snapshots'), [
    ('TX03', 0, 'SYNTHETIC FACILITY', 2),
    ('TX01', 2, 'SYNTHETIC GENERAL', 1),
    ('TX04', 1, 'SYNTHETIC OTHER', 1),
    ('TX02', 3, 'SYNTHETIC SECOND', 2),
])
def test_v9_live_catalog_absent_start_explicit_null_end(
        monkeypatch, code, index, description, snapshots):
    raw, record, forms = inputs(monkeypatch, code=code, live_validity=True, snapshots=snapshots)
    proof = forms[0]['projection']
    proof['kind'] = projection.INDUK_INDEPENDENT_KIND
    _, legacy_section, legacy_report = decode(raw, record, forms)
    assert legacy_report['rate_source'] is None
    proof['kind'] = projection.INDUK_LIVE_KIND
    result, section, report = decode(raw, record, forms)
    expected = {'sequence': 2, 'sequences': list(range(2, 2 + snapshots)),
                'sha256': raw[1]['context']['sha256'], 'index': index,
                'valid_from_presence': 'missing'}
    assert report['rate_source'] == expected
    assert result['provenance']['field_contracts']['Induk']['rate_source'] == expected
    assert [f for f in section['fields'] if f['field'] != 'TaxRate'] == legacy_section['fields']
    assert section['tables'] == legacy_section['tables']
    assert [f for f in section['fields'] if f['field'] == 'TaxRate'] == [{
        'group': 'D. PENGHITUNGAN PPh', 'field': 'TaxRate',
        'label': '11. Tarif Pajak *', 'value': code[-1] + '.' + description}]
    entries = [e for e in report['values'] if e.get('source') == 'rate-catalog']
    assert [(e['path'], e['type'], e['value']) for e in entries] == [
        ([0, 'Details', index, 'Code'], 'string', code),
        ([0, 'Details', index, 'CodeDescription'], 'string', description),
        ([0, 'Details', index, 'ValidFrom'], 'missing', None),
        ([0, 'Details', index, 'ValidTo'], 'null', None),
    ]
    assert all(e['response_sequence'] == 2 and e['container'] == ['Payload'] for e in entries)
    for item in raw[1:]:
        rows = json.loads(item['body'])['Payload'][0]['Details']
        assert len(rows) == 4 and all('ValidFrom' not in r and r['ValidTo'] is None for r in rows)


@pytest.mark.parametrize('defect', [
    'mixed-from', 'dated-from', 'empty-from', 'boolean-from', 'missing-to',
    'empty-to', 'dated', 'short', 'missing-code', 'duplicate', 'prefixed',
    'wrong-type', 'absent', 'failed', 'missing-provider',
])
def test_v9_missing_start_refuses_unreviewed_catalog_profiles(monkeypatch, defect):
    raw, record, forms = inputs(monkeypatch, live_validity=True, defect=defect)
    forms[0]['projection']['kind'] = projection.INDUK_LIVE_KIND
    _, section, report = decode(raw, record, forms)
    assert report['rate_source'] is None
    assert not any(f['field'] == 'TaxRate' for f in section['fields'])
    assert not any(e.get('source') == 'rate-catalog' for e in report['values'])


@pytest.mark.parametrize('kind', [
    projection.INDUK_RATE_KIND, projection.INDUK_INDEPENDENT_KIND,
])
def test_missing_start_does_not_expand_legacy_rate_descriptors(monkeypatch, kind):
    raw, record, forms = inputs(monkeypatch, live_validity=True)
    forms[0]['projection']['kind'] = kind
    _, section, report = decode(raw, record, forms)
    assert report['rate_source'] is None
    assert not any(f['field'] == 'TaxRate' for f in section['fields'])


@pytest.mark.parametrize('defect', ['null-instead-of-missing', 'drop-validity', 'wrong-path',
                                    'wrong-sequence', 'presence-marker', 'extra-validity'])
def test_v9_independent_contract_rejects_changed_validity_receipt(monkeypatch, defect):
    raw, record, forms = inputs(monkeypatch, live_validity=True)
    forms[0]['projection']['kind'] = projection.INDUK_LIVE_KIND
    result, _, report = decode(raw, record, forms)
    entry = next(e for e in report['values'] if e.get('source') == 'rate-catalog'
                 and e['path'][-1] == 'ValidFrom')
    if defect == 'null-instead-of-missing':
        entry['type'] = 'null'
    elif defect == 'drop-validity':
        report['values'].remove(entry)
    elif defect == 'wrong-path':
        entry['path'][2] = (entry['path'][2] + 1) % 4
    elif defect == 'wrong-sequence':
        entry['response_sequence'] = 3
    elif defect == 'presence-marker':
        report['rate_source']['valid_from_presence'] = 'null'
    else:
        report['values'].append(deepcopy(entry))
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


def test_v9_missing_start_changed_snapshot_is_still_fatal(monkeypatch):
    raw, record, forms = inputs(monkeypatch, live_validity=True, defect='changed-snapshot')
    forms[0]['projection']['kind'] = projection.INDUK_LIVE_KIND
    with pytest.raises(adapter.JsonSafetyError):
        adapter.adapt_corporate_detail(iter(raw), record, corpus.SCOPE, forms)


def test_rotated_providers_are_reviewed_for_induk_only():
    prefix = adapter.ORIGIN + '/returnsheets/id-ID/'
    providers = {
        prefix + '525.98aaab04bf61e25a.js':
            'cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239',
        prefix + 'main.56a6958fa8bb8c88.js':
            '7aff60dd70bb9fdd3c743ad5ea461bd2df6a2b9e85625a168714d374c0bb8055',
        prefix + 'vendor.090ea4e2199d5b65.js':
            'dc8528623b2fc4b6ce3503734f1f2c45a2ac0015985f034101c6157e923cae50',
    }
    assert induk_slice.induk_rate_reviewed(providers)
    assert not induk_slice.induk_rate_reviewed(providers, kind=projection.INDUK_INDEPENDENT_KIND)
    assert not l10c_slice.l10c_controls_reviewed(providers)
    assert not induk_slice.induk_rate_reviewed({**providers, prefix + 'vendor.090ea4e2199d5b65.js': 'a' * 64})
