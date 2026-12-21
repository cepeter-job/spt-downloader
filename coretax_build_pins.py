"""Build-pin allowlist loader: reviewed data, fail-closed when absent.

The live Coretax frontend redeploys without notice, rotating the hashed
filename of every chunk. Pins therefore live in resources/build-pins.json
(reviewed data) instead of scattered Python constants; a missing or malformed
file yields an empty allowlist, which fails closed to DOM capture.

A redeploy needs no release. When the observer sees a build it does not
recognise it discovers what the portal currently serves, re-measures those
assets, and records them in a user-scoped overlay keyed by *role* rather than
by URL (build-pins.local.json, version 3). Keying by role is what makes a
rename self-healing: the overlay can follow a chunk to its new filename,
where a URL-keyed overlay could only ever override digests for URLs the
reviewed file already listed.

The overlay is stamped with the reviewed bundle it was measured against, so
shipping a new reviewed file invalidates it and the reviewed bundle stays
authoritative whenever it changes. It is also stamped with the time it was
measured and expires after ``_OVERLAY_MAX_AGE_SECONDS``: an override nobody
re-measured is not evidence, so the reviewed pins regain authority on a fixed
cadence instead of an overlay from one redeploy governing every later run. The
expiry is harmless to availability -- the next drift re-measures and records a
fresh overlay -- and it is the only way a reviewed pin update that does not
change the bundle (a re-measured value for the same build) can ever take
effect. Admission still requires the re-measured CIT asset to equal the digest
the page actually loaded, and the structural checks in the observer remain the
real gate on the build.
"""
import contextlib
from contextvars import ContextVar
import hashlib
import json
import os
import re
import stat
import tempfile
import time
from pathlib import Path

# Reviewed 2026-12-07 provider tuple (corporate-l10c-control-mapping report).
# Only saved v1 corporate replay can select this immutable historical policy.
DECEMBER_7_CORPORATE_BUILDS = {
    'https://coretax.intranet.pajak.go.id/returnsheets/id-ID/525.98aaab04bf61e25a.js':
        'cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239',
    'https://coretax.intranet.pajak.go.id/returnsheets/id-ID/main.d61f01fa867aea90.js':
        'b9962ab70f213747fb2c1d9da8caa052c4d3cac419355c560a4930475799134d',
    'https://coretax.intranet.pajak.go.id/returnsheets/id-ID/vendor.c32c4ee39d966e30.js':
        '6458fddb0ca985860e262293ea1251518f44df497dec987f58ae79eae110d173',
}
DECEMBER_7_VENDOR_SHA256 = next(digest for url, digest in DECEMBER_7_CORPORATE_BUILDS.items()
                                if '/vendor.' in url)
_REPLAY_V1 = ContextVar('historical_corporate_replay_v1', default=False)


@contextlib.contextmanager
def historical_corporate_replay(capture):
    """Scope retired pins to call-time resolution during saved v1 replay.

    Import-time pin constants are not changed. Never persist an overlay.
    """
    provider = capture.get('corporate_reference_providers') if isinstance(capture, dict) else None
    recognized = (isinstance(capture, dict) and type(capture.get('version')) is int
                  and capture['version'] == 1 and isinstance(provider, dict)
                  and provider.get('kind') == 'corporate-reference-providers-v1'
                  and provider.get('builds') == DECEMBER_7_CORPORATE_BUILDS)
    token = _REPLAY_V1.set(recognized)
    try:
        yield
    finally:
        _REPLAY_V1.reset(token)


_DIGEST = re.compile(r'\A[0-9a-f]{64}\Z')
_CHUNK_ID = re.compile(r'(\d{3,4})\.[0-9a-f]{16}\.js\Z')
_LOCAL_NAME = 'build-pins.local.json'
_OVERLAY_VERSION = 3
# One week: long enough that a stable portal is not re-measured on every run,
# short enough that a reviewed pin update is never masked for a whole release
# cycle. The portal has redeployed twice in one day, so this is not the
# dominant term in how long an override lives.
_OVERLAY_MAX_AGE_SECONDS = 7 * 24 * 60 * 60
_PARTIAL_RETRY_SECONDS = 30 * 60
_PARTIAL_RETRY_NAME = 'build-pins.retry'

# The numeric chunk id is stable across rotations; only its hash changes. That
# is what lets a role follow a rename. Ids are the ones the reviewed bundle
# pins, so an unrecognised id degrades to a chunkN role instead of colliding.
# The 2026-12-10 runtime moved Article2126 from 803 to 353.
# Both IDs are explicitly reviewed aliases of the same semantic role.
_ROLE_BY_CHUNK = {'525': 'cit', '803': 'l1', '353': 'l1', '640': 'l2', '693': 'l3'}


def _valid(digests):
    """Return a clean {url: digest} copy, or None when anything is unusable."""
    if not isinstance(digests, dict) or not digests:
        return None
    for url, digest in digests.items():
        if not isinstance(url, str) or not url.startswith('https://'):
            return None
        if not isinstance(digest, str) or not _DIGEST.match(digest):
            return None
    return dict(digests)


