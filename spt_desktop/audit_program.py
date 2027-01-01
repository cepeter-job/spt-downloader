"""Local Audit Program draft model. Contains display labels and no portal request schema.

Saved drafts and templates use schema version 2: every catalog-bound value is
stored as a ``{code, caption}`` pair plus a catalog digest, with the stable
code authoritative on load. A stored non-null code missing from the active
catalog, or a null-code caption that now matches a catalog caption or a raw
catalog key, refuses the load with the fixed ``code`` error instead of
falling back to captions.
Schema version 1 files (display captions only) still load and migrate to
version 2 on the next save. The position dialog stores the resolved
return-type code; drafts tolerate either the caption or the code in memory
and every stored pair keeps the code authoritative.
"""

from collections import Counter
from dataclasses import asdict, dataclass, fields, replace
import hashlib
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

from . import diagnostics
from .audit_program_api import WORKING_PAPER_SPECS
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
_LAMPIRAN_IDENTITY_KEYS = frozenset({
    'document_number', 'filename', 'aggregate_id', 'fingerprint',
})
_LAMPIRAN_GUID = re.compile(
    r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
_MAX_LAMPIRAN_DELETIONS = 2000
_MAX_DRAFT_BYTES = 2 * 1024 * 1024
_LOCAL_DRAFT_DIR = 'audit-program-drafts'
_LOCAL_DRAFT_FORMAT = 'spt-audit-program-local-draft'
_LOCAL_DRAFT_VERSION = 1
_LOCAL_DRAFT_MAX_BYTES = _MAX_DRAFT_BYTES * 3
_LOCAL_OBSOLETE_SUFFIX = '.obsolete'
_LOCAL_OBSOLETE_FALLBACK = 'obsolete'
_LOCAL_OBSOLETE_UNBOUND = 'unbound'
_LOCAL_MARKER_ERROR = object()
_LOCAL_STAT_GENERATION = re.compile(r'stat:[0-9]+:[0-9]+')
_LOCAL_SHA_GENERATION = re.compile(r'sha256:[0-9a-f]{64}')
_SCHEMA_VERSION = 2
_V1_SCHEMA_VERSION = 1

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


# The frozen APG-11 registry is the single source of the per-working-paper
# position prefix and return-type restriction; the draft model, the position
# dialog and the payload builder all validate against it.
_SPECS_BY_CODE = {spec.code: spec for spec in WORKING_PAPER_SPECS}


def working_paper_spec(value, catalog=None):
    """Return the frozen WorkingPaperSpec for one working-paper caption or code."""
    entries = load_bundled_catalog() if catalog is None else catalog
    papers = entries.get('working_papers') if isinstance(entries, dict) else None
    if isinstance(papers, dict) and papers:
        code = _code_for(value, papers)
        if code is not None:
            spec = _SPECS_BY_CODE.get(code)
            if spec is not None:
                return spec
    raise AuditDraftError('papers')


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
class AuditDetail:
    purpose: str = ''
    technique: str = ''
    procedure: str = ''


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
    detail_rows: tuple[AuditDetail, ...] = ()


_PAIR_KEYS = frozenset({'code', 'caption'})
_V2_RECORD_KEYS = frozenset({
    'catalog_digest', 'case_url', 'document_version', 'purpose', 'period_start',
    'period_end', 'working_papers', 'positions', 'business_process',
    'documents_to_borrow', 'attachments', 'detail_rows',
})
_V2_POSITION_KEYS = frozenset(AuditPosition.__dataclass_fields__)
_V2_DETAIL_KEYS = frozenset({'purpose', 'technique', 'procedure'})
_DIGEST = re.compile(r'[0-9a-f]{64}')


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


def validate_detail(detail: AuditDetail) -> None:
    if not isinstance(detail, AuditDetail) or not _has_valid_text(detail):
        raise AuditDraftError('text')
    if not detail.purpose.strip():
        raise AuditDraftError('detail')


def _validate_details(details) -> None:
    if not isinstance(details, tuple):
        raise AuditDraftError('detail')
    for detail in details:
        validate_detail(detail)


def _validate_documents(documents) -> None:
    if not isinstance(documents, tuple):
        raise AuditDraftError('document')
    for document in documents:
        validate_document(document)


def validate_return_type(value, working_paper, catalog=None):
    """Shared catalog return-type rule for the dialog, drafts and payloads.

    Accepts a catalog caption or its stable code and, when the working paper's
    frozen spec restricts ``allowed_return_types``, requires the code to be in
    that set. Returns the canonical API code (for example ``VAT_VATR``), never
    the typed caption, so stored positions and payload fields always carry the
    code. Raises ``AuditDraftError('mapping')`` for an unknown or disallowed
    return type.
    """
    if not isinstance(value, str) or not value.strip():
        raise AuditDraftError('mapping')
    spec = working_paper_spec(working_paper, catalog)
    entries = load_bundled_catalog() if catalog is None else catalog
    returns = entries.get('return_sheet_types') if isinstance(entries, dict) else None
    if not isinstance(returns, dict) or not returns:
        raise AuditDraftError('mapping')
    code = _code_for(value, returns)
    if code is None or (spec.allowed_return_types is not None
                        and code not in spec.allowed_return_types):
        raise AuditDraftError('mapping')
    return code


def validate_position_code(value, working_paper, catalog=None):
    """Shared ``EWS_<prefix>_TOTnn_ACCnn`` position rule for every entry path."""
    spec = working_paper_spec(working_paper, catalog)
    if (not isinstance(value, str) or value != value.strip()
            or re.fullmatch(r'EWS_' + spec.account_prefix + r'_TOT[0-9]{2}_ACC[0-9]{2}',
                            value) is None):
        raise AuditDraftError('position_format')
    return value


def _position_catalog(catalog=None):
    entries = load_bundled_catalog() if catalog is None else catalog
    codes = entries.get('position_codes') if isinstance(entries, dict) else None
    return codes if isinstance(codes, dict) else {}


def position_choice_options(working_paper, catalog=None):
    """Return readable Pos SPT choices as (display label, canonical code) pairs.

    Captions come only from the live reference catalog. A caption repeated
    inside the same working paper gets its stable code appended so every
    choice stays unambiguous; the stored/payload value remains the code and
    the live page options are never changed.
    """
    spec = working_paper_spec(working_paper, catalog)
    entries = load_bundled_catalog() if catalog is None else catalog
    codes = entries.get('position_codes') if isinstance(entries, dict) else None
    if not isinstance(codes, dict):
        return ()
    prefix = f'EWS_{spec.account_prefix}_'
    pattern = re.compile(
        r'EWS_' + re.escape(spec.account_prefix) + r'_TOT[0-9]{2}_ACC[0-9]{2}')
    rows = []
    for code, caption in codes.items():
        if (not isinstance(code, str) or not isinstance(caption, str)
                or not code.startswith(prefix) or pattern.fullmatch(code) is None):
            continue
        rows.append((caption, code))
    counts = Counter(caption for caption, _code in rows)
    return tuple(
        (caption if counts[caption] == 1 else f'{caption} ({code})', code)
        for caption, code in sorted(rows, key=lambda item: (item[0].casefold(), item[1])))


def position_label(value, working_paper, catalog=None):
    """Return the readable caption for one stored/payload Pos SPT code."""
    if not isinstance(value, str):
        return value
    caption = _position_catalog(catalog).get(value)
    if not isinstance(caption, str) or not caption:
        return value
    try:
        options = position_choice_options(working_paper, catalog)
    except AuditDraftError:
        return caption
    for label, code in options:
        if code == value:
            return label
    return caption


def resolve_position_value(value, working_paper, catalog=None):
    """Resolve a readable choice or stable code back to the canonical code.

    Unknown text is returned unchanged so the shared position validator still
    refuses malformed codes with the existing fixed error.
    """
    if not isinstance(value, str):
        return value
    try:
        options = position_choice_options(working_paper, catalog)
    except AuditDraftError:
        return value
    for label, code in options:
        if value in (label, code):
            return code
    return value


def next_free_position(working_paper, existing, catalog=None):
    """Return the first catalog Pos SPT code not used by this working paper."""
    used = {item.position for item in existing if item.working_paper == working_paper}
    for _label, code in position_choice_options(working_paper, catalog):
        if code not in used:
            return code
    return None


def _borrow_catalog(catalog=None):
    entries = load_bundled_catalog() if catalog is None else catalog
    documents = entries.get('borrow_documents') if isinstance(entries, dict) else None
    return documents if isinstance(documents, dict) else {}


def borrow_document_options(catalog=None):
    """Return readable AUDIT_DATA_REQUEST captions for borrow-document choices."""
    documents = _borrow_catalog(catalog)
    rows = sorted(
        ((caption, code) for code, caption in documents.items()
         if isinstance(code, str) and isinstance(caption, str)),
        key=lambda item: (item[0].casefold(), item[1]))
    return tuple(caption for caption, _code in rows)


def borrow_document_label(value, catalog=None):
    """Return the readable caption for one borrow-document code or legacy text."""
    if not isinstance(value, str):
        return value
    documents = _borrow_catalog(catalog)
    return documents.get(value, value)


def resolve_borrow_document(value, catalog=None):
    """Map a readable borrow-document caption or code to its captured code.

    Legacy/free-text values outside the catalog pass through unchanged so
    existing local drafts keep their exact text.
    """
    if not isinstance(value, str):
        return value
    documents = _borrow_catalog(catalog)
    if value in documents:
        return value
    for code, caption in documents.items():
        if caption == value:
            return code
    return value


def duplicate_position_key(position, catalog=None):
    """Canonical duplicate identity for one position (APG-07).

    The return type resolves to its stable catalog code, so a caption and its
    code can never alias into two different keys; the position code is already
    normalized by the shared position rule. Run the shared validators before
    comparing keys so every return type resolves.
    """
    entries = load_bundled_catalog() if catalog is None else catalog
    returns = entries.get('return_sheet_types') if isinstance(entries, dict) else None
    code = _code_for(position.return_type, returns) if isinstance(returns, dict) else None
    return (position.working_paper, code, position.position)


def _refuse_duplicate_positions(positions, catalog=None):
    """One strict duplicate rule shared by draft and template validation."""
    keys = [duplicate_position_key(position, catalog) for position in positions]
    if len(set(keys)) != len(keys):
        raise AuditDraftError('duplicate')


def validate_position(position: AuditPosition, working_papers: tuple[str, ...],
                      catalog=None) -> None:
    if not isinstance(position, AuditPosition) or not _has_valid_text(position):
        raise AuditDraftError('text')
    if (position.working_paper not in working_papers
            or not position.return_type.strip() or not position.position.strip()):
        raise AuditDraftError('position')
    validate_return_type(position.return_type, position.working_paper, catalog)
    validate_position_code(position.position, position.working_paper, catalog)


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
                   require_papers: bool = True, catalog=None,
                   allow_duplicates: bool = False) -> None:
    """Validate one draft; ``allow_duplicates`` keeps the tolerant read-side
    mapping used by live load, where existing duplicate rows must stay
    repairable in the editor instead of refusing the whole load."""
    if not _has_valid_text(draft, exclude=('working_papers', 'positions', 'documents_to_borrow',
                                           'detail_rows')):
        raise AuditDraftError('text')
    _validate_documents(draft.documents_to_borrow)
    _validate_details(draft.detail_rows)
    validate_case_url(draft.case_url)
    versions = _catalog_values(catalog, 'document_versions', 'version')
    if draft.document_version not in versions.values():
        raise AuditDraftError('version')
    purposes = _catalog_values(catalog, 'audit_purposes', 'purpose')
    if draft.purpose not in purposes.values():
        raise AuditDraftError('purpose')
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
        validate_position(position, draft.working_papers, catalog)
    if not allow_duplicates:
        _refuse_duplicate_positions(draft.positions, catalog)


