"""Bundled Audit Program captions and locally refreshed Coretax reference data."""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile

from . import diagnostics
from .build_info import resource_root


_FILE = 'audit-program-catalog.json'
_STAGED_FILE = 'audit-program-catalog.staged.json'
_BUNDLED_FILE = 'resources/audit-program-catalog-default.json'
_VERSION = 1
_MAX_BYTES = 1024 * 1024
_CODE = re.compile(r'[A-Za-z0-9_ ]{1,120}')
_JOB_ID = re.compile(r'[A-Za-z0-9_-]{1,64}')
SECTIONS = (
    'working_papers', 'return_sheet_types', 'methods', 'techniques',
    'document_versions', 'audit_purposes', 'position_codes', 'borrow_documents',
)
REFERENCE_TYPES = {
    'working_papers': 'WORKING_PAPER_TYPE',
    'return_sheet_types': 'RETURN_SHEET_TYPE',
    'methods': 'AUDIT_METHODS',
    'techniques': 'AUDIT_TECHNIQUES',
    'document_versions': 'VERSIONING',
    'audit_purposes': 'AUDIT_PURPOSE',
    'borrow_documents': 'AUDIT_DATA_REQUEST',
}
# Captured per-working-paper Pos SPT reference groups from the served Audit
# Program form component (TaxReturnsAccounts fields optionLabel CodeDescription,
# optionValue Code). The catalog merges them into one code->caption section;
# choice filtering per working paper uses the frozen account prefix.
POSITION_REFERENCE_TYPES = {
    'WP_ICT_CI_CB': 'CIT_CONVENTIONAL_BANK_TAX_RETURN_ACCOUNT',
    'WP_ICT_CI_GTS': 'CIT_GENERAL_TRADING_AND_SERVICE_TAX_RETURN_ACCOUNT',
    'WP_ICT_CI_MAN': 'CIT_MANUFACTURING_TAX_RETURN_ACCOUNT',
    'WP_ICT_CI_PFI': 'CIT_PENSION_FUND_AND_INSURANCE_TAX_RETURN_ACCOUNT',
    'WP_ICT_CI_PI': 'CIT_PROPERTY_AND_INFRASTRUCTURE_TAX_RETURN_ACCOUNT',
    'WP_ICT_CI_SB': 'CIT_SHARIA_BANK_TAX_RETURN_ACCOUNT',
    'WP_ICT_CI_SF': 'CIT_SECURITIES_AND_FINANCING_TAX_RETURN_ACCOUNT',
    'WP_ICT_PI': 'PERSONAL_INCOME_TAX_RETURN_ACCOUNT',
    'WP_ICT_WH': 'WITHOLDING_TAX_RETURN_ACCOUNT',
    'WP_LBT_LB': 'LAND_AND_BUILDING_TAX_RETURN_ACCOUNT',
    'WP_OGT_OG': 'CIT_OIL_AND_GAS_TAX_RETURN_ACCOUNT',
    'WP_SDT_SD': 'STAMP_DUTY_TAX_RETURN_ACCOUNT',
    'WP_VAT_STLG': 'STLG_TAX_RETURN_ACCOUNT',
    'WP_VAT_VAT': 'VALUE_ADDED_TAX_RETURN_ACCOUNT',
}
_REFERENCE_TYPE_NAMES = tuple(dict.fromkeys((
    *(kind for kind in REFERENCE_TYPES.values() if kind != 'AUDIT_DATA_REQUEST'),
    *POSITION_REFERENCE_TYPES.values(),
    REFERENCE_TYPES['borrow_documents'],
)))
REFERENCE_TYPE_NAMES = _REFERENCE_TYPE_NAMES


class AuditCatalogError(ValueError):
    """A fixed refusal reason for an unsupported reference catalog."""

    def __init__(self, reason, section=None):
        super().__init__(reason)
        self.reason = reason
        # Name of the one failing catalog section when known; never entry content.
        self.section = section


@dataclass(frozen=True)
class ReferenceEntry:
    code: str
    caption: str
    valid_to: object
    parameters: dict


def _caption(value):
    return ' '.join(value.split())


# WIB is a fixed UTC+7 offset with no daylight saving, so a constant offset
# avoids the Windows tzdata dependency (same policy as coretax_masa_bindings).
_WIB = timezone(timedelta(hours=7))


