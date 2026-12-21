"""Synthetic streaming grammar and resource-bound regressions for #413."""
import hashlib
import io
import json

import pytest

from spt_desktop import job_pruning as pruning
from spt_desktop import run_metadata as metadata


def _parse(raw, monkeypatch, chunk):
    monkeypatch.setattr(metadata, 'CHUNK_BYTES', chunk)
    stream = io.BytesIO(raw)
    return metadata.parse_run_metadata(stream.read, lambda: None)


@pytest.mark.parametrize('chunk', [1, 2, 3, 7, 31, 256 * 1024])
def test_streaming_projection_matches_json_at_token_and_utf8_boundaries(monkeypatch, chunk):
    run = {'complete': True, 'npwp': 'SYNTHETIC', 'year': 2025,
           'year_basis': 'period', 'records': [
               {'text': 'é漢😀\n"\\\t', 'n': -123.45e-9,
                'empty': {}, 'items': [False, True, None, 0, [], {}]}]}
    for ascii_only in (True, False):
        raw = json.dumps(run, ensure_ascii=ascii_only, indent=2).encode('utf-8')
        assert _parse(raw, monkeypatch, chunk) == {
            key: run[key] for key in ('complete', 'npwp', 'year', 'year_basis')}


@pytest.mark.parametrize('raw', [
    b'', b'{', b'{"complete":true}{}', b'{"complete":true,}',
    b'{"complete":true,"a":[1,]}', b'{"complete":true,"a":[1 2]}',
    b'{"complete":true,"a":01}', b'{"complete":true,"a":1e+}',
    b'{"complete":true,"a":NaN}', b'{"complete":true,"a":Infinity}',
    b'{"complete":true,"a":-Infinity}', b'{"complete":true,"a":+1}',
    b'{"complete":true,"a":"\\x"}', b'{"complete":true,"a":"\\u00xz"}',
    b'{"complete":true,"a":"\x01"}', b'{"complete":true,"a":"\xff"}',
    b'{"complete":true,"a":"\xe2\x82', b'{"complete":true,"a":falsex}',
    b'{"complete":true,"complete":false}',
    b'{"complete":true,"a":{"x":1,"\\u0078":2}}',
    b'{"complete":1}', b'{"complete":null}', b'{"complete":[]}',
    b'\xef\xbb\xbf{}',
])
def test_streaming_rejects_invalid_document_even_after_completion(monkeypatch, raw):
    with pytest.raises((ValueError, UnicodeError)):
        _parse(raw, monkeypatch, 3)


@pytest.mark.parametrize('raw', [b'null', b'[]', b'42', b'"text"'])
def test_non_object_is_not_missing(monkeypatch, raw):
    assert _parse(raw, monkeypatch, 2) == []


@pytest.mark.parametrize('name,limit,raw', [
    ('MAX_DEPTH', 4, b'{"x":[[[[0]]]]}'),
    ('MAX_STRING_CHARS', 4, b'{"x":"12345"}'),
    ('MAX_KEY_CHARS', 4, b'{"12345":0}'),
    ('MAX_NUMBER_CHARS', 4, b'{"x":12345}'),
    ('MAX_OBJECT_KEYS', 1, b'{"a":0,"b":1}'),
    ('MAX_ACTIVE_KEY_COST', 330, b'{"a":{"b":{"c":0}}}'),
])
def test_streaming_structure_budgets(monkeypatch, name, limit, raw):
    monkeypatch.setattr(metadata, name, limit)
    with pytest.raises(metadata.RunMetadataBudget):
        _parse(raw, monkeypatch, 3)


def test_stream_reader_hashes_original_bytes_and_checks_eof(tmp_path, monkeypatch):
    raw = b'{ "complete" : true, "unknown":[1,2] }\r\n'
    path = tmp_path / 'run.json'
    path.write_bytes(raw)
    monkeypatch.setattr(metadata, 'CHUNK_BYTES', 3)
    projection, fingerprint = pruning._read_run_metadata(path, deadline=float('inf'))
    assert projection == {'complete': True}
    assert fingerprint[-1] == hashlib.sha256(raw).hexdigest()
    assert fingerprint[3] == len(raw)
    path.write_bytes(raw + b'!')
    with pytest.raises(metadata.InvalidRunMetadata):
        pruning._read_run_metadata(path, deadline=float('inf'))


def test_stream_deadline_interrupts_mid_document(monkeypatch):
    monkeypatch.setattr(metadata, 'CHUNK_BYTES', 4)
    stream = io.BytesIO(b'{"complete":true,"records":[1,2,3,4]}')
    checks = 0

    def check():
        nonlocal checks
        checks += 1
        if checks > 6:
            raise TimeoutError('synthetic deadline')

    with pytest.raises(TimeoutError):
        metadata.parse_run_metadata(stream.read, check)
    assert stream.tell() < len(stream.getvalue())


def test_long_ignored_string_validates_without_accumulating_token(monkeypatch):
    monkeypatch.setattr(metadata, 'CHUNK_BYTES', 17)
    monkeypatch.setattr(metadata, 'MAX_STRING_CHARS', 128 * 1024)
    text = 'é😀\n\\' * 4096
    raw = json.dumps({'complete': True, 'records': [text]}, ensure_ascii=True).encode('utf-8')
    stream = io.BytesIO(raw)
    parser = metadata._Parser(stream.read, lambda: None)
    assert parser.parse() == {'complete': True}
    assert len(parser.buffer) <= 2 * metadata.CHUNK_BYTES


def test_malformed_long_string_refuses_before_consuming_remaining_document(monkeypatch):
    monkeypatch.setattr(metadata, 'CHUNK_BYTES', 16)
    raw = b'{"x":"\\x' + b'a' * 10000 + b'"}'
    stream = io.BytesIO(raw)
    with pytest.raises(metadata.InvalidRunMetadata):
        metadata.parse_run_metadata(stream.read, lambda: None)
    assert stream.tell() <= 32


def test_split_string_at_exact_limit(monkeypatch):
    monkeypatch.setattr(metadata, 'MAX_STRING_CHARS', 4)
    assert _parse(b'{"x":"1234","complete":true}', monkeypatch, 1) == {'complete': True}

@pytest.mark.parametrize(('reason', 'error'), [
    ('run_metadata_too_large', pruning._MetadataTooLarge),
    ('deadline', TimeoutError),
])
def test_run_metadata_refusal_identifies_context(monkeypatch, tmp_path, reason, error):
    events = []

    def refuse(*args, **kwargs):
        raise error('synthetic')

    monkeypatch.setattr(pruning, '_stream_run_metadata', refuse)
    monkeypatch.setattr(pruning.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    with pytest.raises(error):
        pruning._read_run_metadata(tmp_path / 'run.json', deadline=1, context='storage_inventory')
    assert events == [('jobs.run_metadata_refused', {
        'reason': reason, 'job_metadata_context': 'storage_inventory', 'level': 'WARNING'})]
