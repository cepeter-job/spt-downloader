"""Read and send one reviewed Audit Program Simpan payload through Coretax's form API.

The owned browser binds the exact case-routing page and its form-render iframe.
The reviewed read routes load the current form record and the routing binding.
Only the captured ``POST /casemanagement/api/generichandler/save`` route is a
write. The caller must supply a complete reviewed envelope; this module never
builds a partial ``Data`` object from a local draft.
"""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import base64
import re
import time

from coretax_portal_request import (
    CORETAX_BROWSER_REQUEST as _CALL, CORETAX_MULTIPART_UPLOAD as _UPLOAD_CALL,
    CORETAX_ORIGIN as _ORIGIN,
    CORETAX_SESSION_PREFIX as _SESSION_STORAGE_PREFIX,
)
from . import diagnostics
from .audit_program_catalog import AuditCatalogError, REFERENCE_TYPE_NAMES, parse_reference

SAVE_PATH = '/casemanagement/api/generichandler/save'
VIEW_PATH = '/casemanagement/api/generichandler/view'
ROUTING_VIEW_PATH = '/casemanagement/api/caserouting/view'
UPLOAD_PATH = '/documentmanagement/api/upload/newupload'
REFERENCE_PATH = ('/referencedata/api/currentreferencedata/id-ID/'
                  + ','.join(REFERENCE_TYPE_NAMES))
FORM_ID = 'FC I.02.1_FORM002'
# Captured Audit Program Lampiran upload configuration and fixed document
# fields from the live served form component, response and DOC_01 options.
UPLOAD_TYPE_CODE = 'AUD20053'
UPLOAD_TYPE_TITLE = '[AUD20053] Lampiran Pemberitahuan Pemeriksaan'
UPLOAD_TYPE_CONFIG_ID = '732d2025-b914-408e-893a-6dcd57225201'
UPLOAD_BUSINESS_PROCESS = 'AUDIT'
UPLOAD_CLASSIFICATION = 'STANDARD'
UPLOAD_LANGUAGE = 'id-ID'
UPLOAD_ORIGINALITY = 'Original'
UPLOAD_ACTION = 'AddDocument'
UPLOAD_EMPTY_GUID = '00000000-0000-0000-0000-000000000000'
UPLOAD_MAX_BYTES = 512 * 1024 * 1024
UPLOAD_SUFFIXES = {
    '.pdf': 'application/pdf',
    '.doc': 'application/msword',
    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
}
UPLOAD_ACTION_DISPLAY = 'Add New Document'
UPLOAD_CLASSIFICATION_DISPLAY = 'Biasa'
UPLOAD_ORIGINALITY_OPTIONS = ('Original', 'Copy')
UPLOAD_LANGUAGE_OPTIONS = (('Indonesia', 'id-ID'), ('English', 'en-EN'))
UPLOAD_MONTH_OPTIONS = (
    ('Januari', 'TD.00701'), ('Februari', 'TD.00702'), ('Maret', 'TD.00703'),
    ('April', 'TD.00704'), ('Mei', 'TD.00705'), ('Juni', 'TD.00706'),
    ('Juli', 'TD.00707'), ('Agustus', 'TD.00708'), ('September', 'TD.00709'),
    ('Oktober', 'TD.00710'), ('November', 'TD.00711'), ('Desember', 'TD.00712'),
)
UPLOAD_FIELDS_KEYS = frozenset({
    'document_no', 'document_date', 'receipt_date', 'subject', 'sender',
    'originality', 'description', 'notes', 'tag', 'language', 'tax_year',
    'tax_month',
})
_UPLOAD_ISO_DATE = re.compile(r'[0-9]{4}-[0-9]{2}-[0-9]{2}')
_CALL_MS = 30000
_MAX_RESPONSE_CHARS = 16 * 1024 * 1024
_GUID = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
_CODE = re.compile(r'[A-Za-z0-9_]{1,120}')
_PERIOD = re.compile(r'(0[1-9]|1[0-2])\1[0-9]{4}')

ENVELOPE_KEYS = frozenset({
    'CaseAggregateIdentifier', 'CaseSubProcessIdentifier', 'FormId', 'Data',
    'RequestingAction', 'workflowComponentIdentifier', 'WorkflowStepIdentifier',
    'IsReadOnlyForm', 'RequiresValidationEditableForm', 'RequiresValidationReadOnlyForm',
})
VIEW_PAYLOAD_KEYS = frozenset({
    'CaseAggregateIdentifier', 'CaseSubProcessIdentifier', 'FormId', 'Data', 'Portal',
})

DATA_KEYS = frozenset({
    'DocumentVersioning', 'AuditPurpose', 'Taxpayer', 'Tin', 'StartTaxablePeriod',
    'EndTaxablePeriod', 'DetailTujuanTeknikDanProsedurPemeriksaans',
    'WorkingPaperTypeSelectionNormals',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas',
    'IdentifikasiMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas',
    'IdentifikasiMasalahDanPosSptPPhOrangPribadiYangDiperiksas',
    'IdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas',
    'IdentifikasiMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas',
    'IdentifikasiMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas',
    'IdentifikasiMasalahDanPosSptBeaMeteraiYangDiperiksas',
    'IdentifikasiMasalahDanPosSptPPnBmYangDiperiksas',
    'IdentifikasiMasalahDanPosSptPpnYangDiperiksas',
    'IdentifikasiMasalahDanPosYangDiperiksas',
    'WorkingPaperTypeSelectionReviseds',
    'IdentifikasiPerubahanMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptPPhOrangPribadiYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptBeaMeteraiYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptPPnBmYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosSptPpnYangDiperiksas',
    'IdentifikasiPerubahanMasalahDanPosYangDiperiksas',
    'WorkingPaperTypeSelection001s',
    'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas',
    'UraianIdentifikasiMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPPhOrangPribadiYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptBeaMeteraiYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPPnBmYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPpnYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosYangDiperiksas',
    'NamaBukuCatatanDanDokumenYangDipinjams', 'Lampirans',
})

