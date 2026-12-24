"""Shared synthetic L3 native builders (no fixture or test import cycle)."""
from copy import deepcopy

import support_json_corpus as corpus
import support_corporate_native as shared
from test_corporate_l1d_native import DETAIL, packet as fresh_packet
from test_corporate_l11c_native import L11C_PINS
from test_corporate_l3_projection import ROOT, HEADERS, SPANS, LABELS, inputs
from test_corporate_l7_native import bindings as old_bindings


GRID = corpus.ORIGIN + '/returnsheet/api/loadcit/l3-table-b-grid'
FOOTER = GRID + '/footer'
REFERENCES = {kind: corpus.ORIGIN + '/referencedata/api/currentreferencedata/id-ID/' + kind
              for kind in LABELS}
OWNERS = ['rsh-citr-l3-grid1', 'rshshr-citr-l3-grid2']
GROUPS = ['A. PENGHASILAN DARI LUAR NEGERI', 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN']


def request(first, record_id=None):
    return shared.request(first, record_id=record_id, period_year='2025',
                          sort_field='WithholdingSlipsDate')


def envelope(model='Normal', form=None, record_id=None):
    root = corpus.current_form()
    if record_id is not None:
        root['ReturnSheetRecordIdentifier'] = record_id
    root['MainFormData']['IsIncomeTaxOverseas'] = 1
    root[ROOT] = inputs()[0] if form is None else form
    return shared.envelope(root, model=model, extra={'IsIncomeTaxOverseas': 1})


def catalog(kind):
    return shared.catalog(kind, LABELS[kind].items())


def packet(value, sequence, endpoint, body, *, method='POST', status=200):
    item = corpus.packet(value, sequence, endpoint=endpoint, request=body, status=status)
    item['context'].update(frame_url=DETAIL, method=method,
                          component_lifetime=deepcopy(fresh_packet()['context']['component_lifetime']))
    return item


def packets(model='Normal', *, form=None, record_id=None):
    _, pages, footer = inputs()
    values = [fresh_packet(envelope(model, form, record_id)),
        packet({'IsSuccessful': True, 'Payload': footer}, 2, FOOTER,
               {'ReturnSheetRecordId': record_id or corpus.RECORD_ID})]
    for index, page in enumerate(pages):
        values.append(packet({'IsSuccessful': True, 'Payload': {
            'TotalRecords': page['total'], 'Data': page['data']}}, index + 3, GRID,
            request(page['offset'], record_id)))
    values.extend(packet({'IsSuccessful': True, 'Payload': catalog(kind)}, index + 5,
                         url, None, method='GET') for index, (kind, url) in enumerate(REFERENCES.items()))
    return values


def bindings():
    return [old_bindings()[0], {'name': 'L3', 'paths': [[ROOT]], 'grids': [],
        'responses': [{'name': 'L3/domestic', 'endpoint': GRID, 'requests': [request(0), request(10)]}],
        'dependencies': [{'endpoint': FOOTER, 'request_json': {'ReturnSheetRecordId': corpus.RECORD_ID}}],
        'projection': {'kind': 'corporate-l3-v1', 'builds': dict(L11C_PINS), 'route': DETAIL,
            'locale': 'id-ID', 'timezone': 'Asia/Jakarta',
            'references': [{'endpoint': url, 'method': 'GET', 'sequences': [index + 5]}
                           for index, url in enumerate(REFERENCES.values())],
            'tables': [{'component': owner, 'headers': list(HEADERS[index]),
                'footer_spans': deepcopy(SPANS[index]),
                'source_structure': {'form': 'L3', 'component': owner, 'groups': [GROUPS[index]]}}
                for index, owner in enumerate(OWNERS)]}}]
