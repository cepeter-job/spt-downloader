"""Global admission inventory tests using original synthetic source packets."""
from copy import deepcopy

import pytest

import coretax_browser as driver
import coretax_json as adapter
import support_json_corpus as corpus


@pytest.mark.parametrize('defect', [
    None, 'unknown', 'missing-proof', 'duplicate-binding', 'duplicate-section',
    'duplicate-report', 'extra-section', 'extra-report', 'missing-contract',
    'extra-contract', 'missing-section', 'missing-report', 'unsupported-kind',
    'unknown-disabled', 'enabled-l1b', 'malformed-coverage', 'missing-primary',
    'unexpected-custody', 'unknown-disabled-marker',
])
def test_exact_observed_registry(defect):
    forms = corpus.observed()
    decoded = adapter.adapt_corporate_detail([corpus.primary()], corpus.selected_record(),
                                             corpus.SCOPE, forms)
    assert decoded['eligible']
    assert driver._reviewed_corporate_field_contracts_complete(forms=forms, decoded=decoded)
    assert driver._corporate_registry_complete(forms=forms, decoded=decoded)
    provenance = decoded['provenance']
    reports = provenance['projections']
    if defect == 'unknown':
        forms.append({'name': 'Unknown', 'paths': [['UnknownData']]})
    elif defect == 'missing-proof':
        forms[0].pop('projection')
    elif defect == 'duplicate-binding':
        forms.append(deepcopy(forms[0]))
    elif defect == 'duplicate-section':
        decoded['sections'].append(deepcopy(decoded['sections'][0]))
    elif defect == 'duplicate-report':
        reports.append(deepcopy(reports[0]))
    elif defect == 'extra-section':
        decoded['sections'].append({'name': 'L6', 'tables': [], 'fields': []})
    elif defect == 'extra-report':
        reports.append({'form': 'L6', 'kind': 'unexpected'})
    elif defect == 'missing-contract':
        provenance['field_contracts'].pop('Induk')
    elif defect == 'extra-contract':
        provenance['field_contracts']['L6'] = {}
    elif defect == 'missing-section':
        decoded['sections'].clear()
    elif defect == 'missing-report':
        reports.clear()
    elif defect == 'unsupported-kind':
        reports[0]['kind'] = 'unknown'
    elif defect == 'unknown-disabled':
        forms.append({'name': 'Unknown', 'paths': [['UnknownData']], 'disabled': True})
    elif defect == 'enabled-l1b':
        forms.append({'name': 'L1-B', 'paths': [['L1bFormData']]})
    elif defect == 'malformed-coverage':
        decoded['coverage'] = None
    elif defect == 'missing-primary':
        provenance.pop('primary_sequence')
    elif defect == 'unexpected-custody':
        provenance['non_display_originals'] = [{}]
    elif defect == 'unknown-disabled-marker':
        forms.append({'name': 'L1-B', 'paths': [['L1bFormData']], 'disabled': 'true'})
    assert driver._corporate_registry_complete(forms=forms, decoded=decoded) is (defect is None)


def test_reviewed_inert_disabled_form_has_no_published_section():
    forms = corpus.observed()
    forms.append({'name': 'L1-B', 'paths': [['L1bFormData']], 'disabled': True,
                  'grids': [], 'responses': [], 'dependencies': []})
    decoded = adapter.adapt_corporate_detail([corpus.primary()], corpus.selected_record(),
                                             corpus.SCOPE, forms)
    assert decoded['eligible']
    assert driver._corporate_registry_complete(forms=forms, decoded=decoded)
