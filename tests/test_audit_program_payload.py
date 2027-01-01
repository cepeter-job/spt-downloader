"""Synthetic coverage of complete Audit Program Simpan payload construction."""

import copy

import pytest


CASE_ID = '00000000-0000-4000-8000-000000000001'
SUB_PROCESS_ID = '00000000-0000-4000-8000-000000000002'
COMPONENT_ID = '00000000-0000-4000-8000-000000000003'
WORKFLOW_STEP_ID = '00000000-0000-4000-8000-000000000004'
CASE_URL = (
    'https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/' + CASE_ID
)


def view_payload():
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
        'DetailTujuanTeknikDanProsedurPemeriksaans': [
            {'ActivityPurpose': 'Loaded purpose', 'AuditTechniques1s': ['AUDIT_TECHNIQUES_14'],
             'AuditProcedures1': 'Loaded procedure'},
        ],
        'IdentifikasiMasalahDanPosYangDiperiksas': [
            {'AccountTypeNormalOther': 'OTHER', 'AccountRemarksNormalOther': 'Loaded other'},
        ],
        'NamaBukuCatatanDanDokumenYangDipinjams': [
            {'DocumentRequiredBasedOnAuditProgram': 'Loaded document', 'Remark': None},
        ],
        'Lampirans': [
            {'DocumentNumber': 'SYNTHETIC-1', 'SupportingDocumentName': 'Loaded attachment'},
        ],
    })
    return {
        'CaseAggregateIdentifier': CASE_ID,
        'CaseSubProcessIdentifier': SUB_PROCESS_ID,
        'FormId': 'FC I.02.1_FORM002',
        'Data': data,
        'Portal': False,
    }


def draft(**changes):
    from spt_desktop.audit_program import AuditDraft, AuditPosition

    paper = 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa'
    values = {
        'case_url': CASE_URL,
        'document_version': 'Normal',
        'purpose': 'Menguji Kepatuhan',
        'period_start': '2025-01',
        'period_end': '2025-12',
        'working_papers': (paper,),
        'positions': (AuditPosition(paper, 'SPT PPh Badan Rupiah',
                                    'EWS_ICT_CI_GTS_TOT01_ACC01'),),
    }
    values.update(changes)
    return AuditDraft(**values)


def test_preserved_data_fields_excludes_only_overlay_fields():
    from spt_desktop.audit_program_payload import (
        _PLAN_COLLECTIONS, _URAIAN_COLLECTIONS, preserved_data_fields,
    )

    preserved = preserved_data_fields(view_payload())
    assert preserved['Taxpayer'] == 'Synthetic taxpayer'
    assert preserved['Tin'] == '0000000000000000'
    assert preserved['Lampirans'] == [
        {'DocumentNumber': 'SYNTHETIC-1', 'SupportingDocumentName': 'Loaded attachment'},
    ]
    assert preserved['IdentifikasiMasalahDanPosYangDiperiksas'] == [
        {'AccountTypeNormalOther': 'OTHER', 'AccountRemarksNormalOther': 'Loaded other'},
    ]
    for key in ('StartTaxablePeriod', 'EndTaxablePeriod',
                'WorkingPaperTypeSelectionNormals', 'WorkingPaperTypeSelection001s',
                'NamaBukuCatatanDanDokumenYangDipinjams',
                'DetailTujuanTeknikDanProsedurPemeriksaans',
                next(iter(_PLAN_COLLECTIONS.values())),
                next(iter(_URAIAN_COLLECTIONS.values()))):
        assert key not in preserved


def test_overlay_digest_is_deterministic_and_key_order_independent():
    from spt_desktop.audit_program_payload import overlay_digest

    first = view_payload()
    second = view_payload()
    second['Data'] = dict(reversed(list(second['Data'].items())))
    assert overlay_digest(first) == overlay_digest(second)


def test_overlay_digest_ignores_preserved_fields_outside_guarded_scope():
    from spt_desktop.audit_program_payload import overlay_digest

    loaded = view_payload()
    baseline = overlay_digest(loaded)
    loaded['Data']['Lampirans'] = []
    loaded['Data']['IdentifikasiMasalahDanPosYangDiperiksas'] = []
    assert overlay_digest(loaded) == baseline


