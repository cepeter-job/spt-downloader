"""Build-pin overlay: a redeploy self-heals instead of silently falling to DOM.

The Coretax frontend redeploys without notice. Before this, every redeploy
broke native capture until someone re-measured the JS hashes by hand and
shipped a release -- the live regression on NPWP 0211096821016000 (native JSON
on 24 Nov, DOM on 26 Nov) was exactly that.

The overlay is deliberately narrow: it may only supply digests for URLs the
reviewed bundle already pins, so it can never widen the allowlist; it is only
written once the re-measured CIT asset matches what the page loaded; and it is
stamped with the reviewed bundle it was measured against, so a new reviewed
release retires it and the reviewed bundle stays authoritative.
"""
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

import coretax_build_pins as pins_mod
import coretax_corporate

DIGEST_A = 'a' * 64
DIGEST_B = 'b' * 64
UNPINNED_URL = 'https://synthetic.invalid/not-pinned.js'


@pytest.fixture
def isolated_overlay(monkeypatch, tmp_path):
    """Point the user-scoped overlay at a temp dir, never the real profile."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    return tmp_path / 'local' / 'SPTDownloader' / 'build-pins.local.json'


@pytest.fixture
def reviewed():
    """The reviewed bundle read verbatim, so a stray overlay cannot skew it."""
    target = Path(pins_mod.__file__).resolve().parent / 'resources' / 'build-pins.json'
    pins = pins_mod.load_build_pins(target)
    assert pins, 'the reviewed pin bundle must be present'
    return pins


def test_overlay_overrides_a_pinned_digest(reviewed, isolated_overlay):
    url = sorted(reviewed)[0]
    assert pins_mod.record_local_pins({url: DIGEST_B}) is True
    merged = pins_mod.load_build_pins()
    assert merged[url] == DIGEST_B
    for other, digest in reviewed.items():
        if other != url:
            assert merged[other] == digest


def test_explicit_path_is_never_merged_with_the_overlay(tmp_path, reviewed, isolated_overlay):
    url = sorted(reviewed)[0]
    target = tmp_path / 'build-pins.json'
    target.write_text(json.dumps({'version': 1, 'digests': {url: DIGEST_A}}), encoding='utf-8')
    assert pins_mod.record_local_pins({url: DIGEST_B}) is True
    assert pins_mod.load_build_pins(target)[url] == DIGEST_A


def test_overlay_cannot_widen_the_allowlist(reviewed, isolated_overlay):
    # An unknown URL maps to no reviewed role, so there is nothing to record.
    assert pins_mod.record_local_pins({UNPINNED_URL: DIGEST_B}) is False
    merged = pins_mod.load_build_pins()
    assert UNPINNED_URL not in merged, 'the overlay must never introduce a new asset'
    assert set(merged) == set(reviewed)
    assert not isolated_overlay.exists()


def test_overlay_rejects_malformed_digests(isolated_overlay):
    assert pins_mod.record_local_pins({UNPINNED_URL: 'not-a-digest'}) is False
    assert pins_mod.record_local_pins({UNPINNED_URL: DIGEST_A.upper()}) is False
    assert pins_mod.record_local_pins({UNPINNED_URL: DIGEST_A[:-1]}) is False
    assert not isolated_overlay.exists()


def test_corrupt_overlay_falls_back_to_the_reviewed_pins(reviewed, isolated_overlay):
    isolated_overlay.parent.mkdir(parents=True, exist_ok=True)
    isolated_overlay.write_text('{not json', encoding='utf-8')
    assert pins_mod.load_build_pins() == reviewed


def test_overlay_is_retired_when_the_reviewed_bundle_changes(reviewed, isolated_overlay, monkeypatch, tmp_path):
    """A new reviewed release must win over an overlay measured against the old one."""
    url = sorted(reviewed)[0]
    assert pins_mod.record_local_pins({url: DIGEST_B}) is True
    assert pins_mod.load_build_pins()[url] == DIGEST_B

    # Ship a new reviewed bundle in an isolated module root; the overlay that
    # was measured against the previous bundle must stop applying.
    root = tmp_path / 'app'
    (root / 'resources').mkdir(parents=True)
    retired = dict(reviewed)
    retired[url] = DIGEST_A
    (root / 'resources' / 'build-pins.json').write_text(
        json.dumps({'version': 1, 'digests': retired}), encoding='utf-8')
    monkeypatch.setattr(pins_mod, '__file__', str(root / 'coretax_build_pins.py'))

    assert pins_mod.load_build_pins() == retired


def test_overlay_without_a_base_stamp_is_ignored(reviewed, isolated_overlay):
    """An overlay written by an older build cannot override today's bundle."""
    isolated_overlay.parent.mkdir(parents=True, exist_ok=True)
    isolated_overlay.write_text(
        json.dumps({'version': 1, 'digests': {sorted(reviewed)[0]: DIGEST_B}}),
        encoding='utf-8')
    assert pins_mod.load_build_pins() == reviewed