@dataclass(frozen=True)
class WorkingPaperSpec:
    """One reviewed working-paper row family shared by the API and payload builder.

    ``suffix`` is the Coretax form row-number suffix, ``account_prefix`` the
    ``EWS_<prefix>_TOTnn_ACCnn`` position prefix, and the two collection names
    are the exact ``Data`` keys of the plan and uraian tables for this working
    paper. ``allowed_return_types`` stays ``None`` until Coretax evidence
    captures a per-working-paper return-type restriction; ``None`` keeps every
    reviewed return type allowed.
    """

    code: str
    suffix: str
    account_prefix: str
    plan_collection: str
    uraian_collection: str
    allowed_return_types: frozenset | None = None


# One frozen registry in captured suffix order; every working-paper table in
# this module and in audit_program_payload is derived from it.
WORKING_PAPER_SPECS = (
    WorkingPaperSpec(
        'WP_ICT_CI_CB', '1', 'ICT_CI_CB',
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_CI_GTS', '2', 'ICT_CI_GTS',
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_CI_MAN', '3', 'ICT_CI_MAN',
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_CI_PFI', '4', 'ICT_CI_PFI',
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_CI_PI', '5', 'ICT_CI_PI',
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_CI_SB', '6', 'ICT_CI_SB',
        'IdentifikasiMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas',
        'UraianIdentifikasiMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_CI_SF', '7', 'ICT_CI_SF',
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_PI', '8', 'ICT_PI',
        'IdentifikasiMasalahDanPosSptPPhOrangPribadiYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptPPhOrangPribadiYangDiperiksas'),
    WorkingPaperSpec(
        'WP_ICT_WH', '9', 'ICT_WH',
        'IdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas'),
    WorkingPaperSpec(
        'WP_LBT_LB', '10', 'LBT_LB',
        'IdentifikasiMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas'),
    WorkingPaperSpec(
        'WP_OGT_OG', '11', 'OGT_OG',
        'IdentifikasiMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas'),
    WorkingPaperSpec(
        'WP_SDT_SD', '12', 'SDT_SD',
        'IdentifikasiMasalahDanPosSptBeaMeteraiYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptBeaMeteraiYangDiperiksas'),
    WorkingPaperSpec(
        'WP_VAT_STLG', '13', 'VAT_STLG',
        'IdentifikasiMasalahDanPosSptPPnBmYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptPPnBmYangDiperiksas'),
    WorkingPaperSpec(
        'WP_VAT_VAT', '14', 'VAT_VAT',
        'IdentifikasiMasalahDanPosSptPpnYangDiperiksas',
        'UraianIdentifikasiMasalahDanPosSptPpnYangDiperiksas'),
)

KNOWN_WORKING_PAPER_CODES = frozenset(spec.code for spec in WORKING_PAPER_SPECS)
_REVISION_COLLECTIONS = frozenset(
    key for key in DATA_KEYS if 'Perubahan' in key
) | frozenset({'WorkingPaperTypeSelectionReviseds'})

# Reviewed Normal row shapes from the live form component. Revision and
# other collections keep the generic scalar guard below. Both suffix tables
# are derived from WORKING_PAPER_SPECS and must stay equal to the captured
# collection-to-suffix mapping.
_PLAN_ROW_SUFFIXES = {spec.plan_collection: spec.suffix for spec in WORKING_PAPER_SPECS}
_URAIAN_ROW_SUFFIXES = {spec.uraian_collection: spec.suffix for spec in WORKING_PAPER_SPECS}
_PLAN_ROW_KEYS = {
    key: frozenset({f'ReturnSheetType{suffix}Normal', f'TaxReturnsAccounts{suffix}Normal'})
    for key, suffix in _PLAN_ROW_SUFFIXES.items()
}
_URAIAN_ROW_KEYS = {
    key: frozenset({
        f'ReturnSheetType{suffix}A', f'TaxReturnsAccounts{suffix}A',
        f'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount{suffix}A', f'AuditMethods{suffix}A',
        f'AuditTechnique{suffix}As', f'AuditProcedures{suffix}A', f'PersonInCharge{suffix}A',
    })
    for key, suffix in _URAIAN_ROW_SUFFIXES.items()
}
_OTHER_PLAN_ROW_KEYS = {
    'IdentifikasiMasalahDanPosYangDiperiksas':
        frozenset({'AccountTypeNormalOther', 'AccountRemarksNormalOther'}),
}
_OTHER_URAIAN_ROW_KEYS = {
    'UraianIdentifikasiMasalahDanPosYangDiperiksas':
        frozenset({
            'AccountTypeOther', 'AccountRemarksOther',
            'PurposeToAuditAccountOther', 'AuditMethodsOther',
            'AuditTechniqueOthers', 'AuditProceduresOther', 'PersonInChargeOther',
        }),
}
_DETAIL_ROW_KEYS = frozenset({'ActivityPurpose', 'AuditTechniques1s', 'AuditProcedures1'})
_BORROW_ROW_KEYS = frozenset({'DocumentRequiredBasedOnAuditProgram', 'Remark'})
_ATTACHMENT_ROW_KEYS = frozenset({'DocumentNumber', 'SupportingDocumentName'})
_ATTACHMENT_ROW_ALLOWED_KEYS = _ATTACHMENT_ROW_KEYS | frozenset({
    'SupportingDocument', 'SupportingDocumentAggregateIdentifier',
})
_UPLOAD_RENAME_DOCUMENT_NUMBER = re.compile(r'DN[0-9]+')
_EXTRA_ROW_KEYS = {
    'DetailTujuanTeknikDanProsedurPemeriksaans': _DETAIL_ROW_KEYS,
    'NamaBukuCatatanDanDokumenYangDipinjams': _BORROW_ROW_KEYS,
    'Lampirans': _ATTACHMENT_ROW_KEYS,
}
_PROFILE_KEYS = frozenset({
    'DocumentVersioning', 'AuditPurpose', 'Taxpayer', 'Tin',
    'StartTaxablePeriod', 'EndTaxablePeriod',
    'WorkingPaperTypeSelectionNormals', 'WorkingPaperTypeSelection001s',
})