@pytest.mark.parametrize('change', [
    'plan_row', 'uraian_row', 'borrow_row', 'detail_row', 'revision_row',
    'taxpayer', 'tin', 'period', 'selection',
])
def test_overlay_digest_detects_drift_in_guarded_scope(change):
    from spt_desktop.audit_program_payload import overlay_digest

    loaded = view_payload()
    baseline = overlay_digest(loaded)
    if change == 'plan_row':
        loaded['Data'][
            'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
        ].append({'ReturnSheetType2Normal': 'ICT_RCITR',
                  'TaxReturnsAccounts2Normal': 'EWS_ICT_CI_GTS_TOT01_ACC02'})
    elif change == 'uraian_row':
        loaded['Data'][
            'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
        ][0]['AuditMethods2A'] = 'AUDIT_METHODS_01'
    elif change == 'borrow_row':
        loaded['Data']['NamaBukuCatatanDanDokumenYangDipinjams'].append(
            {'DocumentRequiredBasedOnAuditProgram': 'Synthetic extra', 'Remark': None})
    elif change == 'detail_row':
        loaded['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'][0][
            'AuditProcedures1'] = 'Synthetic changed procedure'
    elif change == 'revision_row':
        loaded['Data']['WorkingPaperTypeSelectionReviseds'] = ['WP_VAT_VAT']
    elif change == 'taxpayer':
        loaded['Data']['Taxpayer'] = 'Synthetic changed taxpayer'
    elif change == 'tin':
        loaded['Data']['Tin'] = '0000000000000001'
    elif change == 'period':
        loaded['Data']['StartTaxablePeriod'] = '01012024'
    else:
        loaded['Data']['WorkingPaperTypeSelectionNormals'] = ['WP_VAT_VAT']
    assert overlay_digest(loaded) != baseline


def test_overlay_diff_detects_added_removed_and_changed_rows():
    from spt_desktop.audit_program_payload import overlay_diff, overlay_snapshot

    baseline = overlay_snapshot(view_payload())
    assert overlay_diff(baseline, overlay_snapshot(view_payload())) == {
        'added': 0, 'removed': 0, 'changed': 0}
    fresh = view_payload()
    fresh['Data'][
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
    ].append({'ReturnSheetType2Normal': 'ICT_RCITR',
              'TaxReturnsAccounts2Normal': 'EWS_ICT_CI_GTS_TOT01_ACC02'})
    fresh['Data'][
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
    ][0]['AuditMethods2A'] = 'AUDIT_METHODS_01'
    fresh['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] = []
    fresh['Data']['WorkingPaperTypeSelectionNormals'] = ['WP_ICT_CI_GTS', 'WP_VAT_VAT']
    fresh['Data']['StartTaxablePeriod'] = '01012024'
    diff = overlay_diff(baseline, overlay_snapshot(fresh))
    assert diff == {'added': 2, 'removed': 1, 'changed': 2}
    assert all(type(value) is int for value in diff.values())


def test_overlay_diff_refuses_malformed_snapshots():
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import overlay_diff, overlay_snapshot

    baseline = overlay_snapshot(view_payload())
    with pytest.raises(AuditProgramRefused, match='overlay'):
        overlay_diff(baseline, {})
    with pytest.raises(AuditProgramRefused, match='overlay'):
        overlay_diff(None, baseline)


def test_builder_overlays_reviewed_fields_and_preserves_loaded_data():
    from spt_desktop.audit_program import AuditDetail, AuditDocument
    from spt_desktop.audit_program_payload import build_save_payload
    from spt_desktop.audit_program_api import validate_save_payload

    loaded = view_payload()
    original = copy.deepcopy(loaded)
    position = draft().positions[0]
    from dataclasses import replace

    updated = draft(
        positions=(replace(
            position, objective='Synthetic objective', method='Langsung',
            technique='Wawancara; AUDIT_TECHNIQUES_14\nInspeksi',
            procedure='Synthetic procedure', assignee='Synthetic assignee',
        ),),
        documents_to_borrow=(
            AuditDocument('Synthetic book', 'Synthetic remark'),
            AuditDocument('Synthetic note'),
        ),
        detail_rows=(AuditDetail('Changed purpose', 'Konfirmasi', 'Changed procedure'),),
    )
    envelope = build_save_payload(loaded, WORKFLOW_STEP_ID, COMPONENT_ID, updated)
    validate_save_payload(envelope)
    assert loaded == original
    assert envelope['CaseAggregateIdentifier'] == CASE_ID
    assert envelope['CaseSubProcessIdentifier'] == SUB_PROCESS_ID
    assert envelope['workflowComponentIdentifier'] == COMPONENT_ID
    assert envelope['WorkflowStepIdentifier'] == WORKFLOW_STEP_ID
    data = envelope['Data']
    assert data['Taxpayer'] == 'Synthetic taxpayer'
    assert data['Tin'] == '0000000000000000'
    assert data['StartTaxablePeriod'] == '01012025'
    assert data['EndTaxablePeriod'] == '12122025'
    assert data['WorkingPaperTypeSelectionNormals'] == ['WP_ICT_CI_GTS']
    assert data['WorkingPaperTypeSelection001s'] == ['WP_ICT_CI_GTS']
    assert data['IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] == [
        {'ReturnSheetType2Normal': 'ICT_RCITR',
         'TaxReturnsAccounts2Normal': 'EWS_ICT_CI_GTS_TOT01_ACC01'},
    ]
    assert data['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] == [{
        'ReturnSheetType2A': 'ICT_RCITR',
        'TaxReturnsAccounts2A': 'EWS_ICT_CI_GTS_TOT01_ACC01',
        'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount2A': 'Synthetic objective',
        'AuditMethods2A': 'AUDIT_METHODS_01',
        'AuditTechnique2As': ['AUDIT_TECHNIQUES_14', 'AUDIT_TECHNIQUES_11'],
        'AuditProcedures2A': 'Synthetic procedure',
        'PersonInCharge2A': 'Synthetic assignee',
    }]
    assert data['DetailTujuanTeknikDanProsedurPemeriksaans'] == [
        {'ActivityPurpose': 'Changed purpose',
         'AuditTechniques1s': ['AUDIT_TECHNIQUES_10'],
         'AuditProcedures1': 'Changed procedure'},
    ]
    assert data['IdentifikasiMasalahDanPosYangDiperiksas'] == [
        {'AccountTypeNormalOther': 'OTHER', 'AccountRemarksNormalOther': 'Loaded other'},
    ]
    assert data['NamaBukuCatatanDanDokumenYangDipinjams'] == [
        {'DocumentRequiredBasedOnAuditProgram': 'Synthetic book',
         'Remark': 'Synthetic remark'},
        {'DocumentRequiredBasedOnAuditProgram': 'Synthetic note', 'Remark': None},
    ]
    assert data['Lampirans'] == [
        {'DocumentNumber': 'SYNTHETIC-1', 'SupportingDocumentName': 'Loaded attachment'},
    ]


