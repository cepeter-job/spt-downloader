"""Shared bounded encoding and reading for run.json checkpoints (issue #509).

The CLI and desktop aggregate checkpoint keeps its historical JSON shape, but
compact UTF-8 serialization fits observed full-scope runs inside the existing
128 MiB reader bound. Every in-repo run.json writer and reader uses this module
so oversized files fail closed with one fixed message.
"""
import json
from pathlib import Path

RUN_JSON_MAX_BYTES = 128 * 1024 * 1024
RUN_JSON_TOO_LARGE = 'run.json exceeds the supported 128 MiB checkpoint bound'


class RunJsonTooLarge(ValueError):
    """A run.json checkpoint exceeds the shared 128 MiB bound."""


def encode_run_json(value):
    """Serialize one run.json checkpoint within the shared reader bound."""
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(raw) > RUN_JSON_MAX_BYTES:
        raise RunJsonTooLarge(RUN_JSON_TOO_LARGE)
    return raw


def read_run_json_bytes(path):
    """Read one run.json checkpoint without reading past the shared bound."""
    with Path(path).open('rb') as stream:
        raw = stream.read(RUN_JSON_MAX_BYTES + 1)
    if len(raw) > RUN_JSON_MAX_BYTES:
        raise RunJsonTooLarge(RUN_JSON_TOO_LARGE)
    return raw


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