class AuditProgramRefused(ValueError):
    """A fixed refusal reason for an unsupported or unsafe Simpan request."""

    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason


class AuditProgramWriteNotSent(AuditProgramRefused):
    """The bound page refused before the single write was dispatched."""


def _is_text(value):
    return isinstance(value, str) and '\x00' not in value and not re.search(r'[\ud800-\udfff]', value)


def _is_code(value):
    return isinstance(value, str) and _CODE.fullmatch(value) is not None


def _record_data_drift(data):
    """Record added/removed ``Data`` key names (never values) for maintainers."""
    keys = frozenset(data) if type(data) is dict else frozenset()
    added = sorted(keys - DATA_KEYS)
    removed = sorted(DATA_KEYS - keys)
    if added or removed:
        diagnostics.record('audit_program.data_shape_drift', level='WARNING',
                           audit_program_data_added_keys=','.join(added),
                           audit_program_data_removed_keys=','.join(removed))


def _same_guid(value, expected):
    return isinstance(value, str) and value.lower() == expected.lower()


def _validate_scalar(key, value):
    if key.startswith('AuditTechnique'):
        if type(value) is list and all(_is_text(item) for item in value):
            return
        raise AuditProgramRefused('row')
    if value is None or _is_text(value):
        return
    raise AuditProgramRefused('row')


def _row_keys(collection):
    if collection in _EXTRA_ROW_KEYS:
        return _EXTRA_ROW_KEYS[collection]
    for table in (_PLAN_ROW_KEYS, _URAIAN_ROW_KEYS, _OTHER_PLAN_ROW_KEYS, _OTHER_URAIAN_ROW_KEYS):
        if collection in table:
            return table[collection]
    return None


def _validate_row_value(key, value):
    if key.startswith('ReturnSheetType') or key.startswith('TaxReturnsAccounts'):
        if not _is_code(value):
            raise AuditProgramRefused('row')
        return
    _validate_scalar(key, value)


def _validate_row(collection, row):
    if type(row) is not dict:
        raise AuditProgramRefused('row')
    expected = _row_keys(collection)
    if expected is not None:
        if collection == 'Lampirans':
            keys = frozenset(row)
            if not expected <= keys or not keys <= _ATTACHMENT_ROW_ALLOWED_KEYS:
                raise AuditProgramRefused('row')
        elif frozenset(row) != expected:
            raise AuditProgramRefused('row')
        for key, value in row.items():
            _validate_row_value(key, value)
        return
    for key, value in row.items():
        if not _is_text(key):
            raise AuditProgramRefused('row')
        _validate_scalar(key, value)


def _validate_collection(name, value):
    if type(value) is not list:
        raise AuditProgramRefused('collection')
    if name in _REVISION_COLLECTIONS and value:
        raise AuditProgramRefused('profile')
    for row in value:
        _validate_row(name, row)


def _validate_envelope(payload):
    if type(payload) is not dict or frozenset(payload) != ENVELOPE_KEYS:
        raise AuditProgramRefused('envelope')
    for key in ('CaseAggregateIdentifier', 'CaseSubProcessIdentifier',
                'workflowComponentIdentifier', 'WorkflowStepIdentifier'):
        if not isinstance(payload[key], str) or _GUID.fullmatch(payload[key]) is None:
            raise AuditProgramRefused('identifier')
    if payload['FormId'] != FORM_ID:
        raise AuditProgramRefused('form')
    if payload['RequestingAction'] != 'Save':
        raise AuditProgramRefused('action')
    if (payload['IsReadOnlyForm'] is not False
            or payload['RequiresValidationEditableForm'] is not True
            or payload['RequiresValidationReadOnlyForm'] is not False):
        raise AuditProgramRefused('flags')


def _valid_selection(data, *, allow_blank=False):
    # An empty selection equal on both lists is a blank Coretax form: a new
    # program starts with nothing selected. The blank allowance is inbound
    # only: it may permit LOADING and EDITING a form that has no rows, never
    # relaxing validation on the way OUT (draft save, template save, payload
    # build, or post), so outbound callers keep the pre-APG-02 minimum of at
    # least one selected working paper. Every other strictness is kept: list
    # types, exact equality with the zeroes list, known codes and uniqueness.
    normals = data.get('WorkingPaperTypeSelectionNormals')
    zeroes = data.get('WorkingPaperTypeSelection001s')
    return (type(normals) is list and type(zeroes) is list and normals == zeroes
            and (bool(normals) or allow_blank)
            and all(_is_code(code) and code in KNOWN_WORKING_PAPER_CODES for code in normals)
            and len(set(normals)) == len(normals))