def _parse_valid_to(value):
    """Parse one ValidTo stamp as an aware datetime; None when unsupported.

    ``Z`` means UTC, an explicit offset is kept, and a naive stamp is read as
    Coretax server-local WIB. The previous naive comparison could skew up to
    seven hours and crashed on ``-hh:mm`` offsets.
    """
    if not isinstance(value, str):
        return None
    try:
        if value.endswith('Z'):
            parsed = datetime.fromisoformat(value[:-1]).replace(tzinfo=timezone.utc)
        else:
            parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=_WIB)
    return parsed


def _valid_label(value):
    return (isinstance(value, str) and 0 < len(value) <= 350
            and value.strip() == value and value.isprintable())


def _valid_technique_caption(value):
    # Technique selections are stored as '; '-joined caption text, so a
    # separator-bearing caption could never be resolved back to one code;
    # such entries never enter the catalog.
    return _valid_label(value) and ';' not in value


def _live(entry, now):
    if entry.valid_to is None:
        return True
    valid_to = _parse_valid_to(entry.valid_to)
    if valid_to is None:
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


def _reference_now(now):
    """Default to the current WIB time; naive stamps read as Coretax-local WIB."""
    if now is None:
        return datetime.now(_WIB)
    if now.tzinfo is None:
        return now.replace(tzinfo=_WIB)
    return now


def _live_section_entries(entries, now, section):
    """Collect the live, validly captioned entries of one reference section."""
    valid_caption = (_valid_technique_caption if section == 'techniques'
                     else _valid_label)
    live = []
    skipped = 0
    for entry in entries:
        if not _live(entry, now) or not valid_caption(entry.caption):
            skipped += 1
            continue
        live.append(entry)
    return live, skipped


def _quarantined_values(live):
    """Keep one caption per code, quarantining every ambiguous mapping.

    A caption claimed by several distinct codes, a code claiming several
    distinct captions, or a caption equal to a different active code is
    ambiguous: every mapping involved is skipped so the kept set never
    depends on the response order, while exact duplicates (same code and
    caption) still collapse. A caption equal to its own code stays supported.
    """
    code_captions = {}
    caption_codes = {}
    for entry in live:
        code_captions.setdefault(entry.code, set()).add(entry.caption)
        caption_codes.setdefault(entry.caption, set()).add(entry.code)
    codes = {entry.code for entry in live}
    values = {}
    skipped = 0
    for entry in live:
        if (len(code_captions[entry.code]) > 1
                or len(caption_codes[entry.caption]) > 1
                or entry.code in values
                or (entry.caption != entry.code and entry.caption in codes)):
            skipped += 1
            continue
        values[entry.code] = entry.caption
    return values, skipped


def _section_values(reference, now, section):
    """Build one catalog section; return its values and the total skipped count."""
    live, skipped = _live_section_entries(
        reference[REFERENCE_TYPES[section]], now, section)
    values, ambiguous = _quarantined_values(live)
    return values, skipped + ambiguous


def _position_section_values(reference, now):
    """Merge the per-working-paper Pos SPT references into one code map.

    Captions may repeat across working papers and even inside one working
    paper (the live reference data does), so duplicate captions are kept for
    this section; only one code claiming multiple distinct captions is
    ambiguous and skipped.
    """
    skipped = 0
    captions_by_code = {}
    for kind in POSITION_REFERENCE_TYPES.values():
        live, section_skipped = _live_section_entries(reference[kind], now, 'position_codes')
        skipped += section_skipped
        for entry in live:
            captions_by_code.setdefault(entry.code, []).append(entry.caption)
    values = {}
    for code, captions in captions_by_code.items():
        distinct = set(captions)
        if len(distinct) != 1:
            skipped += len(captions)
            continue
        values[code] = captions[0]
    return values, skipped


