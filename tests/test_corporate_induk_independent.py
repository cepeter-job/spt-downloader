"""Independent Induk capability groups; original-source checks and legacy replay."""
from copy import deepcopy
from itertools import product

import pytest

import coretax_browser as driver
import coretax_corporate as observer
import coretax_corporate_projection as projection
import coretax_corporate_projection_induk as induk_slice
import coretax_json as adapter
from coretax_json_capture import DetailJsonCapture
from spt_desktop import diagnostics
from l1d_observer_fixture import ASSET
from test_corporate_l1d_observer import open_selected
from test_corporate_induk_inactive import InactiveFixture
from test_corporate_induk_amendment import inputs as amendment_inputs, original, NAMES as AMENDMENT
from test_corporate_induk_dependent import decode, inputs as dependent_inputs, SLOTS
from test_corporate_induk_fiscal import NAMES as FISCAL
from test_corporate_induk_rate import inputs as rate_inputs
from test_json_hybrid_native import browser as browser
import support_json_corpus as corpus


def independent(forms, *, rate=False, fiscal=False, amendment=False):
    proof = forms[0]['projection']
    proof['kind'] = projection.INDUK_INDEPENDENT_KIND
    proof['controls'] = [name for _, name, _ in
                         (*induk_slice.INDUK_SUBMITTED_FIELDS, *projection.INDUK_INACTIVE_FIELDS)]
    if rate:
        proof['controls'].append('TaxRate')
    if fiscal:
        proof['controls'].extend(FISCAL)
    if amendment:
        proof['controls'].extend(projection.INDUK_AMENDMENT_CONTROLS)
    return proof


@pytest.mark.parametrize(('fiscal', 'amendment'), list(product((False, True), repeat=2)))
@pytest.mark.parametrize('model', ['NORMAL', 'AMENDMENT'])
def test_amount_groups_without_rate_structure_or_receipt(monkeypatch, fiscal, amendment, model):
    value = original(model, previous=0 if model == 'NORMAL' else -1000,
                     due=None if model == 'NORMAL' else -1000)
    raw, record, forms = amendment_inputs(monkeypatch, value)
    independent(forms, fiscal=fiscal, amendment=amendment)
    for item in raw:
        item['context'].pop('corporate_reference_providers', None)
    _, section, report = decode(raw, record, forms)
    assert [item['field'] for item in report['dependent_sources']] == list(SLOTS)
    assert ('fiscal_sources' in report) is fiscal
    if fiscal:
        assert report['fiscal_sources'] == FISCAL
    assert ('amendment_sources' in report) is amendment
    if amendment:
        assert report['amendment_sources'] == AMENDMENT
    assert 'rate_source' not in report
    assert not any(f['field'] == 'TaxRate' for f in section['fields'])
    assert section['projection_complete'] is False


@pytest.mark.parametrize('defect', [None, 'absent', 'missing-provider'])
def test_rate_is_independent_and_still_requires_original_catalog(monkeypatch, defect):
    raw, record, forms = rate_inputs(monkeypatch, defect=defect)
    independent(forms, rate=True)
    _, section, report = decode(raw, record, forms)
    assert (report['rate_source'] is not None) is (defect is None)
    assert any(f['field'] == 'TaxRate' for f in section['fields']) is (defect is None)


@pytest.mark.parametrize('defect', ['partial-fiscal', 'partial-amendment', 'duplicate',
                                    'order', 'unknown', 'rotated'])
def test_malformed_independent_proof_is_not_admitted(monkeypatch, defect):
    raw, record, forms = amendment_inputs(monkeypatch)
    proof = independent(forms, rate=True, fiscal=True, amendment=True)
    if defect == 'partial-fiscal':
        proof['controls'].remove(FISCAL[0])
    elif defect == 'partial-amendment':
        proof['controls'].remove('ReplacementPrevious:absent')
    elif defect == 'duplicate':
        proof['controls'].append('TaxRate')
    elif defect == 'order':
        proof['controls'][-1], proof['controls'][-2] = proof['controls'][-2], proof['controls'][-1]
    elif defect == 'unknown':
        proof['controls'].append('UnknownControl')
    else:
        proof['builds'][next(iter(proof['builds']))] = 'a' * 64
    result = adapter.adapt_corporate_detail(iter(raw), record, corpus.SCOPE, forms)
    assert not result['eligible'] or not driver._reviewed_corporate_field_contracts_complete(
        forms=forms, decoded=result)