def test_builder_maps_bundled_method_alias_to_synced_code():
    from dataclasses import replace

    from spt_desktop.audit_program_catalog import load_bundled_catalog
    from spt_desktop.audit_program_payload import build_save_payload

    catalog = copy.deepcopy(load_bundled_catalog())
    catalog['methods']['AUDIT_METHODS_01'] = 'Secara langsung'
    base = draft()
    changed = draft(positions=(replace(base.positions[0], method='Langsung'),))
    envelope = build_save_payload(
        view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID, changed, catalog=catalog)
    row = envelope['Data'][
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
    ][0]
    assert row['AuditMethods2A'] == 'AUDIT_METHODS_01'


def test_builder_removes_only_exact_staged_lampiran_identities():
    from spt_desktop.audit_program_payload import build_save_payload
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload

    removed = {'DocumentNumber': 'SYNTHETIC-1',
               'SupportingDocumentName': 'remove.pdf',
               'SupportingDocumentAggregateIdentifier':
                   '00000000-0000-4000-8000-0000000000a1'}
    kept = {'DocumentNumber': 'SYNTHETIC-2',
            'SupportingDocumentName': 'keep.pdf',
            'SupportingDocumentAggregateIdentifier':
                '00000000-0000-4000-8000-0000000000a2'}
    legacy = {'DocumentNumber': 'SYNTHETIC-3',
              'SupportingDocumentName': 'legacy.pdf'}
    from spt_desktop.audit_program_payload import lampiran_row_fingerprint

    identity = {'document_number': removed['DocumentNumber'],
                'filename': removed['SupportingDocumentName'],
                'aggregate_id': removed['SupportingDocumentAggregateIdentifier'],
                'fingerprint': lampiran_row_fingerprint(removed)}
    loaded = view_payload()
    loaded['Data']['Lampirans'] = [copy.deepcopy(removed), copy.deepcopy(kept),
                                   copy.deepcopy(legacy)]
    envelope = build_save_payload(
        loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft(),
        remove_attachments=[identity])
    validate_save_payload(envelope)
    assert envelope['Data']['Lampirans'] == [kept, legacy]
    assert loaded['Data']['Lampirans'] == [removed, kept, legacy]

    # Each identity field must match the live row; any mismatch fails closed.
    for change in (
            {'document_number': 'OTHER'},
            {'filename': 'other.pdf'},
            {'aggregate_id': '00000000-0000-4000-8000-0000000000a9'},
            {'fingerprint': '0' * 64}):
        with pytest.raises(AuditProgramRefused, match='lampiran'):
            build_save_payload(
                loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft(),
                remove_attachments=[{**identity, **change}])

    # The complete targeted row fingerprint binds SupportingDocument too.
    changed = copy.deepcopy(loaded)
    changed['Data']['Lampirans'][0]['SupportingDocument'] = 'changed.pdf'
    with pytest.raises(AuditProgramRefused, match='lampiran'):
        build_save_payload(
            changed, WORKFLOW_STEP_ID, COMPONENT_ID, draft(),
            remove_attachments=[identity])

    # Duplicate identities and malformed removal collections fail closed.
    with pytest.raises(AuditProgramRefused, match='lampiran'):
        build_save_payload(
            loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft(),
            remove_attachments=[identity, identity])
    with pytest.raises(AuditProgramRefused, match='lampiran'):
        build_save_payload(
            loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft(),
            remove_attachments='not-a-list')
    # Ambiguous live rows sharing an identity or aggregate are refused.
    for second_row in (
            copy.deepcopy(removed),
            {**kept, 'SupportingDocumentAggregateIdentifier':
                removed['SupportingDocumentAggregateIdentifier']}):
        ambiguous = view_payload()
        ambiguous['Data']['Lampirans'] = [copy.deepcopy(removed), second_row]
        with pytest.raises(AuditProgramRefused, match='lampiran'):
            build_save_payload(
                ambiguous, WORKFLOW_STEP_ID, COMPONENT_ID, draft(),
                remove_attachments=[identity])