def validate_loaded_profile(data, *, allow_blank=False):
    """Require the loaded record to be the supported Normal/COMPLIANCE profile.

    ``allow_blank`` accepts the blank-form selection (both lists empty) and is
    reserved for the inbound mapping: the live view load and the view-to-draft
    mapping. Outbound validation (save payload, payload build, posting) never
    passes it, so a save payload must still select at least one working paper.
    """
    if (type(data) is not dict
            or data.get('DocumentVersioning') != 'Normal'
            or data.get('AuditPurpose') != 'COMPLIANCE'
            or not _valid_selection(data, allow_blank=allow_blank)):
        raise AuditProgramRefused('profile')
    for key in _REVISION_COLLECTIONS:
        if data.get(key):
            raise AuditProgramRefused('profile')


def _validate_profile(data):
    validate_loaded_profile(data)
    for key in ('Taxpayer', 'Tin'):
        if not _is_text(data[key]) or not data[key].strip():
            raise AuditProgramRefused('profile')
    for key in ('StartTaxablePeriod', 'EndTaxablePeriod'):
        if not isinstance(data[key], str) or _PERIOD.fullmatch(data[key]) is None:
            raise AuditProgramRefused('profile')
    start = data['StartTaxablePeriod']
    end = data['EndTaxablePeriod']
    if start[4:] + start[:2] > end[4:] + end[:2]:
        raise AuditProgramRefused('profile')


def _validate_data(data):
    if type(data) is not dict or frozenset(data) != DATA_KEYS:
        _record_data_drift(data)
        raise AuditProgramRefused('data')
    _validate_profile(data)
    for key in DATA_KEYS:
        if key in _PROFILE_KEYS:
            continue
        _validate_collection(key, data[key])


def validate_save_payload(payload):
    """Require the complete captured envelope and the reviewed Normal profile."""
    _validate_envelope(payload)
    _validate_data(payload['Data'])


def _request(portal, check_cancel, method, path, body=None, *, write=False):
    request = {
        'origin': _ORIGIN, 'tokenPrefix': _SESSION_STORAGE_PREFIX,
        'method': method, 'path': path, 'body': body,
        'timeoutMs': _CALL_MS, 'maxChars': _MAX_RESPONSE_CHARS, 'profile': True,
    }
    call = portal.evaluate_write if write else portal.evaluate_read
    return call(_CALL, request)


def _post(portal, check_cancel, path, body, *, write=False):
    return _request(portal, check_cancel, 'POST', path, body, write=write)


def _get(portal, check_cancel, path):
    return _request(portal, check_cancel, 'GET', path)


def _response_outcome(result):
    if not isinstance(result, dict):
        return 'malformed', None, None
    if 'error' in result:
        return result['error'], result.get('status'), None
    status = result.get('status')
    document = result.get('json')
    if status != 200:
        return 'http_error', status, document
    if not isinstance(document, dict):
        return 'malformed', status, None
    if document.get('IsSuccessful') is True and document.get('ErrorCode') == 0:
        return 'ok', status, document
    if document.get('IsSuccessful') is False:
        return 'rejected', status, document
    return 'malformed', status, document


def _guard(portal, check_cancel):
    try:
        portal.guard()
    except Exception as error:
        check_cancel()
        raise AuditProgramRefused('binding') from error


def _routing_binding_from_rows(rows, sub_process_id):
    if type(rows) is not list:
        raise AuditProgramRefused('routing_shape')
    matches = [row for row in rows if isinstance(row, dict)
               and _same_guid(row.get('SubProcessIdentifier'), sub_process_id)]
    if len(matches) != 1:
        raise AuditProgramRefused('routing_shape')
    row = matches[0]
    workflow_step_id = row.get('WorkflowStepIdentifier')
    components = row.get('Components')
    if (not isinstance(workflow_step_id, str) or _GUID.fullmatch(workflow_step_id) is None
            or type(components) is not list):
        raise AuditProgramRefused('routing_shape')
    bound = [component for component in components if isinstance(component, dict)
             and component.get('Code') == FORM_ID
             and _same_guid(component.get('WorkflowStepIdentifier'), workflow_step_id)]
    if len(bound) != 1:
        raise AuditProgramRefused('routing_shape')
    component_id = bound[0].get('RecordId')
    if not isinstance(component_id, str) or _GUID.fullmatch(component_id) is None:
        raise AuditProgramRefused('routing_shape')
    return workflow_step_id, component_id


def upload_date():
    """Return the captured default WIB document/receipt date (ISO YYYY-MM-DD)."""
    return (datetime.now(timezone.utc) + timedelta(hours=7)).strftime('%Y-%m-%d')


def _valid_upload_value(value, *, required=False):
    if not isinstance(value, str) or len(value) > 512:
        return False
    if required and not value.strip():
        return False
    return not any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)


def _valid_upload_date(value):
    if not isinstance(value, str) or _UPLOAD_ISO_DATE.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value, '%Y-%m-%d')
    except ValueError:
        return False
    return True


