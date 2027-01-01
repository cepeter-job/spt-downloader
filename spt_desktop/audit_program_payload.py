"""Build one complete Audit Program Simpan payload from a loaded form record.

The local draft never replaces the whole ``Data`` object. The caller first
loads the current record through the reviewed ``generichandler/view`` route;
this module preserves every loaded field and overlays only the reviewed draft
fields: header, periods, working-paper selection, the Normal plan/uraian rows,
the borrow-document rows, and the Detail Tujuan rows. Revision collections,
identity, other attached rows and the remaining loaded Lampirans stay as
returned by Coretax; only Lampirans rows staged for deletion by exact live
identity are removed.
"""
import copy
import json
import re
from collections import Counter, defaultdict
from hashlib import sha256

from .audit_program import (
    AuditDetail, AuditDocument, AuditDraft, AuditDraftError, AuditPosition,
    resolve_borrow_document, valid_lampiran_deletions, validate_case_url,
    validate_draft, validate_position_code, validate_return_type,
)
from .audit_program_api import (
    _BORROW_ROW_KEYS, _DETAIL_ROW_KEYS, _REVISION_COLLECTIONS, _record_data_drift,
    AuditProgramRefused, DATA_KEYS, FORM_ID, VIEW_PAYLOAD_KEYS, WORKING_PAPER_SPECS,
    validate_loaded_profile, validate_save_payload,
)
from .audit_program_catalog import load_bundled_catalog


def _bundled_maps():
    entries = load_bundled_catalog()
    return (
        {caption: code for code, caption in entries['working_papers'].items()},
        {caption: code for code, caption in entries['return_sheet_types'].items()},
        {caption: code for code, caption in entries['methods'].items()},
        {caption: code for code, caption in entries['techniques'].items()},
    )


_WORKING_PAPER_CODES, _RETURN_TYPE_CODES, _METHOD_CODES, _TECHNIQUE_CODES = _bundled_maps()
# All four working-paper tables are derived from the one frozen
# WORKING_PAPER_SPECS registry in audit_program_api; the names stay module
# aliases because tests and helpers import them from this module.
_WORKING_PAPER_SUFFIX = {spec.code: spec.suffix for spec in WORKING_PAPER_SPECS}
_PLAN_COLLECTIONS = {spec.code: spec.plan_collection for spec in WORKING_PAPER_SPECS}
_URAIAN_COLLECTIONS = {spec.code: spec.uraian_collection for spec in WORKING_PAPER_SPECS}
_PERIOD = re.compile(r'(?!0000)[0-9]{4}-(?:0[1-9]|1[0-2])')
_PERIOD_CODE = re.compile(r'(0[1-9]|1[0-2])\1([0-9]{4})')
_OVERLAY_KEYS = frozenset({
    'StartTaxablePeriod', 'EndTaxablePeriod',
    'WorkingPaperTypeSelectionNormals', 'WorkingPaperTypeSelection001s',
    'NamaBukuCatatanDanDokumenYangDipinjams',
    'DetailTujuanTeknikDanProsedurPemeriksaans',
    *_PLAN_COLLECTIONS.values(), *_URAIAN_COLLECTIONS.values(),
})
_BORROW_COLLECTION = 'NamaBukuCatatanDanDokumenYangDipinjams'
_DETAIL_COLLECTION = 'DetailTujuanTeknikDanProsedurPemeriksaans'
_OVERLAY_SCALARS = frozenset({'StartTaxablePeriod', 'EndTaxablePeriod'})
# The stale-write digest covers every Data field the Simpan payload
# overwrites: the period scalars, the working-paper selection collections,
# and the plan, uraian, and borrow collections the overlay empties and
# rebuilds, plus the revision collections and the preserved identity fields.
# Preserved non-identity fields stay outside the scope because the overlay
# never replaces them.
_DIGEST_KEYS = _OVERLAY_KEYS | _REVISION_COLLECTIONS | {'Taxpayer', 'Tin'}
_GUID = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
def _text(value):
    return isinstance(value, str) and '\x00' not in value and not re.search(r'[\ud800-\udfff]', value)


def _section(entries, name):
    values = entries.get(name) if isinstance(entries, dict) else None
    if not isinstance(values, dict) or not values:
        raise AuditProgramRefused('mapping')
    return values


