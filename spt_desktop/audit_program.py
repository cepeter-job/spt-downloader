"""Local Audit Program draft model. Contains display labels and no portal request schema."""

from dataclasses import asdict, dataclass, fields
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from .audit_program_catalog import (
    SECTIONS, AuditCatalogError, load_bundled_catalog,
)
from .json_policy import strict_object_pairs


_CASE_URL = re.compile(
    r'https://coretax\.intranet\.pajak\.go\.id/case-management/id-ID/case-routing/'
    r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
)
_PERIOD = re.compile(r'(?!0000)[0-9]{4}-(?:0[1-9]|1[0-2])')
_PACKET_DIGEST = re.compile(r'[0-9a-f]{64}')
_MAX_DRAFT_BYTES = 2 * 1024 * 1024
_SCHEMA_VERSION = 1

DOCUMENT_VERSIONS = ('Normal', 'Perubahan', 'Perubahan Selanjutnya')
WORKING_PAPERS = (
    'Kertas Kerja Bea Meterai',
    'Kertas Kerja PPh Badan Sektor Bank Konvensional',
    'Kertas Kerja PPh Badan Sektor Bank Syariah',
    'Kertas Kerja PPh Badan Sektor Dana Pensiun dan Asuransi',
    'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',
    'Kertas Kerja PPh Orang Pribadi',
    'Kertas Kerja Pajak Bumi dan Bangunan',
    'Kertas Kerja Pajak Penghasilan Badan Bidang Manufaktur',
    'Kertas Kerja Pajak Penghasilan Badan Bidang Surat Berharga dan Pembiayaan',
    'Kertas Kerja Pajak Penghasilan Badan Properti dan Infrastruktur',
    'Kertas Kerja Pajak Penghasilan Migas',
    'Kertas Kerja Pajak Penjualan atas Barang Mewah',
    'Kertas Kerja Pajak Pertambahan Nilai',
    'Kertas Kerja Pemotongan Pajak',
)


class AuditDraftError(ValueError):
    """A fixed UI error code for an invalid draft or case link."""


@dataclass(frozen=True)
class AuditPosition:
    working_paper: str
    return_type: str
    position: str
    objective: str = ''
    method: str = ''
    technique: str = ''
    procedure: str = ''
    assignee: str = ''


@dataclass(frozen=True)
class AuditDocument:
    document: str = ''
    remark: str = ''


@dataclass(frozen=True)
class AuditDraft:
    case_url: str = ''
    document_version: str = 'Normal'
    purpose: str = ''
    period_start: str = ''
    period_end: str = ''
    working_papers: tuple[str, ...] = ()
    positions: tuple[AuditPosition, ...] = ()
    business_process: str = ''
    documents_to_borrow: tuple[AuditDocument, ...] = ()
    attachments: str = ''


def validate_case_url(url: str) -> str:
    """Accept only the inspected top-level case-routing link."""
    if not isinstance(url, str) or not _CASE_URL.fullmatch(url):
        raise AuditDraftError('case')
    return url


def validate_document(document: AuditDocument) -> None:
    if not isinstance(document, AuditDocument) or not _has_valid_text(document):
        raise AuditDraftError('text')
    if not document.document.strip():
        raise AuditDraftError('document')


def _validate_documents(documents) -> None:
    if not isinstance(documents, tuple):
        raise AuditDraftError('document')
    for document in documents:
        validate_document(document)


def validate_position(position: AuditPosition, working_papers: tuple[str, ...]) -> None:
    if not isinstance(position, AuditPosition) or not _has_valid_text(position):
        raise AuditDraftError('text')
    if (position.working_paper not in working_papers
            or not position.return_type.strip() or not position.position.strip()):
        raise AuditDraftError('position')


def _has_valid_text(record, *, exclude=()) -> bool:
    return all(_valid_text(getattr(record, field.name)) for field in fields(record)
               if field.name not in exclude)


def _catalog_values(catalog, section, error):
    entries = load_bundled_catalog() if catalog is None else catalog
    values = entries.get(section) if isinstance(entries, dict) else None
    if not isinstance(values, dict) or not values:
        raise AuditDraftError(error)
    return values


def validate_draft(draft: AuditDraft, *, require_positions: bool = True,
                   require_papers: bool = True, catalog=None) -> None:
    if not _has_valid_text(draft, exclude=('working_papers', 'positions', 'documents_to_borrow')):
        raise AuditDraftError('text')
    _validate_documents(draft.documents_to_borrow)
    validate_case_url(draft.case_url)
    versions = _catalog_values(catalog, 'document_versions', 'version')
    if draft.document_version not in versions.values():
        raise AuditDraftError('version')
    if (not _PERIOD.fullmatch(draft.period_start) or not _PERIOD.fullmatch(draft.period_end)
            or draft.period_start > draft.period_end):
        raise AuditDraftError('period')
    papers = _catalog_values(catalog, 'working_papers', 'papers')
    if (not isinstance(draft.working_papers, tuple)
            or (require_papers and not draft.working_papers)
            or any(paper not in papers.values() for paper in draft.working_papers)
            or len(set(draft.working_papers)) != len(draft.working_papers)):
        raise AuditDraftError('papers')
    if not isinstance(draft.positions, tuple) or (require_positions and not draft.positions):
        raise AuditDraftError('position')
    for position in draft.positions:
        validate_position(position, draft.working_papers)


