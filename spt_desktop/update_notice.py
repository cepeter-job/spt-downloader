"""Non-installing, public update notice; no GitHub or OneDrive API access.

An operator manually deploys an informational JSON response at an owned Worker
URL after accepting the exact released source-main Windows build.
"""
from dataclasses import dataclass
import json
import re
import time
from urllib import error, request

from . import diagnostics
from .json_policy import strict_object_pairs
from .build_info import is_valid_build_info

# This is the exact user-authorized public Cloudflare Worker. Its response
# currently has no manifest; invalid/empty responses cause no notification.
MANIFEST_URL = 'https://divine-hill-13fc.punzer4.workers.dev/'
MAX_BYTES = 4096
HTTP_TIMEOUT_SECONDS = 5

# Maintainer-approved personal OneDrive within the organizational Microsoft 365
# tenant, intentionally shared with colleagues in the organization. '/personal/'
# identifies its storage location; it does not imply public access or a team site.
# The maintainer confirmed this exact destination. Because the repository
# and binary are public, the path exposes the owner's account identifier;
# this disclosure and its lifecycle implications require explicit review.
# Personnel changes, link revocation, or folder moves require a reviewed URL
# migration; no permissions, credentials, or download links come from Worker JSON.
UPDATE_FOLDER_URL = ('https://kemenkeu-my.sharepoint.com/my?'
    'id=%2Fpersonal%2Fpuntoami%5Fpriyono%5Fkemenkeu%5Fgo%5Fid%2FDocuments%2FSPT%20Downloader'
    '&ga=1')

#punto ami priyono


def record_check(outcome, duration_ms=None):
    """Record only fixed update outcomes and duration, never response metadata."""
    fields = {'update_check_result': outcome, 'update_check_trigger': 'automatic'}
    if duration_ms is not None:
        fields['duration_ms'] = max(0.0, duration_ms)
    diagnostics.record('update.check', **fields)


def fetch_with_logging(installed):
    """Run off the UI thread; never log the URL, manifest or exception."""
    began = time.monotonic()
    try:
        notice = fetch_notice(MANIFEST_URL, installed)
    except Exception:
        # Preserve the original fail-silent contract for network/format failures.
        result = ('unavailable', None)
        outcome = 'unavailable'
    else:
        result = ('ok', notice)
        outcome = 'update_available' if notice is not None else 'up_to_date'
    record_check(outcome, (time.monotonic() - began) * 1000)
    return result


class UpdateLookupError(ValueError):
    """Network/format errors; do not display the exception to end users."""


@dataclass(frozen=True)
class UpdateNotice:
    commit: str
    run_id: str
    run_attempt: int


class _NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def validate_url(url):
    """Only the approved Worker root; never use a URL supplied by the manifest."""
    if url != MANIFEST_URL:
        raise UpdateLookupError('unapproved update endpoint')
    return url


def _strict_pairs(pairs):
    return strict_object_pairs(pairs, lambda: ValueError('duplicate key'))


def parse_manifest(raw):
    """Require exact public build coordinates; refuse extra fields or links."""
    try:
        data = json.loads(raw, object_pairs_hook=_strict_pairs)
        if not isinstance(data, dict) or set(data) != {
                'schema', 'commit', 'run_id', 'run_attempt'}:
            raise ValueError('unexpected fields')
        commit, run_id, attempt = data['commit'], data['run_id'], data['run_attempt']
        if type(data['schema']) is not int or data['schema'] != 1:
            raise ValueError('schema')
        if not isinstance(commit, str) or re.fullmatch(r'[0-9a-f]{40}', commit) is None:
            raise ValueError('commit')
        if not isinstance(run_id, str) or re.fullmatch(r'[1-9][0-9]{0,23}', run_id) is None:
            raise ValueError('run_id')
        if type(attempt) is not int or not 1 <= attempt <= 1_000_000:
            raise ValueError('run_attempt')
        return UpdateNotice(commit, run_id, attempt)
    except (ValueError, TypeError, UnicodeError, OverflowError, RecursionError) as exc:
        raise UpdateLookupError('invalid update manifest') from exc


def newer_than_installed(notice, installed):
    """Only notify for a newer manually approved Actions run; never sort SHAs."""
    return (isinstance(notice, UpdateNotice) and is_valid_build_info(installed)
            and notice.commit != installed['commit']
            and int(notice.run_id) > int(installed['run_id']))


def fetch_notice(url, installed, *, opener=None):
    """Read only public metadata; bounded, HTTPS, no redirects or telemetry."""
    if not is_valid_build_info(installed):
        return None
    validate_url(url)
    req = request.Request(url, headers={
        'User-Agent': 'SPTDownloader-UpdateCheck/1.0',
        'Accept': 'application/json',
        'Cache-Control': 'no-cache',
    }, method='GET')
    opener = request.build_opener(_NoRedirect()) if opener is None else opener
    try:
        with opener.open(req, timeout=HTTP_TIMEOUT_SECONDS) as response:
            if (response.status != 200 or response.geturl() != url
                    or response.headers.get_content_type().lower() != 'application/json'):
                raise UpdateLookupError('unexpected update response')
            raw = response.read(MAX_BYTES + 1)
    except (OSError, ValueError, TypeError, error.URLError, error.HTTPError) as exc:
        raise UpdateLookupError('update check unavailable') from exc
    if len(raw) > MAX_BYTES:
        raise UpdateLookupError('oversized update response')
    notice = parse_manifest(raw)
    return notice if newer_than_installed(notice, installed) else None
