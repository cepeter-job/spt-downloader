"""Synthetic coverage of Audit Program reference catalogs and catalog-aware mapping."""

import copy
from datetime import datetime

import pytest


CASE_ID = '00000000-0000-4000-8000-000000000001'
SUB_PROCESS_ID = '00000000-0000-4000-8000-000000000002'
CASE_URL = (
    'https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/' + CASE_ID
)


def reference_payload(entries=None):
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS
    from spt_desktop.audit_program_catalog import (
        POSITION_REFERENCE_TYPES, REFERENCE_TYPES, load_bundled_catalog,
    )

    entries = entries or load_bundled_catalog()
    payload = [
        {'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None, 'ParameterData': None}
            for code, caption in entries[section].items()
        ]}
        for section, kind in REFERENCE_TYPES.items()
    ]
    prefixes = {spec.code: f'EWS_{spec.account_prefix}_'
                for spec in WORKING_PAPER_SPECS}
    position_codes = entries.get('position_codes', {})
    for paper, kind in POSITION_REFERENCE_TYPES.items():
        prefix = prefixes[paper]
        payload.append({'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None,
             'ParameterData': None}
            for code, caption in position_codes.items() if code.startswith(prefix)
        ]})
    return payload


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
    })
    return {
        'CaseAggregateIdentifier': CASE_ID,
        'CaseSubProcessIdentifier': SUB_PROCESS_ID,
        'FormId': 'FC I.02.1_FORM002',
        'Data': data,
        'Portal': False,
    }


def test_bundled_catalog_matches_reviewed_defaults():
    from spt_desktop.audit_program import DOCUMENT_VERSIONS, WORKING_PAPERS
    from spt_desktop.audit_program_catalog import SECTIONS, load_bundled_catalog

    entries = load_bundled_catalog()
    assert set(entries) == set(SECTIONS)
    assert tuple(entries['working_papers'].values()) == WORKING_PAPERS
    assert tuple(entries['document_versions'].values()) == DOCUMENT_VERSIONS
    assert entries['audit_purposes']['COMPLIANCE'] == 'Menguji Kepatuhan'
    assert entries['methods']['AUDIT_METHODS_01'] == 'Langsung'
    assert entries['techniques']['AUDIT_TECHNIQUES_14'] == 'Wawancara'
    assert entries['position_codes']['EWS_SDT_SD_TOT01_ACC01'] == (
        'Surat berharga berupa Cek dan Bilyet Giro')
    assert entries['borrow_documents']['AUDIT_DATA_REQUEST_ADR01'] == (
        'SPT Tahunan PPh Badan beserta lampiran dan SSP')
    assert len(entries['position_codes']) == 578
    assert len(entries['borrow_documents']) == 32


def test_reference_types_cover_all_position_groups_and_borrow_documents():
    from spt_desktop.audit_program_catalog import (
        POSITION_REFERENCE_TYPES, REFERENCE_TYPE_NAMES, REFERENCE_TYPES,
    )

    assert len(POSITION_REFERENCE_TYPES) == 14
    assert len(REFERENCE_TYPE_NAMES) == 21
    assert set(POSITION_REFERENCE_TYPES.values()) <= set(REFERENCE_TYPE_NAMES)
    assert REFERENCE_TYPES['borrow_documents'] == 'AUDIT_DATA_REQUEST'
    assert 'AUDIT_DATA_REQUEST' in REFERENCE_TYPE_NAMES


