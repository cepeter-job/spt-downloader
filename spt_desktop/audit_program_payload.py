"""Build one complete Audit Program Simpan payload from a loaded form record.

The local draft never replaces the whole ``Data`` object. The caller first
loads the current record through the reviewed ``generichandler/view`` route;
this module preserves every loaded field and overlays only the reviewed draft
fields: header, periods, working-paper selection, the Normal plan/uraian rows,
and the borrow-document rows. Revision collections, identity, attachments and
other loaded rows stay as returned by Coretax.
"""
import copy
import json
import re
from collections import Counter, defaultdict
from hashlib import sha256

from .audit_program import (
    AuditDocument, AuditDraft, AuditDraftError, AuditPosition, validate_case_url, validate_draft,
)
from .audit_program_api import (
    _BORROW_ROW_KEYS, _REVISION_COLLECTIONS, AuditProgramRefused, DATA_KEYS, FORM_ID,
    VIEW_PAYLOAD_KEYS, validate_loaded_profile, validate_save_payload,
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
_WORKING_PAPER_SUFFIX = {
    'WP_ICT_CI_CB': '1', 'WP_ICT_CI_GTS': '2', 'WP_ICT_CI_MAN': '3',
    'WP_ICT_CI_PFI': '4', 'WP_ICT_CI_PI': '5', 'WP_ICT_CI_SB': '6',
    'WP_ICT_CI_SF': '7', 'WP_ICT_PI': '8', 'WP_ICT_WH': '9',
    'WP_LBT_LB': '10', 'WP_OGT_OG': '11', 'WP_SDT_SD': '12',
    'WP_VAT_STLG': '13', 'WP_VAT_VAT': '14',
}
_WORKING_PAPER_ACCOUNT_PREFIX = {
    'WP_ICT_CI_CB': 'ICT_CI_CB', 'WP_ICT_CI_GTS': 'ICT_CI_GTS',
    'WP_ICT_CI_MAN': 'ICT_CI_MAN', 'WP_ICT_CI_PFI': 'ICT_CI_PFI',
    'WP_ICT_CI_PI': 'ICT_CI_PI', 'WP_ICT_CI_SB': 'ICT_CI_SB',
    'WP_ICT_CI_SF': 'ICT_CI_SF', 'WP_ICT_PI': 'ICT_PI', 'WP_ICT_WH': 'ICT_WH',
    'WP_LBT_LB': 'LBT_LB', 'WP_OGT_OG': 'OGT_OG', 'WP_SDT_SD': 'SDT_SD',
    'WP_VAT_STLG': 'VAT_STLG', 'WP_VAT_VAT': 'VAT_VAT',
}
_PLAN_COLLECTIONS = {
    'WP_ICT_CI_CB': 'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas',
    'WP_ICT_CI_GTS': 'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas',
    'WP_ICT_CI_MAN': 'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas',
    'WP_ICT_CI_PFI': 'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas',
    'WP_ICT_CI_PI': 'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas',
    'WP_ICT_CI_SB': 'IdentifikasiMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas',
    'WP_ICT_CI_SF': 'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas',
    'WP_ICT_PI': 'IdentifikasiMasalahDanPosSptPPhOrangPribadiYangDiperiksas',
    'WP_ICT_WH': 'IdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas',
    'WP_LBT_LB': 'IdentifikasiMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas',
    'WP_OGT_OG': 'IdentifikasiMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas',
    'WP_SDT_SD': 'IdentifikasiMasalahDanPosSptBeaMeteraiYangDiperiksas',
    'WP_VAT_STLG': 'IdentifikasiMasalahDanPosSptPPnBmYangDiperiksas',
    'WP_VAT_VAT': 'IdentifikasiMasalahDanPosSptPpnYangDiperiksas',
}
_URAIAN_COLLECTIONS = {
    'WP_ICT_CI_CB': 'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas',
    'WP_ICT_CI_GTS': 'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas',
    'WP_ICT_CI_MAN': 'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas',
    'WP_ICT_CI_PFI': 'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas',
    'WP_ICT_CI_PI': 'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas',
    'WP_ICT_CI_SB': 'UraianIdentifikasiMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas',
    'WP_ICT_CI_SF': 'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas',
    'WP_ICT_PI': 'UraianIdentifikasiMasalahDanPosSptPPhOrangPribadiYangDiperiksas',
    'WP_ICT_WH': 'UraianIdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas',
    'WP_LBT_LB': 'UraianIdentifikasiMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas',
    'WP_OGT_OG': 'UraianIdentifikasiMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas',
    'WP_SDT_SD': 'UraianIdentifikasiMasalahDanPosSptBeaMeteraiYangDiperiksas',
    'WP_VAT_STLG': 'UraianIdentifikasiMasalahDanPosSptPPnBmYangDiperiksas',
    'WP_VAT_VAT': 'UraianIdentifikasiMasalahDanPosSptPpnYangDiperiksas',
}
_PERIOD = re.compile(r'(?!0000)[0-9]{4}-(?:0[1-9]|1[0-2])')
_PERIOD_CODE = re.compile(r'(0[1-9]|1[0-2])\1([0-9]{4})')
_OVERLAY_KEYS = frozenset({
    'StartTaxablePeriod', 'EndTaxablePeriod',
    'WorkingPaperTypeSelectionNormals', 'WorkingPaperTypeSelection001s',
    'NamaBukuCatatanDanDokumenYangDipinjams',
    *_PLAN_COLLECTIONS.values(), *_URAIAN_COLLECTIONS.values(),
})
_BORROW_COLLECTION = 'NamaBukuCatatanDanDokumenYangDipinjams'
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


def _return_code(value, catalog=None):
    _, return_types, _, _ = _maps(catalog)
    if value in return_types:
        return return_types[value]
    if value in return_types.values():
        return value
    raise AuditProgramRefused('mapping')


def _position_code(value, working_paper):
    if not _text(value) or value != value.strip():
        raise AuditProgramRefused('position')
    prefix = _WORKING_PAPER_ACCOUNT_PREFIX[working_paper]
    if re.fullmatch(r'EWS_' + prefix + r'_TOT[0-9]{2}_ACC[0-9]{2}', value) is None:
        raise AuditProgramRefused('position')
    return value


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
    raise AuditProgramRefused('mapping')


def _technique_codes(value, catalog=None):
    if value == '':
        return []
    _, _, _, techniques = _maps(catalog)
    tokens = [token.strip() for token in re.split(r'[;\n]+', value) if token.strip()]
    codes = []
    for token in tokens:
        if token in techniques:
            code = techniques[token]
        elif token in techniques.values():
            code = token
        else:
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
    return_code = _return_code(position.return_type, catalog)
    position_code = _position_code(position.position, working_paper)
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


def _document_records(documents):
    records = []
    for item in documents:
        if (not isinstance(item, AuditDocument) or not _text(item.document)
                or not item.document.strip() or not _text(item.remark)):
            raise AuditProgramRefused('row')
        records.append({'DocumentRequiredBasedOnAuditProgram': item.document,
                        'Remark': _optional_text(item.remark)})
    return records


def build_save_payload(view_payload, workflow_step_id, component_id, draft, catalog=None):
    """Overlay only reviewed draft fields onto one complete loaded record."""
    _validate_view_payload(view_payload)
    validate_loaded_profile(view_payload['Data'])
    _validate_draft_binding(view_payload, draft, catalog)
    papers = _draft_papers(draft, catalog)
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
        draft.documents_to_borrow)
    for position in draft.positions:
        _apply_position(data, position, papers, catalog)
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
    for code in value:
        if code in labels:
            label = labels[code]
        elif code in techniques.values():
            label = code
        else:
            raise AuditProgramRefused('mapping')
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
        position = _position_code(row[f'TaxReturnsAccounts{suffix}A'], code)
        pending.append((return_type, position, row))
    positions = []
    for row in plan_rows:
        row = _require_row(row, plan_keys)
        return_type = _decode_return_type(row[f'ReturnSheetType{suffix}Normal'], catalog)
        position = _position_code(row[f'TaxReturnsAccounts{suffix}Normal'], code)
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


def draft_from_view_payload(view_payload, case_url, catalog=None):
    """Map one loaded Normal/COMPLIANCE form record back to an editable draft."""
    _validate_view_payload(view_payload)
    validate_loaded_profile(view_payload['Data'])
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
    )
    validate_draft(draft, require_positions=False, require_papers=False, catalog=catalog)
    return draft