def test_builder_maps_all_reviewed_working_papers_and_clears_other_normal_rows():
    from spt_desktop.audit_program import AuditPosition
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS, validate_save_payload
    from spt_desktop.audit_program_payload import (
        _PLAN_COLLECTIONS, _URAIAN_COLLECTIONS,
        _WORKING_PAPER_CODES, _WORKING_PAPER_SUFFIX, build_save_payload,
    )

    account_prefixes = {spec.code: spec.account_prefix for spec in WORKING_PAPER_SPECS}
    assert set(_WORKING_PAPER_CODES.values()) == set(_PLAN_COLLECTIONS) == set(_URAIAN_COLLECTIONS)
    for label, code in _WORKING_PAPER_CODES.items():
        loaded = view_payload()
        # The display-only selection posts the loaded record's own selection,
        # so each scenario loads a record whose selection is that paper.
        loaded['Data']['WorkingPaperTypeSelectionNormals'] = [code]
        loaded['Data']['WorkingPaperTypeSelection001s'] = [code]
        position = AuditPosition(
            label, 'ICT_RCITR', f'EWS_{account_prefixes[code]}_TOT01_ACC01',
        )
        envelope = build_save_payload(
            loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft(working_papers=(label,), positions=(position,)),
        )
        validate_save_payload(envelope)
        suffix = _WORKING_PAPER_SUFFIX[code]
        assert envelope['Data']['WorkingPaperTypeSelectionNormals'] == [code]
        assert envelope['Data'][_PLAN_COLLECTIONS[code]] == [{
            f'ReturnSheetType{suffix}Normal': 'ICT_RCITR',
            f'TaxReturnsAccounts{suffix}Normal': position.position,
        }]
        assert envelope['Data'][_URAIAN_COLLECTIONS[code]][0][f'ReturnSheetType{suffix}A'] == 'ICT_RCITR'
        if code != 'WP_ICT_CI_GTS':
            assert envelope['Data'][_PLAN_COLLECTIONS['WP_ICT_CI_GTS']] == []