_UNSET = object()


def _write_overlay(path, roles, *, version=None, base=None, measured_at=_UNSET):
    """Write an overlay document, defaulting to a fresh v3 stamp."""
    import time
    payload = {
        'version': pins_mod._OVERLAY_VERSION if version is None else version,
        'base': base,
        'roles': roles,
        'measured_at': int(time.time()) if measured_at is _UNSET else measured_at,
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding='utf-8')


def test_expired_overlay_stops_overriding_the_reviewed_pins(reviewed, isolated_overlay):
    """An old measurement must not govern every later run.

    This is the live 30 Nov case: an overlay measured once kept overriding five
    of six reviewed roles three days later, so a reviewed pin update could never
    take effect. Past its lifetime the overlay contributes nothing and the
    reviewed bundle is authoritative again.
    """
    url = sorted(reviewed)[0]
    role = pins_mod.role_for_url(url)
    stale = pins_mod._base(reviewed)
    _write_overlay(isolated_overlay, {role: {'url': url, 'digest': DIGEST_B}},
                   base=stale,
                   measured_at=int(pins_mod.time.time()) - pins_mod._OVERLAY_MAX_AGE_SECONDS - 1)
    assert pins_mod.load_build_pins() == reviewed
    assert pins_mod.resolve_role_url(role, url) == url


def test_fresh_overlay_still_overrides_the_reviewed_pins(reviewed, isolated_overlay):
    """The lifetime must not disable the self-heal it is bounded by."""
    url = sorted(reviewed)[0]
    role = pins_mod.role_for_url(url)
    _write_overlay(isolated_overlay, {role: {'url': url, 'digest': DIGEST_B}},
                   base=pins_mod._base(reviewed))
    merged = pins_mod.load_build_pins()
    assert merged[url] == DIGEST_B
    assert pins_mod.resolve_role_url(role, url) == url


def test_overlay_without_a_measured_at_stamp_is_expired(reviewed, isolated_overlay):
    """An override nobody can date is not evidence, so it does not apply."""
    url = sorted(reviewed)[0]
    role = pins_mod.role_for_url(url)
    _write_overlay(isolated_overlay, {role: {'url': url, 'digest': DIGEST_B}},
                   base=pins_mod._base(reviewed), measured_at=None)
    assert pins_mod.load_build_pins() == reviewed


def test_overlay_measured_in_the_future_is_expired(reviewed, isolated_overlay):
    """A clock change must not buy a permanent override.

    A future stamp yields a negative age, which ``> max_age`` alone reads as
    fresh forever -- the same permanent override the lifetime exists to remove,
    reached through a skewed clock or a malformed local file instead of age.
    """
    url = sorted(reviewed)[0]
    role = pins_mod.role_for_url(url)
    _write_overlay(isolated_overlay, {role: {'url': url, 'digest': DIGEST_B}},
                   base=pins_mod._base(reviewed),
                   measured_at=int(pins_mod.time.time()) + pins_mod._OVERLAY_MAX_AGE_SECONDS)
    assert pins_mod.load_build_pins() == reviewed
    assert pins_mod.resolve_role_url(role, url) == url


def test_expired_overlay_is_replaced_by_the_next_measurement(reviewed, isolated_overlay):
    """Expiry costs availability only until the next drift re-measures."""
    url = sorted(reviewed)[0]
    role = pins_mod.role_for_url(url)
    _write_overlay(isolated_overlay, {role: {'url': url, 'digest': DIGEST_A}},
                   base=pins_mod._base(reviewed),
                   measured_at=int(pins_mod.time.time()) - pins_mod._OVERLAY_MAX_AGE_SECONDS - 1)
    assert pins_mod.load_build_pins() == reviewed

    def evaluate(script, *args):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {}
        return DIGEST_B

    refreshed = coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
    assert refreshed is not None
    stored = json.loads(isolated_overlay.read_text(encoding='utf-8'))
    assert stored['version'] == pins_mod._OVERLAY_VERSION
    assert stored['measured_at'] >= int(pins_mod.time.time()) - 5
    assert stored['roles'][role]['digest'] == DIGEST_B


