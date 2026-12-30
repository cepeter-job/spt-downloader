"""Synthetic coverage of the reviewed Audit Program Simpan API boundary."""

import pytest


CASE_ID = '00000000-0000-4000-8000-000000000001'
SUB_PROCESS_ID = '00000000-0000-4000-8000-000000000002'
COMPONENT_ID = '00000000-0000-4000-8000-000000000003'
WORKFLOW_STEP_ID = '00000000-0000-4000-8000-000000000004'


# The literal captured values; the derived tables must stay equal to these.
_CAPTURED_PLAN_ROW_SUFFIXES = {
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorBankKonvensionalYangDiperiksas': '1',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas': '2',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorManufakturingYangDiperiksas': '3',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorDanaPensiunDanAsuransiYangDiperiksas': '4',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorPropertiDanInfrastrukturYangDiperiksas': '5',
    'IdentifikasiMasalahDanSptTahunanPPhBadanSektorBankSyariahYangDiperiksas': '6',
    'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorSecuritiesDanKeuanganYangDiperiksas': '7',
    'IdentifikasiMasalahDanPosSptPPhOrangPribadiYangDiperiksas': '8',
    'IdentifikasiMasalahDanPosSptPPhPemotonganDanPemungutanYangDiperiksas': '9',
    'IdentifikasiMasalahDanPosSptPajakBumiDanBangunanYangDiperiksas': '10',
    'IdentifikasiMasalahDanPosSptPPhMinyakDanGasBumiYangDiperiksas': '11',
    'IdentifikasiMasalahDanPosSptBeaMeteraiYangDiperiksas': '12',
    'IdentifikasiMasalahDanPosSptPPnBmYangDiperiksas': '13',
    'IdentifikasiMasalahDanPosSptPpnYangDiperiksas': '14',
}
_CAPTURED_WORKING_PAPER_SUFFIX = {
    'WP_ICT_CI_CB': '1', 'WP_ICT_CI_GTS': '2', 'WP_ICT_CI_MAN': '3',
    'WP_ICT_CI_PFI': '4', 'WP_ICT_CI_PI': '5', 'WP_ICT_CI_SB': '6',
    'WP_ICT_CI_SF': '7', 'WP_ICT_PI': '8', 'WP_ICT_WH': '9',
    'WP_LBT_LB': '10', 'WP_OGT_OG': '11', 'WP_SDT_SD': '12',
    'WP_VAT_STLG': '13', 'WP_VAT_VAT': '14',
}
_CAPTURED_WORKING_PAPER_ACCOUNT_PREFIX = {
    'WP_ICT_CI_CB': 'ICT_CI_CB', 'WP_ICT_CI_GTS': 'ICT_CI_GTS',
    'WP_ICT_CI_MAN': 'ICT_CI_MAN', 'WP_ICT_CI_PFI': 'ICT_CI_PFI',
    'WP_ICT_CI_PI': 'ICT_CI_PI', 'WP_ICT_CI_SB': 'ICT_CI_SB',
    'WP_ICT_CI_SF': 'ICT_CI_SF', 'WP_ICT_PI': 'ICT_PI', 'WP_ICT_WH': 'ICT_WH',
    'WP_LBT_LB': 'LBT_LB', 'WP_OGT_OG': 'OGT_OG', 'WP_SDT_SD': 'SDT_SD',
    'WP_VAT_STLG': 'VAT_STLG', 'WP_VAT_VAT': 'VAT_VAT',
}


def test_working_paper_spec_registry_matches_captured_tables():
    from spt_desktop import audit_program_api, audit_program_payload

    specs = audit_program_api.WORKING_PAPER_SPECS
    assert len(specs) == 14
    assert len({spec.code for spec in specs}) == 14
    assert [spec.suffix for spec in specs] == [str(n) for n in range(1, 15)]
    assert audit_program_api.KNOWN_WORKING_PAPER_CODES == {
        spec.code for spec in specs}
    assert audit_program_api._PLAN_ROW_SUFFIXES == _CAPTURED_PLAN_ROW_SUFFIXES
    assert audit_program_api._URAIAN_ROW_SUFFIXES == {
        'Uraian' + key: suffix for key, suffix in _CAPTURED_PLAN_ROW_SUFFIXES.items()}
    assert audit_program_payload._WORKING_PAPER_SUFFIX == _CAPTURED_WORKING_PAPER_SUFFIX
    assert ({spec.code: spec.account_prefix for spec in specs}
            == _CAPTURED_WORKING_PAPER_ACCOUNT_PREFIX)
    assert audit_program_payload._PLAN_COLLECTIONS == {
        spec.code: spec.plan_collection for spec in specs}
    assert audit_program_payload._URAIAN_COLLECTIONS == {
        spec.code: spec.uraian_collection for spec in specs}
    for spec in specs:
        assert spec.plan_collection in audit_program_api.DATA_KEYS
        assert spec.uraian_collection in audit_program_api.DATA_KEYS
        assert spec.allowed_return_types is None


def test_data_shape_drift_records_added_and_removed_key_names(monkeypatch):
    from spt_desktop import audit_program_api
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    records = []
    monkeypatch.setattr(audit_program_api.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    envelope = payload()
    envelope['Data']['SyntheticAddedKey'] = []
    del envelope['Data']['Lampirans']
    with pytest.raises(AuditProgramRefused, match='data'):
        validate_save_payload(envelope)
    assert records == [(
        'audit_program.data_shape_drift',
        {'level': 'WARNING',
         'audit_program_data_added_keys': 'SyntheticAddedKey',
         'audit_program_data_removed_keys': 'Lampirans'},
    )]

def payload():
    from spt_desktop.audit_program_api import DATA_KEYS

    data = {key: [] for key in DATA_KEYS}
    data.update({
        'DocumentVersioning': 'Normal',
        'AuditPurpose': 'COMPLIANCE',
        'Taxpayer': 'Synthetic taxpayer',
        'Tin': '0000000000000000',
        'StartTaxablePeriod': '01012025',
        'EndTaxablePeriod': '12122025',
        'WorkingPaperTypeSelectionNormals': ['WP_ICT_CI_GTS'],
        'WorkingPaperTypeSelection001s': ['WP_ICT_CI_GTS'],
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas': [
            {'ReturnSheetType2Normal': 'ICT_RCITR',
             'TaxReturnsAccounts2Normal': 'EWS_ICT_CI_GTS_TOT01_ACC01'},
        ],
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas': [
            {'ReturnSheetType2A': 'ICT_RCITR',
             'TaxReturnsAccounts2A': 'EWS_ICT_CI_GTS_TOT01_ACC01',
             'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount2A': None,
             'AuditMethods2A': None, 'AuditTechnique2As': [],
             'AuditProcedures2A': None, 'PersonInCharge2A': None},
        ],
    })
    return {
        'CaseAggregateIdentifier': CASE_ID,
        'CaseSubProcessIdentifier': SUB_PROCESS_ID,
        'FormId': 'FC I.02.1_FORM002',
        'Data': data,
        'RequestingAction': 'Save',
        'workflowComponentIdentifier': COMPONENT_ID,
        'WorkflowStepIdentifier': WORKFLOW_STEP_ID,
        'IsReadOnlyForm': False,
        'RequiresValidationEditableForm': True,
        'RequiresValidationReadOnlyForm': False,
    }