def role_for_url(url):
    """Map a pinned URL to its stable role, never echoing the URL itself."""
    name = url.rsplit('/', 1)[-1]
    if name.startswith('main.'):
        return 'main'
    if name.startswith('vendor.'):
        return 'vendor'
    found = _CHUNK_ID.match(name)
    if found:
        return _ROLE_BY_CHUNK.get(found.group(1), 'chunk' + found.group(1))
    return 'other'


def local_pins_path():
    """User-scoped overlay written when a redeploy is auto-admitted."""
    base = os.environ.get('LOCALAPPDATA') or os.environ.get('XDG_STATE_HOME')
    if not base:
        return None
    return Path(base) / 'SPTDownloader' / _LOCAL_NAME


def _read_pins(target):
    """Read one pin file verbatim; anything unusable yields an empty allowlist."""
    try:
        data = json.loads(Path(target).read_text(encoding='utf-8'))
        if not isinstance(data, dict) or data.get('version') != 1:
            return {}
        return _valid(data.get('digests')) or {}
    except Exception:
        # A broken pin file must never crash startup or grant native
        # eligibility; DOM fallback is the safe default.
        return {}


def _reviewed():
    """The reviewed bundle, read verbatim and never merged with the overlay."""
    root = Path(__file__).resolve().parent
    return _read_pins(root / 'resources' / 'build-pins.json')


def _base(digests):
    """Stable identity of a reviewed bundle, so a new release drops the overlay."""
    canonical = json.dumps(digests, sort_keys=True, separators=(',', ':'))
    return hashlib.sha256(canonical.encode('utf-8')).hexdigest()


def _overlay():
    """Return the raw overlay document, or {} when absent or unusable."""
    target = local_pins_path()
    if target is None:
        return {}
    try:
        data = json.loads(target.read_text(encoding='utf-8'))
        if not isinstance(data, dict):
            return {}
        # A version 1 overlay was URL-keyed and cannot follow a rename; a
        # version 2 one is role-keyed but never expires; version 3 is role-keyed
        # and time-stamped. Anything else is ignored.
        if data.get('version') != _OVERLAY_VERSION:
            return {}
        roles = data.get('roles')
        if not isinstance(roles, dict):
            return {}
        return data
    except Exception:
        # An unreadable overlay is simply absent; the reviewed pins still apply.
        return {}


def _measured_at(data):
    """The overlay's measurement time, or None when it carries none.

    ``type(...) is int`` keeps a bool from passing as a timestamp.
    """
    value = data.get('measured_at')
    return value if type(value) is int and value > 0 else None


def _expired(data, now=None):
    """True when the overlay is too old to override the reviewed bundle.

    An overlay with no usable timestamp is expired: an override nobody can
    date is not evidence, and treating it as fresh is exactly the permanent
    override this guard exists to remove.

    A timestamp in the future is expired too. A negative age would otherwise
    read as freshly measured forever, which is the same permanent override
    this guard exists to remove -- reached through a clock change or a
    malformed local file rather than through age.
    """
    measured = _measured_at(data)
    if measured is None:
        return True
    current = time.time() if now is None else now
    age = current - measured
    return age < 0 or age > _OVERLAY_MAX_AGE_SECONDS


def _roles(base, *, now=None):
    """Overlay roles measured against this reviewed bundle, else {}.

    A stale overlay (different bundle, or past its lifetime) contributes
    nothing, so the reviewed pins regain authority instead of an old
    measurement governing every later run.
    """
    data = _overlay()
    if not data or data.get('base') != base:
        # An overlay measured against a retired reviewed bundle must not
        # override the bundle that replaced it.
        return {}
    if _expired(data, now=now):
        return {}
    return data['roles']


def resolve_role_url(role, default):
    """The URL a role currently resolves to: overlay first, reviewed default.

    This is what lets a renamed chunk be picked up without a release: the
    overlay records the new filename under the same role.
    """
    if _REPLAY_V1.get():
        for url in DECEMBER_7_CORPORATE_BUILDS:
            if role_for_url(url) == role:
                return url
    entry = _roles(_base(_reviewed())).get(role)
    if isinstance(entry, dict):
        url = entry.get('url')
        if isinstance(url, str) and url.startswith('https://'):
            return url
    return default


def load_build_pins(path=None):
    """Return {url: sha256} from the reviewed pin file, or {} if unusable.

    An explicit ``path`` is read verbatim (tests and tooling). The default
    reviewed bundle is merged with the local overlay, which may override the
    digest of a URL the reviewed file pins and may add the new URL a role has
    moved to. It can never widen the allowlist beyond the roles the reviewed
    file defines.
    """
    if path is not None:
        return _read_pins(path)
    reviewed = _reviewed()
    if not reviewed:
        return {}
    historical = DECEMBER_7_CORPORATE_BUILDS if _REPLAY_V1.get() else {}
    return {**reviewed, **dict(_overlay_pins(reviewed).values()), **historical}