def _maps(catalog):
    if catalog is None:
        return (_WORKING_PAPER_CODES, _RETURN_TYPE_CODES, _METHOD_CODES, _TECHNIQUE_CODES)
    return (
        {caption: code for code, caption in _section(catalog, 'working_papers').items()},
        {caption: code for code, caption in _section(catalog, 'return_sheet_types').items()},
        {caption: code for code, caption in _section(catalog, 'methods').items()},
        {caption: code for code, caption in _section(catalog, 'techniques').items()},
    )


def _working_paper_code(value, catalog=None):
    codes, _, _, _ = _maps(catalog)
    code = codes.get(value, value)
    if code in _WORKING_PAPER_SUFFIX:
        return code
    raise AuditProgramRefused('mapping')


def _return_code(value, working_paper, catalog=None):
    try:
        return validate_return_type(value, working_paper, catalog)
    except AuditDraftError as error:
        raise AuditProgramRefused('mapping') from error


def _position_code(value, working_paper, catalog=None):
    try:
        return validate_position_code(value, working_paper, catalog)
    except AuditDraftError as error:
        raise AuditProgramRefused('position') from error


def _period_code(value):
    if not isinstance(value, str) or _PERIOD.fullmatch(value) is None:
        raise AuditProgramRefused('period')
    month, year = value[5:7], value[:4]
    return f'{month}{month}{year}'


def _optional_text(value):
    if value == '':
        return None
    if not _text(value):
        raise AuditProgramRefused('text')
    return value


def _method_code(value, catalog=None):
    if value == '':
        return None
    _, _, methods, _ = _maps(catalog)
    if value in methods:
        return methods[value]
    if value in methods.values():
        return value
    # The bundled catalog keeps the reviewed ``Langsung`` caption for the
    # stable AUDIT_METHODS_01 code while a synced catalog may rename it to
    # ``Secara langsung``. Resolve that reviewed alias by code; unknown text
    # still refuses below.
    code = _METHOD_CODES.get(value)
    if code is not None and code in methods.values():
        return code
    raise AuditProgramRefused('mapping')


def _technique_codes(value, catalog=None):
    if value == '':
        return []
    _, _, _, techniques = _maps(catalog)
    tokens = [token.strip() for token in re.split(r'[;\n]+', value) if token.strip()]
    codes = []
    captions = {code_key: caption for caption, code_key in techniques.items()}
    for token in tokens:
        if token in techniques:
            code = techniques[token]
        elif token in techniques.values():
            code = token
        else:
            raise AuditProgramRefused('mapping')
        # A separator-bearing caption can never appear as one token, and a
        # code whose caption carries the separator is refused for the same
        # ambiguity against multi-technique rows. _maps maps caption to code,
        # so the caption lookup needs the explicit reverse map.
        if ';' in captions.get(code, ''):
            raise AuditProgramRefused('mapping')
        if code not in codes:
            codes.append(code)
    return codes


def _validate_view_payload(view_payload):
    if (not isinstance(view_payload, dict)
            or frozenset(view_payload) != VIEW_PAYLOAD_KEYS
            or not isinstance(view_payload.get('CaseAggregateIdentifier'), str)
            or _GUID.fullmatch(view_payload['CaseAggregateIdentifier']) is None
            or not isinstance(view_payload.get('CaseSubProcessIdentifier'), str)
            or _GUID.fullmatch(view_payload['CaseSubProcessIdentifier']) is None
            or view_payload.get('FormId') != FORM_ID
            or view_payload.get('Portal') is not False
            or type(view_payload.get('Data')) is not dict
            or frozenset(view_payload['Data']) != DATA_KEYS):
        if isinstance(view_payload, dict) and type(view_payload.get('Data')) is dict:
            _record_data_drift(view_payload['Data'])
        raise AuditProgramRefused('view_shape')


def preserved_data_fields(view_payload):
    """Return loaded Data fields unchanged by the Simpan payload overlay."""
    _validate_view_payload(view_payload)
    data = view_payload['Data']
    return {key: copy.deepcopy(data[key]) for key in DATA_KEYS if key not in _OVERLAY_KEYS}


def _canonical_json(value):
    return json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(',', ':'))