def catalog_entries(reference, now=None):
    """Build the complete caption catalog from one live reference response.

    Sections are independent: one expired, duplicated, ambiguous or invalid
    entry is skipped with a per-section warning diagnostic (section name and
    skipped count, never entry content) while structurally invalid input still
    refuses the whole sync with the strict 'catalog' reason. A caption claimed
    by several distinct codes, a code claiming several distinct captions, or a
    caption equal to a different active code is ambiguous: every mapping
    involved is quarantined so the kept set never depends on the response
    order, while exact duplicates (same code and caption) still collapse and
    a caption equal to its own code stays supported.
    """
    if not isinstance(reference, dict) or set(reference) != set(REFERENCE_TYPE_NAMES):
        raise AuditCatalogError('catalog')
    now = _reference_now(now)
    result = {}
    for section in SECTIONS:
        if section == 'position_codes':
            values, skipped = _position_section_values(reference, now)
        else:
            values, skipped = _section_values(reference, now, section)
        if skipped:
            diagnostics.record('audit_program.catalog_entry_skipped', level='WARNING',
                               audit_program_catalog_section=section,
                               audit_program_catalog_skipped=skipped)
        if not values:
            diagnostics.record('audit_program.catalog_section_failed', level='ERROR',
                               audit_program_catalog_section=section,
                               audit_program_catalog_skipped=skipped)
            raise AuditCatalogError('catalog', section=section)
        result[section] = values
    if 'Normal' not in result['document_versions'] or 'COMPLIANCE' not in result['audit_purposes']:
        raise AuditCatalogError('catalog')
    return result


def _validate(entries, *, complete):
    if not isinstance(entries, dict) or not entries or not set(entries) <= set(SECTIONS):
        raise AuditCatalogError('catalog')
    if complete and set(entries) != set(SECTIONS):
        raise AuditCatalogError('catalog')
    for section, values in entries.items():
        if not isinstance(values, dict) or not values:
            raise AuditCatalogError('catalog')
        valid_caption = (_valid_technique_caption if section == 'techniques'
                         else _valid_label)
        captions = set()
        for code, caption in values.items():
            if (not isinstance(code, str) or code != code.strip()
                    or not _CODE.fullmatch(code)
                    or not valid_caption(caption)
                    or (section != 'position_codes' and caption in captions)
                    or (caption in values and caption != code)):
                # A caption equal to a different active key would let caption
                # lookup resolve that key to the wrong code; a caption equal
                # to its own key stays supported. Pos SPT captions may repeat
                # across working papers and within one working paper.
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


def _serialized(entries):
    data = json.dumps({'version': _VERSION, 'entries': entries},
                      ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    if len(data) > _MAX_BYTES:
        raise AuditCatalogError('catalog')
    return data


def _write_atomic(path, data):
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix='.audit-program-catalog-', suffix='.tmp',
                                delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def _staged_path(root, job_id):
    if not isinstance(job_id, str) or _JOB_ID.fullmatch(job_id) is None:
        raise AuditCatalogError('catalog')
    return Path(root) / 'jobs' / job_id / _STAGED_FILE


def _discard_path(path):
    try:
        path.unlink(missing_ok=True)
    except OSError:
        return
    try:
        path.parent.rmdir()
    except OSError:
        # Parent may still hold other staged files; nothing left to clean up.
        pass


def _valid_document(document):
    return (isinstance(document, dict) and set(document) == {'version', 'entries'}
            and type(document['version']) is int and document['version'] == _VERSION)


def _read_complete_catalog(path):
    try:
        with path.open('rb') as stream:
            raw = stream.read(_MAX_BYTES + 1)
    except OSError as error:
        raise AuditCatalogError('catalog') from error
    if len(raw) > _MAX_BYTES:
        raise AuditCatalogError('catalog')
    try:
        document = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise AuditCatalogError('catalog') from error
    if not _valid_document(document):
        raise AuditCatalogError('catalog')
    entries = document['entries']
    _validate(entries, complete=True)
    return entries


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
        data = _serialized({**_read_catalog(folder / _FILE), **entries})
        _write_atomic(folder / _FILE, data)


def stage_catalog(root, job_id, entries):
    """Stage a complete refresh for one job without touching the published file."""
    path = _staged_path(root, job_id)
    _validate(entries, complete=True)
    data = _serialized(entries)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_atomic(path, data)


def commit_staged_catalog(root, job_id):
    """Publish one job's staged refresh atomically; clean up on every outcome."""
    path = _staged_path(root, job_id)
    try:
        entries = _read_complete_catalog(path)
        save_catalog(root, entries)
    finally:
        _discard_path(path)


def discard_staged_catalog(root, job_id):
    """Remove one job's staged refresh if present; never touches published bytes."""
    try:
        path = _staged_path(root, job_id)
    except AuditCatalogError:
        return
    _discard_path(path)