def test_auto_refresh_records_every_pinned_asset(reviewed, isolated_overlay):
    import coretax_corporate

    seen = []

    def evaluate(script, *args):
        # The first call discovers current URLs; the rest measure each asset.
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {}
        seen.append(script)
        return DIGEST_B

    refreshed = coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)

    assert refreshed is not None
    assert set(refreshed) == set(reviewed)
    assert len(seen) == len(refreshed)
    assert isolated_overlay.exists()
    assert json.loads(isolated_overlay.read_text(encoding='utf-8'))['version'] == 3


def test_auto_refresh_uses_the_larger_reader_for_main(reviewed, isolated_overlay):
    """MAIN is the one reviewed chunk above 4 MiB; the 4 MiB guard refuses it."""
    import coretax_corporate
    from coretax_corporate_projection import MAIN_SOURCE

    scripts = {}

    def evaluate(script, url):
        scripts[url] = script
        return DIGEST_B

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
    assert scripts[MAIN_SOURCE] is coretax_corporate._MEASURE_MAIN_PIN_JS
    assert '5*1024*1024' in scripts[MAIN_SOURCE] and '4*1024*1024' not in scripts[MAIN_SOURCE]
    for url, script in scripts.items():
        if url != MAIN_SOURCE:
            assert script is coretax_corporate._MEASURE_PIN_JS


def test_auto_refresh_refuses_when_no_asset_can_be_measured(isolated_overlay):
    import coretax_corporate

    def evaluate(script, url):
        return 'missing'

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B) is None
    assert not isolated_overlay.exists(), 'an unverifiable build must not be recorded'


def test_auto_refresh_refuses_when_the_page_raises(isolated_overlay):
    import coretax_corporate

    def evaluate(script, url):
        raise RuntimeError('synthetic navigation')

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B) is None
    assert not isolated_overlay.exists()


def test_auto_refresh_records_the_assets_that_still_verify(
        reviewed, isolated_overlay, monkeypatch, tmp_path):
    """A retired chunk name must not abort the whole refresh.

    This is the live 27 Nov case: the portal rolled new chunk names, so the
    pinned non-CIT assets serve the ~8 KB shell. The assets that still verify
    must be recorded, and each refusal named by fixed role and state.
    """
    import coretax_corporate
    from coretax_corporate_projection import CIT_SOURCE, MAIN_SOURCE
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))

    def evaluate(script, *args):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {}
        url = args[0]
        if url in (CIT_SOURCE, MAIN_SOURCE):
            return DIGEST_B
        return 'fallback_html'

    with diagnostics.session(tmp_path, 'worker') as log:
        refreshed = coretax_corporate._auto_refresh_build_pins(
            SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
        assert log.flush()

    assert refreshed is not None
    assert set(refreshed) == {CIT_SOURCE, MAIN_SOURCE}
    stored = json.loads(isolated_overlay.read_text(encoding='utf-8'))
    assert set(stored['roles']) == {'cit', 'main'}

    refused = [e for e in records(tmp_path) if e['event'] == 'build.refresh_refused']
    assert refused, 'each unverified asset must be named'
    assert all(e['build_source'] == 'corporate' for e in refused)
    assert {e['refresh_asset_state'] for e in refused} == {'fallback_html'}
    # Roles only: no URL, digest or byte count may reach the record.
    blob = json.dumps(refused)
    assert 'http' not in blob and DIGEST_B not in blob
    assert {e['refresh_asset'] for e in refused} == {'l1', 'l2', 'l3', 'vendor'}


def test_auto_refresh_names_a_missing_asset_state(reviewed, isolated_overlay,
                                                  monkeypatch, tmp_path):
    """A non-2xx asset is reported as 'missing', not as a bare refusal."""
    import coretax_corporate
    from coretax_corporate_projection import CIT_SOURCE, MAIN_SOURCE
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))

    def evaluate(script, *args):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {}
        url = args[0]
        if url in (CIT_SOURCE, MAIN_SOURCE):
            return DIGEST_B
        return 'missing'

    with diagnostics.session(tmp_path, 'worker') as log:
        assert coretax_corporate._auto_refresh_build_pins(
            SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
        assert log.flush()

    refused = [e for e in records(tmp_path) if e['event'] == 'build.refresh_refused']
    assert {e['refresh_asset_state'] for e in refused} == {'missing'}


def test_auto_refresh_emits_no_refusal_when_every_asset_verifies(
        reviewed, isolated_overlay, monkeypatch, tmp_path):
    """The healthy path stays silent: no spurious WARNING on a good build."""
    import coretax_corporate
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))

    def evaluate(script, url):
        return DIGEST_B

    with diagnostics.session(tmp_path, 'worker') as log:
        assert coretax_corporate._auto_refresh_build_pins(
            SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
        assert log.flush()

    assert not [e for e in records(tmp_path) if e['event'] == 'build.refresh_refused']


@pytest.mark.parametrize('expected', [None, '', 'not-a-digest', DIGEST_B.upper(),
                                      DIGEST_B[:-1]])
def test_auto_refresh_refuses_an_unusable_expected_digest(isolated_overlay, expected):
    """A missing/unusable loaded digest must never admit a build.

    The gate passes the digest the page actually loaded. When that is None the
    re-measured CIT asset would otherwise compare equal to nothing and the
    build would be admitted with no evidence at all (None == None). Admission
    is refused; the positively measured assets are still recorded so the next
    run can use them.
    """
    import coretax_corporate

    def evaluate(script, url):
        return DIGEST_B

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=expected) is None
    assert isolated_overlay.exists(), 'verified assets must be recorded for the next run'
    stored = json.loads(isolated_overlay.read_text(encoding='utf-8'))
    assert stored['roles'], 'the positively measured CIT asset must be recorded'