def test_position_catalog_choices_preserve_duplicate_captions_and_resolve():
    from spt_desktop.audit_program import (
        AuditPosition, next_free_position, position_choice_options, position_label,
        resolve_position_value,
    )
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    catalog = load_bundled_catalog()
    paper = 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa'
    options = position_choice_options(paper, catalog)
    labels = {code: label for label, code in options}
    assert len(labels) == len(options) == 50
    assert labels['EWS_ICT_CI_GTS_TOT01_ACC08'] == (
        'Biaya_Lainnya (EWS_ICT_CI_GTS_TOT01_ACC08)')
    assert labels['EWS_ICT_CI_GTS_TOT01_ACC24'] == (
        'Biaya_Lainnya (EWS_ICT_CI_GTS_TOT01_ACC24)')
    assert all(code.startswith('EWS_ICT_CI_GTS_') for code in labels)
    from collections import Counter

    paper_captions = {code: caption for code, caption in catalog['position_codes'].items()
                      if code.startswith('EWS_ICT_CI_GTS_')}
    counts = Counter(paper_captions.values())
    for code, label in labels.items():
        expected = paper_captions[code]
        if counts[expected] > 1:
            expected = f'{expected} ({code})'
        assert label == expected
        assert position_label(code, paper, catalog) == label
        assert resolve_position_value(label, paper, catalog) == code
        assert resolve_position_value(code, paper, catalog) == code
    assert resolve_position_value('EWS_ICT_CI_GTS_UNKNOWN', paper, catalog) == (
        'EWS_ICT_CI_GTS_UNKNOWN')

    owned = (AuditPosition(paper, 'SPT PPh Badan Rupiah', options[0][1]),)
    assert next_free_position(paper, owned, catalog) == options[1][1]
    used = tuple(AuditPosition(paper, 'SPT PPh Badan Rupiah', code)
                 for _label, code in options)
    assert next_free_position(paper, used, catalog) is None


def test_borrow_document_choices_map_readable_captions_and_legacy_text():
    from spt_desktop.audit_program import (
        borrow_document_label, borrow_document_options, resolve_borrow_document,
    )
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    catalog = load_bundled_catalog()
    options = borrow_document_options(catalog)
    code = 'AUDIT_DATA_REQUEST_ADR01'
    caption = 'SPT Tahunan PPh Badan beserta lampiran dan SSP'
    assert len(options) == 32
    assert options == tuple(sorted(options, key=lambda item: (item.casefold(), item)))
    assert caption in options
    assert borrow_document_label(code, catalog) == caption
    assert borrow_document_label(caption, catalog) == caption
    assert borrow_document_label('Legacy free text', catalog) == 'Legacy free text'
    assert resolve_borrow_document(caption, catalog) == code
    assert resolve_borrow_document(code, catalog) == code
    assert resolve_borrow_document('Legacy free text', catalog) == 'Legacy free text'


def test_catalog_entries_preserves_repeated_position_captions(monkeypatch):
    from collections import Counter

    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import (
        catalog_entries, load_bundled_catalog, parse_reference,
    )

    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    entries = load_bundled_catalog()
    result = catalog_entries(
        parse_reference(reference_payload(entries)), now=datetime(2026, 1, 1))
    assert result == entries
    duplicate = next(caption for caption, count in Counter(
        entries['position_codes'].values()).items() if count > 1)
    assert sum(caption == duplicate
               for caption in result['position_codes'].values()) > 1
    assert records == []


def test_bundled_return_type_codes_decode():
    from spt_desktop.audit_program_catalog import load_bundled_catalog
    from spt_desktop.audit_program_payload import _decode_return_type, _return_code

    # Only the captured codes with literal in-repo evidence are bundled; the
    # remaining captured RETURN_SHEET_TYPE codes stay sync-only until their
    # captions are recorded, and every bundled code must decode both ways.
    entries = load_bundled_catalog()['return_sheet_types']
    assert entries == {
        'ICT_RCITR': 'SPT PPh Badan Rupiah',
        'ICT_DCITR': 'SPT Pajak Penghasilan Badan Dolar',
        'ICT_WITR': 'SPT Masa PPh Pasal 21/26',
        'ICT_WTR': 'SPT Masa PPh Unifikasi',
        'VAT_VATR': 'SPT Masa PPN',
    }
    for code, caption in entries.items():
        assert _decode_return_type(code) == caption
        assert _return_code(caption, 'WP_SDT_SD') == code


def test_parse_reference_and_catalog_entries_round_trip():
    from spt_desktop.audit_program_catalog import (
        catalog_entries, load_bundled_catalog, parse_reference,
    )

    groups = parse_reference(reference_payload())
    assert catalog_entries(groups) == load_bundled_catalog()


