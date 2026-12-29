"""SCR-2 drift report: the CLI summary names JSON/DOM usage and fallback gates."""
from coretax import _portal_path_summary


def test_portal_path_summary_counts_sources_and_fallback_reasons():
    run = {'audit': [
        {'status': 'SPT Dilaporkan', 'used_source': 'json'},
        {'status': 'SPT Dilaporkan', 'used_source': 'json'},
        {'status': 'SPT Dilaporkan', 'used_source': 'dom-fallback',
         'fallback_reason': 'unsupported_reference_layout'},
    ]}
    assert _portal_path_summary(run) == (
        'dom-fallback=1, json=2, dom-fallback:unsupported_reference_layout=1')


def test_portal_path_summary_ignores_runs_without_path_evidence():
    assert _portal_path_summary({'audit': [{'status': 'SPT Dilaporkan'}]}) is None
    assert _portal_path_summary({'records': []}) is None
    assert _portal_path_summary(None) is None