def test_auto_refresh_records_nothing_when_no_asset_verifies(isolated_overlay):
    """Nothing measured means nothing to record, and no admission."""
    import coretax_corporate

    def evaluate(script, url):
        return 'fallback_html'

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=None) is None
    assert not isolated_overlay.exists(), 'an unverified build must not be persisted'


def test_gate_records_the_overlay_when_the_loaded_digest_is_missing(
        monkeypatch, tmp_path, isolated_overlay):
    """A renamed chunk leaves no loaded digest; the run must still self-heal.

    This is the live 27 Nov case: the pinned CIT URL is a retired name the
    document never referenced, so the gate's loaded digest is None. The refresh
    must still run, record what verifies, and refuse admission for this run.
    """
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))

    def evaluate(script, *args):
        # Nothing loaded for the pinned CIT URL; a fresh fetch still verifies.
        return None if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH) else DIGEST_B

    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(),
            approved_digest=DIGEST_A)
        assert log.flush()

    assert forms is None
    events = records(tmp_path)
    assert [e for e in events if e['event'] == 'build.contract_drift']
    assert not [e for e in events if e['event'] == 'build.auto_admitted']
    assert isolated_overlay.exists(), 'the verified assets must be recorded for the next run'


def test_auto_refresh_does_not_record_a_mismatched_cit_asset(reviewed, isolated_overlay):
    """The overlay is written only after the re-measured CIT asset is verified."""
    import coretax_corporate
    from coretax_corporate_projection import CIT_SOURCE

    def evaluate(script, url):
        return DIGEST_A if url == CIT_SOURCE else DIGEST_B

    refreshed = coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)

    assert refreshed is None
    assert not isolated_overlay.exists(), 'an unverified build must not be persisted'


def test_gate_auto_admits_on_drift_and_emits_diagnostic(
        monkeypatch, tmp_path, isolated_overlay):
    """A redeploy is admitted only after every pinned asset re-measures.

    This is the live regression: NPWP 0211096821016000 captured native JSON on
    24 Nov and fell to DOM on 26 Nov purely because the portal redeployed. The
    gate must now re-verify and admit instead of silently degrading.
    """
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))

    def evaluate(script, *args):
        return DIGEST_B  # the redeployed build, every asset verifies

    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(),
            approved_digest=DIGEST_A)
        assert log.flush()

    assert forms is None, 'the stubbed tab list is empty, so observation stops'
    events = records(tmp_path)
    admitted = [e for e in events if e['event'] == 'build.auto_admitted']
    assert len(admitted) == 1 and admitted[0]['build_source'] == 'corporate'
    assert not [e for e in events if e['event'] == 'build.unfamiliar_build']
    assert isolated_overlay.exists(), 'the admitted build must be recorded'


def test_gate_refuses_and_records_nothing_when_the_remeasure_disagrees(
        monkeypatch, tmp_path, isolated_overlay):
    """A page whose loaded chunk differs from a fresh fetch stays fail-closed."""
    import coretax_browser
    import coretax_corporate
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))

    def evaluate(script, *args):
        # The loaded chunk is DIGEST_B; a fresh fetch of the same URL says DIGEST_A.
        return DIGEST_A if script not in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH) else DIGEST_B

    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(),
            approved_digest=DIGEST_A)
        assert log.flush()

    assert forms is None
    events = records(tmp_path)
    assert [e for e in events if e['event'] == 'build.contract_drift']
    assert not [e for e in events if e['event'] == 'build.auto_admitted']
    assert not isolated_overlay.exists(), 'a mismatched build must not be recorded'