class Portal:
    def __init__(self, result=None, *, guard_error=None, write_error=None, guard_after_error=None,
                 read_result=None, read_error=None, write_not_sent=None):
        self.result = result if result is not None else {
            'status': 200,
            'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Message': None,
                     'Payload': None, 'DocumentId': None},
        }
        self.read_result = read_result
        self.read_error = read_error
        self.write_not_sent = write_not_sent
        self.guard_error = guard_error
        self.write_error = write_error
        self.guard_after_error = guard_after_error
        self.guards = 0
        self.calls = []
        self.reads = []

    def guard(self):
        self.guards += 1
        if self.guards == 1 and self.guard_error is not None:
            raise self.guard_error
        if self.guards > 1 and self.guard_after_error is not None:
            raise self.guard_after_error
        return {}

    def evaluate_read(self, script, request):
        self.reads.append((script, request))
        if self.read_error is not None:
            raise self.read_error
        if (isinstance(self.read_result, dict) and 'status' not in self.read_result
                and 'error' not in self.read_result):
            return self.read_result.get(request['path'])
        return self.read_result

    def evaluate_write(self, script, request):
        self.calls.append((script, request))
        if self.write_not_sent is not None:
            raise self.write_not_sent
        if self.write_error is not None:
            raise self.write_error
        return self.result


def ready_api(portal, case_id=CASE_ID):
    from spt_desktop.audit_program_api import AuditProgramApi, ROUTING_VIEW_PATH, VIEW_PATH

    portal.read_result = {
        ROUTING_VIEW_PATH: {'status': 200, 'json': routing_response()},
        VIEW_PATH: {'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': view_payload()}},
    }
    api = AuditProgramApi(portal, lambda: None, case_id)
    assert api.routing_binding(SUB_PROCESS_ID) == (WORKFLOW_STEP_ID, COMPONENT_ID)
    assert api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID) == view_payload()
    portal.reads.clear()
    return api


def test_valid_payload_passes():
    from spt_desktop.audit_program_api import validate_save_payload

    validate_save_payload(payload())


def test_envelope_and_data_keys_are_exact():
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    missing = payload()
    del missing['FormId']
    with pytest.raises(AuditProgramRefused, match='envelope'):
        validate_save_payload(missing)

    extra = payload()
    extra['Unexpected'] = True
    with pytest.raises(AuditProgramRefused, match='envelope'):
        validate_save_payload(extra)

    data_missing = payload()
    del data_missing['Data']['Lampirans']
    with pytest.raises(AuditProgramRefused, match='data'):
        validate_save_payload(data_missing)

    data_extra = payload()
    data_extra['Data']['Unexpected'] = []
    with pytest.raises(AuditProgramRefused, match='data'):
        validate_save_payload(data_extra)


@pytest.mark.parametrize(('field', 'value', 'reason'), [
    ('CaseAggregateIdentifier', 'not-a-guid', 'identifier'),
    ('FormId', 'OTHER_FORM', 'form'),
    ('RequestingAction', 'Submit', 'action'),
    ('IsReadOnlyForm', True, 'flags'),
    ('RequiresValidationEditableForm', False, 'flags'),
    ('RequiresValidationReadOnlyForm', True, 'flags'),
])
def test_envelope_fields_are_strict(field, value, reason):
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    record = payload()
    record[field] = value
    with pytest.raises(AuditProgramRefused, match=reason):
        validate_save_payload(record)


def test_profile_refuses_unknown_working_paper_and_revision_data():
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    unknown = payload()
    unknown['Data']['WorkingPaperTypeSelectionNormals'] = ['WP_UNKNOWN']
    unknown['Data']['WorkingPaperTypeSelection001s'] = ['WP_UNKNOWN']
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(unknown)

    revision = payload()
    revision['Data']['WorkingPaperTypeSelectionReviseds'] = ['WP_VAT_VAT']
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(revision)

    changed = payload()
    changed['Data']['DocumentVersioning'] = 'Perubahan'
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(changed)


def test_blank_form_selection_is_inbound_only():
    from spt_desktop.audit_program_api import (
        AuditProgramRefused, validate_loaded_profile, validate_save_payload,
    )

    blank = payload()
    blank['Data']['WorkingPaperTypeSelectionNormals'] = []
    blank['Data']['WorkingPaperTypeSelection001s'] = []
    # Inbound: a blank live form loads and maps to an editable draft.
    validate_loaded_profile(blank['Data'], allow_blank=True)
    # Outbound: the save payload keeps the pre-APG-02 minimum selection.
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_loaded_profile(blank['Data'])
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(blank)

    normals_empty = payload()
    normals_empty['Data']['WorkingPaperTypeSelectionNormals'] = []
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(normals_empty)

    zeroes_empty = payload()
    zeroes_empty['Data']['WorkingPaperTypeSelection001s'] = []
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(zeroes_empty)

    duplicated = payload()
    duplicated['Data']['WorkingPaperTypeSelectionNormals'] = ['WP_VAT_VAT', 'WP_VAT_VAT']
    duplicated['Data']['WorkingPaperTypeSelection001s'] = ['WP_VAT_VAT', 'WP_VAT_VAT']
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(duplicated)


def test_view_loads_a_blank_form_but_save_still_refuses_it():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    blank = view_payload()
    blank['Data']['WorkingPaperTypeSelectionNormals'] = []
    blank['Data']['WorkingPaperTypeSelection001s'] = []
    portal = Portal(read_result={
        'status': 200,
        'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': blank},
    })
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    # Inbound: the blank live form loads into the editor path.
    assert api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID) == blank
    # Outbound: the same blank record is refused as a save payload before any
    # dispatch, exactly as before APG-02.
    save = payload()
    save['Data']['WorkingPaperTypeSelectionNormals'] = []
    save['Data']['WorkingPaperTypeSelection001s'] = []
    with pytest.raises(AuditProgramRefused, match='profile'):
        api.save(save)
    assert portal.calls == []


@pytest.mark.parametrize(('start', 'end'), [
    ('99999999', '12122025'),
    ('00000000', '12122025'),
    ('31122025', '31122025'),
    ('12122025', '01012025'),
])
def test_profile_refuses_invalid_or_reversed_period_codes(start, end):
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    record = payload()
    record['Data']['StartTaxablePeriod'] = start
    record['Data']['EndTaxablePeriod'] = end
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(record)


