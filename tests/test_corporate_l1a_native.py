"""Synthetic packet admission and canonical L1-A contract checks."""
from copy import deepcopy
import json

import pytest

import coretax_browser as driver
from coretax_json import adapt_corporate_detail
import support_json_corpus as corpus
from test_corporate_l1d_native import envelope, packet, DETAIL
from test_corporate_l1a_projection import source
from test_corporate_l1d_projection import HEADERS, SPANS
from test_corporate_l7_native import selected, bindings as previous_bindings
from test_corporate_l11c_native import L11C_PINS


def scenario():
    raw = envelope()
    form = json.loads(raw['Payload']['CurrentFormData'])
    del form['L1dFormData']
    form['L1aFormData'] = source()
    form['MainFormData'].update(BusinessClassification='BC01', TaxYear=2025, Tin=corpus.NPWP)
    raw['Payload']['CurrentFormData'] = corpus.wire(form)
    del raw['Payload']['BusinessClassification']
    binding = {'name': 'L1-A', 'paths': [['L1aFormData']], 'projection': {
        'kind': 'corporate-l1a-submitted-v1', 'builds': dict(L11C_PINS), 'route': DETAIL,
        'locale': 'id-ID', 'timezone': 'Asia/Jakarta', 'visibility_binding': 'current-induk-enabled-v1',
        'tables': [{'form': 'L1-A', 'component': f'rsh-citr-l1a-grid{i + 1}',
                    'groups': ['A. LAPORAN LABA RUGI' if i == 0 else 'B. LAPORAN POSISI KEUANGAN'],
                    'headers': HEADERS[i], 'footer_spans': SPANS[i], 'body_rows': count}
                   for i, count in enumerate((47, 33, 29))]}}
    return raw, [previous_bindings()[0], binding]


def test_original_l1a_packet_admits_only_intact_rows_and_provenance():
    raw, observed = scenario()
    result = adapt_corporate_detail([packet(raw)], selected(), corpus.SCOPE, observed)
    assert result['eligible'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=observed, decoded=result)
    damaged = deepcopy(result)
    section = next(s for s in damaged['sections'] if s['name'] == 'L1-A')
    assert [table['body_row_count'] for table in section['tables']] == [47, 33, 29]
    section['tables'][1]['rows'][1][2] = 'Rp. | 7'
    assert not driver._reviewed_corporate_field_contracts_complete(forms=observed, decoded=damaged)


@pytest.mark.parametrize(('l1d', 'eligible'), [(None, True), ({}, False), ({'Evidence': 'SYNTHETIC'}, False)])
def test_l1a_only_requires_absent_or_null_l1d_source(l1d, eligible):
    raw, observed = scenario()
    form = json.loads(raw['Payload']['CurrentFormData'])
    form['L1dFormData'] = l1d
    raw['Payload']['CurrentFormData'] = corpus.wire(form)
    result = adapt_corporate_detail([packet(raw)], selected(), corpus.SCOPE, observed)
    assert result['eligible'] is eligible, result['reason']
    if eligible:
        assert not any(section['name'] == 'L1-D' for section in result['sections'])
        assert driver._reviewed_corporate_field_contracts_complete(forms=observed, decoded=result)
    else:
        assert 'unmapped_corporate_source_subtree' in result['reason']


@pytest.mark.parametrize('fault', ['component_lifetime', 'owner', 'count', 'migrated', 'classification'])
def test_l1a_rejects_unverified_contract(fault):
    raw, observed = scenario()
    tables = observed[1]['projection']['tables']
    if fault == 'owner':
        tables[0]['component'] = 'rsh-citr-l1d-grid1'
    elif fault == 'count':
        tables[2]['body_rows'] += 1
    elif fault == 'migrated':
        raw['Payload']['IsMigrated'] = True
    elif fault == 'classification':
        raw['Payload']['BusinessClassification'] = 'BC04'
    item = packet(raw)
    if fault == 'component_lifetime':
        del item['context']['component_lifetime']
    result = adapt_corporate_detail([item], selected(), corpus.SCOPE, observed)
    assert not result['eligible']
