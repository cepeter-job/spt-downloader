"""Live-confirmed Induk v9 shapes; runner-only synthetic source and browser tests."""
from copy import deepcopy
import json

import pytest

import coretax_corporate as observer
import coretax_corporate_projection as projection
import coretax_json as adapter
from coretax_json_capture import DetailJsonCapture
from spt_desktop import diagnostics
from l1d_observer_fixture import ASSET
from test_corporate_l1d_observer import open_selected
from test_corporate_induk_inactive import InactiveFixture
from test_corporate_induk_amendment import inputs as amendment_inputs, original
from test_corporate_induk_dependent import decode, SLOTS
from test_corporate_induk_fiscal import NAMES as FISCAL
from test_corporate_induk_independent import independent
from test_corporate_induk_rate import inputs as rate_inputs
from test_json_hybrid_native import browser as browser
import support_json_corpus as corpus


def live(forms, *, rate=False, fiscal=True, replacement='visible'):
    proof = independent(forms, rate=rate, fiscal=fiscal, amendment=True)
    proof['kind'] = projection.INDUK_LIVE_KIND
    proof['controls'].pop()
    if replacement != 'unproved':
        proof['controls'].append('ReplacementPrevious:' + replacement)
    return proof


@pytest.mark.parametrize(('model', 'solely', 'expected'), [
    ('AMENDMENT', 'missing', True), ('AMENDMENT', 'null', True),
    ('NORMAL', 'missing', False), ('AMENDMENT', 'one', False),
    ('AMENDMENT', 'false', False), ('AMENDMENT', 'zero-string', False),
])
def test_missing_solely_is_only_admitted_for_reviewed_amendment(monkeypatch, model, solely, expected):
    v = original(model, previous=0 if model == 'NORMAL' else -1000,
                 due=None if model == 'NORMAL' else -1000)
    root = json.loads(v['Payload']['CurrentFormData'], parse_int=corpus.Number,
                      parse_float=corpus.Number)
    main = root['MainFormData']
    if solely == 'missing':
        main.pop('IsIncomeSolely', None)
    else:
        main['IsIncomeSolely'] = {'null': None, 'one': 1, 'false': False,
                                 'zero-string': '0'}[solely]
    v['Payload']['CurrentFormData'] = corpus.wire(root)
    raw, record, forms = amendment_inputs(monkeypatch, v)
    old = deepcopy(forms)
    independent(old, fiscal=True, amendment=True)
    _, old_section, old_report = decode(raw, record, old)
    live(forms, replacement='visible' if model == 'AMENDMENT' else 'absent')
    _, section, report = decode(raw, record, forms)
    assert bool(report['dependent_sources']) is expected
    assert bool(report['fiscal_sources']) is expected
    if expected:
        assert [x['field'] for x in report['dependent_sources']] == list(SLOTS)
        assert report['fiscal_sources'] == FISCAL
    if solely == 'missing':
        assert not old_report['dependent_sources'] and not old_report['fiscal_sources']
        assert section['tables'] == old_section['tables']
        if expected:
            entries = [e for e in report['values'] if e['path'] == ['MainFormData', 'IsIncomeSolely']
                       and e['rule'] in ('submitted-dependent-fixed-point', 'submitted-fiscal-fixed-point')]
            assert entries and all(e['type'] == 'missing' and e['value'] is None for e in entries)


@pytest.mark.parametrize(('model', 'mode', 'expected'), [
    ('AMENDMENT', 'visible', 'Tidak'), ('NORMAL', 'absent', ''),
    ('AMENDMENT', 'absent', None), ('NORMAL', 'visible', None),
    ('AMENDMENT', 'unproved', None),
])
def test_replacement_disposition_does_not_block_f18(monkeypatch, model, mode, expected):
    raw, record, forms = amendment_inputs(monkeypatch, original(
        model, previous=0 if model == 'NORMAL' else -1000,
        due=None if model == 'NORMAL' else -1000))
    live(forms, replacement=mode)
    _, section, report = decode(raw, record, forms)
    assert 'UnderpaymentIncomeInAmended' in report['amendment_sources']
    assert 'UnderpaymentIncomeDueAmended' in report['amendment_sources']
    fields = [f for f in section['fields'] if f['label'] == 'Ganti SPT sebelumnya']
    if expected is None:
        assert not fields
    else:
        assert len(fields) == 1 and fields[0]['value'] == expected
    if mode == 'visible' and model == 'AMENDMENT':
        assert any(e['rule'] == 'submitted-visible-replacement' for e in report['values'])