def test_catalog_entries_filters_expired_reference_rows():
    from spt_desktop.audit_program_catalog import (
        REFERENCE_TYPES, catalog_entries, load_bundled_catalog, parse_reference,
    )

    entries = load_bundled_catalog()
    payload = reference_payload(entries)
    for group in payload:
        if group['ReferenceDataType'] == REFERENCE_TYPES['methods']:
            group['Details'][0]['ValidTo'] = '2020-01-01T00:00:00'
    groups = parse_reference(payload)
    result = catalog_entries(groups, now=datetime(2026, 1, 1))
    assert 'AUDIT_METHODS_01' not in result['methods']
    assert result['methods'] == {'AUDIT_METHODS_02': 'Tidak langsung'}


@pytest.mark.parametrize('valid_to', [
    '2020-01-01T00:00:00Z',
    '2020-01-01T00:00:00+07:00',
    '2020-01-01T00:00:00-05:30',
    '2020-01-01T00:00:00',
])
def test_catalog_expiry_compares_timezone_aware_stamps(valid_to):
    from spt_desktop.audit_program_catalog import (
        REFERENCE_TYPES, catalog_entries, load_bundled_catalog, parse_reference,
    )

    entries = load_bundled_catalog()
    payload = reference_payload(entries)
    for group in payload:
        if group['ReferenceDataType'] == REFERENCE_TYPES['methods']:
            group['Details'][0]['ValidTo'] = valid_to
    groups = parse_reference(payload)
    result = catalog_entries(groups, now=datetime(2026, 1, 1))
    assert result['methods'] == {'AUDIT_METHODS_02': 'Tidak langsung'}


def test_catalog_future_utc_stamp_stays_live():
    from spt_desktop.audit_program_catalog import (
        catalog_entries, load_bundled_catalog, parse_reference,
    )

    groups = parse_reference(reference_payload(load_bundled_catalog()))
    result = catalog_entries(groups, now=datetime(2026, 1, 1))
    assert result['methods'] == load_bundled_catalog()['methods']


def test_catalog_sync_skips_invalid_entry_with_section_diagnostic(monkeypatch):
    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import (
        REFERENCE_TYPES, catalog_entries, load_bundled_catalog, parse_reference,
    )

    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    payload = reference_payload(load_bundled_catalog())
    for group in payload:
        if group['ReferenceDataType'] == REFERENCE_TYPES['techniques']:
            group['Details'][0]['CodeDescription'] = 'x' * 351
    result = catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    assert 'AUDIT_TECHNIQUES_01' not in result['techniques']
    assert len(result['techniques']) == 16
    assert records == [(
        'audit_program.catalog_entry_skipped',
        {'level': 'WARNING', 'audit_program_catalog_section': 'techniques',
         'audit_program_catalog_skipped': 1},
    )]


def test_catalog_sync_quarantines_stale_caption_reuse(monkeypatch):
    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import (
        REFERENCE_TYPES, catalog_entries, load_bundled_catalog, parse_reference,
    )

    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    payload = reference_payload(load_bundled_catalog())
    for group in payload:
        if group['ReferenceDataType'] == REFERENCE_TYPES['techniques']:
            group['Details'][0]['CodeDescription'] = 'Wawancara'
    result = catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    # 'Wawancara' is now claimed by two distinct codes: the whole ambiguous
    # mapping is quarantined instead of keeping the first claim.
    assert 'AUDIT_TECHNIQUES_01' not in result['techniques']
    assert 'AUDIT_TECHNIQUES_14' not in result['techniques']
    assert len(result['techniques']) == 15
    assert records[0][0] == 'audit_program.catalog_entry_skipped'
    assert records[0][1]['audit_program_catalog_section'] == 'techniques'
    assert records[0][1]['audit_program_catalog_skipped'] == 2


