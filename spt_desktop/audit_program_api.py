"""Send one reviewed Audit Program Simpan payload through Coretax's form API.

The owned browser binds the exact case-routing page and its form-render iframe.
Only the captured ``POST /casemanagement/api/generichandler/save`` route is
reachable. The caller must supply a complete reviewed envelope; this module
never builds a partial ``Data`` object from a local draft.
"""
import re
import time

from coretax_portal_request import (
    CORETAX_BROWSER_REQUEST as _CALL, CORETAX_ORIGIN as _ORIGIN,
    CORETAX_SESSION_PREFIX as _SESSION_STORAGE_PREFIX,
)
from . import diagnostics

SAVE_PATH = '/casemanagement/api/generichandler/save'
FORM_ID = 'FC I.02.1_FORM002'
_CALL_MS = 30000
_MAX_RESPONSE_CHARS = 16 * 1024 * 1024
_GUID = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')
_CODE = re.compile(r'[A-Za-z0-9_]{1,120}')
_PERIOD = re.compile(r'[0-9]{8}')

ENVELOPE_KEYS = frozenset({
    'CaseAggregateIdentifier', 'CaseSubProcessIdentifier', 'FormId', 'Data',
    'RequestingAction', 'workflowComponentIdentifier', 'WorkflowStepIdentifier',
    'IsReadOnlyForm', 'RequiresValidationEditableForm', 'RequiresValidationReadOnlyForm',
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

KNOWN_WORKING_PAPER_CODES = frozenset({'WP_ICT_CI_GTS', 'WP_VAT_VAT', 'WP_ICT_WH'})
_REVISION_COLLECTIONS = frozenset(
    key for key in DATA_KEYS if 'Perubahan' in key
) | frozenset({'WorkingPaperTypeSelectionReviseds'})

_PLAN_ROW_KEYS = {
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas':
        frozenset({'ReturnSheetType2Normal', 'TaxReturnsAccounts2Normal'}),
    'IdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas':
        frozenset({'ReturnSheetType9Normal', 'TaxReturnsAccounts9Normal'}),
    'IdentifikasiMasalahDanPosSptPpnYangDiperiksas':
        frozenset({'ReturnSheetType14Normal', 'TaxReturnsAccounts14Normal'}),
}
_URAIAN_ROW_KEYS = {
    'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas':
        frozenset({
            'ReturnSheetType2A', 'TaxReturnsAccounts2A',
            'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount2A', 'AuditMethods2A',
            'AuditTechnique2As', 'AuditProcedures2A', 'PersonInCharge2A',
        }),
    'UraianIdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas':
        frozenset({
            'ReturnSheetType9A', 'TaxReturnsAccounts9A',
            'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount9A', 'AuditMethods9A',
            'AuditTechnique9As', 'AuditProcedures9A', 'PersonInCharge9A',
        }),
    'UraianIdentifikasiMasalahDanPosSptPpnYangDiperiksas':
        frozenset({
            'ReturnSheetType14A', 'TaxReturnsAccounts14A',
            'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount14A', 'AuditMethods14A',
            'AuditTechnique14As', 'AuditProcedures14A', 'PersonInCharge14A',
        }),
}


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


def _validate_scalar(value):
    if value is None or _is_text(value):
        return
    if type(value) is list and all(_is_text(item) for item in value):
        return
    raise AuditProgramRefused('row')


def _validate_row(collection, row):
    if type(row) is not dict:
        raise AuditProgramRefused('row')
    expected = _PLAN_ROW_KEYS.get(collection) or _URAIAN_ROW_KEYS.get(collection)
    if expected is not None:
        if frozenset(row) != expected:
            raise AuditProgramRefused('row')
        for key, value in row.items():
            if key.startswith('ReturnSheetType') or key.startswith('TaxReturnsAccounts'):
                if not _is_code(value):
                    raise AuditProgramRefused('row')
            else:
                _validate_scalar(value)
        return
    for key, value in row.items():
        if not _is_text(key):
            raise AuditProgramRefused('row')
        _validate_scalar(value)


def _validate_collection(name, value):
    if type(value) is not list:
        raise AuditProgramRefused('collection')
    if name in _REVISION_COLLECTIONS and value:
        raise AuditProgramRefused('profile')
    for row in value:
        _validate_row(name, row)


def validate_save_payload(payload):
    """Require the complete captured envelope and the reviewed Normal profile."""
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
    data = payload['Data']
    if type(data) is not dict or frozenset(data) != DATA_KEYS:
        raise AuditProgramRefused('data')
    if data['DocumentVersioning'] != 'Normal' or data['AuditPurpose'] != 'COMPLIANCE':
        raise AuditProgramRefused('profile')
    for key in ('Taxpayer', 'Tin'):
        if not _is_text(data[key]) or not data[key].strip():
            raise AuditProgramRefused('profile')
    for key in ('StartTaxablePeriod', 'EndTaxablePeriod'):
        if not isinstance(data[key], str) or _PERIOD.fullmatch(data[key]) is None:
            raise AuditProgramRefused('profile')
    normals = data['WorkingPaperTypeSelectionNormals']
    zeroes = data['WorkingPaperTypeSelection001s']
    if (type(normals) is not list or type(zeroes) is not list or normals != zeroes
            or not all(_is_code(code) and code in KNOWN_WORKING_PAPER_CODES for code in normals)
            or len(set(normals)) != len(normals)):
        raise AuditProgramRefused('profile')
    for key in DATA_KEYS:
        if key in ('DocumentVersioning', 'AuditPurpose', 'Taxpayer', 'Tin',
                   'StartTaxablePeriod', 'EndTaxablePeriod',
                   'WorkingPaperTypeSelectionNormals', 'WorkingPaperTypeSelection001s'):
            continue
        _validate_collection(key, data[key])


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


class AuditProgramApi:
    """One reviewed Simpan call inside the bound, authenticated form iframe."""

    def __init__(self, portal, check_cancel, case_id):
        if not isinstance(case_id, str) or _GUID.fullmatch(case_id) is None:
            raise AuditProgramRefused('case')
        self.portal = portal
        self.check_cancel = check_cancel
        self.case_id = case_id
        self.dispatch_attempted = False

    def save(self, payload):
        """Validate and send one complete payload. Return the fixed outcome; never retry."""
        validate_save_payload(payload)
        if payload['CaseAggregateIdentifier'] != self.case_id:
            raise AuditProgramRefused('case_binding')
        self.check_cancel()
        try:
            self.portal.guard()
        except Exception as error:
            raise AuditProgramRefused('binding') from error
        request = {
            'origin': _ORIGIN, 'tokenPrefix': _SESSION_STORAGE_PREFIX,
            'method': 'POST', 'path': SAVE_PATH, 'body': payload,
            'timeoutMs': _CALL_MS, 'maxChars': _MAX_RESPONSE_CHARS, 'profile': True,
        }
        self.dispatch_attempted = True
        started = time.perf_counter()
        try:
            result = self.portal.evaluate_write(_CALL, request)
        except Exception:
            diagnostics.record('audit_program.api_call', operation='audit_program',
                               audit_program_api_outcome='uncertain',
                               duration_ms=(time.perf_counter() - started) * 1000)
            self.check_cancel()
            return 'uncertain'
        outcome, status, _ = _response_outcome(result)
        diagnostics.record('audit_program.api_call', operation='audit_program',
                           audit_program_api_outcome=outcome,
                           audit_program_api_status=status if type(status) is int else None,
                           duration_ms=(time.perf_counter() - started) * 1000)
        self.check_cancel()
        try:
            self.portal.guard()
        except Exception:
            return 'uncertain'
        return outcome