def validate_template(draft: AuditDraft, *, catalog=None) -> None:
    """Validate edited editor values for a reusable JSON template."""
    if not _has_valid_text(draft, exclude=('working_papers', 'positions', 'documents_to_borrow')):
        raise AuditDraftError('text')
    _validate_documents(draft.documents_to_borrow)
    if draft.case_url:
        validate_case_url(draft.case_url)
    versions = _catalog_values(catalog, 'document_versions', 'version')
    if draft.document_version not in versions.values():
        raise AuditDraftError('version')
    if draft.period_start or draft.period_end:
        if (not _PERIOD.fullmatch(draft.period_start) or not _PERIOD.fullmatch(draft.period_end)
                or draft.period_start > draft.period_end):
            raise AuditDraftError('period')
    papers = _catalog_values(catalog, 'working_papers', 'papers')
    if (not isinstance(draft.working_papers, tuple)
            or any(paper not in papers.values() for paper in draft.working_papers)
            or len(set(draft.working_papers)) != len(draft.working_papers)):
        raise AuditDraftError('papers')
    if not isinstance(draft.positions, tuple):
        raise AuditDraftError('position')
    for position in draft.positions:
        validate_position(position, draft.working_papers)


def _catalog_labels(catalog, section):
    values = catalog.get(section) if isinstance(catalog, dict) else None
    if not isinstance(values, dict) or not values:
        raise AuditCatalogError('catalog')
    return values


def _catalog_sections(catalog):
    if not isinstance(catalog, dict):
        raise AuditCatalogError('catalog')
    return {section: _catalog_labels(catalog, section) for section in SECTIONS}


def _remap_catalog_caption(value, old_values, new_values):
    if value == '':
        return value
    if value in old_values.values():
        code = next(code for code, caption in old_values.items() if caption == value)
    elif value in old_values:
        code = value
    else:
        raise AuditCatalogError('catalog')
    if code not in new_values:
        raise AuditCatalogError('catalog')
    return new_values[code]


def _remap_technique_tokens(value, old_values, new_values):
    if value == '':
        return value
    tokens = re.split(r'([;\n]+)', value)
    for index in range(0, len(tokens), 2):
        raw = tokens[index]
        token = raw.strip()
        if token:
            mapped = _remap_catalog_caption(token, old_values, new_values)
            prefix = raw[:len(raw) - len(raw.lstrip())]
            suffix = raw[len(raw.rstrip()):]
            tokens[index] = prefix + mapped + suffix
    return ''.join(tokens)


def _remap_catalog_positions(positions, old, new):
    return tuple(AuditPosition(
        working_paper=_remap_catalog_caption(
            position.working_paper, old['working_papers'], new['working_papers']),
        return_type=_remap_catalog_caption(
            position.return_type, old['return_sheet_types'], new['return_sheet_types']),
        position=position.position,
        objective=position.objective,
        method=_remap_catalog_caption(position.method, old['methods'], new['methods']),
        technique=_remap_technique_tokens(
            position.technique, old['techniques'], new['techniques']),
        procedure=position.procedure,
        assignee=position.assignee,
    ) for position in positions)


def reconcile_draft_catalog(draft, old_catalog, new_catalog):
    """Reconcile caption based draft values by stable catalog code."""
    old = _catalog_sections(old_catalog)
    new = _catalog_sections(new_catalog)
    return AuditDraft(
        case_url=draft.case_url,
        document_version=_remap_catalog_caption(
            draft.document_version, old['document_versions'], new['document_versions']),
        purpose=_remap_catalog_caption(
            draft.purpose, old['audit_purposes'], new['audit_purposes']),
        period_start=draft.period_start,
        period_end=draft.period_end,
        working_papers=tuple(
            _remap_catalog_caption(paper, old['working_papers'], new['working_papers'])
            for paper in draft.working_papers),
        positions=_remap_catalog_positions(draft.positions, old, new),
        business_process=draft.business_process,
        documents_to_borrow=draft.documents_to_borrow,
        attachments=draft.attachments,
    )


def draft_to_record(draft: AuditDraft, *, require_positions: bool = True,
                    require_papers: bool = True, catalog=None) -> dict:
    """Return a JSON-safe draft record for private worker/GUI delivery."""
    validate_draft(draft, require_positions=require_positions, require_papers=require_papers,
                   catalog=catalog)
    record = asdict(draft)
    record['working_papers'] = list(draft.working_papers)
    record['positions'] = [asdict(position) for position in draft.positions]
    record['documents_to_borrow'] = [asdict(document) for document in draft.documents_to_borrow]
    return record


