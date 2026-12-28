"""Cross-layer regressions for shared JSON and independently reviewed registries."""
import json

import pytest

from coretax_exporter import _unique_proof_keys
from coretax_financial_post import _unique_object
from coretax_json import JsonSafetyError, _CIT_SECRET_KEYS, _CIT_SECRET_TEXT, _object_pairs
from coretax_mpn_export import _unique
from spt_desktop.json_policy import MPN_SENSITIVE_KEYS, SECRET_KEYS, SECRET_TEXT
from spt_desktop.update_notice import _strict_pairs


@pytest.mark.parametrize(('hook', 'expected_error', 'message'), [
    (_object_pairs, JsonSafetyError, 'Duplicate JSON field makes source evidence ambiguous'),
    (_unique_proof_keys, ValueError, 'Duplicate workbook proof key'),
    (_unique_object, ValueError, 'Financial body contains duplicate keys'),
    (_unique, ValueError, 'MPN proof has duplicate keys'),
    (_strict_pairs, ValueError, 'duplicate key'),
])
def test_strict_json_hook_keeps_exact_refusal(hook, expected_error, message):
    assert list(json.loads('{"b":1,"a":2}', object_pairs_hook=hook).items()) == [('b', 1), ('a', 2)]
    with pytest.raises(expected_error) as exc:
        json.loads('{"outer":{"x":1,"x":2}}', object_pairs_hook=hook)
    assert type(exc.value) is expected_error
    assert str(exc.value) == message


def test_shared_secret_policy_preserves_accounting_scope():
    from coretax_json_capture import _SECRET_KEYS, _SECRET_TEXT
    from coretax_mpn import SENSITIVE_KEYS

    assert SECRET_KEYS is _CIT_SECRET_KEYS is _SECRET_KEYS
    assert SECRET_TEXT is _CIT_SECRET_TEXT is _SECRET_TEXT
    assert SENSITIVE_KEYS is MPN_SENSITIVE_KEYS
    assert SENSITIVE_KEYS == {'authorization', 'cookie', 'setcookie', 'password',
                              'accesstoken', 'refreshtoken', 'idtoken', 'clientsecret'}
    assert SECRET_KEYS - SENSITIVE_KEYS == {'apikey', 'passwd', 'pwd', 'secret', 'sessionid', 'token'}
    assert SECRET_TEXT.search('bearer synthetic-value')
    assert SECRET_TEXT.search('eyJheader.payload.signature')
    assert not SECRET_TEXT.search('ordinary display text')


def test_independently_reviewed_diagnostic_registries_match_sources():
    from coretax_corporate import FORMS
    from spt_desktop.diagnostics import _CORPORATE_FORM_NAMES, _RUNTIME_RESOURCE_NAMES
    from spt_desktop.runtime import WORKER_FILES

    assert set(FORMS) == _CORPORATE_FORM_NAMES
    assert set(WORKER_FILES) <= _RUNTIME_RESOURCE_NAMES
    assert _RUNTIME_RESOURCE_NAMES - set(WORKER_FILES) == {
        'build-info.json', 'runtime-ready.txt', 'tools/uv.exe',
    }


def test_resume_reader_chunk_limit_matches_the_worker_envelope():
    from spt_desktop import audit_program_resume
    from spt_desktop.controller import _RESUME_CHUNK_LIMIT, _RESUME_MAX_ROWS

    assert audit_program_resume.CHUNK_ROWS == _RESUME_CHUNK_LIMIT
    assert audit_program_resume.MAX_ROWS == _RESUME_MAX_ROWS


def test_presentation_vocabularies_stay_aligned():
    from coretax_badan_template import _L10C_CONTROL_HEADERS
    from coretax_browser import _INVENTORY_MONTHS
    from coretax_corporate_projection_l10c import L10C_HEADERS
    from coretax_masa_json import _MONTHS
    from spt_desktop.app import _SELECTION_MONTHS
    from spt_desktop.kkp_ews import _GROUP_ROUTES
    from spt_desktop.kkp_plan import MONTHS, TAXES

    assert _L10C_CONTROL_HEADERS == L10C_HEADERS
    assert _INVENTORY_MONTHS == _MONTHS == _SELECTION_MONTHS == MONTHS
    assert TAXES.keys() == _GROUP_ROUTES.keys()


def test_browser_json_and_mpn_share_the_reviewed_coretax_origin():
    from coretax_browser import ORIGIN as BROWSER_ORIGIN
    from coretax_json import ORIGIN as JSON_ORIGIN
    from coretax_mpn import ORIGIN as MPN_ORIGIN
    from coretax_portal_request import CORETAX_ORIGIN

    assert BROWSER_ORIGIN is JSON_ORIGIN is MPN_ORIGIN is CORETAX_ORIGIN
    assert CORETAX_ORIGIN == 'https://coretax.intranet.pajak.go.id'