def test_builder_maps_empty_optional_fields_to_none_and_empty_list():
    from spt_desktop.audit_program_api import validate_save_payload
    from spt_desktop.audit_program_payload import build_save_payload

    envelope = build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID, draft())
    validate_save_payload(envelope)
    row = envelope['Data'][
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
    ][0]
    assert row['PurposeToAuditTaxReturnAccountOrSubsidiaryAccount2A'] is None
    assert row['AuditMethods2A'] is None
    assert row['AuditTechnique2As'] == []
    assert row['AuditProcedures2A'] is None
    assert row['PersonInCharge2A'] is None
    assert envelope['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] == []
    assert envelope['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'] == []


def test_detail_rows_round_trip_through_load_and_payload():
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDetail
    from spt_desktop.audit_program_api import validate_save_payload
    from spt_desktop.audit_program_payload import (
        _DETAIL_COLLECTION, build_save_payload, draft_from_view_payload,
    )

    draft = draft_from_view_payload(view_payload(), CASE_URL)
    assert draft.detail_rows == (
        AuditDetail('Loaded purpose', 'Wawancara', 'Loaded procedure'),)
    envelope = build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID, draft)
    validate_save_payload(envelope)
    assert envelope['Data'][_DETAIL_COLLECTION] == [
        {'ActivityPurpose': 'Loaded purpose',
         'AuditTechniques1s': ['AUDIT_TECHNIQUES_14'],
         'AuditProcedures1': 'Loaded procedure'},
    ]
    changed = replace(draft, detail_rows=(AuditDetail('Tujuan', '', ''),))
    envelope = build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID, changed)
    validate_save_payload(envelope)
    assert envelope['Data'][_DETAIL_COLLECTION] == [
        {'ActivityPurpose': 'Tujuan', 'AuditTechniques1s': [], 'AuditProcedures1': None},
    ]


@pytest.mark.parametrize('factory', [
    lambda: [{'ActivityPurpose': '  ', 'AuditTechniques1s': [], 'AuditProcedures1': None}],
    lambda: [{'ActivityPurpose': 'Tujuan', 'AuditTechniques1s': ['UNKNOWN'], 'AuditProcedures1': None}],
    lambda: [{'ActivityPurpose': 'Tujuan', 'AuditTechniques1s': ['AUDIT_TECHNIQUES_14', 'AUDIT_TECHNIQUES_14'],
              'AuditProcedures1': None}],
    lambda: [{'ActivityPurpose': 'Tujuan', 'AuditTechniques1s': [], 'AuditProcedures1': None,
              'Unexpected': True}],
])
def test_loader_refuses_malformed_detail_rows(factory):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    loaded['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'] = factory()
    with pytest.raises(AuditProgramRefused, match='(row|mapping)'):
        draft_from_view_payload(loaded, CASE_URL)


@pytest.mark.parametrize(('changes', 'reason'), [
    ({'case_url': CASE_URL.replace(CASE_ID, '00000000-0000-4000-8000-000000000099')}, 'case_binding'),
    ({'case_url': 'https://example.com/case-management/id-ID/case-routing/' + CASE_ID}, 'case'),
    ({'document_version': 'Perubahan'}, 'profile'),
    ({'purpose': 'Other'}, 'profile'),
    ({'working_papers': ()}, 'papers'),
    ({'working_papers': ('Unknown paper',)}, 'mapping'),
    ({'period_start': '2025-12', 'period_end': '2025-01'}, 'period'),
    ({'period_start': '2025-00'}, 'period'),
    ({'positions': ()}, 'position'),
])
def test_builder_refuses_unsupported_profile_or_header(changes, reason):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    with pytest.raises(AuditProgramRefused, match=reason):
        build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID, draft(**changes))


@pytest.mark.parametrize(('changes', 'reason'), [
    ({'return_type': 'Unknown return type'}, 'mapping'),
    ({'position': 'EWS_ICT_PI_TOT01_ACC01'}, 'position'),
    ({'position': 'EWS_ICT_CI_GTS_TOT01_ACC01 '}, 'position'),
    ({'method': 'Unknown method'}, 'mapping'),
    ({'technique': 'Unknown technique'}, 'mapping'),
])
def test_builder_refuses_unknown_position_mappings(changes, reason):
    from dataclasses import replace

    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    base = draft()
    changed = draft(positions=(replace(base.positions[0], **changes),))
    with pytest.raises(AuditProgramRefused, match=reason):
        build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID, changed)


@pytest.mark.parametrize(('detail', 'reason'), [
    ({'purpose': '  ', 'technique': '', 'procedure': ''}, 'row'),
    ({'purpose': 'Tujuan', 'technique': 'Unknown technique', 'procedure': ''}, 'mapping'),
])
def test_builder_refuses_invalid_detail_rows(detail, reason):
    from spt_desktop.audit_program import AuditDetail
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    changed = draft(detail_rows=(AuditDetail(**detail),))
    with pytest.raises(AuditProgramRefused, match=reason):
        build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID, changed)