def _valid_upload_required(fields):
    return (_valid_upload_value(fields.get('document_no'), required=True)
            and _valid_upload_date(fields.get('document_date'))
            and _valid_upload_date(fields.get('receipt_date'))
            and _valid_upload_value(fields.get('subject'), required=True)
            and _valid_upload_value(fields.get('sender'), required=True)
            and all(_valid_upload_value(fields.get(key))
                    for key in ('description', 'notes', 'tag')))


def _valid_upload_tax(fields):
    tax_year = fields.get('tax_year')
    if tax_year != '' and (not isinstance(tax_year, str)
                           or re.fullmatch(r'[0-9]{4}', tax_year) is None
                           or not 1980 <= int(tax_year) <= datetime.now().year):
        return False
    return fields.get('tax_month') in {'', *(code for _, code in UPLOAD_MONTH_OPTIONS)}


def valid_upload_fields(fields):
    """Validate every operator-supplied Lampiran field without guessing keys."""
    if not isinstance(fields, dict) or frozenset(fields) != UPLOAD_FIELDS_KEYS:
        return False
    if not all(isinstance(value, str) for value in fields.values()):
        return False
    return (_valid_upload_required(fields)
            and fields['originality'] in UPLOAD_ORIGINALITY_OPTIONS
            and fields['language'] in {code for _, code in UPLOAD_LANGUAGE_OPTIONS}
            and _valid_upload_tax(fields))


def _validated_upload_fields(document_number, date_text, upload_fields):
    if upload_fields is None:
        return _default_upload_fields(document_number, date_text)
    if not valid_upload_fields(upload_fields):
        raise AuditProgramRefused('upload_file')
    return upload_fields


def _default_upload_fields(document_number, date_text=None):
    date_value = date_text if isinstance(date_text, str) else upload_date()
    return {
        'document_no': document_number,
        'document_date': date_value,
        'receipt_date': date_value,
        'subject': UPLOAD_TYPE_TITLE,
        'sender': document_number,
        'originality': UPLOAD_ORIGINALITY,
        'description': document_number,
        'notes': document_number,
        'tag': document_number,
        'language': UPLOAD_LANGUAGE,
        'tax_year': '',
        'tax_month': '',
    }


def attachment_row(document_number, filename, aggregate_id):
    """Build one uploaded Lampirans row from the checked values and response."""
    return {
        'DocumentNumber': document_number,
        'SupportingDocument': filename,
        'SupportingDocumentName': filename,
        'SupportingDocumentAggregateIdentifier': aggregate_id,
    }


def _upload_form_fields(case_id, filename, fields):
    # Exact field order of the served upload-document-form processToDMS, with
    # values pinned by the reviewed live capture and operator form dialog.
    return [
        ['DocumentTypeName', UPLOAD_TYPE_CODE],
        ['DocumentNo', fields['document_no']],
        ['DocumentDate', fields['document_date']],
        ['DocumentSubject', fields['subject']],
        ['DocumentOriginality', fields['originality']],
        ['DocumentDescription', fields['description']],
        ['Recipient', ''],
        ['DocumentTag', fields['tag']],
        ['NotesAndComments', fields['notes']],
        ['Language', fields['language']],
        ['DocumentReceiptDate', fields['receipt_date']],
        ['IsTaxpayerDocument', 'false'],
        ['PicTinNik', ''],
        ['Action', UPLOAD_ACTION],
        ['RelatedDocumentAggregate', UPLOAD_EMPTY_GUID],
        ['DocumentSender', fields['sender']],
        ['Classification', UPLOAD_CLASSIFICATION],
        ['IsPhysicalDocument', 'false'],
        ['PhysicalDocStatus', ''],
        ['UnitCode', ''],
        ['File.DocumentNumber', fields['document_no']],
        ['File.FileName', filename],
        ['File.File', {'file': True}],
        ['File.VersionNumber', ''],
        ['CaseAggregateIdentifier', case_id],
        ['CaseNumber', ''],
        ['TaxType', ''],
        ['TaxYear', fields['tax_year']],
        ['TaxMonth', fields['tax_month']],
        ['DocumentTypeConfigurationAggregateIdentifier', UPLOAD_TYPE_CONFIG_ID],
        ['TaxpayerAggregateIdentifier', ''],
    ]


def _upload_renamed_name(filename, document_number):
    """Return the one admitted server-renamed basename, or None."""
    if (not isinstance(document_number, str)
            or _UPLOAD_RENAME_DOCUMENT_NUMBER.fullmatch(document_number) is None):
        return None
    stem, _, suffix = filename.rpartition('.')
    return f'{stem}_{document_number}.{suffix}'


def upload_row_name_matches(stored_name, filename):
    """Match an existing Lampirans name against the selected original file.

    The live server stores an upload as ``<stem>_<DocumentNumber>.<suffix>``
    with a generated ``DN<digits>`` number (captured ``Temp0.pdf`` became
    ``Temp0_DN20261798526918574448.pdf``). Only the exact original name or that
    captured rename pattern count as the same file.
    """
    if not isinstance(stored_name, str):
        return False
    if stored_name == filename:
        return True
    stem, _, suffix = filename.rpartition('.')
    pattern = (re.escape(stem) + '_' + _UPLOAD_RENAME_DOCUMENT_NUMBER.pattern
               + re.escape('.' + suffix))
    return re.fullmatch(pattern, stored_name) is not None


