"""Shared JSON primitives; callers own their admissibility and refusal policy."""
import json
import re


SECRET_KEYS = frozenset({
    'password', 'passwd', 'pwd', 'authorization', 'cookie', 'setcookie',
    'token', 'accesstoken', 'refreshtoken', 'idtoken', 'apikey', 'clientsecret',
    'secret', 'sessionid',
})
SECRET_TEXT = re.compile(r'\bBearer\s+\S+|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', re.I)
SECRET_KEY_TEXT = re.compile(
    r'(?<![A-Za-z0-9])(?:' + '|'.join(
        '[_-]*'.join(re.escape(char) for char in key)
        for key in sorted(SECRET_KEYS)
    ) + r')(?![A-Za-z0-9])\s*[\'"]?\s*[:=]', re.I)
_JSON_KEY_TOKEN = re.compile(r'"((?:\\.|[^"\\])*)"\s*:')


# Preserve MPN's narrower key contract. This is not a redaction pass:
# the Accounting decoder refuses an entire response containing a blocked key.
MPN_SENSITIVE_KEYS = SECRET_KEYS - {'apikey', 'passwd', 'pwd', 'secret', 'sessionid', 'token'}


def strict_object_pairs(pairs, duplicate_error):
    """Decode unique keys or raise the caller's exact refusal exception."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise duplicate_error()
        result[key] = value
    return result


def secret_key(value):
    return re.sub(r'[^a-z0-9]', '', value.casefold()) in SECRET_KEYS


def _text_has_secret_metadata(text):
    if SECRET_TEXT.search(text) or SECRET_KEY_TEXT.search(text):
        return True
    candidate = text
    for _ in range(4):
        for match in _JSON_KEY_TOKEN.finditer(candidate):
            key = match.group(1)
            try:
                decoded = json.loads('"' + key + '"')
            except (ValueError, RecursionError):
                decoded = key
            if isinstance(decoded, str) and secret_key(decoded):
                return True
        normalized = candidate.replace('\\\\', '\\').replace('\\"', '"')
        if normalized == candidate:
            break
        candidate = normalized
        if SECRET_TEXT.search(candidate) or SECRET_KEY_TEXT.search(candidate):
            return True
    return False


def contains_secret(value, decode):
    """Inspect decoded JSON and embedded JSON-like text without rejecting plain text."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            for key, child in item.items():
                if not isinstance(key, str) or secret_key(key):
                    return True
                stack.append(child)
        elif isinstance(item, list):
            stack.extend(item)
        elif isinstance(item, str):
            if SECRET_TEXT.search(item):
                return True
            text = item.lstrip()
            if text.startswith(('{', '[', '"')):
                try:
                    decoded = decode(text)
                except (ValueError, RuntimeError):
                    if _text_has_secret_metadata(text):
                        return True
                else:
                    if decoded != item:
                        stack.append(decoded)
    return False


def decode_catalog_entries(raw, *, max_bytes, version):
    """Check the bounded catalog envelope; callers validate the entries."""
    if len(raw) > max_bytes:
        return None, 'oversized'
    document = json.loads(raw)
    if (not isinstance(document, dict) or set(document) != {'version', 'entries'}
            or type(document['version']) is not int or document['version'] != version):
        return None, 'schema'
    return document['entries'], None