def overlay_digest(view_payload):
    """Return the canonical sha256 digest of one loaded record's stale-write scope."""
    _validate_view_payload(view_payload)
    data = view_payload['Data']
    covered = {key: data[key] for key in _DIGEST_KEYS}
    return sha256(_canonical_json(covered).encode('ascii')).hexdigest()


def overlay_snapshot(view_payload):
    """Return a detached copy of the overlay-relevant Data fields for drift comparison."""
    _validate_view_payload(view_payload)
    data = view_payload['Data']
    return {key: copy.deepcopy(data[key]) for key in sorted(_OVERLAY_KEYS)}


def _row_identity(collection, row):
    """Return the drift-comparison key of one row; never any raw row value."""
    if type(row) is not dict:
        return _canonical_json(row)
    if collection == _BORROW_COLLECTION:
        fields = ('DocumentRequiredBasedOnAuditProgram',)
    elif collection == _DETAIL_COLLECTION:
        fields = ('ActivityPurpose',)
    else:
        fields = tuple(sorted(
            name for name in row
            if isinstance(name, str)
            and name.startswith(('ReturnSheetType', 'TaxReturnsAccounts'))))
    if not fields:
        return _canonical_json(row)
    return _canonical_json({name: row.get(name) for name in fields})


def _collection_diff(collection, base_rows, fresh_rows):
    base = defaultdict(Counter)
    fresh = defaultdict(Counter)
    for row in base_rows:
        base[_row_identity(collection, row)][_canonical_json(row)] += 1
    for row in fresh_rows:
        fresh[_row_identity(collection, row)][_canonical_json(row)] += 1
    added = removed = changed = 0
    for identity in set(base) | set(fresh):
        base_variants = base.get(identity, Counter())
        fresh_variants = fresh.get(identity, Counter())
        base_count = sum(base_variants.values())
        fresh_count = sum(fresh_variants.values())
        added += max(0, fresh_count - base_count)
        removed += max(0, base_count - fresh_count)
        changed += min(base_count, fresh_count) - sum(
            (base_variants & fresh_variants).values())
    return added, removed, changed


def overlay_diff(baseline, fresh):
    """Compare two overlay snapshots; returns row counts only, never raw values."""
    if (not isinstance(baseline, dict) or not isinstance(fresh, dict)
            or frozenset(baseline) != _OVERLAY_KEYS
            or frozenset(fresh) != _OVERLAY_KEYS):
        raise AuditProgramRefused('overlay')
    added = removed = changed = 0
    for key in sorted(_OVERLAY_KEYS):
        base_value, fresh_value = baseline[key], fresh[key]
        if key in _OVERLAY_SCALARS:
            if base_value != fresh_value:
                changed += 1
            continue
        base_rows = base_value if type(base_value) is list else [base_value]
        fresh_rows = fresh_value if type(fresh_value) is list else [fresh_value]
        key_added, key_removed, key_changed = _collection_diff(key, base_rows, fresh_rows)
        added += key_added
        removed += key_removed
        changed += key_changed
    return {'added': added, 'removed': removed, 'changed': changed}


def detail_row_diff(base_rows, details, catalog=None):
    """Compare loaded Detail Tujuan records with draft rows; counts only."""
    if type(base_rows) is not list:
        raise AuditProgramRefused('row')
    added, removed, changed = _collection_diff(
        _DETAIL_COLLECTION, base_rows, _detail_records(details, catalog))
    return {'added': added, 'removed': removed, 'changed': changed}


def _validate_draft_binding(view_payload, draft, catalog=None):
    try:
        validate_case_url(draft.case_url)
    except AuditDraftError as error:
        raise AuditProgramRefused('case') from error
    if draft.case_url.rsplit('/', 1)[-1].lower() != view_payload['CaseAggregateIdentifier'].lower():
        raise AuditProgramRefused('case_binding')
    entries = load_bundled_catalog() if catalog is None else catalog
    versions = _section(entries, 'document_versions')
    purposes = _section(entries, 'audit_purposes')
    if draft.document_version != versions.get('Normal'):
        raise AuditProgramRefused('profile')
    if draft.purpose != purposes.get('COMPLIANCE'):
        raise AuditProgramRefused('profile')


def _draft_papers(draft, catalog=None):
    papers = [_working_paper_code(paper, catalog) for paper in draft.working_papers]
    if not papers or len(set(papers)) != len(papers):
        raise AuditProgramRefused('papers')
    return papers


