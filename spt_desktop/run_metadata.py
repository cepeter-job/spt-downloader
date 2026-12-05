"""Bounded full-document UTF-8 JSON validation for private run metadata.

Only the four maintenance fields are retained. Unknown values are validated
rather than materialized. The caller owns byte limits, custody and hashing.
"""
import codecs
import json
import re

CHUNK_BYTES = 256 * 1024
MAX_DEPTH = 128
MAX_STRING_CHARS = 8 * 1024 * 1024
MAX_KEY_CHARS = 4096
MAX_NUMBER_CHARS = 1024
MAX_OBJECT_KEYS = 16384
MAX_ACTIVE_KEY_COST = 2 * 1024 * 1024

_FIELDS = frozenset({'complete', 'npwp', 'year', 'year_basis'})
_SPACE = re.compile(r'[ \t\r\n]*')
_STRING = re.compile(r'"(?:[^"\\\x00-\x1f]++|\\(?:["\\/bfnrt]|u[0-9a-fA-F]{4}))*+"')
_STRING_SPECIAL = re.compile(r'["\\\x00-\x1f]')
_HEX_ESCAPE = re.compile(r'\\u[0-9a-fA-F]{4}')
_NUMBER_CHARS = re.compile(r'[0-9eE+.\-]+')
_NUMBER = re.compile(r'-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?')


class InvalidRunMetadata(ValueError):
    """Invalid JSON; never include source contents in the error."""


class RunMetadataBudget(ValueError):
    """A structural resource bound was exceeded."""