def test_role_overlay_follows_a_renamed_chunk(reviewed, isolated_overlay):
    """The point of keying by role: a rename is followed, not refused.

    A rotation keeps the numeric chunk id and changes the hash, so the live
    shell resolves the same role to a new filename. Recording that under the
    role lets the next process pick the new URL up without a release.
    """
    old_cit = coretax_corporate.CIT_SOURCE_URL
    new_cit = old_cit.replace('525.4e63a9d496f5561d', '525.111122223333444f')
    assert new_cit != old_cit

    assert pins_mod.record_local_pins({new_cit: DIGEST_B}) is True
    stored = json.loads(isolated_overlay.read_text(encoding='utf-8'))
    assert stored['roles']['cit'] == {'url': new_cit, 'digest': DIGEST_B}

    # The role now resolves to the new filename...
    assert pins_mod.resolve_role_url('cit', old_cit) == new_cit
    # ...and the merged allowlist carries the new URL, not the retired one.
    merged = pins_mod.load_build_pins()
    assert merged.get(new_cit) == DIGEST_B

    # A role the overlay never measured still falls back to the reviewed URL.
    assert pins_mod.resolve_role_url('main', 'https://x/main.js') == 'https://x/main.js'


def test_stale_role_overlay_is_ignored_after_a_reviewed_ship(
        reviewed, isolated_overlay, monkeypatch, tmp_path):
    """A role entry measured against a retired bundle must not be followed."""
    old_cit = coretax_corporate.CIT_SOURCE_URL
    new_cit = old_cit.replace('525.4e63a9d496f5561d', '525.999988887777666f')
    assert pins_mod.record_local_pins({new_cit: DIGEST_B}) is True

    root = tmp_path / 'app'
    (root / 'resources').mkdir(parents=True)
    retired = dict(reviewed)
    retired[old_cit] = DIGEST_A
    (root / 'resources' / 'build-pins.json').write_text(
        json.dumps({'version': 1, 'digests': retired}), encoding='utf-8')
    monkeypatch.setattr(pins_mod, '__file__', str(root / 'coretax_build_pins.py'))

    assert pins_mod.resolve_role_url('cit', old_cit) == old_cit
    assert pins_mod.load_build_pins() == retired


def test_discovery_follows_a_renamed_chunk_from_the_live_runtime_map(
        reviewed, isolated_overlay):
    """Discovery resolves a retired URL to the filename the portal serves now.

    The shell names the runtime chunk; the runtime chunk carries the id->hash
    map. A rotation changes the hash and keeps the id, so the reviewed URL's
    id resolves to the new filename without any reviewed change.
    """
    import coretax_corporate

    old_cit = coretax_corporate.CIT_SOURCE_URL
    new_cit = old_cit.replace('525.4e63a9d496f5561d', '525.abcdef0123456789')
    shell = ('<html><head><base href="https://coretax.intranet.pajak.go.id/returnsheets/id-ID/">'
             '<script src="runtime.aaaabbbbccccdddd.js"></script>'
             '<script src="main.ddddeeeeffff0000.js"></script></head></html>')
    runtime = '{525:"abcdef0123456789",803:"1111222233334444"}'

    def evaluate(script, arg=None):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            # Minimal DOM the discovery script reads.
            return {old_cit: new_cit}
        return DIGEST_B

    refreshed = coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
    assert refreshed is not None
    # Measured under the live URL, so the role follows the rename.
    assert new_cit in refreshed
    stored = json.loads(isolated_overlay.read_text(encoding='utf-8'))
    assert stored['roles']['cit']['url'] == new_cit
    assert shell and runtime  # the fixtures document the real page shape


