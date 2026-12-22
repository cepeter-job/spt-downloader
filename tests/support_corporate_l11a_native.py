"""Shared synthetic L11-A native builders (no fixture or test import cycle)."""
from copy import deepcopy

import support_json_corpus as corpus
from support_corporate_l3_native import packet
from test_corporate_l11a_projection import (ROOT, HEADERS, TYPES, LABELS, ENDPOINTS,
                                          CAPTIONS,  # noqa: F401 - re-exported for the observer fixture.
                                          inputs)
from test_corporate_l11c_native import L11C_PINS
from test_corporate_l1d_native import DETAIL, packet as fresh_packet
from test_corporate_l7_native import bindings as old_bindings


BASE = corpus.ORIGIN + '/referencedata/api/currentreferencedata/id-ID/'
REFERENCES = {kind: BASE + kind for kind in TYPES}
PAIR = BASE + 'DEDUCTION_METHOD,TYPE_OF_FULFILLMENT'
GRIDS = {name: corpus.ORIGIN + '/returnsheet/api/loadcit/' + name for name in ENDPOINTS}
OWNERS = ['rshshr-citr-l11a-grid1', 'rshshr-citr-l11a-grid2', 'rshshr-citr-l11a-grid3',
          'rsh-citr-l11a-grid4', 'rshshr-citr-l11a-grid5']
GROUPS = [
    ['I. DAFTAR NOMINATIF BIAYA PROMOSI DAN PENJUALAN, SERTA PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN'],
    ['II. DAFTAR NOMINATIF BIAYA ENTERTAINMENT'],
    ['III. DAFTAR PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH'],
    ['IV. RINCIAN BAGI WAJIB PAJAK PEMBERI NATURA DAN/ATAU KENIKMATAN',
     'IV.A DAFTAR SARANA DAN FASILITAS SERTA PENYUSUTANNYA'],
    ['V. DAFTAR DEBITUR NON-PERFORMING LOAN']]


def request(first):
    return {'ReturnSheetRecordId': corpus.RECORD_ID, 'First': first, 'Rows': 10,
            'SortField': '', 'SortOrder': 1, 'Filters': [], 'LanguageId': 'id-ID'}


def envelope(model='Normal', form=None, *, previous=None):
    root = corpus.current_form()
    root['MainFormData']['IsDeclareEntertainmentExpense'] = 1
    root[ROOT] = inputs()[0] if form is None else form
    return {'IsSuccessful': True, 'Payload': {'TIN': corpus.NPWP, 'PeriodYear': 2025,
        'IsDraft': True, 'ReturnSheetStatusCode': 'SUBMITTED', 'IsDeclareEntertainmentExpense': 1,
        'ReturnSheetModel': 'NORMAL' if model == 'Normal' else 'AMENDMENT',
        'PreviousFormData': previous, 'LastSubmittedFormData': None,
        'CurrentFormData': corpus.wire(root)}}


def catalog(kind):
    return {'ReferenceDataType': kind, 'language': 'id-ID', 'Details': [
        {'Code': code, 'CodeDescription': text, 'ValidFrom': None, 'ValidTo': None}
        for code, text in LABELS[kind].items()]}


def transports(transport='singletons'):
    if transport == 'none':
        return []
    if transport == 'singletons':
        return [(url, [kind]) for kind, url in REFERENCES.items()]
    if transport == 'pair-overlap':
        return transports('pair-reordered') + [(REFERENCES[TYPES[4]], [TYPES[4]])]
    return [(REFERENCES[kind], [kind]) for kind in TYPES[:3]] + [
        (PAIR, TYPES[3:] if transport == 'pair' else list(reversed(TYPES[3:])))]


def packets(model='Normal', transport='singletons', *, form=None, pages=None, previous=None):
    pages = inputs()[1] if pages is None else pages
    raw = [fresh_packet(envelope(model, form, previous=previous))]
    for endpoint, values in pages.items():
        for page in values:
            raw.append(packet({'IsSuccessful': True, 'Payload': {
                'Data': page['data'], 'TotalRecords': page['total']}}, len(raw) + 1,
                GRIDS[endpoint], {**request(page['offset']), 'Rows': page['rows']}))
    for url, kinds in transports(transport):
        raw.append(packet({'IsSuccessful': True, 'Payload': [catalog(kind) for kind in kinds]},
                          len(raw) + 1, url, None, method='GET'))
    return raw


def bindings(transport='singletons', *, pages=None):
    pages = inputs()[1] if pages is None else pages
    sequence = 2 + sum(len(values) for values in pages.values())
    refs = [{'endpoint': url, 'method': 'GET', 'sequences': [sequence + index]}
            for index, (url, _) in enumerate(transports(transport))]
    return [old_bindings()[0], {'name': 'L11-A', 'paths': [[ROOT]], 'grids': [],
        'responses': [{'name': 'L11-A/' + endpoint, 'endpoint': GRIDS[endpoint],
                       'requests': [{**request(page['offset']), 'Rows': page['rows']} for page in values]}
                      for endpoint, values in pages.items()],
        'projection': {'kind': 'corporate-l11a-v1', 'builds': dict(L11C_PINS), 'route': DETAIL,
            'locale': 'id-ID', 'timezone': 'Asia/Jakarta', 'references': refs,
            'tables': [{'component': owner, 'headers': list(HEADERS[index]), 'footer_spans': [],
                'source_structure': {'form': 'L11-A', 'component': owner, 'groups': list(GROUPS[index])}}
                       for index, owner in enumerate(OWNERS)]}}]


def replace_payload(raw, index, payload, *, status=200):
    context = raw[index]['context']
    raw[index] = packet({'IsSuccessful': status == 200, 'Payload': payload}, context['sequence'],
        context['url'], context.get('request_json'), method=context['method'], status=status)


def entertainment_inputs():
    form, populated = inputs()
    form['Facilities'] = None
    rows = populated[ENDPOINTS[1]][0]['data']
    rows[1]['Description'] = 'SYNTHETIC LAST'
    pages = {endpoint: [{'offset': 0, 'rows': 10, 'total': 0, 'data': []}] for endpoint in ENDPOINTS}
    pages[ENDPOINTS[1]] = [
        {'offset': 0, 'rows': 10, 'total': 11, 'data': [deepcopy(rows[0]) for _ in range(10)]},
        {'offset': 10, 'rows': 10, 'total': 11, 'data': [rows[1]]},
    ]
    return form, pages