@pytest.mark.parametrize('defect', [None, 'absent', 'missing-provider', 'duplicate'])
def test_v9_rate_still_needs_exact_original_catalog(monkeypatch, defect):
    raw, record, forms = rate_inputs(monkeypatch, defect=defect)
    live(forms, rate=True, fiscal=False, replacement='unproved')
    _, section, report = decode(raw, record, forms)
    assert (report['rate_source'] is not None) is (defect is None)
    assert any(f['field'] == 'TaxRate' for f in section['fields']) is (defect is None)


@pytest.mark.parametrize(('rate_defect', 'replacement_defect'), [
    (None, None), ('wrong-option', None), ('duplicate', None),
    ('wrapper', None), (None, 'enabled'), (None, 'missing-label'),
    ('missing-provider-pin', None),
])
def test_reviewed_direct_dropdown_and_conditional_checkbox(
        browser, tmp_path, monkeypatch, rate_defect, replacement_defect):
    fixture = InactiveFixture(browser, monkeypatch)
    try:
        monkeypatch.setattr(projection, 'INDUK_RATE_BUILDS', dict(fixture.pins))
        # The capture module obtains pins from the call-time loader (already
        # overridden by InactiveFixture). Its imported receipt validator uses
        # coretax_json's separately imported loader. Keep both views aligned
        # with the actual synthetic assets, without mocking receipt admission.
        monkeypatch.setattr(adapter, 'load_build_pins', lambda: {
            url: digest for url, digest in fixture.pins.items()
            if rate_defect != 'missing-provider-pin' or url != ASSET})
        gates = []
        monkeypatch.setattr(diagnostics, 'record', lambda event, **fields: gates.append(
            fields['corporate_induk_control_gate']) if event == 'corporate.induk_control_gate' else None)
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            page.evaluate('''({names, rate, replacement})=>{
                const form=document.querySelector('rshshr-citr-main-form');
                for(const name of names){
                    const e=document.createElement('p-inputnumber');
                    e.id=name;e.setAttribute('formcontrolname',name);
                    e.setAttribute('mode','decimal');e.style.display='block';
                    const child=document.createElement('input');child.disabled=true;
                    e.append(child);form.append(e);
                }
                const drop='<p-dropdown id="TaxRate" name="TaxRate" style="display:block" '+
                    'optionlabel="CodeDescription" optionvalue="'+(rate==='wrong-option'?'Wrong':'Code')+
                    '"><span>SYNTHETIC</span></p-dropdown>';
                form.insertAdjacentHTML('beforeend',rate==='wrapper'?'<ui-dropdown>'+drop+'</ui-dropdown>':
                    rate==='duplicate'?drop+drop:drop);
                form.insertAdjacentHTML('beforeend','<div><p-checkbox class="checkbox-up" style="display:block">'+
                    '<input type="checkbox" '+(replacement==='enabled'?'':'disabled')+'></p-checkbox>'+
                    (replacement==='missing-label'?'':'<label>Ganti SPT sebelumnya</label>')+'</div>');
            }''', {'names': [*FISCAL, 'UnderpaymentIncomeInAmended'], 'rate': rate_defect,
                   'replacement': replacement_defect})
            proof = observer._observe_induk_submitted(page, page.locator('rshshr-citr-main-form'),
                capture, fixture.pins[ASSET], None)
            assert proof['kind'] == projection.INDUK_LIVE_KIND
            expected_rate_gate = {None: 'rate_admitted', 'wrong-option': 'rate_option_binding',
                'duplicate': 'rate_wrapper_count', 'wrapper': 'rate_wrapper_owner',
                'missing-provider-pin': 'rate_provider_receipt'}[rate_defect]
            assert expected_rate_gate in gates, gates
            assert ('TaxRate' in proof['controls']) is (rate_defect is None)
            if rate_defect is None:
                assert capture.observe_corporate_reference_providers() == fixture.pins
            elif rate_defect == 'missing-provider-pin':
                assert capture.observe_corporate_reference_providers() is None
            assert 'UnderpaymentIncomeInAmended' in proof['controls']
            assert ('ReplacementPrevious:visible' in proof['controls']) is (replacement_defect is None)
            assert 'amendment_admitted' in gates
            assert ('amendment_replacement_visible' in gates) is (replacement_defect is None)
            assert page.evaluate('window.businessReads') == 0
            assert page.evaluate('window.forbiddenClicks') == 0
    finally:
        fixture.close()