@pytest.mark.parametrize('loaded,write_ok,admitted', [
    (DIGEST_B, True, True),
    (None, True, False),
    (DIGEST_A, True, False),
    (DIGEST_B, False, False),
])
def test_missing_retired_cit_retries_once_before_form_observation(
        monkeypatch, tmp_path, isolated_overlay, loaded, write_ok, admitted):
    import coretax_browser
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    old = coretax_corporate.CIT_SOURCE_URL
    new = old.rsplit('/', 1)[0] + '/525.abcdef0123456789.js'
    old_l1 = next(url for url in pins_mod.load_build_pins()
                  if pins_mod.role_for_url(url) == 'l1')
    new_l1 = old_l1.rsplit('/', 1)[0] + '/803.abcdef0123456789.js'
    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    if not write_ok:
        monkeypatch.setattr(pins_mod, 'record_local_pins', lambda *a: False)
    hashes, observed = [], []

    def evaluate(script, arg):
        if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH):
            hashes.append(arg)
            return loaded if arg == new else None
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {old: new, old_l1: new_l1}
        return DIGEST_B

    def tabs(page):
        observed.append(coretax_corporate._current_pins()[0][0])
        return object(), SimpleNamespace(count=lambda: 0)

    monkeypatch.setattr(coretax_corporate, '_tabs', tabs)
    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        assert coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(),
            approved_digest=DIGEST_A) is None  # structural refusal still applies
        assert log.flush()
    persisted = write_ok and loaded != DIGEST_A
    assert hashes == [old, new]  # replacement proof precedes any overlay write
    assert observed == ([new] if persisted else [old])
    events = records(tmp_path)
    assert sum(e['event'] == 'build.auto_admitted' for e in events) == int(admitted)
    assert sum(e['event'] == 'build.contract_drift' for e in events) == int(not admitted)
    if persisted:
        assert json.loads(isolated_overlay.read_text(encoding='utf-8'))['roles']['l1']['url'] == new_l1
    else:
        assert not isolated_overlay.exists()


def test_refresh_after_previous_rotation_measures_one_url_per_role(
        isolated_overlay, reviewed):
    old = coretax_corporate.CIT_SOURCE_URL
    current = old.rsplit('/', 1)[0] + '/525.abcdef0123456789.js'
    assert pins_mod.record_local_pins({current: DIGEST_A})
    reads = []

    def evaluate(script, arg):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {}
        reads.append(arg)
        return DIGEST_B

    refreshed = coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
    assert refreshed is not None
    assert current in reads and old not in reads
    assert len(reads) == len(reviewed) == len(set(reads))
    assert json.loads(isolated_overlay.read_text(encoding='utf-8'))['roles']['cit']['url'] == current


@pytest.mark.parametrize('replacement', [
    'https://synthetic.invalid/803.abcdef0123456789.js',
    'https://coretax.intranet.pajak.go.id/returnsheets/id-ID/804.abcdef0123456789.js',
    'https://coretax.intranet.pajak.go.id/another/803.abcdef0123456789.js',
])
def test_discovery_cannot_fetch_outside_the_reviewed_role(isolated_overlay, replacement):
    l1 = next(url for url in pins_mod.load_build_pins() if pins_mod.role_for_url(url) == 'l1')
    reads = []

    def evaluate(script, arg):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {l1: replacement}
        reads.append(arg)
        return DIGEST_B

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B)
    assert l1 in reads and replacement not in reads

def _aged_partial_overlay(reviewed, isolated_overlay):
    covered = {url: DIGEST_B for url in reviewed if pins_mod.role_for_url(url) != 'l1'}
    now = int(pins_mod.time.time())
    _write_overlay(isolated_overlay, {
        pins_mod.role_for_url(url): {'url': url, 'digest': digest}
        for url, digest in covered.items()}, base=pins_mod._base(reviewed),
        measured_at=now - pins_mod._PARTIAL_RETRY_SECONDS)
    return covered, now


def test_partial_refresh_cooldown_survives_failed_attempt(reviewed, isolated_overlay):
    covered, now = _aged_partial_overlay(reviewed, isolated_overlay)
    before = isolated_overlay.read_bytes()
    assert pins_mod.claim_partial_refresh(now=now) == covered
    assert pins_mod.claim_partial_refresh(now=now + pins_mod._PARTIAL_RETRY_SECONDS - 1) == {}
    assert isolated_overlay.read_bytes() == before
    assert pins_mod.claim_partial_refresh(now=now + pins_mod._PARTIAL_RETRY_SECONDS) == covered


@pytest.mark.parametrize('kind', ['complete', 'absent', 'expired', 'retired', 'young'])
def test_partial_refresh_only_for_due_active_incomplete_overlay(reviewed, isolated_overlay, kind):
    covered, now = _aged_partial_overlay(reviewed, isolated_overlay)
    if kind == 'absent':
        isolated_overlay.unlink()
    else:
        data = json.loads(isolated_overlay.read_text(encoding='utf-8'))
        if kind == 'complete':
            url = next(url for url in reviewed if pins_mod.role_for_url(url) == 'l1')
            data['roles']['l1'] = {'url': url, 'digest': DIGEST_B}
        elif kind == 'expired':
            data['measured_at'] = now - pins_mod._OVERLAY_MAX_AGE_SECONDS - 1
        elif kind == 'retired':
            data['base'] = 'c' * 64
        else:
            data['measured_at'] = now - pins_mod._PARTIAL_RETRY_SECONDS + 1
        isolated_overlay.write_text(json.dumps(data), encoding='utf-8')
    assert pins_mod.claim_partial_refresh(now=now) == {}
    assert not isolated_overlay.with_name(pins_mod._PARTIAL_RETRY_NAME).exists()
    assert covered