def _documents_from_record(value):
    if isinstance(value, str):
        if not _valid_text(value):
            raise AuditDraftError('file')
        value = [{'document': value, 'remark': ''}] if value.strip() else []
    if not isinstance(value, list):
        raise AuditDraftError('file')
    documents = []
    for row in value:
        if not _valid_document_record(row):
            raise AuditDraftError('file')
        documents.append(AuditDocument(**row))
    return tuple(documents)


def _valid_document_record(record) -> bool:
    return (isinstance(record, dict)
            and record.keys() == AuditDocument.__dataclass_fields__.keys()
            and all(_valid_text(value) for value in record.values()))


def _record_to_draft(record):
    """Check record shape and value types without semantic draft validation."""
    if not isinstance(record, dict) or record.keys() != AuditDraft.__dataclass_fields__.keys():
        raise AuditDraftError('file')
    papers = record['working_papers']
    positions = record['positions']
    documents = _documents_from_record(record['documents_to_borrow'])
    scalars = (value for key, value in record.items()
               if key not in ('working_papers', 'positions', 'documents_to_borrow'))
    if (not isinstance(papers, list) or not isinstance(positions, list)
            or not all(_valid_text(value) for value in (*papers, *scalars))
            or not all(_valid_position_record(row) for row in positions)):
        raise AuditDraftError('file')
    return AuditDraft(
        **{key: value for key, value in record.items()
           if key not in ('working_papers', 'positions', 'documents_to_borrow')},
        working_papers=tuple(papers),
        positions=tuple(AuditPosition(**row) for row in positions),
        documents_to_borrow=documents,
    )


def draft_from_record(record, *, require_positions: bool = True,
                      require_papers: bool = True, catalog=None) -> AuditDraft:
    """Validate one draft record without accepting substitute types or unknown fields."""
    draft = _record_to_draft(record)
    validate_draft(draft, require_positions=require_positions, require_papers=require_papers,
                   catalog=catalog)
    return draft


def load_packet_draft(packet, *, catalog=None) -> AuditDraft:
    """Validate the private live-load packet and return its draft."""
    if (not isinstance(packet, dict)
            or not {'step', 'draft'} <= frozenset(packet) <= {'step', 'draft', 'digest', 'overlay'}
            or packet.get('step') != 'loaded'):
        raise AuditDraftError('file')
    digest = packet.get('digest')
    overlay = packet.get('overlay')
    # The stale-write guard fields travel together; the editor refuses to post
    # without them, so a malformed pair is refused here instead of staged.
    if (digest is None) != (overlay is None):
        raise AuditDraftError('file')
    if digest is not None and (
            not isinstance(digest, str) or _PACKET_DIGEST.fullmatch(digest) is None
            or not isinstance(overlay, dict)):
        raise AuditDraftError('file')
    return draft_from_record(packet['draft'], require_positions=False, require_papers=False,
                             catalog=catalog)


def _read_record(path: Path) -> dict:
    try:
        with path.open('rb') as stream:
            payload = stream.read(_MAX_DRAFT_BYTES + 1)
        if len(payload) > _MAX_DRAFT_BYTES:
            raise AuditDraftError('file')
        record = json.loads(
            payload.decode('utf-8'),
            object_pairs_hook=lambda pairs: strict_object_pairs(pairs, lambda: AuditDraftError('file')),
        )
        if (not isinstance(record, dict) or type(record.get('schema_version')) is not int
                or record.pop('schema_version') != _SCHEMA_VERSION):
            raise AuditDraftError('file')
    except (ValueError, RecursionError) as exc:
        raise AuditDraftError('file') from exc
    return record


def load_draft(path: Path, *, catalog=None) -> AuditDraft:
    """Read a versioned draft without accepting substitute types or unknown fields."""
    return draft_from_record(_read_record(path), catalog=catalog)


def load_template(path: Path, *, catalog=None) -> AuditDraft:
    """Read a versioned JSON template, allowing partial editor values."""
    draft = _record_to_draft(_read_record(path))
    validate_template(draft, catalog=catalog)
    return draft


def _valid_text(value) -> bool:
    return isinstance(value, str) and '\x00' not in value and not re.search(r'[\ud800-\udfff]', value)


def _valid_position_record(record) -> bool:
    return (isinstance(record, dict) and record.keys() == AuditPosition.__dataclass_fields__.keys()
            and all(_valid_text(value) for value in record.values()))


def _write_record(path: Path, record: dict) -> None:
    payload = (json.dumps(record, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if len(payload) > _MAX_DRAFT_BYTES:
        raise AuditDraftError('size')
    temporary = None
    try:
        with NamedTemporaryFile(dir=path.parent, prefix='.audit-program-', suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


def save_draft(path: Path, draft: AuditDraft, *, catalog=None) -> None:
    """Replace a user-selected draft after the complete new bytes have been written."""
    validate_draft(draft, catalog=catalog)
    _write_record(path, {'schema_version': _SCHEMA_VERSION, **asdict(draft)})


def save_template(path: Path, draft: AuditDraft, *, catalog=None) -> None:
    """Write the edited editor values as a reusable JSON template."""
    validate_template(draft, catalog=catalog)
    _write_record(path, {'schema_version': _SCHEMA_VERSION, **asdict(draft)})
