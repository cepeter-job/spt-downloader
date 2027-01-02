"""Two source-reviewed L4 singleton transports; hosted execution only."""
from copy import deepcopy

import pytest

import coretax_corporate_projection_l11c as l11c_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_json_capture import Page, SCOPE
from test_corporate_component_lifetime import selected, DETAIL
from test_corporate_l7_native import bindings, packet as primary, selected as corpus_record
from test_corporate_l3_native import packet

from support_corporate_native import assert_catalog_custody, assert_catalog_transport_refused


BASE = corpus.ORIGIN + '/referencedata/api/currentreferencedata/id-ID/'
KINDS = ('TAX_OBJECT_CODE', 'INCOME_EXCLUDED_FROM_TAX_FOR_CIT')


def catalog(kind):
    return [{'ReferenceDataType': kind, 'language': 'id-ID', 'Details': [
        {'Code': 'SYN_CODE', 'CodeDescription': 'Z SYNTHETIC', 'ValidTo': None},
        {'Code': 'SYN_CODE', 'CodeDescription': 'A SYNTHETIC', 'ValidTo': None}]}]


@pytest.mark.parametrize('kind', KINDS)
def test_l4_singleton_capture_and_shared_order_preserve_original_bytes(tmp_path, kind):
    raw = assert_catalog_custody(
        tmp_path, record=selected(), page_type=Page, detail_url=DETAIL, scope=SCOPE,
        base=BASE, kind=kind, catalog_rows=catalog(kind))
    other = packet({'IsSuccessful': True, 'Payload': catalog(kind)}, 2, BASE + kind, None, method='GET')
    other['context'].pop('component_lifetime')
    result = adapter.adapt_corporate_detail([primary(), other], corpus_record(), corpus.SCOPE, bindings())
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert adapter.CORPORATE_REFERENCE_REQUESTS[BASE + kind] == (kind,)
    value = adapter._corporate_json(raw)['Payload']
    before = deepcopy(value)
    projected = l11c_slice._project_corporate_catalog(value, kind=kind)
    assert projected['lookups'] == {'SYN_CODE': 'A SYNTHETIC'}
    assert projected['selected']['SYN_CODE']['path'] == [0, 'Details', 1, 'CodeDescription']
    assert projected['requires_vendor'] and value == before


@pytest.mark.parametrize('kind', KINDS)
@pytest.mark.parametrize('defect', ['batch', 'checksum', 'query', 'slash', 'encoded', 'locale',
    'post', 'body', 'subframe', 'other-tax', 'other-sheet', 'foreign-tab', 'resource', 'description'])
def test_l4_transport_variants_are_never_observed_or_read(tmp_path, kind, defect):
    assert_catalog_transport_refused(
        tmp_path, record=selected(), page_type=Page, detail_url=DETAIL, scope=SCOPE,
        base=BASE, kind=kind, defect=defect)


@pytest.mark.parametrize('kind', KINDS)
def test_l4_adapter_requires_explicit_original_no_body_fact(kind):
    other = packet({'IsSuccessful': True, 'Payload': catalog(kind)}, 2, BASE + kind, None, method='GET')
    other['context'].pop('component_lifetime')
    del other['context']['request_json']
    with pytest.raises(adapter.JsonSafetyError, match='unsafe'):
        adapter.adapt_corporate_detail([primary(), other], corpus_record(), corpus.SCOPE, [])