class _Parser:
    def __init__(self, read, check):
        self.read = read
        self.check = check
        self.decoder = codecs.getincrementaldecoder('utf-8')('strict')
        self.buffer = ''
        self.pos = 0
        self.eof = False
        self.key_cost = 0

    def _fill(self, minimum=1):
        if len(self.buffer) - self.pos >= minimum or self.eof:
            return
        self.buffer = self.buffer[self.pos:]
        self.pos = 0
        while len(self.buffer) < minimum and not self.eof:
            self.check()
            raw = self.read(CHUNK_BYTES)
            self.buffer += self.decoder.decode(raw, final=not raw)
            self.eof = not raw
            self.check()

    def _peek(self):
        while True:
            self._fill()
            if self.pos < len(self.buffer):
                char = self.buffer[self.pos]
                if char not in ' \t\r\n':
                    return char
                self.pos = _SPACE.match(self.buffer, self.pos).end()
                if self.pos < len(self.buffer):
                    return self.buffer[self.pos]
            if self.eof:
                return ''

    def _expect(self, char):
        if self._peek() != char:
            raise InvalidRunMetadata('Invalid JSON punctuation')
        self.pos += 1

    def _string(self, *, keep, limit):
        # Fast path for ordinary strings in the bounded current chunk.
        match = _STRING.match(self.buffer, self.pos)
        if match is not None:
            length = match.end() - self.pos - 2
            if length > limit:
                raise RunMetadataBudget('JSON string budget exceeded')
            if keep:
                token = match.group()
                value = json.loads(token) if '\\' in token else token[1:-1]
            else:
                value = None
            self.pos = match.end()
            return value

        # Split tokens are scanned incrementally. Ignored strings need no
        # assembled token; only small retained strings/keys collect fragments.
        self.pos += 1
        length = 0
        fragments = [] if keep else None

        def consume(end):
            nonlocal length
            length += end - self.pos
            if length > limit:
                raise RunMetadataBudget('JSON string budget exceeded')
            if keep:
                fragments.append(self.buffer[self.pos:end])
            self.pos = end

        while True:
            self._fill()
            if self.pos == len(self.buffer):
                raise InvalidRunMetadata('Truncated JSON string')
            special = _STRING_SPECIAL.search(self.buffer, self.pos)
            if special is None:
                consume(len(self.buffer))
                continue
            consume(special.start())
            char = self.buffer[self.pos]
            if char == '"':
                self.pos += 1
                return json.loads('"' + ''.join(fragments) + '"') if keep else None
            if char != '\\':
                raise InvalidRunMetadata('Invalid JSON string control character')
            self._fill(2)
            if len(self.buffer) - self.pos < 2:
                raise InvalidRunMetadata('Truncated JSON escape')
            escape = self.buffer[self.pos + 1]
            if escape == 'u':
                self._fill(6)
                if _HEX_ESCAPE.match(self.buffer, self.pos) is None:
                    raise InvalidRunMetadata('Invalid JSON Unicode escape')
                consume(self.pos + 6)
            elif escape in '"\\/bfnrt':
                consume(self.pos + 2)
            else:
                raise InvalidRunMetadata('Invalid JSON escape')

    def _number(self, keep):
        while True:
            match = _NUMBER_CHARS.match(self.buffer, self.pos)
            if match is None:
                raise InvalidRunMetadata('Invalid JSON number')
            length = match.end() - self.pos
            if length > MAX_NUMBER_CHARS:
                raise RunMetadataBudget('JSON number budget exceeded')
            if match.end() < len(self.buffer) or self.eof:
                token = match.group()
                if _NUMBER.fullmatch(token) is None:
                    raise InvalidRunMetadata('Invalid JSON number')
                self.pos = match.end()
                return json.loads(token) if keep else None
            self._fill(length + 1)

    def _literal(self, literal, value):
        self._fill(len(literal))
        if not self.buffer.startswith(literal, self.pos):
            raise InvalidRunMetadata('Invalid JSON literal')
        self.pos += len(literal)
        return value

    def _object(self, depth, project=False):
        self.pos += 1
        keys = set()
        cost = 0
        result = {} if project else None
        try:
            if self._peek() == '}':
                self.pos += 1
                return result
            while True:
                if self._peek() != '"':
                    raise InvalidRunMetadata('Invalid JSON object key')
                key = self._string(keep=True, limit=MAX_KEY_CHARS)
                if key in keys:
                    raise InvalidRunMetadata('Duplicate JSON object key')
                # Charge across all live frames, including key object overhead.
                charge = 160 + 4 * len(key)
                if (len(keys) >= MAX_OBJECT_KEYS
                        or self.key_cost + charge > MAX_ACTIVE_KEY_COST):
                    raise RunMetadataBudget('JSON object key budget exceeded')
                keys.add(key)
                cost += charge
                self.key_cost += charge
                self._expect(':')
                keep = project and key in _FIELDS
                value = self._value(depth + 1, keep=keep)
                if keep:
                    result[key] = value
                end = self._peek()
                if end == '}':
                    self.pos += 1
                    return result
                if end != ',':
                    raise InvalidRunMetadata('Invalid JSON object separator')
                self.pos += 1
        finally:
            self.key_cost -= cost

    def _array(self, depth):
        self.pos += 1
        if self._peek() == ']':
            self.pos += 1
            return
        while True:
            self._value(depth + 1)
            end = self._peek()
            if end == ']':
                self.pos += 1
                return
            if end != ',':
                raise InvalidRunMetadata('Invalid JSON array separator')
            self.pos += 1

    def _value(self, depth, *, keep=False, project=False):
        if depth > MAX_DEPTH:
            raise RunMetadataBudget('JSON nesting budget exceeded')
        char = self._peek()
        if char == '{' or char == '[':
            if keep:
                raise InvalidRunMetadata('Invalid run metadata field type')
            if char == '{':
                return self._object(depth, project=project)
            self._array(depth)
            return None
        if char == '"':
            return self._string(keep=keep, limit=MAX_KEY_CHARS if keep else MAX_STRING_CHARS)
        if char == 't':
            return self._literal('true', True)
        if char == 'f':
            return self._literal('false', False)
        if char == 'n':
            return self._literal('null', None)
        if char and char in '-0123456789':
            return self._number(keep)
        raise InvalidRunMetadata('Invalid JSON value')

    def parse(self):
        is_object = self._peek() == '{'
        result = self._value(1, project=is_object)
        if self._peek():
            raise InvalidRunMetadata('Unexpected trailing JSON content')
        self.check()
        if not is_object:
            # Explicit non-object refusal, including JSON null (not absence).
            return []
        if 'complete' in result and type(result['complete']) is not bool:
            raise InvalidRunMetadata('Invalid completion flag')
        return result


def parse_run_metadata(read, check):
    """Consume exactly one JSON value through EOF and return its projection."""
    return _Parser(read, check).parse()
