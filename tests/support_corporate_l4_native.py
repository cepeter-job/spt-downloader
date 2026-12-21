"""Shared synthetic L4 native builders (no fixture or test import cycle)."""

import coretax_corporate_projection as projection
import support_json_corpus as corpus
from support_corporate_l3_native import packet
from test_corporate_l1d_native import DETAIL, packet as primary_packet
from test_corporate_l4_populated import KINDS, LABELS
from test_corporate_l4_projection import ROOT, ROW, B_ROW, root, footer


def request(**overrides):
    return {'ReturnSheetRecordId': corpus.RECORD_ID, 'LanguageId': 'id-ID', 'First': 0,
            'Rows': 10, 'SortField': '', 'SortOrder': 1, 'Filters': [],
            'PeriodYear': str(corpus.SCOPE[1]), **overrides}

GRID, FOOTER = projection.CORPORATE_L4_GRID_URL, projection.CORPORATE_L4_FOOTER_URL
REFS = {kind: corpus.ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind for kind in KINDS}


def original_packets():
    current = corpus.current_form()
    current[ROOT] = root(TotalTaxBase=12000, TotalFinalIncomeTaxPayable=240,
        TotalGrossIncome=1000.5, ListOfIncomeExcludedFromIncomeTax=[{**B_ROW, 'GrossIncome': 500.25}] * 2)
    value = {'IsSuccessful': True, 'Payload': {'TIN': corpus.NPWP, 'PeriodYear': 2025,
        'IsDraft': True, 'ReturnSheetStatusCode': 'SUBMITTED', 'ReturnSheetModel': 'NORMAL',
        'PreviousFormData': None, 'LastSubmittedFormData': None, 'CurrentFormData': corpus.wire(current)}}
    values = [primary_packet(value)]
    for first, count in ((0, 10), (10, 2)):
        values.append(packet({'IsSuccessful': True, 'Payload': {'TotalRecords': 12,
            'Data': [ROW] * count, 'Index': None}}, len(values) + 1, GRID, request(First=first)))
    values.append(packet({'IsSuccessful': True, 'Payload': footer(TaxBase=12000, IncomeTax=240)},
        4, FOOTER, {'ReturnSheetRecordId': corpus.RECORD_ID, 'PeriodYear': '2025'}))
    for kind, endpoint in REFS.items():
        values.append(packet({'IsSuccessful': True, 'Payload': [{'ReferenceDataType': kind,
            'language': 'id-ID', 'Details': [{'Code': code, 'CodeDescription': text,
                'ValidFrom': None, 'ValidTo': None, 'ParameterData': '{}'}
                for code, text in LABELS[kind].items()]}]}, len(values) + 1, endpoint, None, method='GET'))
    for item in values:
        context = item['context']
        context['clock_interval'] = {'attempt': context['attempt'], 'start_ms': 1735689600000,
                                     'end_ms': 1735689601000, 'timezone': 'Asia/Jakarta'}
        context['corporate_reference_providers'] = {'kind': 'corporate-reference-providers-v1',
            'attempt': context['attempt'], 'record_id': context['record_id'],
            'source_url': context['component_lifetime']['source_url'], 'detail_url': DETAIL,
            'builds': dict(projection.L4_POPULATED_BUILD_DIGESTS)}
    return values
