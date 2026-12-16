"""In-page transport for reviewed Coretax operations. Credentials stay in the browser."""

CORETAX_SESSION_PREFIX = 'cats-angular-clientuser:'

# Mirrors the Coretax browser transport. Callers own the exact route, method,
# document and operation-specific authorization and response validation.
CORETAX_BROWSER_REQUEST = r"""async (request) => {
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
    const headers = {'Accept': 'application/json, text/plain, */*', 'Authorization': type + ' ' + token,
                     'request_from': location.href};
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
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), request.timeoutMs);
    let response, text;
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
        text = await response.text();
    } catch {
        return {error: controller.signal.aborted ? 'timeout' : 'transport', sent: true};
    } finally {
        clearTimeout(timer);
    }
    if (text.length > request.maxChars) return {error: 'too_large', status: response.status};
    let json = null;
    try { json = JSON.parse(text); } catch {}
    if (json && request.periodCodes && Array.isArray(json.Payload)) {
        // The full PERIOD catalog is large. Return only the requested codes.
        for (const group of json.Payload) {
            if (group && Array.isArray(group.Details))
                group.Details = group.Details.filter(item => request.periodCodes.includes(item?.Code));
        }
    }
    return {status: response.status, json};
}"""