@pytest.mark.parametrize('mode', ['acquire', 'passive', 'wrong-owner', 'http-error'])
def test_d11_optional_catalog_request_uses_original_owned_capture(browser, tmp_path, monkeypatch, mode):
    from test_corporate_induk_rate import ENDPOINT, ROWS
    fixture = InactiveFixture(browser, monkeypatch)
    try:
        monkeypatch.setattr(projection, 'INDUK_RATE_BUILDS', dict(fixture.pins))
        monkeypatch.setattr(adapter, 'load_build_pins', lambda: dict(fixture.pins))
        rows = deepcopy(ROWS)
        for row in rows:
            row.pop('ValidFrom')
        envelope = {'IsSuccessful': mode != 'http-error',
                    'Payload': [{'ReferenceDataType': 'CIT_TAX_RATE', 'Details': rows}]}
        requests = []

        def rate_route(route):
            requests.append((route.request.url, route.request.method))
            route.fulfill(status=500 if mode == 'http-error' else 200,
                          content_type='application/json', body=corpus.wire(envelope))

        fixture.context.route(ENDPOINT, rate_route)
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            page.evaluate("""bad => {
                const form = document.querySelector('rshshr-citr-main-form');
                form.insertAdjacentHTML('beforeend',
                    '<p-dropdown id="TaxRate" name="TaxRate" style="display:block" ' +
                    'optionlabel="CodeDescription" optionvalue="' + (bad?'Wrong':'Code') +
                    '"><span>SYNTHETIC</span></p-dropdown>');
            }""", mode == 'wrong-owner')
            assert capture.observe_corporate_reference_providers() == fixture.pins
            if mode == 'passive':
                page.evaluate('async url => { await (await fetch(url)).arrayBuffer(); }', ENDPOINT)
            form = page.locator('rshshr-citr-main-form')
            acquired = capture.acquire_induk_rate_catalog(form)
            if mode == 'acquire':
                assert set(acquired) == {ENDPOINT}
            elif mode == 'passive':
                assert acquired == {}
            else:
                assert acquired is None
            if mode == 'acquire':
                assert capture.acquire_induk_rate_catalog(form) is None
            manifest = capture.drain()
            receipt = manifest.get('corporate_reference_providers', {}).get('induk_rate_acquisition')
            assert receipt == (acquired if mode == 'acquire' else None)
            assert len(requests) == (0 if mode == 'wrong-owner' else 1)
            assert all(method == 'GET' for _, method in requests)
            assert page.evaluate('window.businessReads') == 0
            assert page.evaluate('window.forbiddenClicks') == 0
    finally:
        fixture.close()


@pytest.mark.parametrize('mode', ['valid', 'missing-receipt', 'wrong-sequence', 'passive-marker'])
def test_acquired_rate_requires_exact_receipt(monkeypatch, mode):
    from test_corporate_induk_rate import ENDPOINT
    raw, record, forms = rate_inputs(monkeypatch, live_validity=True, snapshots=1)
    proof = live(forms, rate=True, fiscal=False, replacement='unproved')
    if mode != 'passive-marker':
        proof['controls'][proof['controls'].index('TaxRate')] = 'TaxRate:acquired'
    if mode != 'missing-receipt':
        for item in raw:
            item['context']['corporate_reference_providers']['induk_rate_acquisition'] = {
                ENDPOINT: 3 if mode == 'wrong-sequence' else 2}
    _, section, report = decode(raw, record, forms)
    assert (report['rate_source'] is not None) is (mode == 'valid')
    assert any(f['field'] == 'TaxRate' for f in section['fields']) is (mode == 'valid')
