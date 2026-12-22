"""Build one complete Audit Program Simpan payload from a loaded form record.

The local draft never replaces the whole ``Data`` object. The caller first
loads the current record through the reviewed ``generichandler/view`` route;
this module preserves every loaded field and overlays only the reviewed draft
fields: header, periods, working-paper selection and the Normal plan/uraian
rows. Revision collections, identity, attachments and other loaded rows stay
as returned by Coretax.
"""
import copy
import re

from .audit_program import DOCUMENT_VERSIONS, AuditDraftError, validate_case_url
from .audit_program_api import (
    AuditProgramRefused, DATA_KEYS, FORM_ID, VIEW_PAYLOAD_KEYS, validate_save_payload,
)

_WORKING_PAPER_CODES = {
    'Kertas Kerja Bea Meterai': 'WP_SDT_SD',
    'Kertas Kerja PPh Badan Sektor Bank Konvensional': 'WP_ICT_CI_CB',
    'Kertas Kerja PPh Badan Sektor Bank Syariah': 'WP_ICT_CI_SB',
    'Kertas Kerja PPh Badan Sektor Dana Pensiun dan Asuransi': 'WP_ICT_CI_PFI',
    'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa': 'WP_ICT_CI_GTS',
    'Kertas Kerja PPh Orang Pribadi': 'WP_ICT_PI',
    'Kertas Kerja Pajak Bumi dan Bangunan': 'WP_LBT_LB',
    'Kertas Kerja Pajak Penghasilan Badan Bidang Manufaktur': 'WP_ICT_CI_MAN',
    'Kertas Kerja Pajak Penghasilan Badan Bidang Surat Berharga dan Pembiayaan': 'WP_ICT_CI_SF',
    'Kertas Kerja Pajak Penghasilan Badan Properti dan Infrastruktur': 'WP_ICT_CI_PI',
    'Kertas Kerja Pajak Penghasilan Migas': 'WP_OGT_OG',
    'Kertas Kerja Pajak Penjualan atas Barang Mewah': 'WP_VAT_STLG',
    'Kertas Kerja Pajak Pertambahan Nilai': 'WP_VAT_VAT',
    'Kertas Kerja Pemotongan Pajak': 'WP_ICT_WH',
}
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
_RETURN_TYPE_CODES = {
    'SPT PPh Badan Rupiah': 'ICT_RCITR',
    'SPT Masa PPh Pasal 21/26': 'ICT_WITR',
    'SPT Masa PPh Unifikasi': 'ICT_WTR',
    'SPT Masa PPN': 'VAT_VATR',
}
_KNOWN_RETURN_SHEET_CODES = frozenset({
    'ICT_PITR', 'ICT_DCITR', 'ICT_ROGCITR', 'ICT_NADFIT', 'LBT_LBTR',
    'ICT_DOGCITR', 'ICT_RCITR', 'ICT_ITA25DPP', 'ICT_ITA25ICDA',
    'ICT_ITA25ICDM', 'ICT_ITA25ICDQ', 'ICT_OGTR', 'ICT_WITR', 'ICT_WTR',
    'VAT_VATTRNTEVATC', 'VAT_PECVATTR', 'VAT_DPECVATTR', 'SDT_SDTR',
    'VAT_VATR', 'VAT_DVATR', 'ICT_GMTR',
})
_METHOD_CODES = {
    'Langsung': 'AUDIT_METHODS_01', 'Tidak langsung': 'AUDIT_METHODS_02',
}
_TECHNIQUE_CODES = {
    'Pemanfaatan Data dan Informasi Internal/Eksternal': 'AUDIT_TECHNIQUES_01',
    'Pengujian Kebenaran Penghitungan Matematis': 'AUDIT_TECHNIQUES_13',
    'Wawancara': 'AUDIT_TECHNIQUES_14',
    'Permintaan Keterangan atau Bukti': 'AUDIT_TECHNIQUES_09',
    'Penelusuran Angka-angka': 'AUDIT_TECHNIQUES_05',
    'Ekualisasi atau Rekonsiliasi': 'AUDIT_TECHNIQUES_08',
    'Pengujian Keterkaitan': 'AUDIT_TECHNIQUES_07',
    'Uji Petik (Sampling)': 'AUDIT_TECHNIQUES_15',
    'Pengujian Keabsahan Dokumen': 'AUDIT_TECHNIQUES_02',
    'Teknik-teknik Pemeriksaan lainnya': 'AUDIT_TECHNIQUES_17',
    'Konfirmasi': 'AUDIT_TECHNIQUES_10',
    'Penelusuran Bukti': 'AUDIT_TECHNIQUES_06',
    'Teknik Audit Berbantuan Komputer (TABK)': 'AUDIT_TECHNIQUES_16',
    'Pengujian Kebenaran Fisik': 'AUDIT_TECHNIQUES_12',
    'Analisis Angka-angka': 'AUDIT_TECHNIQUES_04',
    'Inspeksi': 'AUDIT_TECHNIQUES_11',
    'Evaluasi': 'AUDIT_TECHNIQUES_03',
}
_KNOWN_METHOD_CODES = frozenset(_METHOD_CODES.values())
_KNOWN_TECHNIQUE_CODES = frozenset(_TECHNIQUE_CODES.values())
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
_GUID = re.compile(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}')