@pytest.mark.parametrize('outcome', ['recovered', 'still_missing', 'known_role_changed'])
def test_healthy_cit_can_repair_l1_once_without_losing_existing_pins(
        monkeypatch, tmp_path, reviewed, isolated_overlay, outcome):
    import coretax_browser
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    covered, _ = _aged_partial_overlay(reviewed, isolated_overlay)
    old_bytes = isolated_overlay.read_bytes()
    old_l1 = next(url for url in reviewed if pins_mod.role_for_url(url) == 'l1')
    new_l1 = old_l1.rsplit('/', 1)[0] + '/803.abcdef0123456789.js'
    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))
    discoveries = []

    def evaluate(script, arg):
        if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH):
            return DIGEST_B
        if script is coretax_corporate._DISCOVER_PIN_JS:
            discoveries.append(arg)
            return {old_l1: new_l1}
        if arg == new_l1 and outcome == 'still_missing':
            return 'fallback_html'
        if pins_mod.role_for_url(arg) == 'main' and outcome == 'known_role_changed':
            return DIGEST_A
        return DIGEST_B

    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        for _ in range(2):
            assert coretax_corporate.observe_forms(
                page, record, ('synthetic', 2025, 'period'), object(),
                approved_digest=DIGEST_B) is None
        assert log.flush()
    assert len(discoveries) == 1
    events = records(tmp_path)
    assert not [e for e in events if e['event'] == 'build.contract_drift']
    if outcome == 'recovered':
        assert pins_mod.load_build_pins()[new_l1] == DIGEST_B
        assert all(pins_mod.load_build_pins()[url] == value for url, value in covered.items())
        assert sum(e['event'] == 'build.partial_refreshed' for e in events) == 1
    else:
        assert isolated_overlay.read_bytes() == old_bytes
        assert not [e for e in events if e['event'] == 'build.partial_refreshed']

@pytest.mark.parametrize('expected', [None, DIGEST_B])
def test_positive_replacement_contradiction_preserves_existing_overlay(
        isolated_overlay, reviewed, expected):
    old = coretax_corporate.CIT_SOURCE_URL
    new = old.rsplit('/', 1)[0] + '/525.abcdef0123456789.js'
    assert pins_mod.record_local_pins({old: DIGEST_A})
    before = isolated_overlay.read_bytes()
    reads = []

    def evaluate(script, arg):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {old: new}
        if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH):
            reads.append(arg)
            return DIGEST_A
        return DIGEST_B

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=expected, retry_loaded=True) is None
    assert reads == [new]
    assert isolated_overlay.read_bytes() == before


def test_missing_replacement_proof_records_only_for_next_job(isolated_overlay):
    old = coretax_corporate.CIT_SOURCE_URL
    new = old.rsplit('/', 1)[0] + '/525.abcdef0123456789.js'

    def evaluate(script, arg):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {old: new}
        if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH):
            return None
        return DIGEST_B

    assert coretax_corporate._auto_refresh_build_pins(
        SimpleNamespace(evaluate=evaluate), expected_digest=DIGEST_B, retry_loaded=True) is None
    assert pins_mod.load_build_pins()[new] == DIGEST_B


def test_cancelled_replacement_proof_never_writes_overlay(isolated_overlay):
    import coretax_browser

    old = coretax_corporate.CIT_SOURCE_URL
    new = old.rsplit('/', 1)[0] + '/525.abcdef0123456789.js'
    assert pins_mod.record_local_pins({old: DIGEST_A})
    before = isolated_overlay.read_bytes()
    checked = []

    def evaluate(script, arg):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {old: new}
        if script in (coretax_corporate._STRUCTURAL_BUILD_HASH, coretax_corporate._BUILD_HASH):
            checked.append(arg)
        return DIGEST_B

    def stop():
        if checked:
            raise coretax_browser.CaptureCancelled()

    with pytest.raises(coretax_browser.CaptureCancelled):
        coretax_corporate._auto_refresh_build_pins(
            SimpleNamespace(evaluate=evaluate), stop, expected_digest=None, retry_loaded=True)
    assert checked == [new]
    assert isolated_overlay.read_bytes() == before

