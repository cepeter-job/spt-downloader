"""Final L4 completeness contracts on synthetic originals; hosted runners only."""
from copy import deepcopy

import pytest

import coretax_browser as driver
import coretax_corporate_projection_l4 as l4_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_l4_populated_native import DETAIL, populated_bindings, adapt as adapt_populated
from test_corporate_l4_projection import observed, packets, root, request, footer, GRID, FOOTER, adapt
from test_corporate_l7_native import selected


def populated_case():
    forms = populated_bindings()
    forms[0]['projection'] = corpus.induk_projection(route=DETAIL)
    result = adapt_populated(forms=forms)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    return result, forms


def parts(result):
    section = next(s for s in result['sections'] if s['name'] == 'L4')
    report = next(p for p in result['provenance']['projections'] if p['form'] == 'L4')
    return section, report, result['provenance']['field_contracts']['L4']


@pytest.mark.parametrize('defect', [
    'missing-contract', 'unknown-kind', 'duplicate-report', 'duplicate-section',
    'wrong-version', 'wrong-primary', 'missing-table', 'duplicate-table',
    'missing-a-row', 'missing-b-row', 'consistent-short-a', 'missing-cell',
    'changed-cell', 'changed-b-cell', 'changed-footer', 'changed-footer-in-both',
    'wrong-span', 'wrong-header', 'added-field', 'missing-grid-envelope',
    'missing-grid-value', 'missing-metadata', 'missing-b-value', 'missing-reference',
    'missing-catalog-inventory', 'missing-root-total', 'missing-footer-value',
    'changed-type', 'all-grid-wrong-sequence', 'missing-page', 'wrong-offset',
    'wrong-total', 'wrong-query', 'wrong-event-status', 'wrong-coverage',
    'missing-footer-binding', 'wrong-footer-query', 'wrong-b-count',
    'wrong-b-state', 'malformed-contract',
])
def test_l4_rejects_incomplete_populated_dto(defect):
    result, forms = populated_case()
    section, report, contract = parts(result)
    a, b = section['tables']
    values = report['values']
    if defect == 'missing-contract':
        result['provenance'].pop('field_contracts')
    elif defect == 'unknown-kind':
        report['kind'] = 'unreviewed'
    elif defect == 'duplicate-report':
        result['provenance']['projections'].append(deepcopy(report))
    elif defect == 'duplicate-section':
        result['sections'].append(deepcopy(section))
    elif defect == 'wrong-version':
        contract['version'] = True
    elif defect == 'wrong-primary':
        contract['primary_sequence'] = 2
    elif defect == 'missing-table':
        section['tables'].pop()
    elif defect == 'duplicate-table':
        section['tables'].append(deepcopy(b))
    elif defect == 'missing-a-row':
        a['rows'].pop(0)
    elif defect == 'missing-b-row':
        b['rows'].pop(0)
    elif defect == 'consistent-short-a':
        a['rows'].pop(0)
        a['body_row_count'] -= 1
        a['source_total'] -= 1
    elif defect == 'missing-cell':
        a['rows'][0].pop()
    elif defect == 'changed-cell':
        a['rows'][0][4] = '999'
    elif defect == 'changed-b-cell':
        b['rows'][0][4] = '999'
    elif defect == 'changed-footer':
        a['footer'] = [['TOTAL', '0', '', '0']]
    elif defect == 'changed-footer-in-both':
        a['footer'][0][1] = a['rows'][-1][1] = '0'
    elif defect == 'wrong-span':
        b['footer_spans'][0][1] = 2
    elif defect == 'wrong-header':
        a['headers'][0] = 'WRONG'
    elif defect == 'added-field':
        section['fields'].append({'field': 'synthetic', 'value': 'x'})
    elif defect == 'missing-grid-envelope':
        values.remove(next(e for e in values if e.get('rule') == 'original-grid-envelope'))
    elif defect == 'missing-grid-value':
        values.remove(next(e for e in values if e.get('source') == 'grid' and 'column' in e.get('destination', {})))
    elif defect == 'missing-metadata':
        values.remove(next(e for e in values if e.get('rule') == 'original-unused-row-metadata'))
    elif defect == 'missing-b-value':
        values.remove(next(e for e in values if e.get('source') == 'current' and 'row' in e.get('destination', {})))
    elif defect == 'missing-reference':
        values.remove(next(e for e in values if 'source' not in e and 'row' in e.get('destination', {})))
    elif defect == 'missing-catalog-inventory':
        values.remove(next(e for e in values if 'reference' in e.get('destination', {})))
    elif defect == 'missing-root-total':
        values.remove(next(e for e in values if e.get('rule') == 'original-stored-total'))
    elif defect == 'missing-footer-value':
        values.remove(next(e for e in values if e.get('source') == 'footer'))
    elif defect == 'changed-type':
        next(e for e in values if e.get('type') == 'number')['type'] = 'string'
    elif defect == 'all-grid-wrong-sequence':
        for e in values:
            if e.get('source') == 'grid':
                e['response_sequence'] = 99
    elif defect == 'missing-page':
        contract['pages'].pop()
    elif defect == 'wrong-offset':
        contract['pages'][1]['offset'] = 9
    elif defect == 'wrong-total':
        contract['pages'][0]['total'] = 11
    elif defect == 'wrong-query':
        forms[1]['grids'][0]['pages'][0]['request_json']['First'] = 1
    elif defect == 'wrong-event-status':
        next(e for e in result['provenance']['events'] if e['sequence'] == contract['pages'][0]['sequence'])['status'] = 400
    elif defect == 'wrong-coverage':
        next(g for g in result['coverage']['grids'] if g['name'] == l4_slice.L4_GRID_NAME)['received'] = 1
    elif defect == 'missing-footer-binding':
        contract['footers'].clear()
    elif defect == 'wrong-footer-query':
        contract['footers'][0]['query_digest'] = '0' * 64
    elif defect == 'wrong-b-count':
        contract['excluded']['rows'] = 1
    elif defect == 'wrong-b-state':
        contract['excluded']['state'] = 'null'
    elif defect == 'malformed-contract':
        result['provenance']['field_contracts']['L4'] = None
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