def test_rows_require_exact_keys_and_scalar_types():
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    missing = payload()
    missing['Data']['IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] = [
        {'ReturnSheetType2Normal': 'ICT_RCITR'},
    ]
    with pytest.raises(AuditProgramRefused, match='row'):
        validate_save_payload(missing)

    bad_type = payload()
    bad_type['Data']['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'][0][
        'AuditTechnique2As'] = [1]
    with pytest.raises(AuditProgramRefused, match='row'):
        validate_save_payload(bad_type)

    bad_list = payload()
    bad_list['Data']['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'][0][
        'AuditProcedures2A'] = ['Synthetic procedure']
    with pytest.raises(AuditProgramRefused, match='row'):
        validate_save_payload(bad_list)

    bad_technique = payload()
    bad_technique['Data']['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'][0][
        'AuditTechnique2As'] = 'AUDIT_TECHNIQUES_14'
    with pytest.raises(AuditProgramRefused, match='row'):
        validate_save_payload(bad_technique)


def test_save_posts_once_to_captured_route():
    from spt_desktop.audit_program_api import SAVE_PATH

    portal = Portal()
    api = ready_api(portal)
    record = payload()
    assert api.save(record) == 'ok'
    assert api.dispatch_attempted is True
    assert len(portal.calls) == 1
    script, request = portal.calls[0]
    assert script
    assert request['method'] == 'POST'
    assert request['path'] == SAVE_PATH
    assert request['body'] is record
    assert request['origin'] == 'https://coretax.intranet.pajak.go.id'
    assert request['tokenPrefix'] == 'cats-angular-clientuser:'


@pytest.mark.parametrize(('result', 'expected'), [
    ({'status': 200, 'json': {'IsSuccessful': False, 'ErrorCode': 1}}, 'rejected'),
    ({'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 1}}, 'malformed'),
    ({'status': 500, 'json': {}}, 'http_error'),
    ({'error': 'timeout'}, 'timeout'),
    ('not-a-dict', 'malformed'),
])
def test_save_reports_fixed_outcomes(result, expected):
    portal = Portal(result)
    api = ready_api(portal)
    assert api.save(payload()) == expected
    assert len(portal.calls) == 1


def test_save_refuses_case_mismatch_before_dispatch():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    portal = Portal()
    api = AuditProgramApi(portal, lambda: None, '00000000-0000-4000-8000-000000000099')
    with pytest.raises(AuditProgramRefused, match='case_binding'):
        api.save(payload())
    assert portal.calls == []
    assert api.dispatch_attempted is False


def test_save_requires_routing_and_view_evidence():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    portal = Portal()
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='binding'):
        api.save(payload())
    assert portal.calls == []
    assert api.dispatch_attempted is False


@pytest.mark.parametrize(('field', 'value', 'reason'), [
    ('CaseSubProcessIdentifier', '00000000-0000-4000-8000-000000000099', 'sub_process_binding'),
    ('WorkflowStepIdentifier', '00000000-0000-4000-8000-000000000099', 'step_binding'),
    ('workflowComponentIdentifier', '00000000-0000-4000-8000-000000000099', 'component_binding'),
])
def test_save_refuses_mismatched_bound_ids_before_transport(field, value, reason):
    from spt_desktop.audit_program_api import AuditProgramRefused

    portal = Portal()
    api = ready_api(portal)
    record = payload()
    record[field] = value
    with pytest.raises(AuditProgramRefused, match=reason):
        api.save(record)
    assert portal.calls == []
    assert api.dispatch_attempted is False


def test_save_refuses_changed_loaded_identity():
    from spt_desktop.audit_program_api import AuditProgramRefused

    portal = Portal()
    api = ready_api(portal)
    record = payload()
    record['Data']['Taxpayer'] = 'Different taxpayer'
    with pytest.raises(AuditProgramRefused, match='view_binding'):
        api.save(record)
    assert portal.calls == []


def test_api_binds_to_portal_case():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    class CasePortal(Portal):
        case_id = CASE_ID

    with pytest.raises(AuditProgramRefused, match='case_binding'):
        AuditProgramApi(CasePortal(), lambda: None, '00000000-0000-4000-8000-000000000099')


def test_save_refuses_binding_before_dispatch():
    from spt_desktop.audit_program_api import AuditProgramRefused

    portal = Portal()
    api = ready_api(portal)

    def changed():
        raise RuntimeError('changed')

    portal.guard = changed
    with pytest.raises(AuditProgramRefused, match='binding'):
        api.save(payload())
    assert portal.calls == []
    assert api.dispatch_attempted is False


def test_save_returns_uncertain_after_dispatch_exception_without_retry():
    from spt_desktop.audit_program_api import AuditProgramRefused

    portal = Portal(write_error=RuntimeError('transport'))
    api = ready_api(portal)
    assert api.save(payload()) == 'uncertain'
    assert len(portal.calls) == 1
    assert api.dispatch_attempted is True
    with pytest.raises(AuditProgramRefused, match='already_dispatched'):
        api.save(payload())
    assert len(portal.calls) == 1


def test_save_returns_uncertain_when_post_guard_fails():
    portal = Portal()
    api = ready_api(portal)
    guards = 0

    def guard():
        nonlocal guards
        guards += 1
        if guards > 1:
            raise RuntimeError('changed')
        return {}

    portal.guard = guard
    assert api.save(payload()) == 'uncertain'
    assert len(portal.calls) == 1


def test_save_post_dispatch_refusal_remains_fenced_without_retry():
    from spt_desktop.audit_program_api import AuditProgramRefused

    portal = Portal(write_error=AuditProgramRefused('frame_changed'))
    api = ready_api(portal)
    assert api.save(payload()) == 'uncertain'
    assert api.dispatch_attempted is True
    assert len(portal.calls) == 1
    with pytest.raises(AuditProgramRefused, match='already_dispatched'):
        api.save(payload())
    assert len(portal.calls) == 1


def test_save_honors_stop_before_dispatch():
    portal = Portal()
    api = ready_api(portal)

    def stop():
        raise RuntimeError('stopped')

    api.check_cancel = stop
    with pytest.raises(RuntimeError, match='stopped'):
        api.save(payload())
    assert portal.calls == []
    assert api.dispatch_attempted is False


@pytest.mark.parametrize('method', ['view', 'routing_binding', 'save'])
def test_stop_raised_inside_guard_is_not_wrapped(method):
    from spt_desktop.audit_program_api import AuditProgramApi

    calls = 0

    def stop():
        nonlocal calls
        calls += 1
        if calls > 1:
            raise RuntimeError('stopped')

    if method == 'save':
        portal = Portal()
        api = ready_api(portal)

        def guard():
            raise RuntimeError('stopped')

        portal.guard = guard
        api.check_cancel = stop
    else:
        portal = Portal(guard_error=RuntimeError('stopped'))
        api = AuditProgramApi(portal, stop, CASE_ID)
    with pytest.raises(RuntimeError, match='stopped'):
        if method == 'view':
            api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID)
        elif method == 'routing_binding':
            api.routing_binding(SUB_PROCESS_ID)
        else:
            api.save(payload())


