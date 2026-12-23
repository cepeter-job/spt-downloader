"""Bundled Audit Program captions and locally refreshed Coretax reference data."""

from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

from . import diagnostics
from .build_info import resource_root


_FILE = 'audit-program-catalog.json'
_BUNDLED_FILE = 'resources/audit-program-catalog-default.json'
_VERSION = 1
_MAX_BYTES = 1024 * 1024
_CODE = re.compile(r'[A-Za-z0-9_ ]{1,120}')
SECTIONS = (
    'working_papers', 'return_sheet_types', 'methods', 'techniques',
    'document_versions', 'audit_purposes',
)
REFERENCE_TYPES = {
    'working_papers': 'WORKING_PAPER_TYPE',
    'return_sheet_types': 'RETURN_SHEET_TYPE',
    'methods': 'AUDIT_METHODS',
    'techniques': 'AUDIT_TECHNIQUES',
    'document_versions': 'VERSIONING',
    'audit_purposes': 'AUDIT_PURPOSE',
}
_REFERENCE_TYPE_NAMES = tuple(REFERENCE_TYPES.values())
REFERENCE_TYPE_NAMES = _REFERENCE_TYPE_NAMES


class AuditCatalogError(ValueError):
    """A fixed refusal reason for an unsupported reference catalog."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class ReferenceEntry:
    code: str
    caption: str
    valid_to: object
    parameters: dict


def _caption(value):
    return ' '.join(value.split())


def _valid_label(value):
    return (isinstance(value, str) and 0 < len(value) <= 350
            and value.strip() == value and value.isprintable())


def _live(entry, now):
    if entry.valid_to is None:
        return True
    if not isinstance(entry.valid_to, str):
        return False
    try:
        valid_to = datetime.fromisoformat(entry.valid_to.removesuffix('Z').split('+')[0])
    except ValueError:
        return False
    return valid_to > now


def _parse_item(item):
    if not isinstance(item, dict):
        raise AuditCatalogError('catalog')
    code, caption, raw = item.get('Code'), item.get('CodeDescription'), item.get('ParameterData')
    if (not isinstance(code, str) or code != code.strip()
            or not _CODE.fullmatch(code) or not isinstance(caption, str)):
        raise AuditCatalogError('catalog')
    if raw in (None, ''):
        parameters = {}
    else:
        try:
            parameters = json.loads(raw) if isinstance(raw, str) else None
        except ValueError:
            parameters = None
        if not isinstance(parameters, dict):
            raise AuditCatalogError('catalog')
    return ReferenceEntry(code, _caption(caption), item.get('ValidTo'), parameters)


def _parse_group(group, types, groups):
    if not isinstance(group, dict):
        raise AuditCatalogError('catalog')
    kind, details = group.get('ReferenceDataType'), group.get('Details')
    if kind not in types or kind in groups or not isinstance(details, list):
        raise AuditCatalogError('catalog')
    groups[kind] = tuple(_parse_item(item) for item in details)


def parse_reference(payload, types=_REFERENCE_TYPE_NAMES):
    """Index reference groups by type, refusing missing, repeated or malformed data."""
    if not isinstance(payload, list):
        raise AuditCatalogError('catalog')
    groups = {}
    for group in payload:
        _parse_group(group, types, groups)
    if set(groups) != set(types):
        raise AuditCatalogError('catalog')
    return groups


def catalog_entries(reference, now=None):
    """Build the complete caption catalog from one live reference response."""
    if not isinstance(reference, dict) or set(reference) != set(REFERENCE_TYPE_NAMES):
        raise AuditCatalogError('catalog')
    now = now or datetime.now()
    result = {}
    for section in SECTIONS:
        entries = [entry for entry in reference[REFERENCE_TYPES[section]] if _live(entry, now)]
        if not entries:
            raise AuditCatalogError('catalog')
        values = {}
        captions = set()
        for entry in entries:
            if entry.code in values or not _valid_label(entry.caption) or entry.caption in captions:
                raise AuditCatalogError('catalog')
            values[entry.code] = entry.caption
            captions.add(entry.caption)
        result[section] = values
    if 'Normal' not in result['document_versions'] or 'COMPLIANCE' not in result['audit_purposes']:
        raise AuditCatalogError('catalog')
    return result


def _validate(entries, *, complete):
    if not isinstance(entries, dict) or not entries or not set(entries) <= set(SECTIONS):
        raise AuditCatalogError('catalog')
    if complete and set(entries) != set(SECTIONS):
        raise AuditCatalogError('catalog')
    for values in entries.values():
        if not isinstance(values, dict) or not values:
            raise AuditCatalogError('catalog')
        captions = set()
        for code, caption in values.items():
            if (not isinstance(code, str) or code != code.strip()
                    or not _CODE.fullmatch(code)
                    or not _valid_label(caption) or caption in captions):
                raise AuditCatalogError('catalog')
            captions.add(caption)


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
                _validate(entries, complete=False)
                return entries
    except FileNotFoundError:
        if source == 'local':
            return {}  # Normal on a new profile.
        reason = 'missing'
    except OSError:
        reason = 'unreadable'
    except AuditCatalogError:
        reason = 'invalid_entries'
    except (ValueError, RecursionError):
        reason = 'invalid_json'
    diagnostics.record('audit_program.catalog_read_failed', level='WARNING',
                       audit_program_catalog_source=source,
                       audit_program_catalog_read_reason=reason)
    return {}


def load_bundled_catalog():
    return _read_catalog(resource_root() / _BUNDLED_FILE, source='bundled')


def load_catalog(root):
    """Use the complete local list for each refreshed section, with bundled defaults."""
    return {**load_bundled_catalog(), **_read_catalog(Path(root) / _FILE)}


def save_catalog(root, entries):
    """Publish a complete refresh atomically, retaining other sections."""
    _validate(entries, complete=True)
    folder = Path(root)
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / 'audit-program-catalog.lock').open('a+b') as lock:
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
            raise AuditCatalogError('catalog')
        temporary = None
        try:
            with NamedTemporaryFile(dir=folder, prefix='audit-program-catalog-', suffix='.tmp',
                                    delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            temporary.replace(folder / _FILE)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)