@pytest.mark.parametrize('excluded', [None, []])
@pytest.mark.parametrize('defect', [None, 'missing-contract', 'missing-zero-page', 'fabricated-row', 'missing-footer'])
def test_l4_positive_empty_completeness(excluded, defect):
    forms = observed()
    result = adapt(forms, raw=packets(root(ListOfIncomeExcludedFromIncomeTax=excluded)))
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    section, _, contract = parts(result)
    assert contract['excluded']['state'] == ('null' if excluded is None else 'array')
    assert [t['body_row_count'] for t in section['tables']] == [0, 0]
    assert len(contract['pages']) == 1 and contract['pages'][0]['total'] == 0
    if defect == 'missing-contract':
        result['provenance'].pop('field_contracts')
    elif defect == 'missing-zero-page':
        contract['pages'].clear()
    elif defect == 'fabricated-row':
        section['tables'][0]['rows'].insert(0, [''] * 7)
    elif defect == 'missing-footer':
        section['tables'][1]['footer'].clear()
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result) is (defect is None)


def test_l4_requires_each_authoritative_footer_sequence():
    forms, raw = observed(), packets()
    query = {'ReturnSheetRecordId': corpus.RECORD_ID, 'PeriodYear': '2025'}
    forms[1]['dependencies'].append({'endpoint': FOOTER, 'request_json': query})
    raw.append(corpus.packet({'IsSuccessful': True, 'Payload': footer()}, 4, endpoint=FOOTER, request=query))
    result = adapt(forms, raw=raw)
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    _, report, contract = parts(result)
    assert [item['sequence'] for item in contract['footers']] == [3, 4]
    report['values'] = [entry for entry in report['values'] if entry['response_sequence'] != 4]
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


def test_l4_refuses_rebinding_page_to_identical_request():
    forms, raw = observed(), packets()
    raw.append(corpus.packet({'IsSuccessful': True, 'Payload': {'TotalRecords': 0, 'Data': [], 'Index': None}},
                             4, endpoint=GRID, request=request()))
    result = adapt(forms, raw=raw)
    assert result['eligible'], result['reason']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)
    result['provenance']['field_contracts']['L4']['pages'][0]['sequence'] = 4
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


def test_l4_original_contract_catches_projector_omission(monkeypatch):
    original = l4_slice.project_l4

    def omit(*args, **kwargs):
        result = original(*args, **kwargs)
        result['tables'][1]['rows'][0][4] = ''
        result['provenance'].remove(next(e for e in result['provenance']
            if e.get('destination') == {'table': l4_slice.L4_EXCLUDED_TABLE, 'row': 0, 'column': 4}))
        return result

    monkeypatch.setattr(l4_slice, 'project_l4', omit)
    forms = populated_bindings()
    forms[0]['projection'] = corpus.induk_projection(route=DETAIL)
    result = adapt_populated(forms=forms)
    assert result['eligible'] and result['coverage']['complete']
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


@pytest.mark.parametrize('mode,used', [('json-first', 'dom'), ('json-only', 'none')])
@pytest.mark.parametrize('defect', ['missing-row', 'missing-evidence', 'missing-contract'])
def test_l4_preserves_whole_record_dispatch(monkeypatch, mode, used, defect):
    result, forms = populated_case()
    section, report, _ = parts(result)
    if defect == 'missing-row':
        section['tables'][0]['rows'].pop(0)
    elif defect == 'missing-evidence':
        report['values'].pop()
    else:
        result['provenance'].pop('field_contracts')
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert not adapter.has_audit_dump_tables(result['sections'], provenance=result['provenance'])
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)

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
        pytest.fail('Incomplete L4 reached native publication')

    monkeypatch.setattr(driver, 'observe_corporate_forms', lambda *args, **kwargs: forms)
    monkeypatch.setattr(adapter, 'adapt_corporate_detail', lambda *args, **kwargs: result)
    monkeypatch.setattr(driver, 'capture_detail', dom)
    monkeypatch.setattr(driver, 'capture_financial_detail', unexpected_financial)
    monkeypatch.setattr(driver.diagnostics, 'record', lambda event, **kwargs: events.append((event, kwargs)))
    actual = driver._hybrid_detail(page, record, corpus.SCOPE, None, Capture(), 1, None, detail_source=mode)
    audit = actual['detail_source']
    assert audit['used'] == used and audit['coverage']['complete'] is True
    assert audit['projection']['complete'] is False
    assert dom_calls == ([True] if mode == 'json-first' else [])
    assert actual['sections'] == ([sentinel] if mode == 'json-first' else [])
    assert actual['capture_complete'] is (mode == 'json-first')
    assert any(event == 'detail.source' and data.get('source_reason') == 'projection_incomplete'
               for event, data in events)
