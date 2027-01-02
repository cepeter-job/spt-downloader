"""Shared JSON primitives; callers own their admissibility and refusal policy."""
import json
import re


SECRET_KEYS = frozenset({
    'password', 'passwd', 'pwd', 'authorization', 'cookie', 'setcookie',
    'token', 'accesstoken', 'refreshtoken', 'idtoken', 'apikey', 'clientsecret',
    'secret', 'sessionid',
})
SECRET_TEXT = re.compile(r'\bBearer\s+\S+|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', re.I)
_UNICODE_ESCAPE = re.compile(r'\\u([0-9A-Fa-f]{4})')
_HEX_ESCAPE = re.compile(r'\\x([0-9A-Fa-f]{2})')
_ESCAPED_CHAR = re.compile(r"\\([\"'\\/])")
_SEGMENT = re.compile(r'[A-Za-z0-9]+|[:=]')
_MAX_SECRET_KEY_LENGTH = max(len(key) for key in SECRET_KEYS)


class PlainTextNotJson(ValueError):
    """Delimiter-prefixed text is not syntactically valid embedded JSON."""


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


def _unescape_text(value):
    value = _UNICODE_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), value)
    value = _HEX_ESCAPE.sub(lambda match: chr(int(match.group(1), 16)), value)
    return _ESCAPED_CHAR.sub(r'\1', value)


def _tokens_have_secret(tokens):
    for start in range(len(tokens)):
        joined = ''
        for token in tokens[start:]:
            joined += token
            if joined in SECRET_KEYS:
                return True
            if len(joined) >= _MAX_SECRET_KEY_LENGTH:
                break
    return False


def _metadata_tokens_have_secret(text):
    recent = []
    for match in _SEGMENT.finditer(text.casefold()):
        token = match.group()
        if token in (':', '='):
            if _tokens_have_secret(recent):
                return True
            recent = []
            continue
        recent.append(token)
        if len(recent) > _MAX_SECRET_KEY_LENGTH:
            recent.pop(0)
    return False


_NORMALIZATION_ROUNDS = 4


def _candidate_is_unsafe(candidate):
    if SECRET_TEXT.search(candidate) or _metadata_tokens_have_secret(candidate):
        return True
    stripped = candidate.strip()
    if not any(char.isalnum() for char in stripped):
        return True
    has_separator = ':' in stripped or '=' in stripped
    return has_separator and (
        '"' in stripped or "'" in stripped
        or stripped.startswith(('{', '['))
    )


def _plain_text_is_unsafe(text):
    candidate = text
    for _ in range(_NORMALIZATION_ROUNDS):
        if _candidate_is_unsafe(candidate):
            return True
        normalized = _unescape_text(candidate)
        if normalized == candidate:
            return False
        candidate = normalized
    return True


def _mapping_has_secret(item):
    for key in item:
        if not isinstance(key, str) or secret_key(key):
            return True
    return False


def _inspect_string(item, decode):
    if SECRET_TEXT.search(item):
        return True, None
    text = item.lstrip()
    if not text.startswith(('{', '[', '"')):
        return False, None
    try:
        return False, decode(text)
    except PlainTextNotJson:
        return _plain_text_is_unsafe(text), None


def contains_secret(value, decode):
    """Inspect decoded JSON and embedded JSON-like text without rejecting plain text."""
    stack = [value]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            if _mapping_has_secret(item):
                return True
            stack.extend(item.values())
            continue
        if isinstance(item, list):
            stack.extend(item)
            continue
        if not isinstance(item, str):
            continue
        secret, decoded = _inspect_string(item, decode)
        if secret:
            return True
        if decoded is not None and decoded != item:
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
