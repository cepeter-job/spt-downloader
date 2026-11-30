"""Build-pin allowlist: reviewed file wins, failures fail closed."""
import json

import coretax_build_pins as pins_mod

GOOD = {'version': 1, 'digests': {'https://example.invalid/a.js': 'a' * 64}}


def test_valid_file_returns_digests(tmp_path):
    path = tmp_path / 'pins.json'
    path.write_text(json.dumps(GOOD), encoding='utf-8')
    assert pins_mod.load_build_pins(path) == GOOD['digests']


def test_missing_file_fails_closed(tmp_path):
    assert pins_mod.load_build_pins(tmp_path / 'absent.json') == {}


def test_corrupt_file_fails_closed(tmp_path):
    path = tmp_path / 'pins.json'
    path.write_text('{not json', encoding='utf-8')
    assert pins_mod.load_build_pins(path) == {}


def test_wrong_shape_fails_closed(tmp_path):
    for payload in ({'version': 2, 'digests': GOOD['digests']},
                    {'version': 1, 'digests': {}},
                    {'version': 1, 'digests': {'http://x/a.js': 'a' * 64}},
                    {'version': 1, 'digests': {'https://x/a.js': 'xyz'}},
                    {'version': 1}):
        path = tmp_path / 'pins.json'
        path.write_text(json.dumps(payload), encoding='utf-8')
        assert pins_mod.load_build_pins(path) == {}


def test_checked_in_pins_cover_all_observer_sources():
    """The shipped pin file must pin every URL an observer hashes."""
    pins = pins_mod.load_build_pins()
    assert len(pins) == 6
    assert all(digest and len(digest) == 64 for digest in pins.values())


def test_single_source_constants_match_the_pin_file():
    """Duplicate digest constants must not drift from build-pins.json."""
    import coretax_corporate
    import coretax_json
    pins = pins_mod.load_build_pins()
    assert coretax_corporate.CIT_SOURCE_SHA256 == pins[coretax_corporate.CIT_SOURCE_URL]
    assert coretax_json.REFERENCE_ORDER_SHA256 == pins[coretax_json.REFERENCE_ORDER_SOURCE]


def test_overlay_is_stamped_with_the_reviewed_bundle(tmp_path, monkeypatch):
    """The overlay records which reviewed bundle it was measured against."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    url = sorted(pins_mod.load_build_pins())[0]
    assert pins_mod.record_local_pins({url: 'b' * 64}) is True
    stored = json.loads(pins_mod.local_pins_path().read_text(encoding='utf-8'))
    assert stored['version'] == 3
    assert stored['base'] == pins_mod._base(pins_mod._reviewed())
    # A time stamp is what keeps one redeploy's override from governing every
    # later run; without it the overlay is treated as expired.
    assert type(stored['measured_at']) is int and stored['measured_at'] > 0
    role = pins_mod.role_for_url(url)
    assert stored['roles'][role] == {'url': url, 'digest': 'b' * 64}


def test_clear_local_pins_removes_the_overlay(tmp_path, monkeypatch):
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    url = sorted(pins_mod.load_build_pins())[0]
    assert pins_mod.record_local_pins({url: 'b' * 64}) is True
    pins_mod.clear_local_pins()
    assert not pins_mod.local_pins_path().exists()
    pins_mod.clear_local_pins()  # a second reset is a no-op, never an error