def _overlay_pins(reviewed):
    known = {role_for_url(url) for url in reviewed}
    pins = {}
    for role, entry in _roles(_base(reviewed)).items():
        if role not in known or not isinstance(entry, dict):
            continue
        url, digest = entry.get('url'), entry.get('digest')
        if not isinstance(url, str) or not _valid({url: digest}):
            continue
        pins[role] = (url, digest)
    return pins


def load_role_pins(roles):
    """Resolve unique reviewed roles from a single effective bundle snapshot."""
    reviewed = _reviewed()
    overlay = _overlay_pins(reviewed)
    pins = {}
    for role in roles:
        known = [(url, digest) for url, digest in reviewed.items() if role_for_url(url) == role]
        if len(known) != 1:
            return {}
        default, = known
        url, digest = overlay.get(role, default)
        if (url.rsplit('/', 1)[0] != default[0].rsplit('/', 1)[0]
                or role_for_url(url) != role
                or not re.fullmatch(r'(?:[0-9]{3,4}|main|vendor)\.[0-9a-f]{16}\.js',
                                    url.rsplit('/', 1)[-1])
                or url in pins):
            return {}
        pins[url] = digest
    return pins


def _claim_retry_marker(path, now):
    """Reserve one optional refresh per cooldown across cooperating processes."""
    flags = os.O_RDWR | os.O_CREAT | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
    try:
        fd = os.open(path, flags, 0o600)
    except OSError:
        return False
    try:
        # Never write through a redirected/shared file.
        opened, actual = os.fstat(fd), path.lstat()
        if (not stat.S_ISREG(opened.st_mode) or not stat.S_ISREG(actual.st_mode)
                or opened.st_nlink != 1 or actual.st_nlink != 1
                or getattr(actual, 'st_file_attributes', 0) & 0x400
                or (opened.st_dev, opened.st_ino) != (actual.st_dev, actual.st_ino)):
            return False
        # Nonblocking, local-only lock. Closing the descriptor releases it.
        if os.name == 'nt':
            import msvcrt
            msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        raw = os.read(fd, 32)
        previous = int(raw) if raw.isdigit() else None
        if previous is not None and 0 <= now - previous < _PARTIAL_RETRY_SECONDS:
            return False
        os.lseek(fd, 0, os.SEEK_SET)
        stamp = str(int(now)).encode('ascii')
        if os.write(fd, stamp) != len(stamp):
            return False
        os.ftruncate(fd, len(stamp))
        return True
    except (OSError, ValueError):
        # Optional recovery must never block a normal verified capture.
        return False
    finally:
        os.close(fd)


def claim_partial_refresh(*, now=None):
    """Return existing measured pins only for a due, incomplete active overlay.

    A complete, absent, expired, malformed or retired overlay needs no optional
    retry. Mandatory CIT drift recovery is independent of this cooldown.
    """
    current = time.time() if now is None else now
    target = local_pins_path()
    reviewed = _reviewed()
    data = _overlay()
    if (target is None or not reviewed or not data
            or data.get('base') != _base(reviewed) or _expired(data, now=current)
            or current - data['measured_at'] < _PARTIAL_RETRY_SECONDS):
        return {}
    known = {role_for_url(url) for url in reviewed}
    covered = {}
    for role, entry in data['roles'].items():
        if role not in known or not isinstance(entry, dict):
            return {}
        url, digest = entry.get('url'), entry.get('digest')
        if not isinstance(url, str) or role_for_url(url) != role or not _valid({url: digest}):
            return {}
        covered[url] = digest
    roles = {role_for_url(url) for url in covered}
    if 'cit' not in roles or roles == known:
        return {}
    if not _claim_retry_marker(target.with_name(_PARTIAL_RETRY_NAME), current):
        return {}
    return covered


def record_local_pins(digests):
    """Atomically record auto-measured digests in the user-scoped overlay.

    Returns False when the overlay cannot be written, so the caller keeps the
    fail-closed DOM fallback rather than admitting an unrecorded build. The
    overlay is stamped with the reviewed bundle it was measured against and
    keyed by role, so a later rename is followed instead of refused.
    """
    target = local_pins_path()
    if target is None:
        return False
    clean = _valid(digests)
    reviewed = _reviewed()
    if clean is None or not reviewed:
        return False
    known = {role_for_url(url) for url in reviewed}
    roles = {}
    for url, digest in clean.items():
        role = role_for_url(url)
        if role in known:
            roles[role] = {'url': url, 'digest': digest}
    if not roles:
        return False
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=str(target.parent), suffix='.tmp')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as fh:
                json.dump({'version': _OVERLAY_VERSION, 'base': _base(reviewed),
                           'measured_at': int(time.time()), 'roles': roles},
                          fh, indent=2, sort_keys=True)
            os.replace(tmp, target)
        except Exception:
            with contextlib.suppress(OSError):
                os.unlink(tmp)
            raise
        return True
    except Exception:
        # An unwritable overlay must not crash the run; the caller keeps the
        # fail-closed DOM fallback instead of admitting an unrecorded build.
        return False


def clear_local_pins():
    """Drop the overlay (used by tests and by the explicit reset command)."""
    target = local_pins_path()
    if target is None:
        return
    with contextlib.suppress(OSError):
        target.unlink()