def test_active_l4_callback_survives_missing_rate_gate(monkeypatch):
    from test_corporate_induk_dependent import original_value

    raw, record, forms = dependent_inputs(monkeypatch, active=True, value=original_value(
        IsIncomeSubject=1, IsIncomeExcluded=1, TotalIncomeSubject=12000, TotalIncomeExcluded=1000))
    _, before, legacy = decode(raw, record, forms)
    independent(forms)
    _, after, report = decode(raw, record, forms)
    assert report['dependent_sources'] == legacy['dependent_sources']
    assert after == before
    assert 'rate_source' not in report


def test_v7_checkpoint_matches_full_v8_without_changing_legacy_facts(monkeypatch):
    raw, record, forms = amendment_inputs(monkeypatch)
    _, earlier, legacy = decode(raw, record, forms)
    independent(forms, rate=True, fiscal=True, amendment=True)
    _, later, report = decode(raw, record, forms)
    assert later == earlier
    assert {k: v for k, v in report.items() if k != 'kind'} == {
        k: v for k, v in legacy.items() if k != 'kind'}


def test_independent_consumer_rejects_unclaimed_group(monkeypatch):
    raw, record, forms = amendment_inputs(monkeypatch)
    independent(forms, fiscal=True)
    result, _, _ = decode(raw, record, forms)
    changed = deepcopy(result)
    changed['provenance']['projections'][0]['amendment_sources'] = []
    assert not driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=changed)


@pytest.mark.parametrize(('rate_markup', 'rate_gate'), [
    ('', 'rate_wrapper_count'),
    ('<p-dropdown id="TaxRate" name="Wrong"></p-dropdown>', 'rate_wrapper_name'),
    ('<p-dropdown id="TaxRate" name="TaxRate" style="display:block"><span>synthetic</span></p-dropdown>',
     'rate_option_binding'),
])
@pytest.mark.parametrize('fiscal', [False, True])
def test_browser_independent_amount_gates_and_value_free_diagnostics(
        browser, tmp_path, monkeypatch, rate_markup, rate_gate, fiscal):
    fixture = InactiveFixture(browser, monkeypatch)
    try:
        # Synthetic fixture provider bytes are separately loaded and hashed by
        # the production observer. Only the reviewed tuple constant is replaced.
        monkeypatch.setattr(projection, 'INDUK_RATE_BUILDS', dict(fixture.pins))
        gates = []
        monkeypatch.setattr(diagnostics, 'record', lambda event, **fields: gates.append(
            fields['corporate_induk_control_gate']) if event == 'corporate.induk_control_gate' else None)
        with DetailJsonCapture(fixture.context, fixture.page, fixture.record, corpus.SCOPE, tmp_path) as capture:
            page = open_selected(fixture, capture)
            names = [*FISCAL, 'UnderpaymentIncomeInAmended'] if fiscal else ['UnderpaymentIncomeInAmended']
            page.evaluate('''({names, rate})=>{
                const form=document.querySelector('rshshr-citr-main-form');
                for(const name of names){
                    const input=document.createElement('p-inputnumber');
                    input.id=name;
                    input.setAttribute('formcontrolname',name);
                    input.setAttribute('mode','decimal');
                    input.style.display='block';
                    const child=document.createElement('input');
                    child.disabled=true;
                    input.append(child);
                    form.append(input);
                }
                form.insertAdjacentHTML('beforeend', rate);
            }''', {'names': names, 'rate': rate_markup})
            proof = observer._observe_induk_submitted(page, page.locator('rshshr-citr-main-form'),
                capture, fixture.pins[ASSET], None)
            assert proof['kind'] == projection.INDUK_LIVE_KIND
            assert 'TaxRate' not in proof['controls']
            assert ('FiscalNetIncomeAfterTax' in proof['controls']) is fiscal
            assert 'ReplacementPrevious:absent' in proof['controls']
            assert rate_gate in gates and 'dependent_admitted' in gates and 'amendment_admitted' in gates
            assert ('fiscal_admitted' in gates) is fiscal
            assert page.evaluate('window.businessReads') == 0
            assert all(diagnostics._safe_fields({'corporate_induk_control_gate': gate}) ==
                       {'corporate_induk_control_gate': gate} for gate in gates)
            assert diagnostics._safe_fields({'corporate_induk_control_gate': 'SYNTHETIC PRIVATE BAIT'}) == {}
    finally:
        fixture.close()
