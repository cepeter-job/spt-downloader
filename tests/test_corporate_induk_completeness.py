"""Reviewed Induk source completeness; worksheet mapping remains partial."""
from copy import deepcopy

import pytest

import coretax_browser as driver
import coretax_corporate_projection_induk as induk_slice
import coretax_json as adapter
import support_json_corpus as corpus
from test_corporate_induk_submitted import adapt, bindings, packet, source
from test_corporate_induk_inactive import inactive_binding, run_adapter
from test_corporate_l7_native import selected


def complete(result, forms):
    return driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=result)


def case(profile):
    if profile == 'identity':
        forms = corpus.observed()
        result = adapter.adapt_corporate_detail(iter([corpus.primary()]), corpus.selected_record(),
                                                corpus.SCOPE, forms)
    elif profile == 'submitted':
        forms = bindings()
        result = adapt(packet(source(NetIncomeBeforeTax=-12345, InstallmentOfIncome=None)), forms)
    elif profile == 'inactive':
        forms = inactive_binding()
        result = run_adapter(observed=forms)
    elif profile == 'active-v3':
        forms = inactive_binding()
        value = source()
        result = run_adapter(value, forms)
    else:
        raise AssertionError('Unknown test profile')
    assert result['eligible'] and result['coverage']['complete'], result['reason']
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert complete(result, forms)
    assert result['sections'][0]['projection_complete'] is False
    return result, forms


def parts(result):
    return (result['sections'][0], result['provenance']['projections'][0],
            result['provenance']['field_contracts']['Induk'])


@pytest.mark.parametrize('profile', ['identity', 'submitted', 'inactive', 'active-v3'])
@pytest.mark.parametrize('defect', [None, 'missing-contract', 'missing-field', 'changed-field',
    'duplicate-field', 'missing-evidence', 'wrong-sequence', 'wrong-container',
    'missing-raw-row', 'changed-raw-row', 'wrong-kind', 'wrong-version',
    'wrong-identity-state', 'wrong-primary', 'wrong-event-request',
    'claimed-complete-mapping', 'wrong-inactive-profile'])
def test_induk_reviewed_profiles_require_original_fields_and_custody(profile, defect):
    result, forms = case(profile)
    section, report, contract = parts(result)
    values = report['values']
    if defect == 'missing-contract':
        result['provenance']['field_contracts'].pop('Induk')
    elif defect == 'missing-field':
        section['fields'].pop()
    elif defect == 'changed-field':
        section['fields'][0]['value'] = 'WRONG'
    elif defect == 'duplicate-field':
        section['fields'].append(deepcopy(section['fields'][0]))
    elif defect == 'missing-evidence':
        values.pop()
    elif defect == 'wrong-sequence':
        for entry in values:
            entry['response_sequence'] = 99
    elif defect == 'wrong-container':
        values[0]['container'] = ['Payload']
    elif defect == 'missing-raw-row':
        section['tables'][0]['rows'].pop()
    elif defect == 'changed-raw-row':
        section['tables'][0]['rows'][0][2] = 'WRONG'
    elif defect == 'wrong-kind':
        report['kind'] = 'unknown'
    elif defect == 'wrong-version':
        contract['version'] = True
    elif defect == 'wrong-identity-state':
        state = contract['identity_states'][0]
        state['state'] = 'null' if state['state'] != 'null' else 'present'
    elif defect == 'wrong-primary':
        contract['primary_sequence'] = 99
    elif defect == 'wrong-event-request':
        next(e for e in result['provenance']['events'] if e['sequence'] == 1)['request_json'] = {}
    elif defect == 'claimed-complete-mapping':
        section['projection_complete'] = True
    elif defect == 'wrong-inactive-profile':
        contract['inactive_profile'] = not contract['inactive_profile']
    assert complete(result, forms) is (defect is None)


@pytest.mark.parametrize('state', ['missing', 'null', 'blank', 'present'])
def test_induk_optional_identity_state_is_original(state):
    root = corpus.current_form()
    main = root['MainFormData']
    main.pop('TinAccountant', None)
    if state != 'missing':
        main['TinAccountant'] = {'null': None, 'blank': '  ', 'present': '0000000000000009'}[state]
    forms = corpus.observed()
    result = adapter.adapt_corporate_detail(iter([corpus.primary(root)]), corpus.selected_record(),
                                            corpus.SCOPE, forms)
    assert result['eligible'], result['reason']
    assert complete(result, forms)
    section, _, contract = parts(result)
    assert next(s for s in contract['identity_states'] if s['field'] == 'TinAccountant')['state'] == state
    assert any(f['field'] == 'TinAccountant' for f in section['fields']) is (state == 'present')


@pytest.mark.parametrize('profile', ['identity', 'submitted'])
def test_induk_contract_catches_projector_omission(monkeypatch, profile):
    original = induk_slice.project_induk

    def omit(*args, **kwargs):
        result = original(*args, **kwargs)
        result['fields'].pop()
        result['provenance'].pop()
        return result

    monkeypatch.setattr(induk_slice, 'project_induk', omit)
    if profile == 'identity':
        forms = corpus.observed()
        result = adapter.adapt_corporate_detail(iter([corpus.primary()]), corpus.selected_record(),
                                                corpus.SCOPE, forms)
    else:
        forms = bindings()
        result = adapt(observed=forms)
    assert result['eligible'] and result['coverage']['complete']
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert not complete(result, forms)


@pytest.mark.parametrize('mode,used', [('json-first', 'dom'), ('json-only', 'none')])
def test_induk_missing_reviewed_amount_refuses_whole_record(monkeypatch, mode, used):
    result, forms = case('submitted')
    section, _, _ = parts(result)
    section['fields'].pop()
    assert driver._corporate_contract_complete(forms=forms, decoded=result)
    assert not adapter.has_audit_dump_tables(result['sections'], provenance=result['provenance'])
    assert not complete(result, forms)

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
        pytest.fail('Incomplete Induk reached native publication')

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