def validate_template(draft: AuditDraft, *, catalog=None) -> None:
    """Validate edited editor values for a reusable JSON template."""
    if not _has_valid_text(draft, exclude=('working_papers', 'positions', 'documents_to_borrow',
                                           'detail_rows')):
        raise AuditDraftError('text')
    _validate_documents(draft.documents_to_borrow)
    _validate_details(draft.detail_rows)
    if draft.case_url:
        validate_case_url(draft.case_url)
    versions = _catalog_values(catalog, 'document_versions', 'version')
    if draft.document_version not in versions.values():
        raise AuditDraftError('version')
    purposes = _catalog_values(catalog, 'audit_purposes', 'purpose')
    # Templates keep partial editor values: an empty purpose stays allowed,
    # a filled purpose must still be a catalog entry.
    if draft.purpose and draft.purpose not in purposes.values():
        raise AuditDraftError('purpose')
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
        validate_position(position, draft.working_papers, catalog)
    # Templates enforce the same canonical uniqueness as drafts.
    _refuse_duplicate_positions(draft.positions, catalog)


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
        method=_remap_catalog_method(position.method, old['methods'], new['methods']),
        technique=_remap_technique_tokens(
            position.technique, old['techniques'], new['techniques']),
        procedure=position.procedure,
        assignee=position.assignee,
    ) for position in positions)