def _validate_draft_period(draft):
    if not isinstance(draft.period_start, str) or not isinstance(draft.period_end, str):
        raise AuditProgramRefused('period')
    if not draft.positions or draft.period_start > draft.period_end:
        raise AuditProgramRefused('position' if not draft.positions else 'period')


def _apply_position(data, position, papers, catalog=None):
    working_paper = _working_paper_code(position.working_paper, catalog)
    if working_paper not in papers:
        raise AuditProgramRefused('position')
    suffix = _WORKING_PAPER_SUFFIX[working_paper]
    return_code = _return_code(position.return_type, working_paper, catalog)
    position_code = _position_code(position.position, working_paper, catalog)
    data[_PLAN_COLLECTIONS[working_paper]].append({
        f'ReturnSheetType{suffix}Normal': return_code,
        f'TaxReturnsAccounts{suffix}Normal': position_code,
    })
    data[_URAIAN_COLLECTIONS[working_paper]].append({
        f'ReturnSheetType{suffix}A': return_code,
        f'TaxReturnsAccounts{suffix}A': position_code,
        f'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount{suffix}A':
            _optional_text(position.objective),
        f'AuditMethods{suffix}A': _method_code(position.method, catalog),
        f'AuditTechnique{suffix}As': _technique_codes(position.technique, catalog),
        f'AuditProcedures{suffix}A': _optional_text(position.procedure),
        f'PersonInCharge{suffix}A': _optional_text(position.assignee),
    })


def _document_records(documents, catalog=None):
    records = []
    for item in documents:
        if (not isinstance(item, AuditDocument) or not _text(item.document)
                or not item.document.strip() or not _text(item.remark)):
            raise AuditProgramRefused('row')
        records.append({
            'DocumentRequiredBasedOnAuditProgram':
                resolve_borrow_document(item.document, catalog),
            'Remark': _optional_text(item.remark),
        })
    return records


def _detail_records(details, catalog=None):
    records = []
    for item in details:
        if (not isinstance(item, AuditDetail) or not _text(item.purpose)
                or not item.purpose.strip() or not _text(item.technique)
                or not _text(item.procedure)):
            raise AuditProgramRefused('row')
        records.append({
            'ActivityPurpose': item.purpose,
            'AuditTechniques1s': _technique_codes(item.technique, catalog),
            'AuditProcedures1': _optional_text(item.procedure),
        })
    return records


def lampiran_row_fingerprint(row):
    """Return the canonical sha256 fingerprint of one complete Lampirans row."""
    if type(row) is not dict:
        raise AuditProgramRefused('lampiran')
    try:
        encoded = _canonical_json(row).encode('ascii')
    except (TypeError, ValueError) as error:
        raise AuditProgramRefused('lampiran') from error
    return sha256(encoded).hexdigest()


def _lampiran_drop_indexes(rows, removals):
    """Return indexes of rows matching every identity field and row fingerprint."""
    if not isinstance(removals, (list, tuple)):
        raise AuditProgramRefused('lampiran')
    if not removals:
        return set()
    items = list(removals)
    if not valid_lampiran_deletions(items):
        raise AuditProgramRefused('lampiran')
    if type(rows) is not list:
        raise AuditProgramRefused('collection')
    aggregates = Counter(
        row['SupportingDocumentAggregateIdentifier'].lower()
        for row in rows
        if isinstance(row, dict)
        and isinstance(row.get('SupportingDocumentAggregateIdentifier'), str))
    drop = set()
    for item in items:
        aggregate = item['aggregate_id'].lower()
        if aggregates[aggregate] != 1:
            raise AuditProgramRefused('lampiran')
        matches = [
            index for index, row in enumerate(rows)
            if isinstance(row, dict)
            and row.get('DocumentNumber') == item['document_number']
            and row.get('SupportingDocumentName') == item['filename']
            and isinstance(row.get('SupportingDocumentAggregateIdentifier'), str)
            and row['SupportingDocumentAggregateIdentifier'].lower() == aggregate
            and lampiran_row_fingerprint(row) == item['fingerprint']]
        if len(matches) != 1:
            raise AuditProgramRefused('lampiran')
        drop.add(matches[0])
    return drop


def validate_lampiran_deletion_targets(view_payload, removals):
    """Verify staged deletions against one complete loaded form view."""
    _validate_view_payload(view_payload)
    _lampiran_drop_indexes(view_payload['Data'].get('Lampirans'), removals)


