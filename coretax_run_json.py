"""Shared bounded encoding and reading for run.json checkpoints (issue #509).

The CLI and desktop aggregate checkpoint keeps its historical JSON shape, but
compact UTF-8 serialization fits observed full-scope runs inside the existing
128 MiB reader bound. Every in-repo run.json writer and reader uses this module
so oversized files fail closed with one fixed message. Production writers stream
encoded chunks directly to their owned staging file instead of materializing the
whole JSON string and UTF-8 buffer first (issue #567).
"""
import hashlib
import json
from pathlib import Path

RUN_JSON_MAX_BYTES = 128 * 1024 * 1024
RUN_JSON_WRITE_BATCH_BYTES = 64 * 1024
RUN_JSON_TOO_LARGE = 'run.json exceeds the supported 128 MiB checkpoint bound'


class RunJsonTooLarge(ValueError):
    """A run.json checkpoint exceeds the shared 128 MiB bound."""


def _run_json_chunks(value):
    """Yield compact JSON text chunks matching json.dumps without joining them.

    The standard one-shot C encoder buffers the full JSON result. The iterative
    encoder keeps only its generator state and one emitted chunk, which is the
    issue #567 bounded-memory path while preserving identical compact output.
    """
    encoder = json.JSONEncoder(ensure_ascii=False, separators=(',', ':'))
    yield from encoder.iterencode(value)


def iter_run_json_bytes(value):
    """Yield exact compact UTF-8 chunks while enforcing the shared byte bound."""
    total = 0
    for chunk in _run_json_chunks(value):
        raw = chunk.encode('utf-8')
        total += len(raw)
        if total > RUN_JSON_MAX_BYTES:
            raise RunJsonTooLarge(RUN_JSON_TOO_LARGE)
        yield raw


def write_run_json(stream, value):
    """Stream one bounded checkpoint into an already-owned binary file.

    Small iterative chunks are combined into bounded <=64 KiB writes; a
    single larger scalar chunk is written directly after the byte-bound check.
    """
    total = 0
    pending = bytearray()
    for raw in iter_run_json_bytes(value):
        total += len(raw)
        if len(raw) >= RUN_JSON_WRITE_BATCH_BYTES:
            if pending:
                stream.write(bytes(pending))
                pending = bytearray()
            stream.write(raw)
        else:
            if len(pending) + len(raw) > RUN_JSON_WRITE_BATCH_BYTES:
                stream.write(bytes(pending))
                pending = bytearray()
            pending.extend(raw)
    if pending:
        stream.write(bytes(pending))
    return total


def run_json_sha256(value):
    """Return the SHA-256 digest of the exact streamed checkpoint bytes."""
    digest = hashlib.sha256()
    for raw in iter_run_json_bytes(value):
        digest.update(raw)
    return digest.digest()


def encode_run_json(value):
    """Return one bounded checkpoint in memory for compatibility and tests.

    Production file writers use ``write_run_json`` instead. This helper still
    checks the bound while iterating chunks, but returning bytes necessarily
    materializes the final compact result.
    """
    return b''.join(iter_run_json_bytes(value))


def read_bounded_bytes(stream, *, max_bytes, overflow):
    """Read at most ``max_bytes + 1`` bytes, refusing past the bound."""
    raw = stream.read(max_bytes + 1)
    if len(raw) > max_bytes:
        raise overflow
    return raw


def read_run_json_bytes(path):
    """Read one run.json checkpoint without reading past the shared bound."""
    with Path(path).open('rb') as stream:
        return read_bounded_bytes(
            stream, max_bytes=RUN_JSON_MAX_BYTES,
            overflow=RunJsonTooLarge(RUN_JSON_TOO_LARGE))


def decode_run_json(raw):
    """Decode bounded checkpoint bytes as strict UTF-8 before parsing.

    ``json.loads`` accepts bytes and auto-detects UTF-16/32, which would widen
    the historical CLI ``read_text(encoding='utf-8')`` contract. The desktop
    streaming reader also requires UTF-8, so both boundaries share this rule.
    """
    return json.loads(raw.decode('utf-8'))


def load_run_json(path):
    """Parse one bounded run.json checkpoint."""
    return decode_run_json(read_run_json_bytes(path))


def read_json_checkpoint(stream, *, filename, max_bytes, other_too_large):
    """Read one bounded JSON checkpoint from an already-owned stream.

    ``run.json`` keeps the strict UTF-8 contract and the shared too-large
    refusal; every other manifest retains byte-parsing (``json.loads``)
    while still refusing past the caller's bound with the caller's
    message. Custody — locked file, directory guard — stays with the
    caller, which owns the stream. Returns ``(value, raw)`` so callers
    can fingerprint the exact bytes read.
    """
    if filename == 'run.json':
        raw = read_bounded_bytes(
            stream, max_bytes=max_bytes,
            overflow=RunJsonTooLarge(RUN_JSON_TOO_LARGE))
        return decode_run_json(raw), raw
    raw = read_bounded_bytes(
        stream, max_bytes=max_bytes, overflow=ValueError(other_too_large))
    return json.loads(raw), raw
