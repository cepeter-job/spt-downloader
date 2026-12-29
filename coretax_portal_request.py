"""In-page transport for reviewed Coretax operations. Credentials stay in the browser."""
import base64
import random
import threading
import time
from urllib.parse import urlparse

CORETAX_ORIGIN = 'https://coretax.intranet.pajak.go.id'
CORETAX_SESSION_PREFIX = 'cats-angular-clientuser:'

# One reviewed limit profile for in-page requests. maxBytes is a UTF-8 byte
# limit in every branch; headers and body reads have separate timeouts so a
# slow-but-progressing body is not cut off by the header timer.
DEFAULT_TRANSPORT_LIMITS = {'maxBytes': 4 * 1024 * 1024, 'headersTimeoutMs': 8000,
                            'idleBodyTimeoutMs': 8000, 'totalTimeoutMs': 30000}
RETRYABLE_ERRORS = frozenset({'timeout', 'transport'})
RETRYABLE_STATUSES = frozenset({408, 425, 429, 500, 502, 503, 504})
AUTH_STATUSES = frozenset({401, 403})
_MAX_RETRY_AFTER_MS = 30000

# Optional shared ceiling for portal reads (SEC-2). One token bucket, disabled
# until the CLI configures it, so existing pacing profiles stay unchanged.
_MIN_RPS, _MAX_RPS = 0.1, 120.0
_rate_lock = threading.Lock()
_rate_state = {'rps': 0.0, 'tokens': 0.0, 'updated': 0.0}


def configure_max_rps(rps):
    """Set the shared read-rate ceiling; 0 disables the bucket."""
    if type(rps) not in (int, float) or not 0 <= rps:
        raise ValueError('max-rps must be a non-negative number')
    if rps and not _MIN_RPS <= rps <= _MAX_RPS:
        raise ValueError(f'max-rps must be 0 or between {_MIN_RPS} and {_MAX_RPS}')
    with _rate_lock:
        _rate_state.update(rps=float(rps), tokens=float(min(rps, 1.0)) if rps else 0.0,
                           updated=time.monotonic())


def rate_limit_enabled():
    """True when the shared read ceiling is configured (rps > 0)."""
    with _rate_lock:
        return bool(_rate_state['rps'])


def rate_limit_acquire(count=1, check_cancel=None, deadline=None):
    """Block until `count` read tokens are consumed; return False past deadline.

    The bucket capacity is at least one token, so sub-1 RPS ceilings still
    admit one read per refill interval instead of deadlocking. A count larger
    than the capacity drains the bucket in successive refills instead of
    waiting for a burst the bucket can never hold. Waits run in bounded slices
    and honor the caller's Stop callback and absolute deadline, so
    cancellation is never delayed by the ceiling."""
    if type(count) is not int or not 1 <= count <= 1000:
        raise ValueError('rate_limit_acquire count must be an integer in 1..1000')
    acquired = 0.0
    while acquired < count:
        with _rate_lock:
            rps = _rate_state['rps']
            if not rps:
                return True
            now = time.monotonic()
            capacity = max(1.0, rps)
            _rate_state['tokens'] = min(capacity,
                                        _rate_state['tokens'] + (now - _rate_state['updated']) * rps)
            _rate_state['updated'] = now
            if _rate_state['tokens'] > 0:
                take = min(count - acquired, _rate_state['tokens'])
                _rate_state['tokens'] -= take
                acquired += take
                if acquired >= count:
                    return True
        if deadline is not None and time.monotonic() >= deadline:
            return False
        if check_cancel is not None:
            check_cancel()
        time.sleep(0.05)
    return True


def _classify_status(status):
    """Fixed outcome kind for a non-2xx status; 2xx is always 'ok'."""
    if type(status) is not int:
        return 'fatal'
    if 200 <= status < 300:
        return 'ok'
    if status in AUTH_STATUSES:
        return 'auth'
    if status in RETRYABLE_STATUSES:
        return 'retryable'
    return 'fatal'