def test_expanded_reviewed_row_shapes_pass():
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    record = payload()
    data = record['Data']
    data['IdentifikasiMasalahDanPosYangDiperiksas'] = [
        {'AccountTypeNormalOther': 'OTHER', 'AccountRemarksNormalOther': 'Synthetic remark'},
    ]
    data['UraianIdentifikasiMasalahDanPosYangDiperiksas'] = [
        {'AccountTypeOther': 'OTHER', 'AccountRemarksOther': 'Synthetic remark',
         'PurposeToAuditAccountOther': None, 'AuditMethodsOther': None,
         'AuditTechniqueOthers': [], 'AuditProceduresOther': None, 'PersonInChargeOther': None},
    ]
    data['DetailTujuanTeknikDanProsedurPemeriksaans'] = [
        {'ActivityPurpose': 'Synthetic purpose', 'AuditTechniques1s': ['AUDIT_TECHNIQUES_14'],
         'AuditProcedures1': 'Synthetic procedure'},
    ]
    data['NamaBukuCatatanDanDokumenYangDipinjams'] = [
        {'DocumentRequiredBasedOnAuditProgram': 'Synthetic document', 'Remark': None},
    ]
    data['Lampirans'] = [
        {'DocumentNumber': 'SYNTHETIC-1', 'SupportingDocumentName': 'Synthetic attachment'},
    ]
    validate_save_payload(record)

    extra = payload()
    extra['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'] = [
        {'ActivityPurpose': 'x', 'AuditTechniques1s': [], 'AuditProcedures1': None,
         'Unexpected': None},
    ]
    with pytest.raises(AuditProgramRefused, match='row'):
        validate_save_payload(extra)


def view_payload():
    return {
        'CaseAggregateIdentifier': CASE_ID,
        'CaseSubProcessIdentifier': SUB_PROCESS_ID,
        'FormId': 'FC I.02.1_FORM002',
        'Data': payload()['Data'],
        'Portal': False,
    }


def test_view_uses_read_transport_and_exact_captured_body():
    from spt_desktop.audit_program_api import AuditProgramApi, VIEW_PATH

    portal = Portal(read_result={
        'status': 200,
        'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': view_payload()},
    })
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    assert api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID) == view_payload()
    assert portal.calls == []
    script, request = portal.reads[0]
    assert script
    assert request['method'] == 'POST'
    assert request['path'] == VIEW_PATH
    assert request['body'] == {
        'CaseAggregateIdentifier': CASE_ID,
        'CaseSubProcessIdentifier': SUB_PROCESS_ID,
        'MainSubProcessIdentifier': SUB_PROCESS_ID,
        'FormId': 'FC I.02.1_FORM002',
        'RequesterWorkflowStepIdentifier': WORKFLOW_STEP_ID,
        'RequesterFormId': 'FC I.02.1_FORM002',
    }


@pytest.mark.parametrize(('change', 'reason'), [
    ('case', 'view_shape'),
    ('sub_process', 'view_shape'),
    ('form', 'view_shape'),
    ('portal', 'view_shape'),
    ('data_keys', 'view_shape'),
    ('extra_key', 'view_shape'),
    ('rejected', 'view'),
])
def test_view_refuses_mismatched_or_rejected_response(change, reason):
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    response = view_payload()
    result = {'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': response}}
    if change == 'case':
        response['CaseAggregateIdentifier'] = '00000000-0000-4000-8000-000000000099'
    elif change == 'sub_process':
        response['CaseSubProcessIdentifier'] = '00000000-0000-4000-8000-000000000099'
    elif change == 'form':
        response['FormId'] = 'OTHER'
    elif change == 'portal':
        response['Portal'] = True
    elif change == 'data_keys':
        response['Data'].pop('Lampirans')
    elif change == 'extra_key':
        response['Unexpected'] = True
    else:
        result = {'status': 200, 'json': {'IsSuccessful': False, 'ErrorCode': 1}}
    portal = Portal(read_result=result)
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match=reason):
        api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID)
    assert portal.calls == []


def routing_response():
    return {
        'IsSuccessful': True,
        'ErrorCode': 0,
        'Payload': [{
            'SubProcessIdentifier': SUB_PROCESS_ID,
            'WorkflowStepIdentifier': WORKFLOW_STEP_ID,
            'Components': [
                {'Code': 'FC I.02.1_FORM002', 'WorkflowStepIdentifier': WORKFLOW_STEP_ID,
                 'RecordId': COMPONENT_ID},
                {'Code': 'OTHER_FORM', 'WorkflowStepIdentifier': WORKFLOW_STEP_ID,
                 'RecordId': '00000000-0000-4000-8000-000000000099'},
            ],
        }],
    }


def test_routing_binding_returns_exact_component_and_step():
    from spt_desktop.audit_program_api import AuditProgramApi, ROUTING_VIEW_PATH

    portal = Portal(read_result={'status': 200, 'json': routing_response()})
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    assert api.routing_binding(SUB_PROCESS_ID) == (WORKFLOW_STEP_ID, COMPONENT_ID)
    assert portal.calls == []
    _, request = portal.reads[0]
    assert request['path'] == ROUTING_VIEW_PATH
    assert request['body'] == {'AggregateIdentifier': CASE_ID, 'LanguageId': 'id-ID'}


@pytest.mark.parametrize('change', ['missing_row', 'duplicate_row', 'wrong_step', 'missing_component',
                                    'duplicate_component', 'bad_record'])
def test_routing_binding_refuses_ambiguous_binding(change):
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    response = routing_response()
    rows = response['Payload']
    row = rows[0]
    if change == 'missing_row':
        rows.clear()
    elif change == 'duplicate_row':
        rows.append(row)
    elif change == 'wrong_step':
        row['Components'][0]['WorkflowStepIdentifier'] = '00000000-0000-4000-8000-000000000099'
    elif change == 'missing_component':
        row['Components'] = row['Components'][1:]
    elif change == 'duplicate_component':
        row['Components'].append(row['Components'][0])
    else:
        row['Components'][0]['RecordId'] = 'not-a-guid'
    portal = Portal(read_result={'status': 200, 'json': response})
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='routing_shape'):
        api.routing_binding(SUB_PROCESS_ID)


@pytest.mark.parametrize('reason', ['frame_changed', 'frame_binding'])
def test_save_pre_dispatch_refusal_allows_retry_and_success_is_one_shot(reason):
    from spt_desktop.audit_program_api import AuditProgramRefused, AuditProgramWriteNotSent

    portal = Portal(write_not_sent=AuditProgramWriteNotSent(reason))
    api = ready_api(portal)
    with pytest.raises(AuditProgramWriteNotSent, match=reason):
        api.save(payload())
    assert api.dispatch_attempted is False
    assert len(portal.calls) == 1

    portal.write_not_sent = None
    assert api.save(payload()) == 'ok'
    assert api.dispatch_attempted is True
    assert len(portal.calls) == 2
    with pytest.raises(AuditProgramRefused, match='already_dispatched'):
        api.save(payload())
    assert len(portal.calls) == 2


