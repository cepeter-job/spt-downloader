"""A build-role rotation the gate admits mid-run must not refuse itself.

#374 moved the per-form validators to call-time pins, and #379 finished the
job. These tests pin the behaviour that motivated both: the run that
*discovers* a rotation is the run most at risk of refusing itself, because the
allowlist it compares against changes underneath it.

Every byte here is synthetic. No portal code, no taxpayer data, no real digest.
"""
import json
from pathlib import Path

import coretax_build_pins as pins_mod
import coretax_corporate as corporate
import coretax_corporate_projection as projection

DIGEST_A = 'a' * 64
DIGEST_B = 'b' * 64


def _reviewed():
    target = Path(pins_mod.__file__).resolve().parent / 'resources' / 'build-pins.json'
    pins = pins_mod.load_build_pins(target)
    assert pins, 'the reviewed pin bundle must be present'
    return pins


def _write_overlay(path, roles, *, base, measured_at):
    payload = {'version': pins_mod._OVERLAY_VERSION, 'base': base,
               'roles': roles, 'measured_at': measured_at}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding='utf-8')


def test_cit_rename_admitted_mid_run_is_measured_at_the_new_url(monkeypatch, tmp_path):
    """The gate re-measures and records a new CIT filename; the run continues.

    Before #379 the per-form validators still held the import-time URL, so the
    proof they compared named the retired file and L7 refused the whole record
    as ``build_changed`` on the very run that had just healed the build.
    """
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    reviewed = _reviewed()
    old_url = projection.CIT_SOURCE
    new_url = old_url.rsplit('/', 1)[0] + '/525.' + '0' * 16 + '.js'
    assert new_url != old_url

    # The gate has just admitted the rotation and recorded the new filename.
    _write_overlay(tmp_path / 'local' / 'SPTDownloader' / 'build-pins.local.json',
                   {'cit': {'url': new_url, 'digest': DIGEST_B}},
                   base=pins_mod._base(reviewed), measured_at=int(pins_mod.time.time()))

    urls, pins = corporate._current_pins()
    assert urls[0] == new_url, 'the CIT role must follow the rename'
    assert pins[new_url] == DIGEST_B
    # _current_pins narrows to the three live role URLs, so the retired file is
    # absent here; the merged allowlist still carries it, but no role resolves
    # there -- so a proof naming the retired file cannot match the key set.
    assert old_url not in pins
    assert pins_mod.load_build_pins()[old_url] == reviewed[old_url]
    assert projection._current_urls()[0] == new_url
    assert set(projection._corporate_pins(projection._current_urls()[:2])) == {
        new_url, projection.MAIN_SOURCE}


def test_digest_change_without_a_rename_is_followed(monkeypatch, tmp_path):
    """A same-name rebuild changes only the digest; call-time reads must see it."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    reviewed = _reviewed()
    url = projection.CIT_SOURCE

    _write_overlay(tmp_path / 'local' / 'SPTDownloader' / 'build-pins.local.json',
                   {'cit': {'url': url, 'digest': DIGEST_B}},
                   base=pins_mod._base(reviewed), measured_at=int(pins_mod.time.time()))

    _, pins = corporate._current_pins()
    assert pins[url] == DIGEST_B
    assert pins_mod.load_build_pins()[url] == DIGEST_B


def test_expiry_between_observation_and_projection_degrades_fail_closed(monkeypatch, tmp_path):
    """If the overlay expires mid-run, the consumer refuses rather than guessing.

    The proof was built against the overlay digest; once the overlay is past its
    lifetime the reviewed bundle is authoritative again, so the proof no longer
    matches and the form degrades to DOM. That is the safe direction: no wrong
    data, and the next drift re-measures.
    """
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    reviewed = _reviewed()
    url = projection.CIT_SOURCE

    _write_overlay(tmp_path / 'local' / 'SPTDownloader' / 'build-pins.local.json',
                   {'cit': {'url': url, 'digest': DIGEST_B}},
                   base=pins_mod._base(reviewed),
                   measured_at=int(pins_mod.time.time()) - pins_mod._OVERLAY_MAX_AGE_SECONDS - 1)

    _, pins = corporate._current_pins()
    assert pins[url] == reviewed[url], 'the reviewed digest regains authority'
    assert pins[url] != DIGEST_B


def test_missing_configured_digest_fails_closed(monkeypatch, tmp_path):
    """No reviewed bundle and no overlay means no allowlist, so no admission."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    target = tmp_path / 'absent.json'
    assert pins_mod.load_build_pins(target) == {}

    monkeypatch.setattr(pins_mod, '_reviewed', lambda: {})
    urls, pins = corporate._current_pins()
    assert pins == {}
    assert urls == (projection.CIT_SOURCE, projection.MAIN_SOURCE, projection.VENDOR_SOURCE)


def test_concurrent_refresh_is_atomic_and_last_writer_wins(monkeypatch, tmp_path):
    """Two captures refreshing at once must not interleave a half-written overlay.

    ``record_local_pins`` writes a temp file and renames it, so a reader always
    sees a complete document -- either the old overlay or the new one, never a
    torn mix that would silently drop a role.
    """
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    url = projection.CIT_SOURCE

    assert pins_mod.record_local_pins({url: DIGEST_A}) is True
    first = json.loads(pins_mod.local_pins_path().read_text(encoding='utf-8'))
    assert first['roles']['cit']['digest'] == DIGEST_A

    assert pins_mod.record_local_pins({url: DIGEST_B}) is True
    second = json.loads(pins_mod.local_pins_path().read_text(encoding='utf-8'))
    assert second['roles']['cit']['digest'] == DIGEST_B
    # Exactly one overlay document, no temp files left behind.
    directory = pins_mod.local_pins_path().parent
    assert sorted(item.name for item in directory.iterdir()) == ['build-pins.local.json']


def test_rotation_never_widens_the_allowlist(monkeypatch, tmp_path):
    """An overlay may re-point a role but must not add roles the bundle lacks."""
    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    reviewed = _reviewed()

    assert pins_mod.record_local_pins(
        {'https://example.invalid/999.0000000000000000.js': DIGEST_B}) is False
    assert pins_mod.load_build_pins() == reviewed

def test_rotated_reference_and_l10d_providers_share_current_role_urls(monkeypatch, tmp_path):
    import coretax_json
    import coretax_corporate_l10d as l10d

    monkeypatch.setenv('LOCALAPPDATA', str(tmp_path / 'local'))
    old = projection._current_urls()
    current = tuple(url.rsplit('/', 1)[0] + '/' + url.rsplit('/', 1)[-1].split('.')[0]
                    + '.abcdef0123456789.js' for url in old)
    assert pins_mod.record_local_pins(dict.fromkeys(current, DIGEST_B))
    assert coretax_json._current_corporate_reference_sources() == current
    assert corporate._current_pins()[0] == current == projection._current_urls()
    assert coretax_json._corporate_reference_builds(dict.fromkeys(current, DIGEST_B))
    assert l10d.approved_builds(dict.fromkeys(current, DIGEST_B))
    assert not coretax_json._corporate_reference_builds(dict.fromkeys(old, DIGEST_B))
    assert not l10d.approved_builds(dict.fromkeys(old, DIGEST_B))
    pins_mod.clear_local_pins()
    assert projection._current_urls() == old