def _text(value):
    return isinstance(value, str) and '\x00' not in value and not re.search(r'[\ud800-\udfff]', value)


def _working_paper_code(value):
    if value in _WORKING_PAPER_CODES:
        return _WORKING_PAPER_CODES[value]
    if value in _WORKING_PAPER_SUFFIX:
        return value
    raise AuditProgramRefused('mapping')


def _return_code(value):
    if value in _KNOWN_RETURN_SHEET_CODES:
        return value
    if value in _RETURN_TYPE_CODES:
        return _RETURN_TYPE_CODES[value]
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


def _method_code(value):
    if value == '':
        return None
    if value in _KNOWN_METHOD_CODES:
        return value
    if value in _METHOD_CODES:
        return _METHOD_CODES[value]
    raise AuditProgramRefused('mapping')


def _technique_codes(value):
    if value == '':
        return []
    tokens = [token.strip() for token in re.split(r'[;\n]+', value) if token.strip()]
    codes = []
    for token in tokens:
        if token in _KNOWN_TECHNIQUE_CODES:
            code = token
        elif token in _TECHNIQUE_CODES:
            code = _TECHNIQUE_CODES[token]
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


def _validate_loaded_profile(data):
    if data['DocumentVersioning'] != 'Normal' or data['AuditPurpose'] != 'COMPLIANCE':
        raise AuditProgramRefused('profile')


def _validate_draft_binding(view_payload, draft):
    try:
        validate_case_url(draft.case_url)
    except AuditDraftError as error:
        raise AuditProgramRefused('case') from error
    if draft.case_url.rsplit('/', 1)[-1].lower() != view_payload['CaseAggregateIdentifier'].lower():
        raise AuditProgramRefused('case_binding')
    if draft.document_version != DOCUMENT_VERSIONS[0]:
        raise AuditProgramRefused('profile')
    if draft.purpose != 'Menguji Kepatuhan':
        raise AuditProgramRefused('profile')


def _draft_papers(draft):
    papers = [_working_paper_code(paper) for paper in draft.working_papers]
    if not papers or len(set(papers)) != len(papers):
        raise AuditProgramRefused('papers')
    return papers


def _validate_draft_period(draft):
    if not isinstance(draft.period_start, str) or not isinstance(draft.period_end, str):
        raise AuditProgramRefused('period')
    if not draft.positions or draft.period_start > draft.period_end:
        raise AuditProgramRefused('position' if not draft.positions else 'period')


def _apply_position(data, position, papers):
    working_paper = _working_paper_code(position.working_paper)
    if working_paper not in papers:
        raise AuditProgramRefused('position')
    suffix = _WORKING_PAPER_SUFFIX[working_paper]
    return_code = _return_code(position.return_type)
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
        f'AuditMethods{suffix}A': _method_code(position.method),
        f'AuditTechnique{suffix}As': _technique_codes(position.technique),
        f'AuditProcedures{suffix}A': _optional_text(position.procedure),
        f'PersonInCharge{suffix}A': _optional_text(position.assignee),
    })


def build_save_payload(view_payload, workflow_step_id, component_id, draft):
    """Overlay only reviewed draft fields onto one complete loaded record."""
    _validate_view_payload(view_payload)
    _validate_loaded_profile(view_payload['Data'])
    _validate_draft_binding(view_payload, draft)
    papers = _draft_papers(draft)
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
    for position in draft.positions:
        _apply_position(data, position, papers)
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