def _remove_lampiran_rows(data, removals):
    """Drop exactly the fingerprinted Lampirans rows staged for deletion."""
    if removals is None:
        return
    drop = _lampiran_drop_indexes(data.get('Lampirans'), removals)
    if drop:
        data['Lampirans'] = [
            row for index, row in enumerate(data['Lampirans']) if index not in drop]


def build_save_payload(view_payload, workflow_step_id, component_id, draft, catalog=None,
                       remove_attachments=()):
    """Overlay only reviewed draft fields onto one complete loaded record."""
    _validate_view_payload(view_payload)
    # The loaded record was already accepted on the inbound side, so a blank
    # form stays a valid overlay base for a new program. The built envelope is
    # validated strictly by validate_save_payload below, so the blank
    # allowance never relaxes the outbound payload.
    validate_loaded_profile(view_payload['Data'], allow_blank=True)
    _validate_draft_binding(view_payload, draft, catalog)
    papers = _draft_papers(draft, catalog)
    # The working-paper selection is display-only: the overlay posts the
    # loaded record's own selection, so a draft that narrowed or widened it
    # is refused before dispatch instead of silently replacing it. A blank
    # inbound record keeps the reviewed new-program allowance above.
    loaded_papers = view_payload['Data'].get('WorkingPaperTypeSelectionNormals')
    if loaded_papers and papers != list(loaded_papers):
        raise AuditProgramRefused('papers')
    _validate_draft_period(draft)
    data = copy.deepcopy(view_payload['Data'])
    data['StartTaxablePeriod'] = _period_code(draft.period_start)
    data['EndTaxablePeriod'] = _period_code(draft.period_end)
    data['WorkingPaperTypeSelectionNormals'] = papers
    data['WorkingPaperTypeSelection001s'] = list(papers)
    for key in _PLAN_COLLECTIONS.values():
        data[key] = []
    for key in _URAIAN_COLLECTIONS.values():
        data[key] = []
    data['NamaBukuCatatanDanDokumenYangDipinjams'] = _document_records(
        draft.documents_to_borrow, catalog)
    data[_DETAIL_COLLECTION] = _detail_records(draft.detail_rows, catalog)
    for position in draft.positions:
        _apply_position(data, position, papers, catalog)
    _remove_lampiran_rows(data, remove_attachments)
    envelope = {
        'CaseAggregateIdentifier': view_payload['CaseAggregateIdentifier'],
        'CaseSubProcessIdentifier': view_payload['CaseSubProcessIdentifier'],
        'FormId': FORM_ID,
        'Data': data,
        'RequestingAction': 'Save',
        'workflowComponentIdentifier': component_id,
        'WorkflowStepIdentifier': workflow_step_id,
        'IsReadOnlyForm': False,
        'RequiresValidationEditableForm': True,
        'RequiresValidationReadOnlyForm': False,
    }
    validate_save_payload(envelope)
    return envelope


def build_attachment_save_payload(view_payload, workflow_step_id, component_id, attachment):
    """Preserve the fresh record and append one verified uploaded Lampirans row."""
    _validate_view_payload(view_payload)
    validate_loaded_profile(view_payload['Data'])
    if type(attachment) is not dict or not attachment:
        raise AuditProgramRefused('row')
    data = copy.deepcopy(view_payload['Data'])
    rows = data.get('Lampirans')
    if type(rows) is not list:
        raise AuditProgramRefused('collection')
    rows.append(copy.deepcopy(attachment))
    envelope = {
        'CaseAggregateIdentifier': view_payload['CaseAggregateIdentifier'],
        'CaseSubProcessIdentifier': view_payload['CaseSubProcessIdentifier'],
        'FormId': FORM_ID,
        'Data': data,
        'RequestingAction': 'Save',
        'workflowComponentIdentifier': component_id,
        'WorkflowStepIdentifier': workflow_step_id,
        'IsReadOnlyForm': False,
        'RequiresValidationEditableForm': True,
        'RequiresValidationReadOnlyForm': False,
    }
    validate_save_payload(envelope)
    return envelope


def _decode_period(value):
    if not isinstance(value, str):
        raise AuditProgramRefused('period')
    match = _PERIOD_CODE.fullmatch(value)
    if match is None:
        raise AuditProgramRefused('period')
    return f'{match[2]}-{match[1]}'


