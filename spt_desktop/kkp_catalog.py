"""Bundled KKP captions and locally refreshed per-tax overrides."""

import json
from pathlib import Path
import sys
from tempfile import NamedTemporaryFile

from . import diagnostics
from .build_info import resource_root
from .kkp_plan import KkpRefused, MAX_CATALOG_OPTIONS, TAXES, valid_catalog_label


_FILE = 'kkp-catalog.json'
_BUNDLED_FILE = 'resources/kkp-catalog-default.json'
_VERSION = 1
_MAX_BYTES = 1024 * 1024


def _validate(entries):
    if not isinstance(entries, dict) or not entries or not TAXES.keys() >= entries.keys():
        raise KkpRefused('catalog')
    for worksheets in entries.values():
        if not isinstance(worksheets, dict) or not 1 <= len(worksheets) <= MAX_CATALOG_OPTIONS:
            raise KkpRefused('catalog')
        for worksheet, objects in worksheets.items():
            if (not valid_catalog_label(worksheet) or not isinstance(objects, list)
                    or not 1 <= len(objects) <= MAX_CATALOG_OPTIONS
                    or not all(valid_catalog_label(obj) for obj in objects) or len(set(objects)) != len(objects)):
                raise KkpRefused('catalog')


def _read_catalog(path, *, source='local'):
    try:
        with path.open('rb') as stream:
            raw = stream.read(_MAX_BYTES + 1)
        if len(raw) > _MAX_BYTES:
            reason = 'oversized'
        else:
            document = json.loads(raw)
            if (not isinstance(document, dict) or set(document) != {'version', 'entries'}
                    or type(document['version']) is not int or document['version'] != _VERSION):
                reason = 'schema'
            else:
                entries = document['entries']
                _validate(entries)
                return entries
    except FileNotFoundError:
        if source == 'local':
            return {}  # Normal on a new profile.
        reason = 'missing'
    except OSError:
        reason = 'unreadable'
    except KkpRefused:
        reason = 'invalid_entries'
    except (ValueError, RecursionError):
        reason = 'invalid_json'
    diagnostics.record('kkp.catalog_read_failed', level='WARNING',
                       kkp_catalog_source=source, kkp_catalog_read_reason=reason)
    return {}


def load_bundled_catalog():
    return _read_catalog(resource_root() / _BUNDLED_FILE, source='bundled')


def load_catalog(root):
    """Use the complete local list for each refreshed tax, with bundled defaults."""
    return {**load_bundled_catalog(),
            **_read_catalog(Path(root) / _FILE)}


def save_catalog(root, entries):
    """Publish a complete refresh atomically, retaining other tax types."""
    _validate(entries)
    folder = Path(root)
    folder.mkdir(parents=True, exist_ok=True)
    # Keep one process at a time inside the read/merge/replace sequence.
    # The OS releases the lock when the stream closes or the worker exits.
    with (folder / 'kkp-catalog.lock').open('a+b') as lock:
        lock.seek(0)
        if sys.platform == 'win32':
            import msvcrt
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        data = json.dumps({'version': _VERSION, 'entries': {**_read_catalog(folder / _FILE), **entries}},
                          ensure_ascii=False, separators=(',', ':')).encode('utf-8')
        if len(data) > _MAX_BYTES:
            raise KkpRefused('catalog')
        temporary = None
        try:
            with NamedTemporaryFile(dir=folder, prefix='kkp-catalog-', suffix='.tmp', delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            temporary.replace(folder / _FILE)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