def test_catalog_sync_quarantine_is_order_independent(monkeypatch):
    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import (
        REFERENCE_TYPES, catalog_entries, load_bundled_catalog, parse_reference,
    )

    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    payload = reference_payload(load_bundled_catalog())
    for group in payload:
        if group['ReferenceDataType'] == REFERENCE_TYPES['techniques']:
            # One caption reused under a second code, and one code claiming a
            # second caption: both conflicts must quarantine identically
            # regardless of the response order.
            group['Details'][0]['CodeDescription'] = 'Wawancara'
            group['Details'].append({'Code': 'AUDIT_TECHNIQUES_13',
                                     'CodeDescription': 'Teknik tambahan sintetis',
                                     'ValidTo': None, 'ParameterData': None})
    forward = catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    forward_records = list(records)
    records.clear()
    for group in payload:
        group['Details'].reverse()
    backward = catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    backward_records = list(records)
    assert forward == backward
    assert sorted(forward['techniques'].items()) == sorted(backward['techniques'].items())
    assert 'AUDIT_TECHNIQUES_01' not in forward['techniques']
    assert 'AUDIT_TECHNIQUES_13' not in forward['techniques']
    assert 'AUDIT_TECHNIQUES_14' not in forward['techniques']
    assert len(forward['techniques']) == 14
    assert forward_records == backward_records
    assert forward_records[0][1]['audit_program_catalog_skipped'] == 4


def test_catalog_sync_exact_duplicates_collapse(monkeypatch):
    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import (
        REFERENCE_TYPES, catalog_entries, load_bundled_catalog, parse_reference,
    )

    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    payload = reference_payload(load_bundled_catalog())
    for group in payload:
        if group['ReferenceDataType'] == REFERENCE_TYPES['techniques']:
            group['Details'].append(copy.deepcopy(group['Details'][0]))
    result = catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    assert result['techniques'] == load_bundled_catalog()['techniques']
    assert records[0][1]['audit_program_catalog_section'] == 'techniques'
    assert records[0][1]['audit_program_catalog_skipped'] == 1


def test_catalog_section_without_live_entries_refuses_with_section(monkeypatch):
    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import (
        REFERENCE_TYPES, AuditCatalogError, catalog_entries, load_bundled_catalog,
        parse_reference,
    )

    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    payload = reference_payload(load_bundled_catalog())
    for group in payload:
        if group['ReferenceDataType'] == REFERENCE_TYPES['methods']:
            for detail in group['Details']:
                detail['ValidTo'] = '2020-01-01T00:00:00Z'
    with pytest.raises(AuditCatalogError, match='catalog') as caught:
        catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    assert caught.value.section == 'methods'
    assert records[-1] == (
        'audit_program.catalog_section_failed',
        {'level': 'ERROR', 'audit_program_catalog_section': 'methods',
         'audit_program_catalog_skipped': 2},
    )


def test_catalog_error_without_section_keeps_fixed_reason():
    from spt_desktop.audit_program_catalog import AuditCatalogError

    error = AuditCatalogError('catalog')
    assert error.reason == 'catalog'
    assert error.section is None


@pytest.mark.parametrize('payload', [
    None,
    [],
    [{'ReferenceDataType': 'WORKING_PAPER_TYPE', 'Details': []}],
    [{'ReferenceDataType': 'WORKING_PAPER_TYPE', 'Details': [{'Code': 'bad code'}]}],
])
def test_parse_reference_refuses_malformed_or_incomplete_payload(payload):
    from spt_desktop.audit_program_catalog import AuditCatalogError, parse_reference

    with pytest.raises(AuditCatalogError, match='catalog'):
        parse_reference(payload)


def test_save_catalog_round_trips_and_keeps_bundled_defaults(tmp_path):
    from spt_desktop.audit_program_catalog import (
        load_bundled_catalog, load_catalog, save_catalog,
    )

    entries = load_bundled_catalog()
    changed = copy.deepcopy(entries)
    changed['methods']['AUDIT_METHODS_01'] = 'Langsung diperbarui'
    save_catalog(tmp_path, changed)
    assert load_catalog(tmp_path)['methods']['AUDIT_METHODS_01'] == 'Langsung diperbarui'
    assert load_catalog(tmp_path)['working_papers'] == entries['working_papers']


