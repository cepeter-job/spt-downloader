"""Shared JSON primitives; callers own their admissibility and refusal policy."""
import json
import re


SECRET_KEYS = frozenset({
    'password', 'passwd', 'pwd', 'authorization', 'cookie', 'setcookie',
    'token', 'accesstoken', 'refreshtoken', 'idtoken', 'apikey', 'clientsecret',
    'secret', 'sessionid',
})
SECRET_TEXT = re.compile(r'\bBearer\s+\S+|\beyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+', re.I)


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


def read_catalog_entries(path, *, max_bytes, version):
    """Check the bounded catalog envelope; callers validate the entries."""
    with path.open('rb') as stream:
        raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        return None, 'oversized'
    document = json.loads(raw)
    if (not isinstance(document, dict) or set(document) != {'version', 'entries'}
            or type(document['version']) is not int or document['version'] != version):
        return None, 'schema'
    return document['entries'], None