def _remap_catalog_method(value, old_values, new_values):
    """Remap one method caption or code, including the bundled legacy alias.

    The bundled catalog uses ``Langsung`` while the live reference catalog
    uses ``Secara langsung`` for the same stable ``AUDIT_METHODS_01`` code.
    A draft saved before a refresh keeps working through that stable code.
    Unknown free text still refuses instead of being guessed.
    """
    if value == '':
        return value
    try:
        return _remap_catalog_caption(value, old_values, new_values)
    except AuditCatalogError:
        bundled = load_bundled_catalog().get('methods', {})
        code = _code_for(value, bundled)
        if code in new_values:
            return new_values[code]
        raise


def normalize_method(value, catalog=None):
    """Resolve one draft method value to the active catalog caption."""
    if not isinstance(value, str) or value == '':
        return value
    entries = load_bundled_catalog() if catalog is None else catalog
    methods = entries.get('methods') if isinstance(entries, dict) else None
    if not isinstance(methods, dict) or not methods:
        return value
    if value in methods:
        return methods[value]
    if value in methods.values():
        return value
    bundled = load_bundled_catalog().get('methods', {})
    code = _code_for(value, bundled)
    if code in methods:
        return methods[code]
    return value


def normalize_draft_methods(draft, catalog=None):
    """Normalize only method captions; other draft fields stay untouched."""
    entries = load_bundled_catalog() if catalog is None else catalog
    methods = entries.get('methods') if isinstance(entries, dict) else None
    if not isinstance(methods, dict) or not methods:
        return draft
    positions = tuple(
        replace(position, method=normalize_method(position.method, entries))
        for position in draft.positions)
    if positions == draft.positions:
        return draft
    return replace(draft, positions=positions)


def _remap_catalog_techniques(value, old, new):
    return _remap_technique_tokens(value, old['techniques'], new['techniques'])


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
        detail_rows=tuple(
            replace(detail, technique=_remap_catalog_techniques(detail.technique, old, new))
            for detail in draft.detail_rows),
    )


def draft_to_record(draft: AuditDraft, *, require_positions: bool = True,
                    require_papers: bool = True, catalog=None,
                    allow_duplicates: bool = False) -> dict:
    """Return a JSON-safe draft record for private worker/GUI delivery."""
    if catalog is not None:
        draft = normalize_draft_methods(draft, catalog)
    validate_draft(draft, require_positions=require_positions, require_papers=require_papers,
                   catalog=catalog, allow_duplicates=allow_duplicates)
    record = asdict(draft)
    record['working_papers'] = list(draft.working_papers)
    record['positions'] = [asdict(position) for position in draft.positions]
    record['documents_to_borrow'] = [asdict(document) for document in draft.documents_to_borrow]
    record['detail_rows'] = [asdict(detail) for detail in draft.detail_rows]
    return record


def _position_groups(positions, catalog):
    groups = {}
    order = []
    for position in positions:
        key = duplicate_position_key(position, catalog)
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(position)
    return {key: tuple(rows) for key, rows in groups.items()}, order


def _merge_position_group(base, current, live):
    if current == base:
        return live
    if len(live) != len(base):
        merged = list(current)
        for row in live:
            if merged.count(row) < live.count(row):
                merged.append(row)
        return tuple(merged)
    return current


def _collection_groups(rows, key):
    groups = {}
    order = []
    for row in rows:
        item_key = key(row)
        if item_key not in groups:
            groups[item_key] = []
            order.append(item_key)
        groups[item_key].append(row)
    return {item_key: tuple(items) for item_key, items in groups.items()}, order


def _merge_collection(base, current, live, key):
    if current == live:
        return current
    if current == base:
        return live
    if live == base:
        return current
    base_groups, base_order = _collection_groups(base, key)
    current_groups, current_order = _collection_groups(current, key)
    live_groups, live_order = _collection_groups(live, key)
    order = []
    seen = set()
    for item_key in (*current_order, *live_order, *base_order):
        if item_key not in seen:
            seen.add(item_key)
            order.append(item_key)
    merged = []
    for item_key in order:
        base_rows = base_groups.get(item_key, ())
        current_rows = current_groups.get(item_key, ())
        live_rows = live_groups.get(item_key, ())
        if current_rows == base_rows:
            chosen = live_rows
        elif live_rows == base_rows:
            chosen = current_rows
        elif current_rows == live_rows:
            chosen = current_rows
        else:
            raise AuditDraftError('conflict')
        merged.extend(chosen)
    return tuple(merged)