def _upload_stored_name_valid(filename, document_number, name):
    if (not isinstance(name, str) or not name.strip() or len(name) > 512
            or '/' in name or '\\' in name or '\x00' in name
            or any(ord(ch) < 32 for ch in name)):
        return False
    # The live response renames the stored file (captured `Temp0.pdf` became
    # `Temp0_DN<generated>.pdf`). Admit only the original basename or that
    # exact rename tied to the response DocumentNumber under the same grammar
    # used by upload_row_name_matches.
    return name == filename or name == _upload_renamed_name(filename, document_number)


def _upload_payload_rejection(payload, case_id, filename, *,
                              originality=UPLOAD_ORIGINALITY,
                              language=UPLOAD_LANGUAGE):
    """Return a fixed rejection reason for a malformed upload payload."""
    if type(payload) is not dict:
        return 'payload'
    scalar_fields = (
        ('DocumentTypeCode', UPLOAD_TYPE_CODE, 'document_type'),
        ('BusinessProcess', UPLOAD_BUSINESS_PROCESS, 'business_process'),
        ('DocumentStatus', 'APPROVED', 'document_status'),
        ('DocumentClassification', UPLOAD_CLASSIFICATION, 'document_classification'),
        ('DocumentOriginality', originality, 'document_originality'),
        ('LanguageId', language, 'language'),
        ('Version', 1, 'version'),
    )
    for field, expected, reason in scalar_fields:
        if payload.get(field) != expected:
            return reason
    if not _same_guid(payload.get('DocumentTypeConfigurationAggregateIdentifier'),
                      UPLOAD_TYPE_CONFIG_ID):
        return 'document_type_configuration'
    if not _same_guid(payload.get('CaseAggregateIdentifier'), case_id):
        return 'case_binding'
    aggregate = payload.get('AggregateIdentifier')
    if not isinstance(aggregate, str) or _GUID.fullmatch(aggregate) is None:
        return 'aggregate_identifier'
    # The live response renames the stored file (e.g. `Temp0_DN<generated>.pdf`);
    # accept the original basename or the exact rename tied to DocumentNumber.
    number = payload.get('DocumentNumber')
    if (not isinstance(number, str) or not number.strip() or len(number) > 512
            or any(ord(ch) < 32 or ch in '/\\' for ch in number)):
        return 'document_number'
    if not _upload_stored_name_valid(filename, number, payload.get('FileName')):
        return 'file_name'
    return None


def _upload_payload_valid(payload, case_id, filename, *, originality=UPLOAD_ORIGINALITY,
                          language=UPLOAD_LANGUAGE):
    return _upload_payload_rejection(
        payload, case_id, filename, originality=originality, language=language) is None


def _upload_response_rejection(result, case_id, filename, *,
                               originality=UPLOAD_ORIGINALITY,
                               language=UPLOAD_LANGUAGE):
    """Return a fixed structural reason when an upload response is malformed."""
    if not isinstance(result, dict):
        return 'result'
    if 'error' in result:
        return None
    status = result.get('status')
    document = result.get('json')
    if isinstance(document, dict) and document.get('IsSuccessful') is False:
        return None
    if status != 200:
        return None
    if not isinstance(document, dict):
        return 'response'
    if document.get('IsSuccessful') is not True:
        return 'is_successful'
    if document.get('ErrorCode') != 0:
        return 'error_code'
    if document.get('ErrorType') != 0:
        return 'error_type'
    return _upload_payload_rejection(
        document.get('Payload'), case_id, filename,
        originality=originality, language=language)


def _upload_response_outcome(result, case_id, filename, *,
                             originality=UPLOAD_ORIGINALITY,
                             language=UPLOAD_LANGUAGE):
    if not isinstance(result, dict):
        return 'malformed', None, None
    if 'error' in result:
        return result['error'], result.get('status'), None
    status = result.get('status')
    document = result.get('json')
    if isinstance(document, dict) and document.get('IsSuccessful') is False:
        return 'rejected', status, None
    if status != 200 or not isinstance(document, dict):
        return 'http_error' if status != 200 else 'malformed', status, None
    if (document.get('IsSuccessful') is not True or document.get('ErrorCode') != 0
            or document.get('ErrorType') != 0):
        return 'malformed', status, None
    payload = document.get('Payload')
    if not _upload_payload_valid(
            payload, case_id, filename, originality=originality, language=language):
        return 'malformed', status, None
    return 'ok', status, {
        'AggregateIdentifier': payload['AggregateIdentifier'],
        'FileName': payload['FileName'],
        'DocumentNumber': payload['DocumentNumber'],
    }