def _decode_return_type(value, catalog=None):
    if not _text(value):
        raise AuditProgramRefused('mapping')
    _, return_types, _, _ = _maps(catalog)
    labels = {code: label for label, code in return_types.items()}
    if value in labels:
        return labels[value]
    if value in return_types.values():
        return value
    raise AuditProgramRefused('mapping')


def _decode_method(value, catalog=None):
    if value is None or value == '':
        return ''
    if not _text(value):
        raise AuditProgramRefused('mapping')
    _, _, methods, _ = _maps(catalog)
    labels = {code: label for label, code in methods.items()}
    if value in labels:
        return labels[value]
    if value in methods.values():
        return value
    raise AuditProgramRefused('mapping')


def _decode_techniques(value, catalog=None):
    if value is None:
        return ''
    if type(value) is not list or not all(_text(item) for item in value):
        raise AuditProgramRefused('row')
    _, _, _, techniques = _maps(catalog)
    labels = {code: label for label, code in techniques.items()}
    result = []
    seen = set()
    for code in value:
        if code in labels:
            label = labels[code]
        elif code in techniques.values():
            label = code
        else:
            raise AuditProgramRefused('mapping')
        # A separator-bearing caption would make the decoded semicolon text
        # ambiguous against a multi-technique row, so the row refuses.
        if ';' in label:
            raise AuditProgramRefused('mapping')
        # A repeated code would lose its multiplicity in the decoded caption
        # text and could never be verified against the posted unique list.
        if code in seen:
            raise AuditProgramRefused('mapping')
        seen.add(code)
        if label not in result:
            result.append(label)
    return '; '.join(result)


def _loaded_optional_text(value):
    if value is None:
        return ''
    if not _text(value):
        raise AuditProgramRefused('text')
    return value


def _require_row(row, keys):
    if type(row) is not dict or frozenset(row) != keys:
        raise AuditProgramRefused('row')
    return row


def _position_from_uraian(label, return_type, position, row, suffix, catalog=None):
    return AuditPosition(
        working_paper=label,
        return_type=return_type,
        position=position,
        objective=_loaded_optional_text(
            row[f'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount{suffix}A']),
        method=_decode_method(row[f'AuditMethods{suffix}A'], catalog),
        technique=_decode_techniques(row[f'AuditTechnique{suffix}As'], catalog),
        procedure=_loaded_optional_text(row[f'AuditProcedures{suffix}A']),
        assignee=_loaded_optional_text(row[f'PersonInCharge{suffix}A']),
    )


def _loaded_positions(data, code, label, catalog=None):
    suffix = _WORKING_PAPER_SUFFIX[code]
    plan_keys = frozenset({
        f'ReturnSheetType{suffix}Normal', f'TaxReturnsAccounts{suffix}Normal',
    })
    uraian_keys = frozenset({
        f'ReturnSheetType{suffix}A', f'TaxReturnsAccounts{suffix}A',
        f'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount{suffix}A', f'AuditMethods{suffix}A',
        f'AuditTechnique{suffix}As', f'AuditProcedures{suffix}A', f'PersonInCharge{suffix}A',
    })
    plan_rows = data[_PLAN_COLLECTIONS[code]]
    uraian_rows = data[_URAIAN_COLLECTIONS[code]]
    if type(plan_rows) is not list or type(uraian_rows) is not list:
        raise AuditProgramRefused('collection')
    pending = []
    for row in uraian_rows:
        row = _require_row(row, uraian_keys)
        return_type = _decode_return_type(row[f'ReturnSheetType{suffix}A'], catalog)
        position = _position_code(row[f'TaxReturnsAccounts{suffix}A'], code, catalog)
        pending.append((return_type, position, row))
    positions = []
    for row in plan_rows:
        row = _require_row(row, plan_keys)
        return_type = _decode_return_type(row[f'ReturnSheetType{suffix}Normal'], catalog)
        position = _position_code(row[f'TaxReturnsAccounts{suffix}Normal'], code, catalog)
        match_index = next((index for index, item in enumerate(pending)
                            if item[0] == return_type and item[1] == position), None)
        if match_index is None:
            positions.append(AuditPosition(label, return_type, position))
            continue
        _, _, uraian = pending.pop(match_index)
        positions.append(_position_from_uraian(label, return_type, position, uraian, suffix, catalog))
    for return_type, position, uraian in pending:
        positions.append(_position_from_uraian(label, return_type, position, uraian, suffix, catalog))
    return positions