def merge_live_reload(current, baseline, live, catalog=None) -> AuditDraft:
    """Merge local editor progress onto fresh live data after catalog reload.

    Positions keep local additions and edits while untouched rows adopt all
    fresh live rows, including duplicate keys kept for operator repair; locally
    deleted rows stay deleted. Borrow documents and Detail Tujuan rows merge
    independent local and live changes and refuse conflicting edits instead of
    replacing one side. Locked header fields always come from the live record,
    while an edited purpose is preserved.
    """
    purpose = live.purpose if current.purpose == baseline.purpose else current.purpose
    base_positions, _ = _position_groups(baseline.positions, catalog)
    live_positions, live_order = _position_groups(live.positions, catalog)
    current_positions, current_order = _position_groups(current.positions, catalog)
    positions = []
    for key in current_order:
        positions.extend(_merge_position_group(
            base_positions.get(key, ()), current_positions[key],
            live_positions.get(key, ())))
    for key in live_order:
        if key in current_positions:
            continue
        if (key in base_positions
                and len(live_positions[key]) == len(base_positions[key])):
            continue
        else:
            positions.extend(live_positions[key])
    local_business = current.business_process != baseline.business_process
    local_attachments = current.attachments != baseline.attachments
    return replace(
        live,
        purpose=purpose,
        positions=tuple(positions),
        documents_to_borrow=_merge_collection(
            baseline.documents_to_borrow, current.documents_to_borrow,
            live.documents_to_borrow, lambda document: document.document),
        detail_rows=_merge_collection(
            baseline.detail_rows, current.detail_rows, live.detail_rows,
            lambda detail: detail.purpose),
        business_process=current.business_process if local_business else live.business_process,
        attachments=current.attachments if local_attachments else live.attachments,
    )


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


def _details_from_record(value):
    if not isinstance(value, list):
        raise AuditDraftError('file')
    details = []
    for row in value:
        if not _valid_detail_record(row):
            raise AuditDraftError('file')
        details.append(AuditDetail(**row))
    return tuple(details)


def _valid_detail_record(record) -> bool:
    return (isinstance(record, dict)
            and record.keys() == AuditDetail.__dataclass_fields__.keys()
            and all(_valid_text(value) for value in record.values()))


def _record_to_draft(record):
    """Check record shape and value types without semantic draft validation.

    Records written before the Detail Tujuan editor lack ``detail_rows``; the
    key stays optional on read (defaulting to no rows) so existing private
    checkpoints and templates keep loading, while unknown keys still refuse.
    """
    if not isinstance(record, dict):
        raise AuditDraftError('file')
    expected = AuditDraft.__dataclass_fields__.keys() - {'detail_rows'}
    if record.keys() not in (expected, AuditDraft.__dataclass_fields__.keys()):
        raise AuditDraftError('file')
    papers = record['working_papers']
    positions = record['positions']
    documents = _documents_from_record(record['documents_to_borrow'])
    details = _details_from_record(record.get('detail_rows', []))
    scalars = (value for key, value in record.items()
               if key not in ('working_papers', 'positions', 'documents_to_borrow',
                              'detail_rows'))
    if (not isinstance(papers, list) or not isinstance(positions, list)
            or not all(_valid_text(value) for value in (*papers, *scalars))
            or not all(_valid_position_record(row) for row in positions)):
        raise AuditDraftError('file')
    return AuditDraft(
        **{key: value for key, value in record.items()
           if key not in ('working_papers', 'positions', 'documents_to_borrow', 'detail_rows')},
        working_papers=tuple(papers),
        positions=tuple(AuditPosition(**row) for row in positions),
        documents_to_borrow=documents,
        detail_rows=details,
    )


def draft_from_record(record, *, require_positions: bool = True,
                      require_papers: bool = True, catalog=None,
                      allow_duplicates: bool = False) -> AuditDraft:
    """Validate one draft record without accepting substitute types or unknown fields."""
    draft = _record_to_draft(record)
    validate_draft(draft, require_positions=require_positions, require_papers=require_papers,
                   catalog=catalog, allow_duplicates=allow_duplicates)
    return draft


def load_packet_lampirans(packet):
    """Validate and return the optional live Lampirans identity rows."""
    if not isinstance(packet, dict):
        raise AuditDraftError('file')
    rows = packet.get('lampirans', [])
    if not valid_lampiran_deletions(rows):
        raise AuditDraftError('file')
    return tuple({key: row[key] for key in _LAMPIRAN_IDENTITY_KEYS} for row in rows)


def valid_lampiran_deletions(value):
    """Accept only unique, well-formed Lampirans identities for staged deletion."""
    if not isinstance(value, list) or len(value) > _MAX_LAMPIRAN_DELETIONS:
        return False
    seen = set()
    for row in value:
        if not _valid_lampiran_identity(row):
            return False
        key = row['aggregate_id'].lower()
        if key in seen:
            return False
        seen.add(key)
    return True


def _valid_lampiran_identity(row):
    if (not isinstance(row, dict) or frozenset(row) != _LAMPIRAN_IDENTITY_KEYS
            or not isinstance(row.get('aggregate_id'), str)
            or _LAMPIRAN_GUID.fullmatch(row['aggregate_id']) is None
            or not isinstance(row.get('fingerprint'), str)
            or _PACKET_DIGEST.fullmatch(row['fingerprint']) is None):
        return False
    for key in ('document_number', 'filename'):
        text = row.get(key)
        if (not _valid_text(text) or not text.strip() or len(text) > 512
                or any(ord(ch) < 32 for ch in text)):
            return False
    return '/' not in row['filename'] and '\\' not in row['filename']


def load_packet_draft(packet, *, catalog=None) -> AuditDraft:
    """Validate the private live-load packet and return its draft.

    The read side stays tolerant: a live form that already contains duplicate
    rows loads into the editor flagged for repair instead of refusing the
    whole load; posting still refuses until the duplicates are removed.
    """
    if (not isinstance(packet, dict)
            or not {'step', 'draft'} <= frozenset(packet)
            <= {'step', 'draft', 'digest', 'overlay', 'lampirans', 'catalog_digest'}
            or packet.get('step') != 'loaded'):
        raise AuditDraftError('file')
    load_packet_lampirans(packet)
    digest = packet.get('digest')
    overlay = packet.get('overlay')
    # The stale-write guard fields travel together; the editor refuses to post
    # without them, so a malformed pair is refused here instead of staged.
    if (digest is None) != (overlay is None):
        raise AuditDraftError('file')
    catalog_digest_value = packet.get('catalog_digest')
    if (catalog_digest_value is not None
            and (not isinstance(catalog_digest_value, str)
                 or _PACKET_DIGEST.fullmatch(catalog_digest_value) is None)):
        raise AuditDraftError('file')
    if digest is not None and (
            not isinstance(digest, str) or _PACKET_DIGEST.fullmatch(digest) is None
            or not isinstance(overlay, dict) or catalog_digest_value is None):
        raise AuditDraftError('file')
    return draft_from_record(packet['draft'], require_positions=False, require_papers=False,
                             catalog=catalog, allow_duplicates=True)


