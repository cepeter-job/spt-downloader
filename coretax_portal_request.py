"""In-page transport for reviewed Coretax operations. Credentials stay in the browser."""
from urllib.parse import urlparse

CORETAX_ORIGIN = 'https://coretax.intranet.pajak.go.id'
CORETAX_SESSION_PREFIX = 'cats-angular-clientuser:'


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
    if (typeof user.expires_at === 'number' && user.expires_at * 1000 < Date.now() + 60000)
        return finish({error: 'token_expired'});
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
    const timer = setTimeout(() => controller.abort(), request.timeoutMs);
    let response, text;
    const fetchStarted = profiling ? performance.now() : 0;
    try {
        response = await fetch(request.path, {method: request.method, headers, body, credentials: 'include',
                                              redirect: 'error', cache: 'no-store', signal: controller.signal});
        if (request.rawResponse) {
            if (!response.ok) return {status: response.status};
            if (response.url !== new URL(request.path, request.origin).href
                    || !/^application\/(?:[\w.+-]+\+)?json(?:\s*;|$)/i.test(response.headers.get('content-type') || '')
                    || !response.body) return {error: 'response'};
            const stream = response.body.getReader();
            const decoder = new TextDecoder('utf-8', {fatal: true, ignoreBOM: true});
            const parts = [];
            let bytes = 0;
            while (true) {
                const {done, value} = await stream.read();
                if (done) break;
                bytes += value.byteLength;
                if (bytes > request.maxChars) {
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
            text = await response.text();
        } else {
            // Read incrementally and enforce the character budget while streaming so an
            // oversized or stalled body is aborted early instead of fully buffering before
            // the size check below. Lenient UTF-8 decoding matches response.text(): invalid
            // bytes become replacement characters and fail JSON.parse, as on the old path.
            // The rawResponse branch keeps its own byte-budget reader and response gates.
            const reader = response.body.getReader();
            const decoder = new TextDecoder('utf-8');
            const parts = [];
            let chars = 0;
            let aborted = false;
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
    if (text.length > request.maxChars) return finish({error: 'too_large', status: response.status});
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