def _retry_delay_ms(reply, attempt):
    """Bounded Retry-After seconds, else exponential backoff with jitter."""
    if not isinstance(reply, dict):
        return None
    after = reply.get('retryAfterMs')
    if type(after) in (int, float) and 0 <= after <= _MAX_RETRY_AFTER_MS:
        return int(after)
    return min(250 * (2 ** attempt), 4000) + random.randint(0, 100)  # nosec B311


def _outcome_kind(reply):
    """Typed outcome for an in-page transport reply; never raises on bad input."""
    if not isinstance(reply, dict):
        return 'fatal'
    status = reply.get('status')
    if type(status) is int:
        kind = _classify_status(status)
        if kind != 'ok':
            return kind
        if isinstance(reply.get('raw'), str) or isinstance(reply.get('json'), (dict, list)):
            return 'ok'
        return 'fatal'
    error = reply.get('error')
    if error in ('token', 'token_expired'):
        return 'auth'
    if error in RETRYABLE_ERRORS:
        return 'retryable'
    return 'fatal'


def _retry_backoff_wait(sleep, delay, deadline, check_cancel):
    """Sleep one retry backoff in Stop-responsive slices.

    Returns True when the absolute deadline clamped the wait to zero/budget,
    meaning the caller must not dispatch another attempt. Mirrors the original
    inline bounded wait: Stop is checked before every slice and the wait never
    runs past the deadline.
    """
    waited = 0.0
    total = delay / 1000
    clamped = False
    if deadline is not None:
        remaining = max(0.0, deadline - time.monotonic())
        if total > remaining:
            total = remaining
            clamped = True
    while waited < total:
        if check_cancel is not None:
            check_cancel()
        step = min(0.05, total - waited)
        sleep(step)
        waited += step
    return clamped


def send_with_retry(fetch, request, *, attempts=3, sleep=time.sleep, check_cancel=None,
                    deadline=None):
    """Retry only typed retryable outcomes of a reviewed read request.

    fetch(request) returns one in-page reply. Only a request that opts in with
    retry=True may repeat; a non-retryable outcome or the last attempt returns
    unchanged, so callers keep their existing validation. Stop is honored
    before every dispatch and between backoff slices, and the absolute
    `deadline` (monotonic seconds) bounds every backoff and rate wait, so a
    late attempt never waits past the caller's acquisition budget; past the
    deadline it returns None without dispatching.
    """
    reply = None
    for attempt in range(attempts):
        if check_cancel is not None:
            check_cancel()
        if deadline is not None and time.monotonic() >= deadline:
            return None
        if not rate_limit_acquire(check_cancel=check_cancel, deadline=deadline):
            return None
        reply = fetch(request)
        if (request.get('retry') is not True
                or _outcome_kind(reply) != 'retryable' or attempt + 1 == attempts):
            return reply
        delay = _retry_delay_ms(reply, attempt)
        if delay is None:
            return reply
        if sleep is not None:
            # Bounded slices keep Stop responsive during the backoff wait and
            # clamp the wait to the caller's absolute deadline. A clamped wait
            # exhausts the budget: return None instead of re-dispatching in
            # the sliver before the deadline.
            if _retry_backoff_wait(sleep, delay, deadline, check_cancel):
                return None
    return reply


