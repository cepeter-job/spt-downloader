"""Synthetic coverage of the reviewed Audit Program Simpan API boundary."""

import pytest


CASE_ID = '00000000-0000-4000-8000-000000000001'
SUB_PROCESS_ID = '00000000-0000-4000-8000-000000000002'
COMPONENT_ID = '00000000-0000-4000-8000-000000000003'
WORKFLOW_STEP_ID = '00000000-0000-4000-8000-000000000004'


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
        return self.read_result

    def evaluate_write(self, script, request):
        self.calls.append((script, request))
        if self.write_not_sent is not None:
            raise self.write_not_sent
        if self.write_error is not None:
            raise self.write_error
        return self.result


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

    empty = payload()
    empty['Data']['WorkingPaperTypeSelectionNormals'] = []
    empty['Data']['WorkingPaperTypeSelection001s'] = []
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(empty)

    revision = payload()
    revision['Data']['WorkingPaperTypeSelectionReviseds'] = ['WP_VAT_VAT']
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(revision)

    changed = payload()
    changed['Data']['DocumentVersioning'] = 'Perubahan'
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(changed)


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
    from spt_desktop.audit_program_api import AuditProgramApi, SAVE_PATH

    portal = Portal()
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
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
    from spt_desktop.audit_program_api import AuditProgramApi

    portal = Portal(result)
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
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


def test_save_refuses_binding_before_dispatch():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    portal = Portal(guard_error=RuntimeError('changed'))
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='binding'):
        api.save(payload())
    assert portal.calls == []
    assert api.dispatch_attempted is False


def test_save_returns_uncertain_after_dispatch_exception_without_retry():
    from spt_desktop.audit_program_api import AuditProgramApi

    portal = Portal(write_error=RuntimeError('transport'))
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    assert api.save(payload()) == 'uncertain'
    assert len(portal.calls) == 1
    assert api.dispatch_attempted is True


def test_save_returns_uncertain_when_post_guard_fails():
    from spt_desktop.audit_program_api import AuditProgramApi

    portal = Portal(guard_after_error=RuntimeError('changed'))
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    assert api.save(payload()) == 'uncertain'
    assert len(portal.calls) == 1


def test_save_honors_stop_before_dispatch():
    from spt_desktop.audit_program_api import AuditProgramApi

    portal = Portal()

    def stop():
        raise RuntimeError('stopped')

    api = AuditProgramApi(portal, stop, CASE_ID)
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


def test_save_pre_dispatch_refusal_keeps_previous_marker():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramWriteNotSent

    portal = Portal(write_not_sent=AuditProgramWriteNotSent('frame_changed'))
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramWriteNotSent, match='frame_changed'):
        api.save(payload())
    assert api.dispatch_attempted is False
    assert len(portal.calls) == 1

    api.dispatch_attempted = True
    with pytest.raises(AuditProgramWriteNotSent, match='frame_changed'):
        api.save(payload())
    assert api.dispatch_attempted is True


def test_view_refuses_read_transport_error():
    from spt_desktop.audit_program_api import AuditProgramApi, AuditProgramRefused

    portal = Portal(read_error=RuntimeError('transport'))
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    with pytest.raises(AuditProgramRefused, match='view'):
        api.view(SUB_PROCESS_ID, WORKFLOW_STEP_ID)
    assert portal.calls == []
    assert portal.reads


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


def test_guid_comparisons_ignore_hex_case():
    from spt_desktop.audit_program_api import AuditProgramApi

    portal = Portal()
    api = AuditProgramApi(portal, lambda: None, CASE_ID.upper())
    record = payload()
    record['CaseAggregateIdentifier'] = CASE_ID.upper()
    assert api.save(record) == 'ok'
    assert portal.calls[0][1]['body'] is record


@pytest.mark.parametrize('outcome', ['token', 'token_expired', 'origin'])
def test_save_token_refusal_rolls_back_attempt_marker(outcome):
    from spt_desktop.audit_program_api import AuditProgramApi

    portal = Portal(result={'error': outcome})
    api = AuditProgramApi(portal, lambda: None, CASE_ID)
    assert api.save(payload()) == outcome
    assert api.dispatch_attempted is False
    assert len(portal.calls) == 1