def test_view_refuses_read_transport_error():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    portal = Portal(read_error=RuntimeError('transport'))
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='view'):
        api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID)
    assert portal.calls == []
    assert portal.reads


@pytest.mark.parametrize('change', ['version', 'purpose', 'revision'])
def test_view_refuses_unsupported_loaded_profile_and_save_writes_nothing(change):
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    loaded = view_payload()
    if change == 'version':
        loaded['Data']['DocumentVersioning'] = 'Perubahan'
    elif change == 'purpose':
        loaded['Data']['AuditPurpose'] = 'OTHER'
    else:
        loaded['Data']['WorkingPaperTypeSelectionReviseds'] = ['WP_VAT_VAT']
    portal = Portal(read_result={
        'status': 200,
        'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': loaded},
    })
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='profile'):
        api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID)
    with pytest.raises(AuditProgramRefused, match='binding'):
        api.save(payload())
    assert portal.calls == []


@pytest.mark.parametrize('change', ['version', 'purpose', 'revision', 'case'])
def test_failed_view_refresh_invalidates_primed_evidence(change):
    from spt_desktop.audit_program_api import AuditProgramRefused, VIEW_PATH

    portal = Portal()
    api = ready_api(portal)
    loaded = view_payload()
    if change == 'version':
        loaded['Data']['DocumentVersioning'] = 'Perubahan'
        reason = 'profile'
    elif change == 'purpose':
        loaded['Data']['AuditPurpose'] = 'OTHER'
        reason = 'profile'
    elif change == 'revision':
        loaded['Data']['WorkingPaperTypeSelectionReviseds'] = ['WP_VAT_VAT']
        reason = 'profile'
    else:
        loaded['CaseAggregateIdentifier'] = '00000000-0000-4000-8000-000000000099'
        reason = 'view_shape'
    portal.read_result = {
        VIEW_PATH: {'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': loaded}},
    }
    with pytest.raises(AuditProgramRefused, match=reason):
        api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID)
    with pytest.raises(AuditProgramRefused, match='binding'):
        api.save(payload())
    assert portal.calls == []
    assert api.dispatch_attempted is False


@pytest.mark.parametrize('change', ['shape', 'duplicate', 'frame'])
def test_failed_routing_refresh_invalidates_primed_evidence(change):
    from spt_desktop.audit_program_api import AuditProgramRefused, ROUTING_VIEW_PATH

    class FramePortal(Portal):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.frame_sub = SUB_PROCESS_ID

        def frame_ids(self):
            return (self.frame_sub, COMPONENT_ID)

    portal = FramePortal()
    api = ready_api(portal)
    response = routing_response()
    if change == 'shape':
        response['Payload'] = []
        reason = 'routing_shape'
    elif change == 'duplicate':
        response['Payload'].append(dict(response['Payload'][0]))
        reason = 'routing_shape'
    else:
        portal.frame_sub = '00000000-0000-4000-8000-000000000099'
        reason = 'frame_binding'
    portal.read_result = {ROUTING_VIEW_PATH: {'status': 200, 'json': response}}
    with pytest.raises(AuditProgramRefused, match=reason):
        api.routing_binding(SUB_PROCESS_ID)
    with pytest.raises(AuditProgramRefused, match='binding'):
        api.save(payload())
    assert portal.calls == []
    assert api.dispatch_attempted is False


def test_refresh_keeps_read_back_and_dispatch_marker_after_one_shot():
    from spt_desktop.audit_program_api import AuditProgramRefused, VIEW_PATH

    portal = Portal()
    api = ready_api(portal)
    assert api.save(payload()) == 'ok'
    assert api.dispatch_attempted is True
    portal.read_result = {
        VIEW_PATH: {'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0,
                                             'Payload': view_payload()}},
    }
    assert api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID) == view_payload()
    assert api.dispatch_attempted is True
    with pytest.raises(AuditProgramRefused, match='already_dispatched'):
        api.save(payload())
    assert len(portal.calls) == 1


def test_routing_binding_refuses_read_transport_error():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    portal = Portal(read_error=RuntimeError('transport'))
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='routing'):
        api.routing_binding(SUB_PROCESS_ID)
    assert portal.calls == []
    assert portal.reads


def test_routing_binding_requires_browser_frame_binding():
    from spt_desktop.audit_program_api import AuditProgramApi

    class BrowserPortal(Portal):
        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.routing = None

        def require_routing(self, sub_process_id, component_id):
            self.routing = (sub_process_id, component_id)

    portal = BrowserPortal(read_result={'status': 200, 'json': routing_response()})
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    assert api.routing_binding(SUB_PROCESS_ID) == (WORKFLOW_STEP_ID, COMPONENT_ID)
    assert portal.routing == (SUB_PROCESS_ID, COMPONENT_ID)


def test_routing_binding_refuses_mismatched_frame_ids():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    class FramePortal(Portal):
        def frame_ids(self):
            return (SUB_PROCESS_ID, '00000000-0000-4000-8000-000000000099')

    portal = FramePortal(read_result={'status': 200, 'json': routing_response()})
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='frame_binding'):
        api.routing_binding(SUB_PROCESS_ID)


def test_guid_comparisons_ignore_hex_case():
    portal = Portal()
    api = ready_api(portal, case_id=CASE_ID.upper())
    record = payload()
    record['CaseAggregateIdentifier'] = CASE_ID.upper()
    assert api.save(record) == 'ok'
    assert portal.calls[0][1]['body'] is record


@pytest.mark.parametrize('outcome', ['token', 'token_expired', 'origin'])
def test_save_token_refusal_rolls_back_attempt_marker(outcome):
    portal = Portal(result={'error': outcome})
    api = ready_api(portal)
    assert api.save(payload()) == outcome
    assert api.dispatch_attempted is False
    assert len(portal.calls) == 1
    portal.result = {'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0}}
    assert api.save(payload()) == 'ok'
    assert len(portal.calls) == 2


def reference_groups():
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS
    from spt_desktop.audit_program_catalog import (
        POSITION_REFERENCE_TYPES, REFERENCE_TYPES, load_bundled_catalog,
    )

    entries = load_bundled_catalog()
    groups = [
        {'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None, 'ParameterData': None}
            for code, caption in entries[section].items()
        ]}
        for section, kind in REFERENCE_TYPES.items()
    ]
    prefixes = {spec.code: f'EWS_{spec.account_prefix}_'
                for spec in WORKING_PAPER_SPECS}
    for paper, kind in POSITION_REFERENCE_TYPES.items():
        prefix = prefixes[paper]
        groups.append({'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None,
             'ParameterData': None}
            for code, caption in entries['position_codes'].items()
            if code.startswith(prefix)
        ]})
    return groups