def test_builder_refuses_position_for_unselected_paper():
    from spt_desktop.audit_program import AuditPosition
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    position = AuditPosition(
        'Kertas Kerja Pajak Pertambahan Nilai', 'VAT_VATR', 'EWS_VAT_VAT_TOT01_ACC01',
    )
    with pytest.raises(AuditProgramRefused, match='position'):
        build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID,
                           draft(positions=(position,)))


@pytest.mark.parametrize('change', ['case', 'sub_process', 'form', 'portal', 'data_keys', 'extra_key'])
def test_builder_refuses_incomplete_or_mismatched_view_payload(change):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    loaded = view_payload()
    if change == 'case':
        loaded['CaseAggregateIdentifier'] = 'not-a-guid'
    elif change == 'sub_process':
        loaded['CaseSubProcessIdentifier'] = 'not-a-guid'
    elif change == 'form':
        loaded['FormId'] = 'OTHER'
    elif change == 'portal':
        loaded['Portal'] = True
    elif change == 'data_keys':
        loaded['Data'].pop('Lampirans')
    else:
        loaded['Unexpected'] = True
    with pytest.raises(AuditProgramRefused, match='view_shape'):
        build_save_payload(loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft())


def test_builder_refuses_non_empty_revision_collection_from_loaded_record():
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    loaded = view_payload()
    loaded['Data']['WorkingPaperTypeSelectionReviseds'] = ['WP_VAT_VAT']
    with pytest.raises(AuditProgramRefused, match='profile'):
        build_save_payload(loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft())


@pytest.mark.parametrize(('field', 'value'), [
    ('DocumentVersioning', 'Perubahan'),
    ('AuditPurpose', 'OTHER'),
])
def test_builder_refuses_unsupported_loaded_profile(field, value):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    loaded = view_payload()
    loaded['Data'][field] = value
    with pytest.raises(AuditProgramRefused, match='profile'):
        build_save_payload(loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft())


def test_loader_maps_loaded_form_record_back_to_editable_draft():
    from spt_desktop.audit_program import AuditDocument
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    loaded['Data']['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] = [{
        'ReturnSheetType2A': 'ICT_RCITR',
        'TaxReturnsAccounts2A': 'EWS_ICT_CI_GTS_TOT01_ACC01',
        'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount2A': 'Synthetic objective',
        'AuditMethods2A': 'AUDIT_METHODS_01',
        'AuditTechnique2As': ['AUDIT_TECHNIQUES_14', 'AUDIT_TECHNIQUES_11'],
        'AuditProcedures2A': 'Synthetic procedure',
        'PersonInCharge2A': 'Synthetic assignee',
    }]
    loaded['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'] = []
    loaded['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] = [
        {'DocumentRequiredBasedOnAuditProgram': 'Synthetic book',
         'Remark': 'Synthetic remark'},
        {'DocumentRequiredBasedOnAuditProgram': 'Synthetic note', 'Remark': None},
    ]
    loaded['Data']['Lampirans'] = []
    result = draft_from_view_payload(loaded, CASE_URL)
    assert result.case_url == CASE_URL
    assert result.document_version == 'Normal'
    assert result.purpose == 'Menguji Kepatuhan'
    assert (result.period_start, result.period_end) == ('2025-01', '2025-12')
    assert result.working_papers == ('Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',)
    assert len(result.positions) == 1
    position = result.positions[0]
    assert position.return_type == 'SPT PPh Badan Rupiah'
    assert position.position == 'EWS_ICT_CI_GTS_TOT01_ACC01'
    assert position.objective == 'Synthetic objective'
    assert position.method == 'Langsung'
    assert position.technique == 'Wawancara; Inspeksi'
    assert position.procedure == 'Synthetic procedure'
    assert position.assignee == 'Synthetic assignee'
    assert result.documents_to_borrow == (
        AuditDocument('Synthetic book', 'Synthetic remark'),
        AuditDocument('Synthetic note', ''),
    )