class _AuditProgramReads:
    """Reviewed read calls inside the bound, authenticated form iframe."""

    def view(self, main_sub_process_id, workflow_step_id):
        """Load the current form record through the reviewed read endpoint."""
        self._view = None
        for value in (main_sub_process_id, workflow_step_id):
            if not isinstance(value, str) or _GUID.fullmatch(value) is None:
                raise AuditProgramRefused('identifier')
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        body = {
            'CaseAggregateIdentifier': self.case_id,
            'CaseSubProcessIdentifier': main_sub_process_id,
            'MainSubProcessIdentifier': main_sub_process_id,
            'FormId': FORM_ID,
            'RequesterWorkflowStepIdentifier': workflow_step_id,
            'RequesterFormId': FORM_ID,
        }
        started = time.perf_counter()
        try:
            result = _post(self.portal, self.check_cancel, VIEW_PATH, body)
        except Exception as error:
            diagnostics.record('audit_program.api_call', operation='audit_program',
                               audit_program_api_outcome='uncertain',
                               duration_ms=(time.perf_counter() - started) * 1000)
            self.check_cancel()
            raise AuditProgramRefused('view') from error
        outcome, status, document = _response_outcome(result)
        diagnostics.record('audit_program.view_call', operation='audit_program',
                           audit_program_api_outcome=outcome,
                           audit_program_api_status=status if type(status) is int else None,
                           duration_ms=(time.perf_counter() - started) * 1000)
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        if outcome != 'ok' or not isinstance(document, dict):
            raise AuditProgramRefused('view')
        payload = document.get('Payload')
        if (not isinstance(payload, dict)
                or frozenset(payload) != VIEW_PAYLOAD_KEYS
                or not _same_guid(payload.get('CaseAggregateIdentifier'), self.case_id)
                or not _same_guid(payload.get('CaseSubProcessIdentifier'), main_sub_process_id)
                or payload.get('FormId') != FORM_ID
                or payload.get('Portal') is not False
                or type(payload.get('Data')) is not dict
                or frozenset(payload['Data']) != DATA_KEYS):
            if isinstance(payload, dict) and type(payload.get('Data')) is dict:
                _record_data_drift(payload['Data'])
            raise AuditProgramRefused('view_shape')
        # Inbound load: a blank Coretax form is a new program (APG-02). The
        # outbound save path never receives this allowance.
        validate_loaded_profile(payload['Data'], allow_blank=True)
        self._view = {
            'sub_process_id': main_sub_process_id.lower(),
            'workflow_step_id': workflow_step_id.lower(),
            'taxpayer': payload['Data']['Taxpayer'],
            'tin': payload['Data']['Tin'],
            'document_version': payload['Data']['DocumentVersioning'],
            'audit_purpose': payload['Data']['AuditPurpose'],
        }
        return payload

    def routing_binding(self, sub_process_id):
        """Return the component/step binding for one sub-process from routing."""
        self._routing = None
        if not isinstance(sub_process_id, str) or _GUID.fullmatch(sub_process_id) is None:
            raise AuditProgramRefused('identifier')
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        body = {'AggregateIdentifier': self.case_id, 'LanguageId': 'id-ID'}
        started = time.perf_counter()
        try:
            result = _post(self.portal, self.check_cancel, ROUTING_VIEW_PATH, body)
        except Exception as error:
            diagnostics.record('audit_program.api_call', operation='audit_program',
                               audit_program_api_outcome='uncertain',
                               duration_ms=(time.perf_counter() - started) * 1000)
            self.check_cancel()
            raise AuditProgramRefused('routing') from error
        outcome, status, document = _response_outcome(result)
        diagnostics.record('audit_program.routing_call', operation='audit_program',
                           audit_program_api_outcome=outcome,
                           audit_program_api_status=status if type(status) is int else None,
                           duration_ms=(time.perf_counter() - started) * 1000)
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        if outcome != 'ok' or not isinstance(document, dict):
            raise AuditProgramRefused('routing')
        binding = _routing_binding_from_rows(document.get('Payload'), sub_process_id)
        frame_ids = getattr(self.portal, 'frame_ids', None)
        if callable(frame_ids):
            frame_sub, frame_component = frame_ids()
            if (not _same_guid(frame_sub, sub_process_id)
                    or not _same_guid(frame_component, binding[1])):
                raise AuditProgramRefused('frame_binding')
        require_routing = getattr(self.portal, 'require_routing', None)
        if require_routing is not None:
            require_routing(sub_process_id, binding[1])
        self._routing = {
            'sub_process_id': sub_process_id.lower(),
            'workflow_step_id': binding[0].lower(),
            'component_id': binding[1].lower(),
        }
        return binding

    def read_reference(self):
        """Read the reviewed Audit Program reference catalogs without any write."""
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        started = time.perf_counter()
        try:
            result = _get(self.portal, self.check_cancel, REFERENCE_PATH)
        except Exception as error:
            diagnostics.record('audit_program.api_call', operation='audit_program',
                               audit_program_api_outcome='uncertain',
                               duration_ms=(time.perf_counter() - started) * 1000)
            self.check_cancel()
            raise AuditProgramRefused('reference') from error
        outcome, status, document = _response_outcome(result)
        diagnostics.record('audit_program.reference_call', operation='audit_program',
                           audit_program_api_outcome=outcome,
                           audit_program_api_status=status if type(status) is int else None,
                           duration_ms=(time.perf_counter() - started) * 1000)
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        if outcome != 'ok' or not isinstance(document, dict):
            raise AuditProgramRefused('reference')
        try:
            return parse_reference(document.get('Payload'), REFERENCE_TYPE_NAMES)
        except AuditCatalogError as error:
            raise AuditProgramRefused('reference') from error