def test_read_reference_uses_reviewed_get_route():
    from spt_desktop.audit_program_api import AuditProgramApi, REFERENCE_PATH

    portal = Portal(read_result={
        'status': 200,
        'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': reference_groups()},
    })
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    groups = api.read_reference()
    expected_types = {group['ReferenceDataType'] for group in reference_groups()}
    assert set(groups) == expected_types
    assert len(expected_types) == 21
    assert 'AUDIT_DATA_REQUEST' in expected_types
    assert 'VALUE_ADDED_TAX_RETURN_ACCOUNT' in expected_types
    script, request = portal.reads[0]
    assert script
    assert request['method'] == 'GET'
    assert request['path'] == REFERENCE_PATH
    assert request['body'] is None
    assert request['origin'] == 'https://coretax.intranet.pajak.go.id'
    assert request['tokenPrefix'] == 'cats-angular-clientuser:'
    assert portal.calls == []


@pytest.mark.parametrize('result', [
    {'status': 500, 'json': {}},
    {'status': 200, 'json': {'IsSuccessful': False, 'ErrorCode': 1}},
    {'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Payload': []}},
    {'error': 'timeout'},
])
def test_read_reference_refuses_unavailable_or_malformed_catalog(result):
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    portal = Portal(read_result=result)
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='reference'):
        api.read_reference()
    assert portal.calls == []

def upload_response(**changes):
    payload = {
        'DocumentTypeCode': 'AUD20053',
        'DocumentTitle': '[AUD20053] Lampiran Pemberitahuan Pemeriksaan',
        'DocumentTypeConfigurationAggregateIdentifier': '732d2025-b914-408e-893a-6dcd57225201',
        'DocumentStatus': 'APPROVED',
        'DocumentClassification': 'STANDARD',
        'BusinessProcess': 'AUDIT',
        'CaseAggregateIdentifier': CASE_ID,
        'AggregateIdentifier': '00000000-0000-4000-8000-000000000099',
        'DocumentNumber': 'DN-SYNTHETIC-1',
        'FileName': 'Lampiran Uji.pdf',
        'Version': 1,
        'DocumentOriginality': 'Original',
        'LanguageId': 'id-ID',
        'ApprovalType': 'Without Approval',
        'Sender': 'Auditor',
    }
    payload.update(changes)
    return {
        'status': 200,
        'json': {'IsSuccessful': True, 'ErrorType': 0, 'ErrorCode': 0,
                 'Message': None, 'Payload': payload},
    }


def test_upload_uses_bound_write_transport_and_exact_captured_multipart_fields():
    import base64
    from spt_desktop.audit_program_api import UPLOAD_PATH

    portal = Portal(result=upload_response())
    api = ready_api(portal)
    assert api.upload(file_bytes=b'%PDF synthetic', filename='Lampiran Uji.pdf',
                      document_number='Nomor Uji', date_text='2026-12-28') == (
        'ok', {'AggregateIdentifier': '00000000-0000-4000-8000-000000000099',
               'FileName': 'Lampiran Uji.pdf', 'DocumentNumber': 'DN-SYNTHETIC-1'})
    assert api.upload_attempted is True and api.dispatch_attempted is False
    script, request = portal.calls[0]
    assert script and 'FormData' in script  # transport is checked by browser tests
    assert request['origin'] == 'https://coretax.intranet.pajak.go.id'
    assert request['tokenPrefix'] == 'cats-angular-clientuser:'
    assert request['path'] == UPLOAD_PATH
    assert request['fileName'] == 'Lampiran Uji.pdf'
    assert request['mimeType'] == 'application/pdf'
    assert request['fileBase64'] == base64.b64encode(b'%PDF synthetic').decode('ascii')
    assert request['fields'] == [
        ['DocumentTypeName', 'AUD20053'], ['DocumentNo', 'Nomor Uji'],
        ['DocumentDate', '2026-12-28'],
        ['DocumentSubject', '[AUD20053] Lampiran Pemberitahuan Pemeriksaan'],
        ['DocumentOriginality', 'Original'], ['DocumentDescription', 'Nomor Uji'],
        ['Recipient', ''], ['DocumentTag', 'Nomor Uji'],
        ['NotesAndComments', 'Nomor Uji'],
        ['Language', 'id-ID'], ['DocumentReceiptDate', '2026-12-28'],
        ['IsTaxpayerDocument', 'false'], ['PicTinNik', ''], ['Action', 'AddDocument'],
        ['RelatedDocumentAggregate', '00000000-0000-0000-0000-000000000000'],
        ['DocumentSender', 'Nomor Uji'], ['Classification', 'STANDARD'],
        ['IsPhysicalDocument', 'false'], ['PhysicalDocStatus', ''], ['UnitCode', ''],
        ['File.DocumentNumber', 'Nomor Uji'], ['File.FileName', 'Lampiran Uji.pdf'],
        ['File.File', {'file': True}], ['File.VersionNumber', ''],
        ['CaseAggregateIdentifier', CASE_ID], ['CaseNumber', ''], ['TaxType', ''],
        ['TaxYear', ''], ['TaxMonth', ''],
        ['DocumentTypeConfigurationAggregateIdentifier',
         '732d2025-b914-408e-893a-6dcd57225201'],
        ['TaxpayerAggregateIdentifier', ''],
    ]
    assert api.save(payload()) == 'ok'  # the form save after upload stays available


def test_upload_dialog_fields_map_exact_captured_multipart_values():
    from spt_desktop.audit_program_api import UPLOAD_PATH

    fields = {
        'document_no': 'Nomor Dokumen Uji',
        'document_date': '2026-12-29', 'receipt_date': '2026-12-30',
        'subject': 'Perihal Uji', 'sender': 'Pengirim Uji',
        'originality': 'Copy', 'description': 'Deskripsi Uji',
        'notes': 'Catatan Uji', 'tag': 'Tag Uji', 'language': 'en-EN',
        'tax_year': '2025', 'tax_month': 'TD.00706',
    }
    portal = Portal(result=upload_response(
        DocumentOriginality='Copy', LanguageId='en-EN'))
    api = ready_api(portal)
    assert api.upload(
        file_bytes=b'%PDF synthetic', filename='Lampiran Uji.pdf',
        document_number='Nomor Uji', upload_fields=fields)[0] == 'ok'
    assert portal.calls[0][1]['path'] == UPLOAD_PATH
    assert portal.calls[0][1]['fields'] == [
        ['DocumentTypeName', 'AUD20053'], ['DocumentNo', 'Nomor Dokumen Uji'],
        ['DocumentDate', '2026-12-29'], ['DocumentSubject', 'Perihal Uji'],
        ['DocumentOriginality', 'Copy'], ['DocumentDescription', 'Deskripsi Uji'],
        ['Recipient', ''], ['DocumentTag', 'Tag Uji'],
        ['NotesAndComments', 'Catatan Uji'], ['Language', 'en-EN'],
        ['DocumentReceiptDate', '2026-12-30'],
        ['IsTaxpayerDocument', 'false'], ['PicTinNik', ''], ['Action', 'AddDocument'],
        ['RelatedDocumentAggregate', '00000000-0000-0000-0000-000000000000'],
        ['DocumentSender', 'Pengirim Uji'], ['Classification', 'STANDARD'],
        ['IsPhysicalDocument', 'false'], ['PhysicalDocStatus', ''], ['UnitCode', ''],
        ['File.DocumentNumber', 'Nomor Dokumen Uji'],
        ['File.FileName', 'Lampiran Uji.pdf'], ['File.File', {'file': True}],
        ['File.VersionNumber', ''], ['CaseAggregateIdentifier', CASE_ID],
        ['CaseNumber', ''], ['TaxType', ''], ['TaxYear', '2025'],
        ['TaxMonth', 'TD.00706'],
        ['DocumentTypeConfigurationAggregateIdentifier',
         '732d2025-b914-408e-893a-6dcd57225201'],
        ['TaxpayerAggregateIdentifier', ''],
    ]


