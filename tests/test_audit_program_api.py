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
    def __init__(self, result=None, *, guard_error=None, write_error=None, guard_after_error=None):
        self.result = result if result is not None else {
            'status': 200,
            'json': {'IsSuccessful': True, 'ErrorCode': 0, 'Message': None,
                     'Payload': None, 'DocumentId': None},
        }
        self.guard_error = guard_error
        self.write_error = write_error
        self.guard_after_error = guard_after_error
        self.guards = 0
        self.calls = []

    def guard(self):
        self.guards += 1
        if self.guards == 1 and self.guard_error is not None:
            raise self.guard_error
        if self.guards > 1 and self.guard_after_error is not None:
            raise self.guard_after_error
        return {}

    def evaluate_write(self, script, request):
        self.calls.append((script, request))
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

    revision = payload()
    revision['Data']['WorkingPaperTypeSelectionReviseds'] = ['WP_VAT_VAT']
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(revision)

    changed = payload()
    changed['Data']['DocumentVersioning'] = 'Perubahan'
    with pytest.raises(AuditProgramRefused, match='profile'):
        validate_save_payload(changed)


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
