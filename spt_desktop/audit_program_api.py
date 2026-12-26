"""Read and send one reviewed Audit Program Simpan payload through Coretax's form API.

The owned browser binds the exact case-routing page and its form-render iframe.
The reviewed read routes load the current form record and the routing binding.
Only the captured ``POST /casemanagement/api/generichandler/save`` route is a
write. The caller must supply a complete reviewed envelope; this module never
builds a partial ``Data`` object from a local draft.
"""
from dataclasses import dataclass
import re
import time

from coretax_portal_request import (
    CORETAX_BROWSER_REQUEST as _CALL, CORETAX_ORIGIN as _ORIGIN,
    CORETAX_SESSION_PREFIX as _SESSION_STORAGE_PREFIX,
)
from . import diagnostics
from .audit_program_catalog import AuditCatalogError, REFERENCE_TYPE_NAMES, parse_reference

SAVE_PATH = '/casemanagement/api/generichandler/save'
VIEW_PATH = '/casemanagement/api/generichandler/view'
ROUTING_VIEW_PATH = '/casemanagement/api/caserouting/view'
REFERENCE_PATH = ('/referencedata/api/currentreferencedata/id-ID/'
                  + ','.join(REFERENCE_TYPE_NAMES))
FORM_ID = 'FC I.02.1_FORM002'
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
        if frozenset(row) != expected:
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


def _valid_selection(data):
    normals = data.get('WorkingPaperTypeSelectionNormals')
    zeroes = data.get('WorkingPaperTypeSelection001s')
    return (type(normals) is list and type(zeroes) is list and normals == zeroes
            and bool(normals)
            and all(_is_code(code) and code in KNOWN_WORKING_PAPER_CODES for code in normals)
            and len(set(normals)) == len(normals))


def validate_loaded_profile(data):
    """Require the loaded record to be the supported Normal/COMPLIANCE profile."""
    if (type(data) is not dict
            or data.get('DocumentVersioning') != 'Normal'
            or data.get('AuditPurpose') != 'COMPLIANCE'
            or not _valid_selection(data)):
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
        validate_loaded_profile(payload['Data'])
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
        validate_loaded_profile(payload['Data'])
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