@pytest.mark.parametrize('change', [
    {'document_date': '29-12-2026'}, {'receipt_date': '2026-02-30'},
    {'document_no': ''}, {'subject': ''}, {'sender': ''},
    {'originality': 'Other'}, {'language': 'fr-FR'},
    {'tax_year': '1700'}, {'tax_year': '26'}, {'tax_month': 'Juni'},
    {'originality': ['Original']}, {'language': []}, {'language': {}},
    {'language': None}, {'tax_month': []}, {'tax_month': {'x': 1}},
    {'tax_month': 6}, {'document_no': ['Nomor Uji']}, {'tax_year': 2025},
    {'extra': 'field'},
])
def test_upload_refuses_invalid_dialog_fields_before_transport(change):
    from spt_desktop.audit_program_api import AuditProgramRefused

    fields = {
        'document_no': 'Nomor Uji', 'document_date': '2026-12-29',
        'receipt_date': '2026-12-29', 'subject': 'Perihal Uji',
        'sender': 'Pengirim Uji', 'originality': 'Original',
        'description': '', 'notes': '', 'tag': '', 'language': 'id-ID',
        'tax_year': '', 'tax_month': '',
    }
    fields.update(change)
    if 'extra' in change:
        fields['extra'] = change['extra']
    portal = Portal(result=upload_response())
    api = ready_api(portal)
    with pytest.raises(AuditProgramRefused, match='upload_file'):
        api.upload(file_bytes=b'%PDF synthetic', filename='Lampiran Uji.pdf',
                   document_number='Nomor Uji', upload_fields=fields)
    assert portal.calls == [] and api.upload_attempted is False


@pytest.mark.parametrize(('kwargs', 'reason'), [
    ({'file_bytes': b'', 'filename': 'Lampiran.pdf', 'document_number': 'x'}, 'upload_file'),
    ({'file_bytes': b'x', 'filename': '../Lampiran.pdf', 'document_number': 'x'}, 'upload_file'),
    ({'file_bytes': b'x', 'filename': 'Lampiran.txt', 'document_number': 'x'}, 'upload_type'),
    ({'file_bytes': b'x', 'filename': 'Lampiran.pdf', 'document_number': ' '}, 'upload_file'),
])
def test_upload_refuses_invalid_file_or_label_before_transport(kwargs, reason):
    from spt_desktop.audit_program_api import AuditProgramRefused

    portal = Portal(result=upload_response())
    api = ready_api(portal)
    with pytest.raises(AuditProgramRefused, match=reason):
        api.upload(**kwargs)
    assert portal.calls == [] and api.upload_attempted is False


def test_upload_requires_bound_evidence_and_is_one_shot():
    from spt_desktop.audit_program_api import (
        AuditProgramApi, AuditProgramRefused, AuditProgramWriteNotSent,
    )

    portal = Portal(result=upload_response())
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='binding'):
        api.upload(file_bytes=b'x', filename='Lampiran.pdf', document_number='x')
    api = ready_api(portal)
    portal.write_not_sent = AuditProgramWriteNotSent('frame_changed')
    with pytest.raises(AuditProgramWriteNotSent, match='frame_changed'):
        api.upload(file_bytes=b'x', filename='Lampiran.pdf', document_number='x')
    assert api.upload_attempted is False
    portal.write_not_sent = None
    assert api.upload(file_bytes=b'x', filename='Lampiran Uji.pdf',
                      document_number='x')[0] == 'ok'
    with pytest.raises(AuditProgramRefused, match='already_dispatched'):
        api.upload(file_bytes=b'x', filename='Lampiran Uji.pdf', document_number='x')
    assert len(portal.calls) == 2


@pytest.mark.parametrize('outcome', ['token', 'token_expired', 'origin'])
def test_upload_token_refusal_rolls_back_attempt_marker(outcome):
    portal = Portal(result={'error': outcome})
    api = ready_api(portal)
    assert api.upload(file_bytes=b'x', filename='Lampiran.pdf',
                      document_number='x') == (outcome, None)
    assert api.upload_attempted is False
    portal.result = upload_response()
    assert api.upload(file_bytes=b'x', filename='Lampiran Uji.pdf',
                      document_number='x')[0] == 'ok'


@pytest.mark.parametrize('result', [
    {'status': 200, 'json': {'IsSuccessful': False, 'ErrorCode': 1}},
    {'status': 500, 'json': {}},
    {'status': 200, 'json': {'IsSuccessful': True, 'ErrorType': 1, 'ErrorCode': 0,
                             'Payload': upload_response()['json']['Payload']}},
    {'status': 200, 'json': {'IsSuccessful': True, 'ErrorType': 0, 'ErrorCode': 0,
                             'Payload': None}},
    {'error': 'timeout', 'sent': True},
    {'error': 'transport', 'sent': True},
    {'error': 'response'},
])
def test_upload_response_classification_never_retries(result):
    from spt_desktop.audit_program_api import UPLOAD_PATH

    portal = Portal(result=result)
    api = ready_api(portal)
    outcome, record = api.upload(file_bytes=b'x', filename='Lampiran Uji.pdf',
                                 document_number='x', date_text='2026-12-28')
    expected = 'rejected' if (isinstance(result.get('json'), dict)
                              and result['json'].get('IsSuccessful') is False) else (
        result.get('error', 'http_error' if result.get('status') != 200 else 'malformed'))
    assert outcome == expected and record is None
    assert len(portal.calls) == 1
    assert portal.calls[0][1]['path'] == UPLOAD_PATH


@pytest.mark.parametrize('change', [
    {'CaseAggregateIdentifier': '00000000-0000-4000-8000-000000000098'},
    {'DocumentTypeCode': 'OTHER'},
    {'DocumentTypeConfigurationAggregateIdentifier':
        '00000000-0000-4000-8000-000000000098'},
    {'BusinessProcess': 'OTHER'},
    {'DocumentStatus': 'REJECTED'},
    {'DocumentClassification': 'SECRET'},
    {'DocumentOriginality': 'Copy'},
    {'LanguageId': 'en-EN'},
    {'Version': 2},
    {'AggregateIdentifier': 'not-a-guid'},
    {'FileName': 'Other.pdf'},
    {'FileName': 'Other.txt'},
    {'FileName': 'Lampiran Uji_DN-SYNTHETIC-1.pdf'},
    {'FileName': 'Lampiran Uji_DN-SYNTHETIC-2.pdf'},
    {'FileName': 'Lampiran Uji_DN-SYNTHETIC-1.txt'},
    {'FileName': '../Lampiran Uji_DN-SYNTHETIC-1.pdf'},
    {'FileName': ''},
    {'DocumentNumber': ''},
])
def test_upload_success_requires_exact_captured_payload_evidence(change):
    from spt_desktop.audit_program_api import _upload_response_outcome

    result = upload_response(**change)
    outcome, _status, record = _upload_response_outcome(
        result, CASE_ID, 'Lampiran Uji.pdf')
    assert outcome == 'malformed' and record is None


