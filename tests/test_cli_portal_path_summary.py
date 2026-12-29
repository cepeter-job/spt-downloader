"""SCR-2 drift report: the CLI summary names JSON/DOM usage and fallback gates."""
from coretax import _portal_path_summary


def test_portal_path_summary_counts_per_page_sources_and_fallback_reasons():
    run = {'audit': [
        {'status': 'SPT Dilaporkan', 'used_source': 'json', 'metadata_pages': [
            {'page': 1, 'used_source': 'json-direct', 'reason': 'direct_api'},
            {'page': 2, 'used_source': 'json', 'reason': 'exact_match'},
        ]},
        {'status': 'SPT Dilaporkan', 'used_source': 'mixed-pages', 'metadata_pages': [
            {'page': 1, 'used_source': 'json', 'reason': 'exact_match'},
            {'page': 2, 'used_source': 'dom-fallback', 'reason': 'unsupported_date_rendering'},
            {'page': 3, 'used_source': 'dom-fallback', 'reason': 'some_new_checkpoint_code'},
        ]},
    ]}
    # Only the fixed reason vocabulary is emitted; an unknown checkpoint code
    # is bucketed under the fixed unsupported_metadata label.
    assert _portal_path_summary(run) == (
        'dom-fallback=2, json=2, json-direct=1, '
        'dom-fallback:unsupported_date_rendering=1, dom-fallback:unsupported_metadata=1')


def test_portal_path_summary_counts_detail_source_per_record():
    run = {'audit': [{'status': 'SPT Dilaporkan', 'used_source': 'json'}],
           'records': [
               {'detail_source': {'version': 1, 'requested': 'json-first', 'used': 'json'}},
               {'detail_source': {'version': 1, 'requested': 'json-first', 'used': 'dom'}},
               {'detail_source': {'version': 1, 'requested': 'json-only', 'used': 'none'}},
           ]}
    assert _portal_path_summary(run) == (
        'detail:dom=1, detail:json=1, detail:none=1, json=1')


def test_portal_path_summary_falls_back_to_record_level_when_no_pages():
    run = {'audit': [
        {'status': 'SPT Dilaporkan', 'used_source': 'dom-fallback',
         'fallback_reason': 'unsupported_date_rendering'},
    ]}
    assert _portal_path_summary(run) == (
        'dom-fallback=1, dom-fallback:unsupported_date_rendering=1')


def test_portal_path_summary_ignores_runs_without_path_evidence():
    assert _portal_path_summary({'audit': [{'status': 'SPT Dilaporkan'}]}) is None
    assert _portal_path_summary({'records': []}) is None
    assert _portal_path_summary(None) is None