def dgt_code(body, key='Test'):
    """X-DGT-CODE the portal expects for one JSON body; mirrors the inline JS.

    The JS checksum iterates UTF-16 code units (charCodeAt), so non-BMP
    characters hash as their surrogate pair, not as one code point."""
    if not isinstance(body, str) or not isinstance(key, str) or not key:
        return None
    units = body.encode('utf-16-le')
    key_units = key.encode('utf-16-le')
    value = 0
    for index in range(0, len(units), 2):
        unit = units[index] | (units[index + 1] << 8)
        key_index = (index // 2) % (len(key_units) // 2) * 2
        key_unit = key_units[key_index] | (key_units[key_index + 1] << 8)
        value ^= 31 * (key_unit + unit)
    value &= 0xFFFFFFFF
    if value >= 0x80000000:
        value -= 0x100000000
    raw = value.to_bytes(4, 'little', signed=True)
    return base64.b64encode(raw).decode('ascii')


def _dgt_code_matches(sent, body):
    """True only when the portal's own header equals our checksum for that body."""
    if not isinstance(sent, str) or not isinstance(body, str):
        return False
    expected = dgt_code(body)
    return expected is not None and sent.strip() == expected


def trusted_origin(value, expected_origin=CORETAX_ORIGIN):
    """Periksa origin HTTPS lengkap sebelum menerima navigasi atau respons.

    Single origin-trust implementation. coretax_browser and coretax_json keep
    thin wrappers that pass their module ORIGIN; ORIGIN must stay a late-bound
    module global because the synthetic browser tests monkeypatch it. Do not
    import this function directly into those modules or delete the wrappers
    without moving that test seam.
    """
    if not isinstance(value, str) or value != value.strip() or '\\' in value or any(ord(c) < 32 for c in value):
        return False
    try:
        parsed = urlparse(value)
        return (parsed.scheme == 'https' and parsed.hostname == urlparse(expected_origin).hostname
                and parsed.port in (None, 443) and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def dispose_owned_document(document):
    """Best-effort cleanup, without logging private browser exception material."""
    if document is not None:
        try:
            document.dispose()
        except Exception:  # nosec B110 - Owned cleanup must preserve the original outcome.
            pass


# Mirrors the Coretax browser transport. Callers own the exact route, method,
# document and operation-specific authorization and response validation.
_CORETAX_BROWSER_REQUEST_BODY = r"""
    const profiling = request.profile === true;
    const scriptStarted = profiling ? performance.now() : 0;
    const profile = {};
    // These observations are advisory only; never replace a reviewed request outcome.
    const observeVisibility = suffix => {
        if (!profiling) return;
        try {
            profile['visibility' + suffix] = document.visibilityState;
            profile['focus' + suffix] = document.hasFocus();
        } catch {}
    };
    observeVisibility('Start');
    const finish = result => {
        observeVisibility('End');
        return profiling ? {...result, profile: {...profile, scriptMs: performance.now() - scriptStarted}} : result;
    };
    if (location.origin !== request.origin || (request.documentUrl && location.href !== request.documentUrl))
        return finish({error: 'origin'});
    const keys = Object.keys(sessionStorage).filter(key => key.startsWith(request.tokenPrefix));
    if (keys.length !== 1) return finish({error: 'token'});
    let user;
    try { user = JSON.parse(sessionStorage.getItem(keys[0])); } catch { return finish({error: 'token'}); }
    const type = user?.token_type, token = user?.access_token;
    if (typeof type !== 'string' || !/^[A-Za-z]{1,20}$/.test(type) || typeof token !== 'string'
            || !token || token.length > 65536 || /\s/.test(token)) return finish({error: 'token'});
    const limits = {
        maxBytes: request.maxBytes ?? request.maxChars,
        headersTimeoutMs: request.headersTimeoutMs ?? request.timeoutMs,
        idleBodyTimeoutMs: request.idleBodyTimeoutMs ?? request.timeoutMs,
        totalTimeoutMs: request.totalTimeoutMs ?? request.timeoutMs,
    };
    const headroomMs = typeof request.tokenHeadroomMs === 'number' ? request.tokenHeadroomMs : 60000;
    if (typeof user.expires_at === 'number' && user.expires_at * 1000 < Date.now() + headroomMs)
        return finish({error: 'token_expired', expiresInMs: Math.max(0, user.expires_at * 1000 - Date.now())});
    const headers = {'Accept': 'application/json, text/plain, */*', 'Authorization': type + ' ' + token,
                     'request_from': location.href};
    if (request.correlationId) headers['X-Correlation-Id'] = request.correlationId;
    const language = document.cookie.split('; ').find(item => item.startsWith('selectedLanguage='));
    if (language) headers.languageId = language.slice('selectedLanguage='.length);
    let body;
    if (request.method === 'POST') {
        body = JSON.stringify(request.body);
        const key = 'Test', hash = new Int32Array(1);
        for (let i = 0; i < body.length; i++) hash[0] ^= 31 * (key.charCodeAt(i % key.length) + body.charCodeAt(i));
        const bytes = new Uint8Array(4);
        new DataView(bytes.buffer).setInt32(0, hash[0], true);
        headers['Content-Type'] = 'application/json';
        headers['X-DGT-CODE'] = btoa(String.fromCharCode(...bytes));
    }
    const classify = status => status >= 200 && status < 300 ? 'ok'
        : status === 401 || status === 403 ? 'auth'
        : [408, 425, 429, 500, 502, 503, 504].includes(status) ? 'retryable' : 'fatal';
    const retryAfterMs = response => {
        const header = response.headers.get('retry-after');
        if (header === null) return null;
        const value = Number(header);
        return Number.isFinite(value) && value >= 0 ? Math.min(value * 1000, 30000) : null;
    };
    // The controller is provided by the wrapper prefix for the normal and
    // abortable variants (see CORETAX_BROWSER_REQUEST*); the abortable variant
    // also injects fetch, so late case traffic stays blockable.
    let timer = setTimeout(() => controller.abort(), limits.headersTimeoutMs);
    let fetchStarted = profiling ? performance.now() : 0;
    const arm = ms => {
        clearTimeout(timer);
        const total = limits.totalTimeoutMs - (performance.now() - fetchStarted);
        timer = setTimeout(() => controller.abort(), Math.max(0, Math.min(ms, total)));
    };
    let response, text, bytes = 0;
    if (!profiling) fetchStarted = performance.now();
    try {
        response = await fetch(request.path, {method: request.method, headers, body, credentials: 'include',
                                              redirect: 'error', cache: 'no-store', signal: controller.signal});
        if (request.rawResponse) {
            if (!response.ok) return {status: response.status, kind: classify(response.status),
                                      retryAfterMs: retryAfterMs(response)};
            if (response.url !== new URL(request.path, request.origin).href
                    || !/^application\/(?:[\w.+-]+\+)?json(?:\s*;|$)/i.test(response.headers.get('content-type') || '')
                    || !response.body) return {error: 'response'};
            const stream = response.body.getReader();
            const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
            const parts = [];
            let bytes = 0;
            while (true) {
                arm(limits.idleBodyTimeoutMs);
                const {done, value} = await stream.read();
                if (done) break;
                bytes += value.byteLength;
                if (bytes > limits.maxBytes) {
                    controller.abort();
                    return {error: 'too_large', status: response.status};
                }
                parts.push(decoder.decode(value, {stream: true}));
            }
            parts.push(decoder.decode());
            return {status: response.status, raw: parts.join('')};
        }
        if (profiling) profile.headersMs = performance.now() - fetchStarted;
        const bodyStarted = profiling ? performance.now() : 0;
        if (!response.body) {
            arm(limits.idleBodyTimeoutMs);
            text = await response.text();
            // The buffered branch has no stream chunks; bound it by UTF-8 bytes.
            bytes = new TextEncoder().encode(text).length;
            if (bytes > limits.maxBytes) return finish({error: 'too_large', status: response.status});
        } else {
            // Read incrementally and enforce the byte budget while streaming so an
            // oversized or stalled body is aborted early instead of fully buffering
            // before the size check below. Lenient UTF-8 decoding matches
            // response.text(): invalid bytes become replacement characters and fail
            // JSON.parse, as on the old path. The rawResponse branch keeps its own
            // strict byte-budget reader and response gates.
            const reader = response.body.getReader();
            const decoder = new TextDecoder('utf-8');
            const parts = [];
            while (true) {
                arm(limits.idleBodyTimeoutMs);
                const {done, value} = await reader.read();
                if (done) break;
                bytes += value.byteLength;
                if (bytes > limits.maxBytes) {
                    // Abort before decoding or appending the violating chunk: a
                    // multibyte body can exceed the byte budget with fewer
                    // UTF-16 characters than bytes.
                    controller.abort();
                    return finish({error: 'too_large', status: response.status});
                }
                parts.push(decoder.decode(value, {stream: true}));
            }
            parts.push(decoder.decode());
            text = parts.join('');
        }
        if (profiling) {
            const bodyFinished = performance.now();
            profile.bodyMs = bodyFinished - bodyStarted;
            profile.fetchMs = bodyFinished - fetchStarted;
            profile.responseChars = text.length;
            // Match only a unique completed resource entry from this fetch window.
            // Timing can be unavailable or ambiguous; never infer a zero or log the URL.
            try {
                const url = new URL(request.path, location.href).href;
                const entries = performance.getEntriesByName(url, 'resource').filter(entry =>
                    entry.initiatorType === 'fetch' && entry.startTime >= fetchStarted
                    && entry.startTime <= bodyFinished);
                profile.resourceState = entries.length === 0 ? 'missing'
                    : entries.length > 1 ? 'ambiguous' : 'incomplete';
                if (entries.length === 1) {
                    const entry = entries[0];
                    if (entry.requestStart > 0 && entry.responseStart >= entry.requestStart
                            && entry.responseEnd >= entry.responseStart && entry.responseEnd <= bodyFinished) {
                        profile.resourceState = 'matched';
                        profile.resourceDurationMs = entry.duration;
                        profile.resourceTtfbMs = entry.responseStart - entry.requestStart;
                        profile.resourceBodyMs = entry.responseEnd - entry.responseStart;
                        profile.bodyAwaitResidualMs = bodyFinished - entry.responseEnd;
                        profile.resourceEncodedBytes = entry.encodedBodySize;
                        profile.resourceDecodedBytes = entry.decodedBodySize;
                    }
                }
            } catch {
                profile.resourceState = 'unavailable';
            }
        }
    } catch {
        if (profiling) profile.fetchMs = performance.now() - fetchStarted;
        return finish({error: controller.signal.aborted ? 'timeout' : 'transport', sent: true});
    } finally {
        clearTimeout(timer);
    }
    if (bytes > limits.maxBytes) return finish({error: 'too_large', status: response.status});
    let json = null;
    const decodeStarted = profiling ? performance.now() : 0;
    try { json = JSON.parse(text); } catch {}
    const decodeMs = profiling ? performance.now() - decodeStarted : 0;
    if (json && request.periodCodes && Array.isArray(json.Payload)) {
        // The full PERIOD catalog is large. Return only the requested codes.
        for (const group of json.Payload) {
            if (group && Array.isArray(group.Details))
                group.Details = group.Details.filter(item => request.periodCodes.includes(item?.Code));
        }
    }
    return finish(profiling ? {status: response.status, json, decodeMs} : {status: response.status, json});
}"""

# The body keeps the arrow function's own closing brace, so no suffix is added.
CORETAX_BROWSER_REQUEST = 'async (request) => { const controller = new AbortController();' + _CORETAX_BROWSER_REQUEST_BODY
CORETAX_BROWSER_REQUEST_ABORTABLE = 'async (request, controller, fetch) => {' + _CORETAX_BROWSER_REQUEST_BODY

# Reviewed in-iframe multipart upload for Audit Program Lampiran. The session
# token stays in the page; only the fixed status/JSON envelope returns.
CORETAX_MULTIPART_UPLOAD = r"""async (request) => {
    if (location.origin !== request.origin) return {error: 'origin'};
    const keys = Object.keys(sessionStorage).filter(key => key.startsWith(request.tokenPrefix));
    if (keys.length !== 1) return {error: 'token'};
    let user;
    try { user = JSON.parse(sessionStorage.getItem(keys[0])); } catch { return {error: 'token'}; }
    const type = user?.token_type, token = user?.access_token;
    if (typeof type !== 'string' || !/^[A-Za-z]{1,20}$/.test(type) || typeof token !== 'string'
            || !token || token.length > 65536 || /\s/.test(token)) return {error: 'token'};
    if (typeof user.expires_at === 'number' && user.expires_at * 1000 < Date.now() + 60000)
        return {error: 'token_expired'};
    if (!Array.isArray(request.fields) || request.fields.length > 64
            || typeof request.fileName !== 'string' || !request.fileName
            || typeof request.fileBase64 !== 'string') return {error: 'request'};
    let bytes;
    try {
        const binary = atob(request.fileBase64);
        bytes = new Uint8Array(binary.length);
        for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
    } catch { return {error: 'file'}; }
    let file;
    try { file = new File([bytes], request.fileName, {type: request.mimeType || 'application/octet-stream'}); }
    catch { return {error: 'file'}; }
    const form = new FormData();
    let fileParts = 0;
    for (const item of request.fields) {
        if (!Array.isArray(item) || item.length !== 2 || typeof item[0] !== 'string'
                || !item[0] || item[0].length > 128) return {error: 'request'};
        const value = item[1];
        if (value && typeof value === 'object' && value.file === true) {
            if (++fileParts !== 1) return {error: 'request'};
            form.append(item[0], file);
        } else if (typeof value === 'string') {
            form.append(item[0], value);
        } else {
            return {error: 'request'};
        }
    }
    if (fileParts !== 1) return {error: 'request'};
    const headers = {'Accept': 'application/json, text/plain, */*',
                     'Authorization': type + ' ' + token,
                     'request_from': location.href,
                     'Content-Disposition': 'multipart/form-data'};
    const language = document.cookie.split('; ').find(item => item.startsWith('selectedLanguage='));
    if (language) headers.languageId = language.slice('selectedLanguage='.length);
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), request.timeoutMs);
    let response, text;
    try {
        response = await fetch(request.path, {method: 'POST', headers, body: form,
            credentials: 'include', redirect: 'error', cache: 'no-store',
            signal: controller.signal});
        if (response.url !== new URL(request.path, request.origin).href)
            return {error: 'response', status: response.status};
        if (!response.body) {
            text = await response.text();
        } else {
            const reader = response.body.getReader();
            const decoder = new TextDecoder('utf-8');
            const parts = [];
            let chars = 0, aborted = false;
            while (true) {
                const {done, value} = await reader.read();
                if (done) break;
                const chunk = decoder.decode(value, {stream: true});
                chars += chunk.length;
                parts.push(chunk);
                if (chars > request.maxChars) {
                    aborted = true;
                    controller.abort();
                    break;
                }
            }
            if (!aborted) parts.push(decoder.decode());
            text = parts.join('');
        }
    } catch {
        return {error: controller.signal.aborted ? 'timeout' : 'transport', sent: true};
    } finally {
        clearTimeout(timer);
    }
    if (text.length > request.maxChars) return {error: 'too_large', status: response.status};
    let json = null;
    try { json = JSON.parse(text); } catch {}
    return {status: response.status, json};
}"""

# Bounded in-page fan-out of the same reviewed transport. Every element keeps
# the full single-request guards (origin, token, timeout, size, redirect);
# callers own the batch size and the per-item validation order.
CORETAX_BROWSER_REQUEST_BATCH = (
    'async (request) => {'
    ' const single = one => (' + CORETAX_BROWSER_REQUEST + ')({...request, ...one});'
    ' return Promise.all(request.requests.map(single));'
    '}')