@pytest.mark.parametrize(('change', 'expected'), [
    ({'CaseAggregateIdentifier': '00000000-0000-4000-8000-000000000098'}, 'case_binding'),
    ({'DocumentTypeCode': 'OTHER'}, 'document_type'),
    ({'DocumentTypeConfigurationAggregateIdentifier':
        '00000000-0000-4000-8000-000000000098'}, 'document_type_configuration'),
    ({'BusinessProcess': 'OTHER'}, 'business_process'),
    ({'DocumentStatus': 'REJECTED'}, 'document_status'),
    ({'DocumentClassification': 'SECRET'}, 'document_classification'),
    ({'DocumentOriginality': 'Copy'}, 'document_originality'),
    ({'LanguageId': 'en-EN'}, 'language'),
    ({'Version': 2}, 'version'),
    ({'AggregateIdentifier': 'not-a-guid'}, 'aggregate_identifier'),
    ({'FileName': 'Other.pdf'}, 'file_name'),
    ({'DocumentNumber': ''}, 'document_number'),
])
def test_upload_malformed_payload_reason_is_fixed_and_reviewed(change, expected):
    from spt_desktop.audit_program_api import _upload_response_rejection
    from spt_desktop.diagnostics import ENUMS

    reason = _upload_response_rejection(
        upload_response(**change), CASE_ID, 'Lampiran Uji.pdf')
    assert reason == expected
    assert reason in ENUMS['audit_program_upload_malformed_reason']


def test_upload_malformed_envelope_reason_is_fixed_and_reviewed():
    from spt_desktop.audit_program_api import _upload_response_rejection
    from spt_desktop.diagnostics import ENUMS

    cases = [
        ({'status': 200, 'json': None}, 'response'),
        ({'status': 200, 'json': {'IsSuccessful': 'true', 'ErrorCode': 0,
                                  'ErrorType': 0, 'Payload': {}}}, 'is_successful'),
        ({'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 1,
                                  'ErrorType': 0, 'Payload': {}}}, 'error_code'),
        ({'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0,
                                  'ErrorType': 1, 'Payload': {}}}, 'error_type'),
        ({'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0,
                                  'ErrorType': 0, 'Payload': None}}, 'payload'),
    ]
    for result, expected in cases:
        reason = _upload_response_rejection(result, CASE_ID, 'Lampiran Uji.pdf')
        assert reason == expected
        assert reason in ENUMS['audit_program_upload_malformed_reason']
    assert _upload_response_rejection(
        {'status': 200, 'json': {'IsSuccessful': False}}, CASE_ID,
        'Lampiran Uji.pdf') is None


def test_upload_malformed_diagnostic_records_fixed_reason(monkeypatch):
    from spt_desktop import audit_program_api as api_module

    recorded = []
    monkeypatch.setattr(api_module.diagnostics, 'record',
                        lambda event, **fields: recorded.append((event, fields)))
    api = ready_api(Portal(result={
        'status': 200, 'json': {'IsSuccessful': True, 'ErrorCode': 0,
                                'ErrorType': 0, 'Payload': None}}))
    outcome, record = api.upload(file_bytes=b'x', filename='Lampiran Uji.pdf',
                                 document_number='x', date_text='2026-12-28')
    assert outcome == 'malformed' and record is None
    assert recorded[-1][0] == 'audit_program.api_call'
    assert recorded[-1][1]['audit_program_upload_malformed_reason'] == 'payload'


def test_upload_accepts_verified_rename_tied_to_response_document_number():
    from spt_desktop.audit_program_api import _upload_response_outcome

    result = upload_response(
        DocumentNumber='DN20261798526918574448',
        FileName='Lampiran Uji_DN20261798526918574448.pdf')
    outcome, _status, record = _upload_response_outcome(
        result, CASE_ID, 'Lampiran Uji.pdf')
    assert outcome == 'ok'
    assert record == {
        'AggregateIdentifier': '00000000-0000-4000-8000-000000000099',
        'FileName': 'Lampiran Uji_DN20261798526918574448.pdf',
        'DocumentNumber': 'DN20261798526918574448',
    }


@pytest.mark.parametrize(('stored', 'expected'), [
    ('Lampiran Uji.pdf', True),
    ('Lampiran Uji_DN20261798526918574448.pdf', True),
    ('Other.pdf', False),
    ('Lampiran Uji_other.pdf', False),
    ('Lampiran Uji_DN-SYNTHETIC-1.pdf', False),
    ('Lampiran Uji_DNabc.pdf', False),
    ('Lampiran Uji_DN20261798526918574448.txt', False),
    (None, False),
])
def test_upload_row_name_matches_only_original_or_captured_rename(stored, expected):
    from spt_desktop.audit_program_api import upload_row_name_matches

    assert upload_row_name_matches(stored, 'Lampiran Uji.pdf') is expected


def test_upload_script_errors_before_fetch_refuse_without_dispatch_marker():
    from spt_desktop.audit_program_api import AuditProgramRefused

    for error in ('file', 'request'):
        portal = Portal(result={'error': error})
        api = ready_api(portal)
        with pytest.raises(AuditProgramRefused, match='upload_request'):
            api.upload(file_bytes=b'x', filename='Lampiran.pdf', document_number='x')
        assert api.upload_attempted is False


def test_lampiran_row_accepts_legacy_and_upload_identities_only():
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    for row in (
            {'DocumentNumber': 'Synthetic-1', 'SupportingDocumentName': 'Synthetic.pdf'},
            {'DocumentNumber': 'Synthetic-1', 'SupportingDocument': 'Synthetic.pdf',
             'SupportingDocumentName': 'Synthetic.pdf',
             'SupportingDocumentAggregateIdentifier':
                 '00000000-0000-4000-8000-000000000099'}):
        record = payload()
        record['Data']['Lampirans'] = [row]
        validate_save_payload(record)
    for row in (
            {'DocumentNumber': 'Synthetic-1'},
            {'DocumentNumber': 'Synthetic-1', 'SupportingDocumentName': 'Synthetic.pdf',
             'Unexpected': 'x'},
            {'DocumentNumber': 'Synthetic-1', 'SupportingDocumentName': 7}):
        record = payload()
        record['Data']['Lampirans'] = [row]
        with pytest.raises(AuditProgramRefused, match='row'):
            validate_save_payload(record)