def _validate_reviewed_collections(data, codes, catalog=None):
    selected = set(codes)
    for code in _PLAN_COLLECTIONS:
        plan = data[_PLAN_COLLECTIONS[code]]
        uraian = data[_URAIAN_COLLECTIONS[code]]
        if type(plan) is not list or type(uraian) is not list:
            raise AuditProgramRefused('collection')
        if code not in selected and (plan or uraian):
            raise AuditProgramRefused('profile')


def _decode_documents(value):
    if type(value) is not list:
        raise AuditProgramRefused('row')
    documents = []
    for row in value:
        row = _require_row(row, _BORROW_ROW_KEYS)
        document = _loaded_optional_text(row['DocumentRequiredBasedOnAuditProgram'])
        remark = _loaded_optional_text(row['Remark'])
        if not document.strip():
            raise AuditProgramRefused('row')
        documents.append(AuditDocument(document=document, remark=remark))
    return tuple(documents)


def _decode_details(value, catalog=None):
    if type(value) is not list:
        raise AuditProgramRefused('row')
    details = []
    for row in value:
        row = _require_row(row, _DETAIL_ROW_KEYS)
        purpose = _loaded_optional_text(row['ActivityPurpose'])
        procedure = _loaded_optional_text(row['AuditProcedures1'])
        if not purpose.strip():
            raise AuditProgramRefused('row')
        details.append(AuditDetail(
            purpose=purpose,
            technique=_decode_techniques(row['AuditTechniques1s'], catalog),
            procedure=procedure,
        ))
    return tuple(details)


def draft_from_view_payload(view_payload, case_url, catalog=None):
    """Map one loaded Normal/COMPLIANCE form record back to an editable draft."""
    _validate_view_payload(view_payload)
    # Inbound view-to-draft mapping: a blank form maps to an empty draft.
    validate_loaded_profile(view_payload['Data'], allow_blank=True)
    try:
        validate_case_url(case_url)
    except AuditDraftError as error:
        raise AuditProgramRefused('case') from error
    if case_url.rsplit('/', 1)[-1].lower() != view_payload['CaseAggregateIdentifier'].lower():
        raise AuditProgramRefused('case_binding')
    data = view_payload['Data']
    if data['DocumentVersioning'] != 'Normal' or data['AuditPurpose'] != 'COMPLIANCE':
        raise AuditProgramRefused('profile')
    period_start = _decode_period(data['StartTaxablePeriod'])
    period_end = _decode_period(data['EndTaxablePeriod'])
    if period_start > period_end:
        raise AuditProgramRefused('period')
    codes = data['WorkingPaperTypeSelectionNormals']
    _validate_reviewed_collections(data, codes, catalog)
    entries = load_bundled_catalog() if catalog is None else catalog
    versions = _section(entries, 'document_versions')
    purposes = _section(entries, 'audit_purposes')
    if 'Normal' not in versions or 'COMPLIANCE' not in purposes:
        raise AuditProgramRefused('profile')
    working_papers = _maps(catalog)[0]
    labels_by_code = {code: label for label, code in working_papers.items()}
    labels = tuple(labels_by_code[code] for code in codes)
    positions = []
    for code, label in zip(codes, labels, strict=True):
        positions.extend(_loaded_positions(data, code, label, catalog))
    draft = AuditDraft(
        case_url=case_url,
        document_version=versions['Normal'],
        purpose=purposes['COMPLIANCE'],
        period_start=period_start,
        period_end=period_end,
        working_papers=labels,
        positions=tuple(positions),
        documents_to_borrow=_decode_documents(
            data['NamaBukuCatatanDanDokumenYangDipinjams']),
        detail_rows=_decode_details(data[_DETAIL_COLLECTION], catalog),
    )
    # Tolerant read-side mapping: a live form that already contains duplicate
    # rows must load into the editor for repair, so the strict duplicate
    # refusal stays at draft save, template save and posting time.
    validate_draft(draft, require_positions=False, require_papers=False, catalog=catalog,
                   allow_duplicates=True)
    return draft