def test_save_catalog_refuses_incomplete_entries(tmp_path):
    from spt_desktop.audit_program_catalog import AuditCatalogError, save_catalog

    with pytest.raises(AuditCatalogError, match='catalog'):
        save_catalog(tmp_path, {'methods': {'AUDIT_METHODS_01': 'Langsung'}})
    assert not (tmp_path / 'audit-program-catalog.json').exists()


def custom_catalog():
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    entries = copy.deepcopy(load_bundled_catalog())
    entries['working_papers']['WP_ICT_CI_GTS'] = 'Kertas Kerja Umum Sintetis'
    entries['return_sheet_types']['ICT_RCITR'] = 'SPT Badan Sintetis'
    entries['methods']['AUDIT_METHODS_01'] = 'Metode Sintetis'
    entries['techniques']['AUDIT_TECHNIQUES_14'] = 'Teknik Sintetis'
    return entries


def test_reconcile_refuses_unidentified_old_caption_even_if_new_contains_it():
    import copy
    from spt_desktop.audit_program import (
        AuditCatalogError, AuditDraft, reconcile_draft_catalog,
    )
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    old = load_bundled_catalog()
    new = copy.deepcopy(old)
    new['working_papers']['WP_ICT_CI_GTS'] = 'Caption only in new catalog'
    draft = AuditDraft(
        document_version=old['document_versions']['Normal'],
        purpose=old['audit_purposes']['COMPLIANCE'],
        working_papers=('Caption only in new catalog',),
    )
    with pytest.raises(AuditCatalogError, match='catalog'):
        reconcile_draft_catalog(draft, old, new)


def test_draft_validation_uses_supplied_catalog():
    from spt_desktop.audit_program import (
        AuditDraft, AuditDraftError, AuditPosition, validate_draft,
    )

    catalog = custom_catalog()
    paper = 'Kertas Kerja Umum Sintetis'
    draft = AuditDraft(
        case_url=CASE_URL, document_version='Normal', purpose='Menguji Kepatuhan',
        period_start='2025-01', period_end='2025-12', working_papers=(paper,),
        positions=(AuditPosition(paper, 'SPT Badan Sintetis', 'EWS_ICT_CI_GTS_TOT01_ACC01'),),
    )
    validate_draft(draft, catalog=catalog)
    with pytest.raises(AuditDraftError, match='papers'):
        validate_draft(draft)


def test_payload_mapping_uses_supplied_catalog_captions():
    from spt_desktop.audit_program import AuditDraft, AuditPosition
    from spt_desktop.audit_program_payload import build_save_payload, draft_from_view_payload

    catalog = custom_catalog()
    paper = 'Kertas Kerja Umum Sintetis'
    draft = AuditDraft(
        case_url=CASE_URL, document_version='Normal', purpose='Menguji Kepatuhan',
        period_start='2025-01', period_end='2025-12', working_papers=(paper,),
        positions=(AuditPosition(
            paper, 'SPT Badan Sintetis', 'EWS_ICT_CI_GTS_TOT01_ACC01',
            method='Metode Sintetis', technique='Teknik Sintetis',
        ),),
    )
    envelope = build_save_payload(
        view_payload(), '00000000-0000-4000-8000-000000000004',
        '00000000-0000-4000-8000-000000000003', draft, catalog=catalog,
    )
    data = envelope['Data']
    assert data['WorkingPaperTypeSelectionNormals'] == ['WP_ICT_CI_GTS']
    row = data['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'][0]
    assert row['ReturnSheetType2A'] == 'ICT_RCITR'
    assert row['AuditMethods2A'] == 'AUDIT_METHODS_01'
    assert row['AuditTechnique2As'] == ['AUDIT_TECHNIQUES_14']

    loaded = view_payload()
    loaded['Data']['UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'][0].update({
        'AuditMethods2A': 'AUDIT_METHODS_01',
        'AuditTechnique2As': ['AUDIT_TECHNIQUES_14'],
    })
    result = draft_from_view_payload(loaded, CASE_URL, catalog=catalog)
    assert result.working_papers == (paper,)
    assert result.positions[0].return_type == 'SPT Badan Sintetis'
    assert result.positions[0].method == 'Metode Sintetis'
    assert result.positions[0].technique == 'Teknik Sintetis'