def test_loader_tolerates_duplicate_live_rows_for_repair():
    """A live form that already contains duplicate rows loads into the editor
    flagged for repair; the strict refusal stays at posting time."""
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    plan_row = {'ReturnSheetType2Normal': 'ICT_RCITR',
                'TaxReturnsAccounts2Normal': 'EWS_ICT_CI_GTS_TOT01_ACC01'}
    uraian_row = {'ReturnSheetType2A': 'ICT_RCITR',
                  'TaxReturnsAccounts2A': 'EWS_ICT_CI_GTS_TOT01_ACC01',
                  'PurposeToAuditTaxReturnAccountOrSubsidiaryAccount2A': None,
                  'AuditMethods2A': None, 'AuditTechnique2As': [],
                  'AuditProcedures2A': None, 'PersonInCharge2A': None}
    loaded['Data']['IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] = [
        plan_row, dict(plan_row)]
    loaded['Data']['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] = [
        uraian_row, dict(uraian_row)]
    result = draft_from_view_payload(loaded, CASE_URL)
    assert len(result.positions) == 2
    assert all(position.position == 'EWS_ICT_CI_GTS_TOT01_ACC01'
               for position in result.positions)


@pytest.mark.parametrize('value', [
    None,
    {'document': 'Synthetic book', 'remark': ''},
    [{'DocumentRequiredBasedOnAuditProgram': 'Synthetic book', 'Remark': None, 'Extra': None}],
    [{'DocumentRequiredBasedOnAuditProgram': None, 'Remark': None}],
    [{'DocumentRequiredBasedOnAuditProgram': '   ', 'Remark': None}],
])
def test_loader_refuses_malformed_borrow_documents(value):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    loaded['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] = value
    with pytest.raises(AuditProgramRefused, match='row'):
        draft_from_view_payload(loaded, CASE_URL)


def test_builder_refuses_blank_borrow_document():
    from spt_desktop.audit_program import AuditDocument
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    with pytest.raises(AuditProgramRefused, match='row'):
        build_save_payload(
            view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID,
            draft(documents_to_borrow=(AuditDocument('   ', 'Synthetic remark'),)),
        )


def test_borrow_document_captions_map_to_canonical_codes_and_load_back_unchanged():
    from spt_desktop.audit_program import AuditDocument, borrow_document_label
    from spt_desktop.audit_program_api import validate_save_payload
    from spt_desktop.audit_program_payload import (
        build_save_payload, draft_from_view_payload,
    )

    code = 'AUDIT_DATA_REQUEST_ADR01'
    caption = borrow_document_label(code)
    assert caption != code
    loaded = view_payload()
    loaded['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] = [
        {'DocumentRequiredBasedOnAuditProgram': code, 'Remark': None},
    ]
    result = draft_from_view_payload(loaded, CASE_URL)
    assert result.documents_to_borrow == (AuditDocument(code, ''),)
    envelope = build_save_payload(
        loaded, WORKFLOW_STEP_ID, COMPONENT_ID,
        draft(documents_to_borrow=(
            AuditDocument(caption, 'Synthetic remark'),)),
    )
    validate_save_payload(envelope)
    assert envelope['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] == [
        {'DocumentRequiredBasedOnAuditProgram': code,
         'Remark': 'Synthetic remark'},
    ]


def test_loader_allows_empty_positions_and_refuses_bad_bindings():
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    loaded['Data']['IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] = []
    loaded['Data']['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'] = []
    assert draft_from_view_payload(loaded, CASE_URL).positions == ()
    with pytest.raises(AuditProgramRefused, match='case_binding'):
        draft_from_view_payload(loaded, CASE_URL.replace(CASE_ID, '00000000-0000-4000-8000-000000000099'))
    bad_period = view_payload()
    bad_period['Data']['StartTaxablePeriod'] = '31122025'
    with pytest.raises(AuditProgramRefused, match='period'):
        draft_from_view_payload(bad_period, CASE_URL)
    bad_paper = view_payload()
    bad_paper['Data']['WorkingPaperTypeSelectionNormals'] = ['WP_UNKNOWN']
    bad_paper['Data']['WorkingPaperTypeSelection001s'] = ['WP_UNKNOWN']
    with pytest.raises(AuditProgramRefused, match='profile'):
        draft_from_view_payload(bad_paper, CASE_URL)


def test_loader_maps_blank_form_to_a_new_program_draft():
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    data = loaded['Data']
    data['WorkingPaperTypeSelectionNormals'] = []
    data['WorkingPaperTypeSelection001s'] = []
    for key in data:
        if key.startswith(('IdentifikasiMasalah', 'UraianIdentifikasi')):
            data[key] = []
    data['NamaBukuCatatanDanDokumenYangDipinjams'] = []
    draft = draft_from_view_payload(loaded, CASE_URL)
    assert draft.working_papers == () and draft.positions == ()
    assert draft.documents_to_borrow == ()


def test_blank_form_start_builds_a_payload_but_refuses_an_empty_draft():
    from spt_desktop.audit_program_api import AuditProgramRefused, validate_save_payload
    from spt_desktop.audit_program_payload import build_save_payload

    loaded = view_payload()
    data = loaded['Data']
    data['WorkingPaperTypeSelectionNormals'] = []
    data['WorkingPaperTypeSelection001s'] = []
    # Inbound blank start: once the draft has positions, the payload build
    # overlays the reviewed selection and the outgoing envelope passes the
    # strict outbound validation.
    envelope = build_save_payload(loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft())
    validate_save_payload(envelope)
    assert envelope['Data']['WorkingPaperTypeSelectionNormals'] == ['WP_ICT_CI_GTS']
    # Outbound: a draft with zero positions is still refused at save/post as
    # before APG-02.
    with pytest.raises(AuditProgramRefused, match='position'):
        build_save_payload(loaded, WORKFLOW_STEP_ID, COMPONENT_ID, draft(positions=()))


def test_builder_refuses_a_draft_selection_that_differs_from_the_loaded_record():
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import build_save_payload

    # The display-only selection posts the loaded record's own selection: a
    # draft that narrowed or widened it is refused before dispatch.
    with pytest.raises(AuditProgramRefused, match='papers'):
        build_save_payload(view_payload(), WORKFLOW_STEP_ID, COMPONENT_ID,
                           draft(working_papers=('Kertas Kerja Pajak Pertambahan Nilai',)))


def test_loader_refuses_contradictory_selection_lists():
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    loaded['Data']['WorkingPaperTypeSelection001s'] = ['WP_VAT_VAT']
    with pytest.raises(AuditProgramRefused, match='profile'):
        draft_from_view_payload(loaded, CASE_URL)


@pytest.mark.parametrize('collection', [
    'IdentifikasiMasalahDanPosSptPpnYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPpnYangDiperiksas',
])
def test_loader_refuses_nonempty_unselected_reviewed_collection(collection):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    loaded['Data'][collection] = [{'synthetic': 'drift'}]
    with pytest.raises(AuditProgramRefused, match='profile'):
        draft_from_view_payload(loaded, CASE_URL)


@pytest.mark.parametrize('collection', [
    'IdentifikasiMasalahDanPosSptPpnYangDiperiksas',
    'UraianIdentifikasiMasalahDanPosSptPpnYangDiperiksas',
])
def test_loader_refuses_malformed_unselected_reviewed_collection(collection):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import draft_from_view_payload

    loaded = view_payload()
    loaded['Data'][collection] = {'synthetic': 'drift'}
    with pytest.raises(AuditProgramRefused, match='collection'):
        draft_from_view_payload(loaded, CASE_URL)


def test_merged_live_reload_collections_reach_outgoing_payload():
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDetail, AuditDocument, merge_live_reload
    from spt_desktop.audit_program_payload import build_save_payload, draft_from_view_payload

    loaded = view_payload()
    baseline = draft_from_view_payload(loaded, CASE_URL)
    current = replace(
        baseline,
        documents_to_borrow=(
            replace(baseline.documents_to_borrow[0], remark='Local remark'),),
        detail_rows=(
            replace(baseline.detail_rows[0], procedure='Local procedure'),),
    )
    live = replace(
        baseline,
        documents_to_borrow=(
            baseline.documents_to_borrow + (AuditDocument('Live added'),)),
        detail_rows=(
            baseline.detail_rows + (AuditDetail('Live added detail', '', 'Live procedure'),)),
    )
    merged = merge_live_reload(current, baseline, live)
    envelope = build_save_payload(loaded, WORKFLOW_STEP_ID, COMPONENT_ID, merged)
    data = envelope['Data']
    assert data['NamaBukuCatatanDanDokumenYangDipinjams'] == [
        {'DocumentRequiredBasedOnAuditProgram': 'Loaded document', 'Remark': 'Local remark'},
        {'DocumentRequiredBasedOnAuditProgram': 'Live added', 'Remark': None},
    ]
    assert data['DetailTujuanTeknikDanProsedurPemeriksaans'] == [
        {'ActivityPurpose': 'Loaded purpose',
         'AuditTechniques1s': ['AUDIT_TECHNIQUES_14'],
         'AuditProcedures1': 'Local procedure'},
        {'ActivityPurpose': 'Live added detail',
         'AuditTechniques1s': [],
         'AuditProcedures1': 'Live procedure'},
    ]