def test_fetch_only_drift_cannot_admit_a_new_pin(monkeypatch, tmp_path, isolated_overlay):
    """Legacy resource evidence must never become loaded-script custody."""
    import coretax_browser
    import coretax_json
    from spt_desktop import diagnostics
    from test_diagnostics import records

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))

    def evaluate(script, *args):
        if script is coretax_corporate._BUILD_HASH:
            return None
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {}
        return DIGEST_B

    page = SimpleNamespace(url='https://synthetic.invalid/view', evaluate=evaluate)
    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        assert coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(),
            approved_digest=DIGEST_A) is None
        assert log.flush()
    events = records(tmp_path)
    assert any(e['event'] == 'build.contract_drift' for e in events)
    assert not any(e['event'] == 'build.auto_admitted' for e in events)
    assert isolated_overlay.exists()  # record-only, never in-run admission

@pytest.mark.parametrize('failure', ['measurement_unavailable', 'loaded_probe_error', 'loaded_mismatch',
                                     'loaded_unavailable', 'overlay_write_failed', 'overlay_verify_failed'])
def test_masa_refresh_reports_required_role_refusal(reviewed, isolated_overlay, monkeypatch, failure):
    from spt_desktop import diagnostics
    from test_diagnostics import records

    l2 = next(url for url in reviewed if pins_mod.role_for_url(url) == 'l2')
    def evaluate(script, arg):
        if script is coretax_corporate._DISCOVER_PIN_JS:
            return {}
        if script in (coretax_corporate._MEASURE_PIN_JS, coretax_corporate._MEASURE_MAIN_PIN_JS):
            return 'missing' if arg == l2 and failure == 'measurement_unavailable' else DIGEST_B
        if arg == l2:
            if failure == 'loaded_probe_error':
                raise RuntimeError('fixture-sensitive-marker')
            if failure == 'loaded_mismatch':
                return DIGEST_A
            if failure == 'loaded_unavailable':
                return None
        return DIGEST_B

    if failure == 'overlay_write_failed':
        monkeypatch.setattr(pins_mod, 'record_local_pins', lambda *args: False)
    elif failure == 'overlay_verify_failed':
        monkeypatch.setattr(pins_mod, 'record_local_pins', lambda *args: True)
    root = isolated_overlay.parent / 'logs'
    with diagnostics.session(root, 'worker') as log:
        assert coretax_corporate._auto_refresh_build_pins(SimpleNamespace(evaluate=evaluate),
            expected_digest=None, required_loaded_roles=('main', 'l2')) is None
        assert log.flush()
    events = [e for e in records(root) if e['event'] == 'build.required_role_refused']
    assert len(events) == 1
    global_failure = failure.startswith('overlay_')
    assert events[0]['refresh_asset'] == ('overlay' if global_failure else 'l2')
    assert events[0]['refresh_asset_state'] == failure
    assert events[0]['build_source'] == ('overlay' if global_failure else 'ppn_chunk')
    assert not isolated_overlay.exists()
    assert all('fixture-sensitive-marker' not in f.read_text(encoding='utf-8')
               for f in root.glob('*.jsonl'))


def test_financial_pins_resolve_rotations_written_after_import(reviewed, isolated_overlay):
    from urllib.parse import urlparse
    from coretax_attachments import _pdf_source_pins

    expected = {urlparse(url).path: digest for url, digest in reviewed.items()
                if pins_mod.role_for_url(url) in ('cit', 'main')}
    initial = _pdf_source_pins()
    assert initial == expected
    root = next(url.rsplit('/', 1)[0] for url in reviewed if pins_mod.role_for_url(url) == 'cit')
    rotated = {root + '/525.' + 'a' * 16 + '.js': DIGEST_A,
               root + '/main.' + 'b' * 16 + '.js': DIGEST_B}
    assert pins_mod.record_local_pins(rotated)
    assert _pdf_source_pins() == {urlparse(url).path: digest for url, digest in rotated.items()}
    assert initial == expected


def test_financial_role_snapshot_refuses_a_misdirected_overlay(reviewed, isolated_overlay):
    from coretax_attachments import _pdf_source_pins

    main = next(url for url in reviewed if pins_mod.role_for_url(url) == 'main')
    _write_overlay(isolated_overlay,
                   {'main': {'url': main.replace('/id-ID/', '/unreviewed/'), 'digest': DIGEST_B}},
                   base=pins_mod._base(reviewed))
    assert _pdf_source_pins() == {}