def catalog_digest(entries) -> str:
    """Return the stable digest of one caption catalog for draft provenance."""
    canonical = json.dumps(
        {section: sorted(values.items()) for section, values in sorted(entries.items())},
        ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode('utf-8')
    return hashlib.sha256(canonical).hexdigest()


def _code_for(value, values):
    if value in values.values():
        return next(code for code, caption in values.items() if caption == value)
    if value in values:
        return value
    return None


def _pair_for(value, values):
    """Store one catalog-bound value as a {code, caption} pair; code may be None."""
    return {'code': _code_for(value, values), 'caption': value}


def _required_pair(value, values, error):
    code = _code_for(value, values)
    if code is None:
        raise AuditDraftError(error)
    return {'code': code, 'caption': values[code]}


def _technique_pairs(value, values):
    if value == '':
        return []
    pairs = []
    for token in re.split(r'[;\n]+', value):
        token = token.strip()
        if token:
            pairs.append(_pair_for(token, values))
    return pairs


def _v2_position(position, papers, returns, methods, techniques):
    return {
        'working_paper': _required_pair(position.working_paper, papers, 'papers'),
        # The draft may hold the caption or the canonical code; validation has
        # already resolved it, so the stored pair always carries the code plus
        # its catalog caption.
        'return_type': _required_pair(position.return_type, returns, 'position'),
        'position': position.position,
        'objective': position.objective,
        'method': _pair_for(position.method, methods),
        'technique': _technique_pairs(position.technique, techniques),
        'procedure': position.procedure,
        'assignee': position.assignee,
    }


def _required_technique_pairs(value, values):
    """Strict detail-technique serialization: every token must own a code.

    Unlike position techniques, a caption-only fallback would let a saved
    detail row silently remap after catalog drift, so an unknown token
    refuses the save instead of storing an unbound caption.
    """
    pairs = []
    for token in re.split(r'[;\n]+', value):
        token = token.strip()
        if not token:
            continue
        code = _code_for(token, values)
        if code is None:
            raise AuditDraftError('detail')
        caption = values[code]
        # A separator-bearing caption would make the stored semicolon text
        # ambiguous against a multi-technique row, so it never enters custody.
        if ';' in caption:
            raise AuditDraftError('detail')
        pairs.append({'code': code, 'caption': caption})
    return pairs


def _v2_detail(detail, techniques):
    return {
        'purpose': detail.purpose,
        'technique': _required_technique_pairs(detail.technique, techniques),
        'procedure': detail.procedure,
    }


def _v2_record(draft, entries):
    """Convert one validated draft into the schema version 2 code-based record."""
    draft = normalize_draft_methods(draft, entries)
    versions = _catalog_values(entries, 'document_versions', 'version')
    papers = _catalog_values(entries, 'working_papers', 'papers')
    returns = _catalog_values(entries, 'return_sheet_types', 'position')
    methods = _catalog_values(entries, 'methods', 'position')
    techniques = _catalog_values(entries, 'techniques', 'position')
    purposes = _catalog_labels(entries, 'audit_purposes')
    return {
        'schema_version': _SCHEMA_VERSION,
        'catalog_digest': catalog_digest(entries),
        'case_url': draft.case_url,
        'document_version': _required_pair(draft.document_version, versions, 'version'),
        'purpose': _pair_for(draft.purpose, purposes),
        'period_start': draft.period_start,
        'period_end': draft.period_end,
        'working_papers': [
            _required_pair(paper, papers, 'papers') for paper in draft.working_papers],
        'positions': [
            _v2_position(position, papers, returns, methods, techniques)
            for position in draft.positions],
        'business_process': draft.business_process,
        'documents_to_borrow': [asdict(document) for document in draft.documents_to_borrow],
        'attachments': draft.attachments,
        'detail_rows': [_v2_detail(detail, techniques) for detail in draft.detail_rows],
    }


def _valid_pair(value) -> bool:
    return (isinstance(value, dict) and value.keys() == _PAIR_KEYS
            and (value['code'] is None or isinstance(value['code'], str))
            and _valid_text(value['caption']))


def _caption_for(pair, values):
    """Resolve one stored pair by its authoritative code; None when unknown."""
    code = pair['code']
    if code is None:
        return pair['caption']
    return values.get(code)


def _resolved_caption(pair, values):
    """Resolve one stored pair by its authoritative code, refusing substitutes.

    A stored non-null code that left the active catalog refuses the load
    instead of falling back to the stored caption. A null-code value refuses
    too when its caption now matches a catalog caption or the raw text
    matches a catalog key (an API code string): either match would silently
    promote the value to whichever code currently owns that text or key; the
    operator must re-select the value (or run Sync Data Coretax) explicitly.
    """
    caption = _caption_for(pair, values)
    if caption is None or (pair['code'] is None
                           and (caption in values.values()
                                or pair['caption'] in values)):
        raise AuditDraftError('code')
    return caption


def _v2_position_record(row, papers, returns, methods, techniques):
    if not isinstance(row, dict) or row.keys() != _V2_POSITION_KEYS:
        raise AuditDraftError('file')
    for key in ('position', 'objective', 'procedure', 'assignee'):
        if not _valid_text(row[key]):
            raise AuditDraftError('file')
    if not _valid_pair(row['working_paper']) or row['working_paper']['code'] not in papers:
        raise AuditDraftError('papers')
    if (not _valid_pair(row['return_type'])
            or (row['return_type']['code'] is not None
                and row['return_type']['code'] not in returns)):
        raise AuditDraftError('position')
    if not _valid_pair(row['method']):
        raise AuditDraftError('file')
    if not isinstance(row['technique'], list) or not all(
            _valid_pair(pair) for pair in row['technique']):
        raise AuditDraftError('file')
    tokens = []
    for pair in row['technique']:
        tokens.append(_resolved_caption(pair, techniques))
    return {
        'working_paper': papers[row['working_paper']['code']],
        'return_type': _resolved_caption(row['return_type'], returns),
        'position': row['position'],
        'objective': row['objective'],
        'method': _resolved_caption(row['method'], methods),
        'technique': '; '.join(tokens),
        'procedure': row['procedure'],
        'assignee': row['assignee'],
    }


def _v2_catalog_values(entries):
    """Resolve the six catalog sections one schema version 2 record needs."""
    return (
        _catalog_values(entries, 'document_versions', 'version'),
        _catalog_values(entries, 'working_papers', 'papers'),
        _catalog_values(entries, 'return_sheet_types', 'position'),
        _catalog_values(entries, 'methods', 'position'),
        _catalog_values(entries, 'techniques', 'position'),
        _catalog_labels(entries, 'audit_purposes'),
    )


def _v2_check_scalars(record):
    for key in ('case_url', 'period_start', 'period_end', 'business_process', 'attachments'):
        if not _valid_text(record[key]):
            raise AuditDraftError('file')


def _v2_paper_captions(pairs, papers):
    captions = []
    for pair in pairs:
        if not _valid_pair(pair) or pair['code'] not in papers:
            raise AuditDraftError('papers')
        captions.append(papers[pair['code']])
    return captions


def _v2_detail_record(row, techniques):
    """Resolve one schema version 2 detail row by its stable technique codes.

    Caption-only technique pairs refuse: a stored caption without a code
    could silently remap to whichever code now owns that caption after
    catalog drift, so the operator must re-select the value explicitly.
    """
    if not isinstance(row, dict) or row.keys() != _V2_DETAIL_KEYS:
        raise AuditDraftError('file')
    if not _valid_text(row['purpose']) or not _valid_text(row['procedure']):
        raise AuditDraftError('file')
    if not isinstance(row['technique'], list) or not all(
            _valid_pair(pair) for pair in row['technique']):
        raise AuditDraftError('file')
    tokens = []
    for pair in row['technique']:
        if pair['code'] is None or pair['code'] not in techniques:
            raise AuditDraftError('detail')
        tokens.append(techniques[pair['code']])
    return {'purpose': row['purpose'], 'technique': '; '.join(tokens),
            'procedure': row['procedure']}


def _v2_to_record(record, entries):
    """Resolve one schema version 2 record back to the caption record shape."""
    if not isinstance(record, dict) or record.keys() not in (
            _V2_RECORD_KEYS, _V2_RECORD_KEYS - {'detail_rows'}):
        raise AuditDraftError('file')
    if (not isinstance(record['catalog_digest'], str)
            or not _DIGEST.fullmatch(record['catalog_digest'])):
        raise AuditDraftError('file')
    _v2_check_scalars(record)
    versions, papers, returns, methods, techniques, purposes = _v2_catalog_values(entries)
    if (not _valid_pair(record['document_version'])
            or record['document_version']['code'] not in versions):
        raise AuditDraftError('version')
    if not _valid_pair(record['purpose']):
        raise AuditDraftError('file')
    purpose = _resolved_caption(record['purpose'], purposes)
    if not isinstance(record['working_papers'], list):
        raise AuditDraftError('file')
    if not isinstance(record['positions'], list):
        raise AuditDraftError('file')
    if not isinstance(record['documents_to_borrow'], list):
        raise AuditDraftError('file')
    documents = _documents_from_record(record['documents_to_borrow'])
    # Templates written before the Detail Tujuan editor lack the key; it stays
    # optional on read so existing local templates keep loading.
    if 'detail_rows' in record and not isinstance(record['detail_rows'], list):
        raise AuditDraftError('file')
    details = [_v2_detail_record(row, techniques)
               for row in record.get('detail_rows', [])]
    return {
        'case_url': record['case_url'],
        'document_version': versions[record['document_version']['code']],
        'purpose': purpose,
        'period_start': record['period_start'],
        'period_end': record['period_end'],
        'working_papers': _v2_paper_captions(record['working_papers'], papers),
        'positions': [
            _v2_position_record(row, papers, returns, methods, techniques)
            for row in record['positions']],
        'business_process': record['business_process'],
        'documents_to_borrow': [asdict(document) for document in documents],
        'attachments': record['attachments'],
        'detail_rows': details,
    }


def _record_catalog_mismatch(record, entries):
    if record.get('catalog_digest') != catalog_digest(entries):
        # Codes stay authoritative; the warning only flags caption drift.
        diagnostics.record('audit_program.draft_catalog_mismatch', level='WARNING')


def _load_record(path, catalog):
    version, record = _read_record(path)
    entries = load_bundled_catalog() if catalog is None else catalog
    if version == _SCHEMA_VERSION:
        _record_catalog_mismatch(record, entries)
        record = _v2_to_record(record, entries)
    return record, entries


def _read_record(path):
    try:
        with path.open('rb') as stream:
            payload = stream.read(_MAX_DRAFT_BYTES + 1)
        if len(payload) > _MAX_DRAFT_BYTES:
            raise AuditDraftError('file')
        record = json.loads(
            payload.decode('utf-8'),
            object_pairs_hook=lambda pairs: strict_object_pairs(pairs, lambda: AuditDraftError('file')),
        )
        version = record.get('schema_version') if isinstance(record, dict) else None
        if type(version) is not int or version not in (_V1_SCHEMA_VERSION, _SCHEMA_VERSION):
            raise AuditDraftError('file')
        record.pop('schema_version')
    except (ValueError, RecursionError) as exc:
        raise AuditDraftError('file') from exc
    return version, record


def load_draft(path: Path, *, catalog=None) -> AuditDraft:
    """Read a versioned draft without accepting substitute types or unknown fields.

    Schema version 2 resolves catalog-bound values by their stable code;
    schema version 1 files still load by caption and migrate on the next save.
    """
    record, entries = _load_record(path, catalog)
    return draft_from_record(record, catalog=entries)


def load_template(path: Path, *, catalog=None) -> AuditDraft:
    """Read a versioned JSON template, allowing partial editor values."""
    record, entries = _load_record(path, catalog)
    draft = _record_to_draft(record)
    validate_template(draft, catalog=entries)
    return draft


def _valid_text(value) -> bool:
    return isinstance(value, str) and '\x00' not in value and not re.search(r'[\ud800-\udfff]', value)


def _valid_position_record(record) -> bool:
    return (isinstance(record, dict) and record.keys() == AuditPosition.__dataclass_fields__.keys()
            and all(_valid_text(value) for value in record.values()))


def _write_record(path: Path, record: dict, *, limit=_MAX_DRAFT_BYTES) -> None:
    payload = (json.dumps(record, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    if len(payload) > limit:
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
    entries = load_bundled_catalog() if catalog is None else catalog
    _write_record(path, _v2_record(draft, entries))


def save_template(path: Path, draft: AuditDraft, *, catalog=None) -> None:
    """Write the edited editor values as a reusable JSON template."""
    validate_template(draft, catalog=catalog)
    entries = load_bundled_catalog() if catalog is None else catalog
    _write_record(path, _v2_record(draft, entries))


def _local_scope(npwp, year, case_number):
    year = str(year)
    if (not isinstance(npwp, str) or re.fullmatch(r'[0-9]{16}', npwp) is None
            or re.fullmatch(r'[0-9]{4}', year) is None
            or not _valid_text(case_number) or not case_number.strip()
            or len(case_number) > 256):
        raise AuditDraftError('scope')
    return {'npwp': npwp, 'year': year, 'case_number': case_number}


def local_draft_path(workspace, *, npwp, year, case_number) -> Path:
    """Return the deterministic per-case local draft path."""
    scope = _local_scope(npwp, year, case_number)
    digest = hashlib.sha256(json.dumps(
        [scope['npwp'], scope['year'], scope['case_number']],
        ensure_ascii=False, separators=(',', ':')).encode('utf-8')).hexdigest()[:16]
    safe = re.sub(r'[^A-Za-z0-9._-]+', '_', case_number).strip('._-')[:40] or 'case'
    name = f"{scope['npwp']}-{scope['year']}-{safe}-{digest}.json"
    return Path(workspace) / _LOCAL_DRAFT_DIR / name


def save_local_draft(path: Path, draft: AuditDraft, *, npwp, year, case_number,
                     baseline=None, catalog=None) -> None:
    """Write one scope-bound recovery draft atomically without a file dialog."""
    scope = _local_scope(npwp, year, case_number)
    validate_draft(draft, catalog=catalog)
    entries = load_bundled_catalog() if catalog is None else catalog
    baseline_record = None
    if baseline is not None:
        validate_draft(baseline, require_positions=False, require_papers=False,
                       catalog=entries, allow_duplicates=True)
        baseline_record = _v2_record(baseline, entries)
    document = {
        'format': _LOCAL_DRAFT_FORMAT,
        'version': _LOCAL_DRAFT_VERSION,
        'scope': scope,
        'draft': _v2_record(draft, entries),
        'baseline': baseline_record,
    }
    path = Path(path)
    markers = _local_obsolete_markers(path)
    _validate_save_markers(markers)
    path.parent.mkdir(parents=True, exist_ok=True)
    _write_record(path, document, limit=_LOCAL_DRAFT_MAX_BYTES)
    for marker in markers:
        if marker.exists():
            try:
                marker.unlink()
            except OSError:
                _log_local_draft_cleanup_failed()


def _validate_save_markers(markers) -> None:
    for marker in markers:
        if not marker.exists():
            continue
        marker_value = _local_marker_token(marker)
        if marker_value is _LOCAL_MARKER_ERROR:
            _log_local_draft_cleanup_failed()
            raise AuditDraftError('recovery')
        parsed = _marker_state_generation(marker_value)
        if parsed is None:
            _log_local_draft_cleanup_failed()
            raise AuditDraftError('recovery')
        state, generation = parsed
        if state == 'pending':
            _log_local_draft_cleanup_failed()
            raise AuditDraftError('recovery')
        if generation.startswith('sha256:'):
            _log_local_draft_cleanup_failed()
            raise AuditDraftError('recovery')


def _local_obsolete_markers(path: Path):
    path = Path(path)
    primary = path.with_name(path.name + _LOCAL_OBSOLETE_SUFFIX)
    root = path.parent.parent if path.parent.name == _LOCAL_DRAFT_DIR else path.parent
    fallback = root / ('.' + path.name + _LOCAL_OBSOLETE_SUFFIX)
    return (primary, fallback)


def _local_obsolete_marker(path: Path) -> Path:
    return _local_obsolete_markers(path)[0]


def _log_local_draft_cleanup_failed() -> None:
    diagnostics.record('audit_program.local_draft_cleanup_failed', level='WARNING')


def _local_generation_value(path: Path) -> str:
    try:
        stat = Path(path).stat()
        return f'stat:{stat.st_mtime_ns}:{stat.st_size}'
    except OSError:
        try:
            payload = Path(path).read_bytes()
        except OSError:
            return _LOCAL_OBSOLETE_UNBOUND
        return 'sha256:' + hashlib.sha256(payload).hexdigest()


def _write_local_marker(marker: Path, marker_value: str) -> bool:
    temporary = None
    try:
        marker.parent.mkdir(parents=True, exist_ok=True)
        with NamedTemporaryFile(
                dir=marker.parent, prefix='.audit-program-obsolete-',
                suffix='.tmp', delete=False) as stream:
            temporary = Path(stream.name)
            stream.write((marker_value + '\n').encode('utf-8'))
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, marker)
    except OSError:
        return False
    finally:
        if temporary is not None:
            try:
                os.unlink(temporary)
            except OSError:
                _log_local_draft_cleanup_failed()
    return True


def _mark_local_draft_obsolete(path: Path, markers) -> bool:
    marker_value = 'obsolete:' + _local_generation_value(path)
    written = False
    for marker in markers:
        if _write_local_marker(marker, marker_value):
            written = True
        else:
            _log_local_draft_cleanup_failed()
    if written:
        diagnostics.record('audit_program.local_draft_marked_obsolete', level='WARNING')
    return written


def mark_local_draft_posting(path: Path) -> bool:
    """Persist one generation-bound invalidation marker before a posting dispatch."""
    path = Path(path)
    markers = _local_obsolete_markers(path)
    existing = [marker for marker in markers if marker.exists()]
    if existing:
        for marker in existing:
            marker_value = _local_marker_token(marker)
            if marker_value is _LOCAL_MARKER_ERROR:
                return False
            parsed = _marker_state_generation(marker_value)
            if parsed is None or parsed[0] == 'pending':
                return False
        return True
    if not path.exists():
        return True
    marker_value = 'pending:' + _local_generation_value(path)
    written = False
    for marker in markers:
        if _write_local_marker(marker, marker_value):
            written = True
        else:
            _log_local_draft_cleanup_failed()
    if written:
        diagnostics.record('audit_program.local_draft_marked_obsolete', level='WARNING')
    return written


def clear_local_draft_markers(path: Path) -> None:
    for marker in _local_obsolete_markers(path):
        if marker.exists():
            _unlink_local_marker(marker)


def clear_local_draft_pending_markers(path: Path) -> None:
    for marker in _local_obsolete_markers(path):
        if not marker.exists():
            continue
        marker_value = _local_marker_token(marker)
        if marker_value is _LOCAL_MARKER_ERROR:
            continue
        parsed = _marker_state_generation(marker_value)
        if parsed is not None and parsed[0] == 'pending':
            _unlink_local_marker(marker)


def _local_content_token(payload: bytes) -> str:
    return 'sha256:' + hashlib.sha256(payload).hexdigest()


def _local_stat_token(path: Path):
    try:
        stat = Path(path).stat()
    except OSError:
        return None
    return f'stat:{stat.st_mtime_ns}:{stat.st_size}'


def _marker_state_generation(marker_value):
    if isinstance(marker_value, str):
        for state in ('pending', 'obsolete'):
            prefix = state + ':'
            if marker_value.startswith(prefix):
                generation = marker_value.removeprefix(prefix)
                if (_LOCAL_STAT_GENERATION.fullmatch(generation)
                        or _LOCAL_SHA_GENERATION.fullmatch(generation)):
                    return state, generation
    return None


def _generation_matches_file(generation, path: Path, payload=None) -> bool:
    if payload is not None and generation == _local_content_token(payload):
        return True
    return generation == _local_stat_token(path)


def _local_marker_token(marker: Path):
    if not marker.exists():
        return None
    try:
        return marker.read_text(encoding='utf-8').strip()
    except (OSError, UnicodeError):
        _log_local_draft_cleanup_failed()
        return _LOCAL_MARKER_ERROR


def _unlink_local_marker(marker: Path) -> None:
    try:
        marker.unlink(missing_ok=True)
    except OSError:
        _log_local_draft_cleanup_failed()


def _matching_marker_state(marker_values, path: Path, payload):
    parsed_markers = []
    for value in marker_values:
        if value is None:
            continue
        parsed = _marker_state_generation(value)
        if parsed is None:
            raise AuditDraftError('recovery')
        parsed_markers.append(parsed)
    if any(state == 'pending' for state, _generation in parsed_markers):
        return 'pending'
    records = []
    for state, generation in parsed_markers:
        if state == 'obsolete' and _generation_matches_file(generation, path, payload):
            records.append('obsolete')
    return 'obsolete' if records else None


def _read_local_payload(path: Path, markers):
    marker_values = [_local_marker_token(marker) for marker in markers]
    if any(value is _LOCAL_MARKER_ERROR for value in marker_values):
        raise AuditDraftError('recovery')
    try:
        with path.open('rb') as stream:
            payload = stream.read(_LOCAL_DRAFT_MAX_BYTES + 1)
    except FileNotFoundError:
        for marker, value in zip(markers, marker_values, strict=True):
            if value is not None:
                _unlink_local_marker(marker)
        return None
    state = _matching_marker_state(marker_values, path, payload)
    if state == 'pending':
        raise AuditDraftError('recovery')
    if state == 'obsolete':
        clear_local_draft(path)
        return None
    for marker, value in zip(markers, marker_values, strict=True):
        if value is not None:
            _unlink_local_marker(marker)
    return payload


def clear_local_draft(path: Path) -> None:
    """Remove one recovery draft; if removal fails mark it non-replayable."""
    path = Path(path)
    markers = _local_obsolete_markers(path)
    try:
        path.unlink(missing_ok=True)
    except OSError:
        _log_local_draft_cleanup_failed()
        _mark_local_draft_obsolete(path, markers)
        return
    for marker in markers:
        if marker.exists():
            _unlink_local_marker(marker)


def _embedded_draft_record(record, entries, *, require_positions=True,
                           require_papers=True, allow_duplicates=False):
    if (not isinstance(record, dict)
            or type(record.get('schema_version')) is not int
            or record['schema_version'] != _SCHEMA_VERSION):
        raise AuditDraftError('file')
    record = dict(record)
    record.pop('schema_version')
    _record_catalog_mismatch(record, entries)
    return draft_from_record(
        _v2_to_record(record, entries), require_positions=require_positions,
        require_papers=require_papers, catalog=entries,
        allow_duplicates=allow_duplicates)


def load_local_draft(path: Path, *, npwp, year, case_number, catalog=None):
    """Load one scope-checked recovery draft, returning (draft, baseline)."""
    scope = _local_scope(npwp, year, case_number)
    entries = load_bundled_catalog() if catalog is None else catalog
    path = Path(path)
    payload = _read_local_payload(path, _local_obsolete_markers(path))
    if payload is None:
        return None
    if len(payload) > _LOCAL_DRAFT_MAX_BYTES:
        raise AuditDraftError('size')
    try:
        document = json.loads(
            payload.decode('utf-8'),
            object_pairs_hook=lambda pairs: strict_object_pairs(
                pairs, lambda: AuditDraftError('file')))
    except (ValueError, UnicodeError, RecursionError) as exc:
        raise AuditDraftError('file') from exc
    if (not isinstance(document, dict)
            or set(document) != {'format', 'version', 'scope', 'draft', 'baseline'}
            or document.get('format') != _LOCAL_DRAFT_FORMAT
            or type(document.get('version')) is not int
            or document['version'] != _LOCAL_DRAFT_VERSION):
        raise AuditDraftError('file')
    if document.get('scope') != scope:
        raise AuditDraftError('scope')
    draft = _embedded_draft_record(document['draft'], entries)
    baseline = document['baseline']
    if baseline is not None:
        baseline = _embedded_draft_record(
            baseline, entries, require_positions=False, require_papers=False,
            allow_duplicates=True)
    return draft, baseline