class AuditProgramApi(_AuditProgramReads):
    """Reviewed reads and one Simpan call inside the bound, authenticated form iframe."""

    def __init__(self, portal, check_cancel, case_id):
        if not isinstance(case_id, str) or _GUID.fullmatch(case_id) is None:
            raise AuditProgramRefused('case')
        portal_case = getattr(portal, 'case_id', None)
        if portal_case is not None and not _same_guid(case_id, portal_case):
            raise AuditProgramRefused('case_binding')
        self.portal = portal
        self.check_cancel = check_cancel
        self.case_id = case_id
        self._routing = None
        self._view = None
        self.dispatch_attempted = False
        self.upload_attempted = False

    def _require_bound_evidence(self, payload):
        if self._routing is None or self._view is None:
            raise AuditProgramRefused('binding')
        routing, view = self._routing, self._view
        expected = (
            (payload['CaseSubProcessIdentifier'], view['sub_process_id'], 'sub_process_binding'),
            (payload['CaseSubProcessIdentifier'], routing['sub_process_id'], 'sub_process_binding'),
            (payload['WorkflowStepIdentifier'], view['workflow_step_id'], 'step_binding'),
            (payload['WorkflowStepIdentifier'], routing['workflow_step_id'], 'step_binding'),
            (payload['workflowComponentIdentifier'], routing['component_id'], 'component_binding'),
        )
        for value, expected_value, reason in expected:
            if not _same_guid(value, expected_value):
                raise AuditProgramRefused(reason)
        data = payload['Data']
        if data['Taxpayer'] != view['taxpayer'] or data['Tin'] != view['tin']:
            raise AuditProgramRefused('view_binding')
        if view['document_version'] != 'Normal' or view['audit_purpose'] != 'COMPLIANCE':
            raise AuditProgramRefused('profile')

    def upload(self, *, file_bytes, filename, document_number, date_text=None,
               upload_fields=None):
        """Send at most one reviewed Lampiran multipart upload inside the bound iframe."""
        if (type(file_bytes) is not bytes or not file_bytes
                or len(file_bytes) > UPLOAD_MAX_BYTES
                or not isinstance(filename, str) or not filename
                or '/' in filename or '\\' in filename or '\x00' in filename):
            raise AuditProgramRefused('upload_file')
        suffix = filename[filename.rfind('.'):].lower() if '.' in filename else ''
        if suffix not in UPLOAD_SUFFIXES:
            raise AuditProgramRefused('upload_type')
        if (not isinstance(document_number, str) or not document_number.strip()
                or len(document_number) > 512 or '\x00' in document_number):
            raise AuditProgramRefused('upload_file')
        upload_fields = _validated_upload_fields(
            document_number, date_text, upload_fields)
        if self._routing is None or self._view is None:
            raise AuditProgramRefused('binding')
        if self.upload_attempted:
            raise AuditProgramRefused('already_dispatched')
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        self.upload_attempted = True
        fields = _upload_form_fields(self.case_id, filename, upload_fields)
        request = {
            'origin': _ORIGIN, 'tokenPrefix': _SESSION_STORAGE_PREFIX,
            'path': UPLOAD_PATH, 'fileName': filename,
            'mimeType': UPLOAD_SUFFIXES[suffix],
            'fileBase64': base64.b64encode(file_bytes).decode('ascii'),
            'fields': fields, 'timeoutMs': 300000, 'maxChars': _MAX_RESPONSE_CHARS,
        }
        started = time.perf_counter()
        try:
            result = self.portal.evaluate_write(_UPLOAD_CALL, request)
        except AuditProgramWriteNotSent:
            self.upload_attempted = False
            raise
        except Exception:
            diagnostics.record('audit_program.api_call', operation='audit_program',
                               audit_program_api_outcome='uncertain',
                               duration_ms=(time.perf_counter() - started) * 1000)
            return 'uncertain', None
        if isinstance(result, dict) and result.get('error') in ('file', 'request'):
            self.upload_attempted = False
            raise AuditProgramRefused('upload_request')
        expected = {'originality': upload_fields['originality'],
                    'language': upload_fields['language']}
        outcome, status, record = _upload_response_outcome(
            result, self.case_id, filename, **expected)
        if outcome in ('token', 'token_expired', 'origin'):
            self.upload_attempted = False
        malformed = {'audit_program_upload_malformed_reason': reason} if (
            outcome == 'malformed'
            and (reason := _upload_response_rejection(
                result, self.case_id, filename, **expected))
            is not None) else {}
        diagnostics.record('audit_program.api_call', operation='audit_program',
                           audit_program_api_outcome=outcome,
                           audit_program_api_status=status if type(status) is int else None,
                           duration_ms=(time.perf_counter() - started) * 1000,
                           **malformed)
        return outcome, record

    def save(self, payload):
        """Validate and send one complete payload. Return the fixed outcome; never retry."""
        validate_save_payload(payload)
        if not _same_guid(payload['CaseAggregateIdentifier'], self.case_id):
            raise AuditProgramRefused('case_binding')
        if self.dispatch_attempted:
            raise AuditProgramRefused('already_dispatched')
        self._require_bound_evidence(payload)
        self.check_cancel()
        _guard(self.portal, self.check_cancel)
        self.dispatch_attempted = True
        started = time.perf_counter()
        try:
            result = _post(self.portal, self.check_cancel, SAVE_PATH, payload, write=True)
        except AuditProgramWriteNotSent:
            # Only a proven pre-dispatch binding refusal clears this attempt's marker.
            self.dispatch_attempted = False
            raise
        except Exception:
            diagnostics.record('audit_program.api_call', operation='audit_program',
                               audit_program_api_outcome='uncertain',
                               duration_ms=(time.perf_counter() - started) * 1000)
            self.check_cancel()
            return 'uncertain'
        outcome, status, _ = _response_outcome(result)
        if outcome in ('token', 'token_expired', 'origin'):
            # The transport refused before sending this request.
            self.dispatch_attempted = False
        diagnostics.record('audit_program.api_call', operation='audit_program',
                           audit_program_api_outcome=outcome,
                           audit_program_api_status=status if type(status) is int else None,
                           duration_ms=(time.perf_counter() - started) * 1000)
        self.check_cancel()
        try:
            self.portal.guard()
        except Exception:
            self.check_cancel()
            return 'uncertain'
        return outcome
