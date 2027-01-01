"""Synthetic coverage of audit program draft boundaries."""

import json
from datetime import datetime

import pytest

from spt_desktop.audit_program import AuditDocument, AuditPosition


CASE_URL = (
    'https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
    '00000000-0000-4000-8000-000000000001'
)


def synthetic_sections():
    """One complete synthetic catalog with no bundled-catalog dependency."""
    return {
        'working_papers': {'WP_A': 'Kertas Kerja Sintetis'},
        'return_sheet_types': {'TYPE_A': 'Caption A', 'TYPE_B': 'Caption B'},
        'methods': {'METHOD_A': 'Metode Sintetis'},
        'techniques': {'TECH_A': 'Teknik Sintetis'},
        'document_versions': {'Normal': 'Normal'},
        'audit_purposes': {'COMPLIANCE': 'Menguji Kepatuhan'},
        'position_codes': {'EWS_ICT_CI_GTS_TOT01_ACC01': 'Pos sintetis'},
        'borrow_documents': {'AUDIT_DATA_REQUEST_ADR01': 'Dokumen sintetis'},
    }


def synthetic_reference(sections):
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS
    from spt_desktop.audit_program_catalog import (
        POSITION_REFERENCE_TYPES, REFERENCE_TYPES,
    )

    payload = [
        {'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None,
             'ParameterData': None}
            for code, caption in sections[section].items()]}
        for section, kind in REFERENCE_TYPES.items()
    ]
    prefixes = {spec.code: f'EWS_{spec.account_prefix}_'
                for spec in WORKING_PAPER_SPECS}
    position_codes = sections.get('position_codes', {})
    for paper, kind in POSITION_REFERENCE_TYPES.items():
        prefix = prefixes[paper]
        payload.append({'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None,
             'ParameterData': None}
            for code, caption in position_codes.items() if code.startswith(prefix)
        ]})
    return payload


def draft():
    from spt_desktop.audit_program import AuditDraft, AuditPosition, WORKING_PAPERS

    paper = WORKING_PAPERS[0]
    return AuditDraft(
        case_url=CASE_URL,
        document_version='Normal',
        purpose='Menguji Kepatuhan',
        period_start='2025-01',
        period_end='2025-12',
        working_papers=(paper,),
        positions=(AuditPosition(paper, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01',
                                 procedure='Baris 1\nBaris 2'),),
        business_process='Catatan sintetis',
        documents_to_borrow=(
            AuditDocument('Buku besar sintetis', 'Salinan sintetis'),
            AuditDocument('Catatan rapat sintetis'),
        ),
    )


def test_draft_round_trips_and_overwrites_existing_draft(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import load_draft, save_draft

    path = tmp_path / 'draft.json'
    original = draft()
    save_draft(path, original)
    assert load_draft(path) == original
    record = json.loads(path.read_text(encoding='utf-8'))
    assert record['schema_version'] == 2
    assert record['document_version'] == {'code': 'Normal', 'caption': 'Normal'}
    assert record['working_papers'] == [
        {'code': 'WP_SDT_SD', 'caption': 'Kertas Kerja Bea Meterai'}]
    assert record['positions'][0]['return_type'] == {'code': 'ICT_RCITR', 'caption': 'SPT PPh Badan Rupiah'}
    assert isinstance(record['catalog_digest'], str) and len(record['catalog_digest']) == 64
    assert record['documents_to_borrow'] == [
        {'document': 'Buku besar sintetis', 'remark': 'Salinan sintetis'},
        {'document': 'Catatan rapat sintetis', 'remark': ''},
    ]

    updated = replace(original, document_version='Perubahan Selanjutnya',
                      purpose='Menguji Kepatuhan')
    save_draft(path, updated)
    assert load_draft(path) == updated
    assert list(tmp_path.iterdir()) == [path]


def test_v1_draft_file_loads_and_resaves_as_schema_version_2(tmp_path):
    from spt_desktop.audit_program import draft_to_record, load_draft, save_draft

    original = draft()
    record = {'schema_version': 1, **draft_to_record(original)}
    path = tmp_path / 'draft.json'
    path.write_text(json.dumps(record), encoding='utf-8')
    assert load_draft(path) == original
    save_draft(path, original)
    reloaded = json.loads(path.read_text(encoding='utf-8'))
    assert reloaded['schema_version'] == 2
    assert reloaded['document_version'] == {'code': 'Normal', 'caption': 'Normal'}


def test_v2_round_trip_resolves_captions_by_code(tmp_path):
    import copy

    from spt_desktop.audit_program import load_draft, save_draft

    path = tmp_path / 'draft.json'
    original = draft()
    save_draft(path, original)
    record = json.loads(path.read_text(encoding='utf-8'))
    renamed = copy.deepcopy(record)
    renamed['document_version'] = {'code': 'Normal', 'caption': 'Caption lama'}
    renamed['working_papers'] = [{'code': 'WP_SDT_SD', 'caption': 'Kertas Kerja lama'}]
    path.write_text(json.dumps(renamed), encoding='utf-8')
    loaded = load_draft(path)
    assert loaded.document_version == 'Normal'
    assert loaded.working_papers == ('Kertas Kerja Bea Meterai',)
    assert loaded == original


def test_v2_detail_rows_round_trip_through_technique_code_pairs(tmp_path):
    import copy

    from dataclasses import replace

    from spt_desktop.audit_program import AuditDetail, load_draft, save_draft

    path = tmp_path / 'draft.json'
    original = replace(draft(), detail_rows=(
        AuditDetail('Tujuan sintetis', 'Wawancara; Konfirmasi', 'Prosedur sintetis'),))
    save_draft(path, original)
    record = json.loads(path.read_text(encoding='utf-8'))
    assert record['detail_rows'] == [
        {'purpose': 'Tujuan sintetis',
         'technique': [
             {'code': 'AUDIT_TECHNIQUES_14', 'caption': 'Wawancara'},
             {'code': 'AUDIT_TECHNIQUES_10', 'caption': 'Konfirmasi'}],
         'procedure': 'Prosedur sintetis'}]
    # A stale stored caption still resolves by its authoritative code.
    renamed = copy.deepcopy(record)
    renamed['detail_rows'][0]['technique'][0]['caption'] = 'Caption lama'
    path.write_text(json.dumps(renamed), encoding='utf-8')
    assert load_draft(path) == original


def test_v2_load_refuses_detail_techniques_without_stable_codes(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDetail, AuditDraftError, load_draft, save_draft,
    )

    path = tmp_path / 'draft.json'
    save_draft(path, replace(draft(), detail_rows=(
        AuditDetail('Tujuan sintetis', 'Wawancara', ''),)))
    record = json.loads(path.read_text(encoding='utf-8'))
    # A stored non-null code that left the catalog refuses the load.
    record['detail_rows'][0]['technique'] = [
        {'code': 'AUDIT_TECHNIQUES_REMOVED', 'caption': 'Wawancara'}]
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='detail'):
        load_draft(path)

    # A caption-only pair could silently remap after catalog drift, so it
    # refuses too even when the caption matches no current entry.
    record = json.loads(path.read_text(encoding='utf-8'))
    record['detail_rows'][0]['technique'] = [{'code': None, 'caption': 'Wawancara'}]
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='detail'):
        load_draft(path)


def test_v2_save_refuses_detail_technique_tokens_outside_the_catalog(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDetail, AuditDraftError, save_draft

    with pytest.raises(AuditDraftError, match='detail'):
        save_draft(tmp_path / 'draft.json', replace(draft(), detail_rows=(
            AuditDetail('Tujuan sintetis', 'Teknik tak dikenal', ''),)))


def test_v2_load_refuses_codes_missing_from_catalog(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['working_papers'] = [{'code': 'WP_REMOVED', 'caption': 'Kertas Kerja lama'}]
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='papers'):
        load_draft(path)

    record = json.loads((tmp_path / 'draft.json').read_text(encoding='utf-8'))
    record['document_version'] = {'code': 'Removed', 'caption': 'Normal'}
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='version'):
        load_draft(path)


def test_v2_load_refuses_missing_non_null_codes(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['purpose'] = {'code': 'PURPOSE_REMOVED', 'caption': 'Tujuan sintetis'}
    record['positions'][0]['method'] = {
        'code': 'AUDIT_METHODS_REMOVED', 'caption': 'Langsung'}
    record['positions'][0]['technique'] = [
        {'code': 'AUDIT_TECHNIQUES_REMOVED', 'caption': 'Wawancara'}]
    path.write_text(json.dumps(record), encoding='utf-8')
    # A stored non-null code that left the catalog refuses the load; it never
    # falls back to the stored caption, which a refreshed catalog can reuse
    # for another code ('Wawancara' belongs to AUDIT_TECHNIQUES_14 here).
    with pytest.raises(AuditDraftError, match='code'):
        load_draft(path)


def test_v2_load_refuses_null_code_caption_matching_the_catalog(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['purpose'] = {'code': None, 'caption': 'Menguji Kepatuhan'}
    record['positions'][0]['method'] = {'code': None, 'caption': 'Langsung'}
    path.write_text(json.dumps(record), encoding='utf-8')
    # A null-code caption that now matches a catalog caption refuses instead
    # of being silently promoted to whichever code currently owns the text;
    # free-text captions that match nothing keep loading (round-trip above).
    with pytest.raises(AuditDraftError, match='code'):
        load_draft(path)


def test_v2_load_refuses_null_code_purpose_matching_a_raw_catalog_key(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['purpose'] = {'code': None, 'caption': 'COMPLIANCE'}
    path.write_text(json.dumps(record), encoding='utf-8')
    # A null-code value whose raw text equals a catalog key (an API code
    # string) refuses too: a refreshed catalog that adds that key would
    # otherwise map the posting without an explicit operator re-selection.
    with pytest.raises(AuditDraftError, match='code'):
        load_draft(path)


def test_v2_load_refuses_null_code_method_matching_a_raw_catalog_key(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['positions'][0]['method'] = {'code': None, 'caption': 'AUDIT_METHODS_01'}
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='code'):
        load_draft(path)


def test_v2_load_refuses_null_code_technique_matching_a_raw_catalog_key(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['positions'][0]['technique'] = [
        {'code': None, 'caption': 'AUDIT_TECHNIQUES_14'}]
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='code'):
        load_draft(path)


def test_v2_load_refuses_null_code_return_type_matching_a_raw_catalog_key(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['positions'][0]['return_type'] = {'code': None, 'caption': 'ICT_RCITR'}
    path.write_text(json.dumps(record), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='code'):
        load_draft(path)


def test_v2_load_keeps_null_code_free_text_matching_no_key_or_caption(tmp_path):
    from spt_desktop.audit_program import load_draft, save_draft

    path = tmp_path / 'draft.json'
    original = draft()
    save_draft(path, original)
    record = json.loads(path.read_text(encoding='utf-8'))
    record['positions'][0]['method'] = {'code': None, 'caption': 'Langsung manual'}
    record['positions'][0]['technique'] = [{'code': None, 'caption': 'Wawancara bebas'}]
    path.write_text(json.dumps(record), encoding='utf-8')
    # Free text that matches neither a catalog key nor a caption is not a
    # mapping collision and keeps loading as the stored caption. Purpose and
    # return type stay strict (unknown values are refused below), so the
    # fixture keeps their known catalog values.
    loaded = load_draft(path)
    assert loaded.purpose == 'Menguji Kepatuhan'
    assert loaded.positions[0].return_type == 'SPT PPh Badan Rupiah'
    assert loaded.positions[0].method == 'Langsung manual'
    assert loaded.positions[0].technique == 'Wawancara bebas'


def test_v2_load_refuses_unknown_purpose(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['purpose'] = {'code': None, 'caption': 'Tujuan sintetis'}
    path.write_text(json.dumps(record), encoding='utf-8')
    # The free text matches no catalog entry, so the null-code guard passes
    # it through and the strict purpose validation refuses the load.
    with pytest.raises(AuditDraftError, match='purpose'):
        load_draft(path)


def test_v2_load_refuses_unknown_return_type(tmp_path):
    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    save_draft(path, draft())
    record = json.loads(path.read_text(encoding='utf-8'))
    record['positions'][0]['return_type'] = {'code': None, 'caption': 'SPT sintetis'}
    path.write_text(json.dumps(record), encoding='utf-8')
    # The free text matches no catalog entry, so the null-code guard passes
    # it through and validate_return_type refuses the unknown return.
    with pytest.raises(AuditDraftError, match='mapping'):
        load_draft(path)


def test_v2_catalog_digest_mismatch_still_loads_by_code(tmp_path, monkeypatch):
    from spt_desktop import audit_program as module
    from spt_desktop.audit_program import load_draft, save_draft

    records = []
    monkeypatch.setattr(module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    path = tmp_path / 'draft.json'
    original = draft()
    save_draft(path, original)
    record = json.loads(path.read_text(encoding='utf-8'))
    record['catalog_digest'] = '0' * 64
    path.write_text(json.dumps(record), encoding='utf-8')
    assert load_draft(path) == original
    assert records == [('audit_program.draft_catalog_mismatch', {'level': 'WARNING'})]


def test_catalog_digest_tracks_catalog_changes():
    import copy

    from spt_desktop.audit_program import catalog_digest
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    entries = load_bundled_catalog()
    digest = catalog_digest(entries)
    assert digest == catalog_digest(load_bundled_catalog())
    changed = copy.deepcopy(entries)
    changed['methods']['AUDIT_METHODS_01'] = 'Langsung lain'
    assert catalog_digest(changed) != digest


def test_sync_quarantines_caption_matching_a_different_active_key(monkeypatch):
    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import catalog_entries, parse_reference

    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    sections = synthetic_sections()
    sections['techniques'] = {'TYPE_A': 'Caption A', 'TYPE_B': 'TYPE_A'}
    payload = synthetic_reference(sections)
    forward = catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    forward_records = list(records)
    records.clear()
    for group in payload:
        group['Details'].reverse()
    backward = catalog_entries(parse_reference(payload), now=datetime(2026, 1, 1))
    backward_records = list(records)
    # TYPE_B's caption equals the different active key TYPE_A: the colliding
    # mapping is quarantined in both response orders, so the caption table can
    # never resolve canonical TYPE_A to TYPE_B while TYPE_A keeps its caption.
    assert forward == backward
    assert forward['techniques'] == {'TYPE_A': 'Caption A'}
    assert forward_records == backward_records
    assert forward_records[0][0] == 'audit_program.catalog_entry_skipped'
    assert forward_records[0][1]['audit_program_catalog_section'] == 'techniques'
    assert forward_records[0][1]['audit_program_catalog_skipped'] == 1


def test_persisted_catalog_refuses_caption_matching_a_different_active_key(tmp_path):
    from spt_desktop.audit_program_catalog import (
        AuditCatalogError, load_catalog, load_bundled_catalog, save_catalog,
    )

    entries = synthetic_sections()
    entries['techniques'] = {'TYPE_A': 'Caption A', 'TYPE_B': 'TYPE_A'}
    with pytest.raises(AuditCatalogError, match='catalog'):
        save_catalog(tmp_path, entries)
    document = {'version': 1, 'entries': entries}
    (tmp_path / 'audit-program-catalog.json').write_text(
        json.dumps(document), encoding='utf-8')
    # A persisted catalog holding the collision is refused on load too: the
    # local section falls back to the bundled defaults instead of resolving
    # canonical TYPE_A to TYPE_B through the caption table.
    assert load_catalog(tmp_path)['techniques'] == load_bundled_catalog()['techniques']


def test_catalog_admission_refuses_separator_technique_captions(
        monkeypatch, tmp_path):
    from datetime import datetime

    from spt_desktop import audit_program_catalog as catalog_module
    from spt_desktop.audit_program_catalog import (
        AuditCatalogError, catalog_entries, parse_reference, save_catalog,
    )

    sections = synthetic_sections()
    sections['techniques'] = {
        'TECH_A': 'Teknik Sintetis', 'TECH_B': 'Teknik; Gabungan',
    }
    records = []
    monkeypatch.setattr(catalog_module.diagnostics, 'record',
                        lambda event, **fields: records.append((event, fields)))
    result = catalog_entries(
        parse_reference(synthetic_reference(sections)), now=datetime(2026, 1, 1))
    # The separator-bearing caption is skipped at admission: a technique
    # selection is stored as '; '-joined caption text, so such a caption could
    # never resolve back to one code.
    assert result['techniques'] == {'TECH_A': 'Teknik Sintetis'}
    assert records[0][0] == 'audit_program.catalog_entry_skipped'
    assert records[0][1]['audit_program_catalog_section'] == 'techniques'

    with pytest.raises(AuditCatalogError, match='catalog'):
        save_catalog(tmp_path, sections)


def test_raw_return_code_round_trips_through_draft_load_and_post(tmp_path):
    from spt_desktop.audit_program import AuditDraft, AuditPosition, load_draft, save_draft
    from spt_desktop.audit_program_payload import _return_code

    catalog = synthetic_sections()
    # The stricter #610 schema resolves working papers through the frozen
    # registry, so the synthetic catalog must expose a registered code.
    catalog['working_papers'] = {'WP_ICT_CI_GTS': 'Kertas Kerja Sintetis'}
    paper = 'Kertas Kerja Sintetis'
    original = AuditDraft(
        case_url=CASE_URL, document_version='Normal', purpose='Menguji Kepatuhan',
        period_start='2025-01', period_end='2025-12', working_papers=(paper,),
        positions=(AuditPosition(paper, 'TYPE_A', 'EWS_ICT_CI_GTS_TOT01_ACC01'),),
    )
    save_draft(tmp_path / 'draft.json', original, catalog=catalog)
    record = json.loads((tmp_path / 'draft.json').read_text(encoding='utf-8'))
    # The raw code is stored as the pair's stable code with the catalog
    # caption, not as a self-caption.
    assert record['positions'][0]['return_type'] == {'code': 'TYPE_A', 'caption': 'Caption A'}
    loaded = load_draft(tmp_path / 'draft.json', catalog=catalog)
    assert loaded.positions[0].return_type == 'Caption A'
    # Posting resolves the loaded caption back to the raw code, never to a
    # different key, because the catalog refuses cross-namespace collisions.
    assert _return_code(loaded.positions[0].return_type, paper, catalog) == 'TYPE_A'


def test_self_code_caption_stays_supported_end_to_end(tmp_path):
    from spt_desktop.audit_program import AuditDraft, AuditPosition, load_draft, save_draft
    from spt_desktop.audit_program_catalog import catalog_entries, parse_reference

    sections = synthetic_sections()
    sections['techniques'] = {'TYPE_A': 'TYPE_A'}
    result = catalog_entries(
        parse_reference(synthetic_reference(sections)), now=datetime(2026, 1, 1))
    # A caption equal to its own key is not a cross-namespace collision.
    assert result['techniques'] == {'TYPE_A': 'TYPE_A'}

    catalog = synthetic_sections()
    # The stricter #610 schema resolves working papers through the frozen
    # registry, so the synthetic catalog must expose a registered code.
    catalog['working_papers'] = {'WP_ICT_CI_GTS': 'Kertas Kerja Sintetis'}
    catalog['return_sheet_types'] = {'TYPE_A': 'TYPE_A'}
    paper = 'Kertas Kerja Sintetis'
    original = AuditDraft(
        case_url=CASE_URL, document_version='Normal', purpose='Menguji Kepatuhan',
        period_start='2025-01', period_end='2025-12', working_papers=(paper,),
        positions=(AuditPosition(paper, 'TYPE_A', 'EWS_ICT_CI_GTS_TOT01_ACC01'),),
    )
    path = tmp_path / 'draft.json'
    save_draft(path, original, catalog=catalog)
    loaded = load_draft(path, catalog=catalog)
    assert loaded.positions[0].return_type == 'TYPE_A'


@pytest.mark.parametrize('suffix', ('?next=1', '#doc', '/'))
def test_case_url_rejects_extra_components(suffix):
    from spt_desktop.audit_program import AuditDraftError, validate_case_url

    with pytest.raises(AuditDraftError, match='case'):
        validate_case_url(CASE_URL + suffix)


def test_case_url_rejects_other_origin_or_route():
    from spt_desktop.audit_program import AuditDraftError, validate_case_url

    assert validate_case_url(CASE_URL) == CASE_URL
    for url in (CASE_URL.replace('coretax.intranet.pajak.go.id', 'example.com'),
                CASE_URL.replace('case-routing', 'case-pinned-components')):
        with pytest.raises(AuditDraftError, match='case'):
            validate_case_url(url)


@pytest.mark.parametrize(('changes', 'code'), (
    ({'period_start': '2026-01'}, 'period'),
    ({'period_start': '2025-13'}, 'period'),
    ({'document_version': 'Tidak dikenal'}, 'version'),
    ({'working_papers': ()}, 'papers'),
    ({'positions': ()}, 'position'),
    ({'documents_to_borrow': (AuditDocument(document='  '),)}, 'document'),
    ({'documents_to_borrow': ('bukan dokumen',)}, 'text'),
))
def test_invalid_draft_does_not_replace_saved_file(tmp_path, changes, code):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraftError, save_draft

    path = tmp_path / 'draft.json'
    path.write_text('existing file', encoding='utf-8')
    with pytest.raises(AuditDraftError, match=code):
        save_draft(path, replace(draft(), **changes))
    assert path.read_text(encoding='utf-8') == 'existing file'


@pytest.mark.parametrize('changes', ({'purpose': 'Tujuan sintetis'}, {'purpose': ''}))
def test_draft_purpose_must_be_a_catalog_entry(tmp_path, changes):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraftError, save_draft, validate_draft

    with pytest.raises(AuditDraftError, match='purpose'):
        validate_draft(replace(draft(), **changes))
    path = tmp_path / 'draft.json'
    with pytest.raises(AuditDraftError, match='purpose'):
        save_draft(path, replace(draft(), **changes))
    assert not path.exists()


def test_template_purpose_must_be_a_catalog_entry_when_filled(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraft, AuditDraftError, save_template

    path = tmp_path / 'template.json'
    save_template(path, AuditDraft(period_start='2025-01', period_end='2025-12'))
    with pytest.raises(AuditDraftError, match='purpose'):
        save_template(tmp_path / 'filled.json',
                      replace(draft(), case_url='', positions=(), purpose='Tujuan sintetis'))
    assert not (tmp_path / 'filled.json').exists()


def test_position_requires_its_selected_working_paper(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraftError, WORKING_PAPERS, save_draft

    original = draft()
    position = replace(original.positions[0], working_paper=WORKING_PAPERS[1])
    with pytest.raises(AuditDraftError, match='position'):
        save_draft(tmp_path / 'draft.json', replace(original, positions=(position,)))


def test_duplicate_positions_are_refused_on_save_and_load(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDraftError, draft_to_record, load_draft, save_draft, validate_draft,
    )

    original = draft()
    duplicate = replace(original, positions=original.positions + original.positions)
    with pytest.raises(AuditDraftError, match='duplicate'):
        validate_draft(duplicate)
    path = tmp_path / 'draft.json'
    path.write_text('existing file', encoding='utf-8')
    with pytest.raises(AuditDraftError, match='duplicate'):
        save_draft(path, duplicate)
    assert path.read_text(encoding='utf-8') == 'existing file'

    record = draft_to_record(original)
    record['positions'] = record['positions'] * 2
    duplicate_path = tmp_path / 'duplicate.json'
    duplicate_path.write_text(json.dumps({'schema_version': 1, **record}), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='duplicate'):
        load_draft(duplicate_path)


def test_duplicate_positions_are_refused_as_caption_and_code_aliases():
    """The duplicate key is the canonical return-type code, so the same row
    entered once as a caption and once as its code is one duplicate for draft
    and template validation alike."""
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDraftError, validate_draft, validate_template,
    )

    original = draft()
    alias = replace(original.positions[0], return_type='ICT_RCITR')
    combined = replace(original, positions=original.positions + (alias,))
    with pytest.raises(AuditDraftError, match='duplicate'):
        validate_draft(combined)
    with pytest.raises(AuditDraftError, match='duplicate'):
        validate_template(combined)


def test_distinct_positions_on_the_same_working_paper_are_accepted(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import load_draft, save_draft

    original = draft()
    second = replace(original.positions[0], position='EWS_SDT_SD_TOT01_ACC02')
    combined = replace(original, positions=original.positions + (second,))
    path = tmp_path / 'draft.json'
    save_draft(path, combined)
    assert load_draft(path) == combined


def test_shared_position_code_rule_accepts_only_the_working_paper_prefix():
    from spt_desktop.audit_program import AuditDraftError, WORKING_PAPERS, validate_position_code

    paper = WORKING_PAPERS[0]
    assert validate_position_code('EWS_SDT_SD_TOT01_ACC01', paper) == 'EWS_SDT_SD_TOT01_ACC01'
    for invalid in ('EWS_ICT_CI_GTS_TOT01_ACC01', 'EWS_SDT_SD_TOT1_ACC01',
                    'EWS_SDT_SD_TOT01_ACC01 ', ' EWS_SDT_SD_TOT01_ACC01', 'Pos sintetis'):
        with pytest.raises(AuditDraftError, match='position_format'):
            validate_position_code(invalid, paper)


def test_shared_return_type_rule_accepts_captions_and_codes_only():
    from spt_desktop.audit_program import AuditDraftError, WORKING_PAPERS, validate_return_type

    paper = WORKING_PAPERS[0]
    # Both input forms resolve to the canonical API code; the caption itself
    # is never stored or forwarded.
    assert validate_return_type('SPT PPh Badan Rupiah', paper) == 'ICT_RCITR'
    assert validate_return_type('ICT_RCITR', paper) == 'ICT_RCITR'
    with pytest.raises(AuditDraftError, match='mapping'):
        validate_return_type('SPT sintetis', paper)
    with pytest.raises(AuditDraftError, match='mapping'):
        validate_return_type('  ', paper)


def test_validate_position_enforces_the_shared_rules():
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraftError, WORKING_PAPERS, validate_position

    paper = WORKING_PAPERS[0]
    base = draft().positions[0]
    validate_position(base, (paper,))
    with pytest.raises(AuditDraftError, match='position_format'):
        validate_position(replace(base, position='Pos sintetis'), (paper,))
    with pytest.raises(AuditDraftError, match='mapping'):
        validate_position(replace(base, return_type='SPT sintetis'), (paper,))


def test_return_type_restriction_follows_the_working_paper_spec(monkeypatch):
    """A restricted spec allows only its codes; an unrestricted spec allows all."""
    from dataclasses import replace

    from spt_desktop import audit_program
    from spt_desktop.audit_program import (
        AuditDraftError, WORKING_PAPERS, validate_return_type, working_paper_spec,
    )
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS

    paper = WORKING_PAPERS[0]
    assert working_paper_spec(paper).allowed_return_types is None
    assert validate_return_type('SPT Masa PPN', paper) == 'VAT_VATR'

    restricted = {
        spec.code: (replace(spec, allowed_return_types=frozenset({'VAT_VATR'}))
                    if spec.code == 'WP_SDT_SD' else spec)
        for spec in WORKING_PAPER_SPECS
    }
    monkeypatch.setattr(audit_program, '_SPECS_BY_CODE', restricted)
    assert working_paper_spec(paper).allowed_return_types == frozenset({'VAT_VATR'})
    assert validate_return_type('SPT Masa PPN', paper) == 'VAT_VATR'
    with pytest.raises(AuditDraftError, match='mapping'):
        validate_return_type('SPT PPh Badan Rupiah', paper)


@pytest.mark.parametrize('malformed', ('bad json', '{"schema_version":true}', '[]', '{"schema_version":1}'))
def test_malformed_draft_is_refused(tmp_path, malformed):
    from spt_desktop.audit_program import AuditDraftError, load_draft

    path = tmp_path / 'draft.json'
    path.write_text(malformed, encoding='utf-8')
    with pytest.raises(AuditDraftError, match='file'):
        load_draft(path)


def test_failed_install_keeps_existing_file_and_removes_temporary_file(tmp_path, monkeypatch):
    from spt_desktop import audit_program

    path = tmp_path / 'draft.json'
    path.write_text('existing file', encoding='utf-8')

    def fail_replace(*_args):
        raise PermissionError('synthetic')

    monkeypatch.setattr(audit_program.os, 'replace', fail_replace)
    with pytest.raises(PermissionError):
        audit_program.save_draft(path, draft())
    assert path.read_text(encoding='utf-8') == 'existing file'
    assert list(tmp_path.iterdir()) == [path]


@pytest.mark.parametrize('invalid', ('text\x00with NUL', None))
def test_saved_text_must_be_readable_again(tmp_path, invalid):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraftError, load_draft, save_draft

    path = tmp_path / 'draft.json'
    original = draft()
    save_draft(path, original)
    with pytest.raises(AuditDraftError, match='text'):
        save_draft(path, replace(original, purpose=invalid))
    assert load_draft(path) == original


def test_template_saves_and_loads_partial_editor_values(tmp_path):
    from spt_desktop.audit_program import AuditDraft, load_template, save_template

    path = tmp_path / 'template.json'
    partial = AuditDraft(purpose='Menguji Kepatuhan', period_start='2025-01', period_end='2025-12',
                         business_process='Catatan template', attachments='Lampiran template')
    save_template(path, partial)
    record = json.loads(path.read_text(encoding='utf-8'))
    assert record['schema_version'] == 2
    assert record['purpose'] == {'code': 'COMPLIANCE', 'caption': 'Menguji Kepatuhan'}
    assert record['case_url'] == ''
    assert record['working_papers'] == []
    assert record['positions'] == []
    assert record['documents_to_borrow'] == []
    assert load_template(path) == partial


@pytest.mark.parametrize('malformed', ('bad json', '{"schema_version":true}', '[]', '{"schema_version":1}'))
def test_malformed_template_is_refused(tmp_path, malformed):
    from spt_desktop.audit_program import AuditDraftError, load_template

    path = tmp_path / 'template.json'
    path.write_text(malformed, encoding='utf-8')
    with pytest.raises(AuditDraftError, match='file'):
        load_template(path)


@pytest.mark.parametrize('changes, code', [
    ({'case_url': 'https://example.test/case'}, 'case'),
    ({'document_version': 'Salah'}, 'version'),
    ({'period_start': '2025-12', 'period_end': '2025-01'}, 'period'),
    ({'working_papers': ['Kertas Kerja Tidak Dikenal']}, 'papers'),
    ({'positions': [{'working_paper': 'Kertas Kerja Bea Meterai', 'return_type': '',
                     'position': 'Pos', 'objective': '', 'method': '', 'technique': '',
                     'procedure': '', 'assignee': ''}]}, 'position'),
    ({'documents_to_borrow': [{'document': '', 'remark': ''}]}, 'document'),
    ({'documents_to_borrow': [{'document': 'Dokumen', 'extra': ''}]}, 'file'),
    ({'documents_to_borrow': ['bukan baris']}, 'file'),
])
def test_template_load_rejects_invalid_values(tmp_path, changes, code):
    from spt_desktop.audit_program import AuditDraftError, draft_to_record, load_template

    record = draft_to_record(draft())
    record.update(changes)
    path = tmp_path / 'template.json'
    path.write_text(json.dumps({'schema_version': 1, **record}), encoding='utf-8')
    with pytest.raises(AuditDraftError, match=code):
        load_template(path)


@pytest.mark.parametrize('changes, code', [
    ({'case_url': 'https://example.test/case'}, 'case'),
    ({'document_version': 'Salah'}, 'version'),
    ({'period_start': '2025-12', 'period_end': '2025-01'}, 'period'),
    ({'working_papers': ('Kertas Kerja Tidak Dikenal',)}, 'papers'),
    ({'positions': (AuditPosition('Kertas Kerja Bea Meterai', '', 'Pos'),)}, 'position'),
    ({'documents_to_borrow': (AuditDocument('  '),)}, 'document'),
])
def test_template_rejects_invalid_values(tmp_path, changes, code):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraftError, save_template

    path = tmp_path / 'template.json'
    with pytest.raises(AuditDraftError, match=code):
        save_template(path, replace(draft(), **changes))
    assert not path.exists()


def test_legacy_text_document_note_loads_as_one_row(tmp_path):
    from spt_desktop.audit_program import draft_to_record, load_draft, load_template

    record = draft_to_record(draft())
    record['documents_to_borrow'] = 'Catatan lama\nbaris kedua'
    draft_path = tmp_path / 'draft.json'
    draft_path.write_text(json.dumps({'schema_version': 1, **record}), encoding='utf-8')
    assert load_draft(draft_path).documents_to_borrow == (
        AuditDocument(document='Catatan lama\nbaris kedua', remark=''),
    )

    record['documents_to_borrow'] = '   '
    template_path = tmp_path / 'template.json'
    template_path.write_text(json.dumps({'schema_version': 1, **record}), encoding='utf-8')
    assert load_template(template_path).documents_to_borrow == ()


def test_method_alias_normalizes_and_reconciles_to_synced_caption():
    import copy
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditCatalogError, AuditDraft, WORKING_PAPERS, draft_to_record,
        normalize_method, reconcile_draft_catalog,
    )
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    catalog = copy.deepcopy(load_bundled_catalog())
    catalog['methods']['AUDIT_METHODS_01'] = 'Secara langsung'
    paper = WORKING_PAPERS[0]
    position = AuditPosition(
        paper, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01',
        method='Langsung', technique='Wawancara')
    original = AuditDraft(
        case_url=CASE_URL, document_version='Normal', purpose='Menguji Kepatuhan',
        period_start='2025-01', period_end='2025-12', working_papers=(paper,),
        positions=(position,))
    assert normalize_method('Langsung', catalog) == 'Secara langsung'
    assert normalize_method('AUDIT_METHODS_01', catalog) == 'Secara langsung'
    assert normalize_method('Unknown method', catalog) == 'Unknown method'
    record = draft_to_record(original, catalog=catalog)
    assert record['positions'][0]['method'] == 'Secara langsung'
    reconciled = reconcile_draft_catalog(original, catalog, catalog)
    assert reconciled.positions[0].method == 'Secara langsung'
    unknown = replace(original, positions=(replace(position, method='Unknown method'),))
    with pytest.raises(AuditCatalogError, match='catalog'):
        reconcile_draft_catalog(unknown, catalog, catalog)


def test_merge_live_reload_preserves_local_progress_and_adopts_fresh_rows():
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDetail, AuditDocument, AuditDraft, merge_live_reload,
    )

    paper = 'Kertas Kerja Bea Meterai'
    return_type = 'SPT PPh Badan Rupiah'

    def position(number, procedure=''):
        return AuditPosition(
            paper, return_type, f'EWS_SDT_SD_TOT01_ACC0{number}', procedure=procedure)

    baseline = AuditDraft(
        case_url=CASE_URL, document_version='Normal', purpose='Menguji Kepatuhan',
        period_start='2025-01', period_end='2025-12', working_papers=(paper,),
        positions=(position(1, 'Base one'), position(2, 'Base two'),
                   position(3, 'Base three')),
        documents_to_borrow=(AuditDocument('Base document'),),
        detail_rows=(AuditDetail('Base detail', '', ''),))
    current = replace(
        baseline,
        positions=(position(1, 'Local one'), position(2, 'Base two'),
                   position(4, 'Local add')),
        documents_to_borrow=(AuditDocument('Local document'),))
    live = replace(
        baseline,
        positions=(position(1, 'Live one'), position(2, 'Live two'),
                   position(3, 'Live three'), position(5, 'Live add')),
        documents_to_borrow=(AuditDocument('Live document'),),
        detail_rows=(AuditDetail('Live detail', '', ''),))
    merged = merge_live_reload(current, baseline, live)
    assert [(item.position, item.procedure) for item in merged.positions] == [
        ('EWS_SDT_SD_TOT01_ACC01', 'Local one'),
        ('EWS_SDT_SD_TOT01_ACC02', 'Live two'),
        ('EWS_SDT_SD_TOT01_ACC04', 'Local add'),
        ('EWS_SDT_SD_TOT01_ACC05', 'Live add'),
    ]
    assert merged.documents_to_borrow == (
        AuditDocument('Local document'), AuditDocument('Live document'))
    assert merged.detail_rows == (AuditDetail('Live detail', '', ''),)


def test_merge_live_reload_preserves_fresh_duplicate_positions_in_order():
    from dataclasses import replace

    from spt_desktop.audit_program import merge_live_reload

    baseline = draft()
    position = baseline.positions[0]
    for procedures in (('Fresh one', 'Fresh two'), ('Fresh two', 'Fresh one')):
        live = replace(baseline, positions=tuple(
            replace(position, procedure=procedure) for procedure in procedures))
        merged = merge_live_reload(baseline, baseline, live)
        assert [item.procedure for item in merged.positions] == list(procedures)
        edited = replace(
            baseline, positions=(replace(position, procedure='Local edit'),))
        merged = merge_live_reload(edited, baseline, live)
        assert [item.procedure for item in merged.positions] == [
            'Local edit', *procedures]
        deleted = replace(baseline, positions=())
        merged = merge_live_reload(deleted, baseline, live)
        assert [item.procedure for item in merged.positions] == list(procedures)


def test_merge_live_reload_merges_collection_changes_and_refuses_conflicts():
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDetail, AuditDraftError, merge_live_reload

    baseline = replace(
        draft(),
        documents_to_borrow=(AuditDocument('Base document'),),
        detail_rows=(AuditDetail('Base purpose', '', 'Base procedure'),),
    )
    current = replace(
        baseline,
        documents_to_borrow=(AuditDocument('Base document', 'Local remark'),),
        detail_rows=(AuditDetail('Base purpose', '', 'Local procedure'),),
    )
    live = replace(
        baseline,
        documents_to_borrow=(
            AuditDocument('Base document'), AuditDocument('Live document')),
        detail_rows=(
            AuditDetail('Base purpose', '', 'Base procedure'),
            AuditDetail('Live purpose', '', 'Live procedure'),
        ),
    )
    merged = merge_live_reload(current, baseline, live)
    assert merged.documents_to_borrow == (
        AuditDocument('Base document', 'Local remark'), AuditDocument('Live document'))
    assert merged.detail_rows == (
        AuditDetail('Base purpose', '', 'Local procedure'),
        AuditDetail('Live purpose', '', 'Live procedure'),
    )

    conflict = replace(
        baseline,
        documents_to_borrow=(AuditDocument('Base document', 'Live remark'),),
        detail_rows=(AuditDetail('Base purpose', '', 'Live procedure'),),
    )
    with pytest.raises(AuditDraftError, match='conflict'):
        merge_live_reload(current, baseline, conflict)


def test_local_draft_store_is_per_case_scope_bound_and_round_trips(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDraftError, load_local_draft, local_draft_path, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    assert path.parent == tmp_path / 'audit-program-drafts'
    assert path.name.startswith('0000000000000000-2025-SYN-A-')
    assert path != local_draft_path(tmp_path, **{**scope, 'case_number': 'SYN-B'})
    assert path != local_draft_path(tmp_path, **{**scope, 'year': '2024'})
    assert path != local_draft_path(tmp_path, **{**scope, 'npwp': '0000000000000001'})

    original = draft()
    baseline = replace(
        original,
        positions=(replace(original.positions[0], procedure='Live baseline'),))
    save_local_draft(path, original, baseline=baseline, **scope)
    loaded, loaded_baseline = load_local_draft(path, **scope)
    assert loaded == original
    assert loaded_baseline == baseline

    with pytest.raises(AuditDraftError, match='scope'):
        load_local_draft(path, **{**scope, 'case_number': 'SYN-B'})
    with pytest.raises(AuditDraftError, match='scope'):
        save_local_draft(tmp_path / 'bad.json', original, **{**scope, 'npwp': 'bad'})


def test_local_draft_store_rejects_corrupt_or_mismatched_wrapper(tmp_path):
    from spt_desktop.audit_program import (
        AuditDraftError, load_local_draft, local_draft_path, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text('{', encoding='utf-8')
    with pytest.raises(AuditDraftError, match='file'):
        load_local_draft(path, **scope)

    save_local_draft(path, draft(), **scope)
    document = json.loads(path.read_text(encoding='utf-8'))
    document['scope']['case_number'] = 'SYN-B'
    path.write_text(json.dumps(document), encoding='utf-8')
    with pytest.raises(AuditDraftError, match='scope'):
        load_local_draft(path, **scope)


def test_local_draft_store_baseline_allows_no_positions_and_duplicates(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import load_local_draft, local_draft_path, save_local_draft

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    original = draft()
    empty_baseline = replace(original, positions=())
    save_local_draft(path, original, baseline=empty_baseline, **scope)
    loaded, loaded_baseline = load_local_draft(path, **scope)
    assert loaded == original
    assert loaded_baseline == empty_baseline

    duplicate_baseline = replace(original, positions=(original.positions[0], original.positions[0]))
    save_local_draft(path, original, baseline=duplicate_baseline, **scope)
    _loaded, loaded_baseline = load_local_draft(path, **scope)
    assert loaded_baseline.positions == duplicate_baseline.positions


def test_clear_local_draft_marks_unremovable_file_obsolete_and_blocks_replay(
        tmp_path, monkeypatch):
    from pathlib import Path

    from spt_desktop.audit_program import (
        clear_local_draft, load_local_draft, local_draft_path, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    save_local_draft(path, draft(), **scope)
    original_unlink = Path.unlink

    def locked_unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError('locked')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_unlink)
    clear_local_draft(path)
    assert path.exists()
    marker = path.with_name(path.name + '.obsolete')
    assert marker.exists()
    assert marker.read_text(encoding='utf-8').strip().startswith('obsolete:stat:')
    assert load_local_draft(path, **scope) is None

    save_local_draft(path, draft(), **scope)
    loaded, _baseline = load_local_draft(path, **scope)
    assert loaded == draft()


def test_posting_marker_blocks_stale_replay_when_cleanup_and_marker_writes_fail(
        tmp_path, monkeypatch):
    from pathlib import Path

    from spt_desktop.audit_program import (
        AuditDraftError, clear_local_draft, load_local_draft, local_draft_path,
        mark_local_draft_posting, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    save_local_draft(path, draft(), **scope)
    assert mark_local_draft_posting(path)
    original_unlink = Path.unlink

    def locked_unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError('locked')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_unlink)
    monkeypatch.setattr('spt_desktop.audit_program._write_local_marker',
                        lambda *args: False)
    clear_local_draft(path)
    assert path.exists()
    with pytest.raises(AuditDraftError, match='recovery'):
        load_local_draft(path, **scope)
    assert path.exists()


def test_save_refuses_unbound_marker_before_replacing_bytes(tmp_path, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from spt_desktop.audit_program import (
        AuditDraftError, _local_obsolete_markers,
        local_draft_path, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    original = draft()
    save_local_draft(path, original, **scope)
    marker = _local_obsolete_markers(path)[0]
    marker.write_text('unbound\n', encoding='utf-8')
    previous_bytes = path.read_bytes()
    original_unlink = Path.unlink

    def locked_marker_unlink(self, *args, **kwargs):
        if self == marker:
            raise PermissionError('locked marker')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_marker_unlink)
    updated = replace(
        original,
        positions=(replace(original.positions[0], procedure='New save'),))
    with pytest.raises(AuditDraftError, match='recovery'):
        save_local_draft(path, updated, **scope)
    assert path.read_bytes() == previous_bytes


@pytest.mark.parametrize('raw_marker', [
    '', 'unknown', 'pending:', 'obsolete:', 'obsolete:stat:123',
    'pending:stat:abc:1', 'sha256:abc', 'pending:stat:1:2 extra',
])
def test_malformed_marker_preserves_bytes_and_refuses_replay_or_save(
        tmp_path, raw_marker):
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDraftError, _local_obsolete_markers, load_local_draft,
        local_draft_path, mark_local_draft_posting, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    original = draft()
    save_local_draft(path, original, **scope)
    marker = _local_obsolete_markers(path)[0]
    marker.write_text(raw_marker + '\n', encoding='utf-8')
    previous_bytes = path.read_bytes()
    with pytest.raises(AuditDraftError, match='recovery'):
        load_local_draft(path, **scope)
    assert path.read_bytes() == previous_bytes
    updated = replace(
        original,
        positions=(replace(original.positions[0], procedure='Refused save'),))
    with pytest.raises(AuditDraftError, match='recovery'):
        save_local_draft(path, updated, **scope)
    assert path.read_bytes() == previous_bytes
    assert marker.exists()
    assert not mark_local_draft_posting(path)
    assert path.read_bytes() == previous_bytes
    assert marker.exists()


def test_save_refuses_pending_marker_and_retains_original_bytes(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDraftError, _local_obsolete_markers, load_local_draft,
        local_draft_path, mark_local_draft_posting, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    original = draft()
    save_local_draft(path, original, **scope)
    assert mark_local_draft_posting(path)
    markers = _local_obsolete_markers(path)
    previous_bytes = path.read_bytes()
    updated = replace(
        original,
        positions=(replace(original.positions[0], procedure='Blocked by pending'),))
    with pytest.raises(AuditDraftError, match='recovery'):
        save_local_draft(path, updated, **scope)
    assert path.read_bytes() == previous_bytes
    assert all(marker.exists() for marker in markers)
    with pytest.raises(AuditDraftError, match='recovery'):
        load_local_draft(path, **scope)


def test_pending_marker_blocks_load_save_and_posting_after_mtime_change(tmp_path):
    import os
    from dataclasses import replace

    from spt_desktop.audit_program import (
        AuditDraftError, _local_obsolete_markers, load_local_draft,
        local_draft_path, mark_local_draft_posting, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    original = draft()
    save_local_draft(path, original, **scope)
    assert mark_local_draft_posting(path)
    markers = _local_obsolete_markers(path)
    previous_bytes = path.read_bytes()
    stat = path.stat()
    os.utime(path, (stat.st_atime + 10, stat.st_mtime + 10))
    assert path.read_bytes() == previous_bytes
    with pytest.raises(AuditDraftError, match='recovery'):
        load_local_draft(path, **scope)
    updated = replace(
        original,
        positions=(replace(original.positions[0], procedure='Mtime change save'),))
    with pytest.raises(AuditDraftError, match='recovery'):
        save_local_draft(path, updated, **scope)
    assert not mark_local_draft_posting(path)
    assert path.read_bytes() == previous_bytes
    assert all(marker.exists() for marker in markers)


def test_bound_obsolete_marker_does_not_delete_newer_save(tmp_path, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from spt_desktop.audit_program import (
        _local_obsolete_markers, clear_local_draft, load_local_draft,
        local_draft_path, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    old = draft()
    save_local_draft(path, old, **scope)
    markers = _local_obsolete_markers(path)
    original_unlink = Path.unlink

    def locked_path_unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError('locked draft')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_path_unlink)
    clear_local_draft(path)
    assert all(marker.exists() for marker in markers)

    def locked_marker_unlink(self, *args, **kwargs):
        if self in markers:
            raise PermissionError('locked marker')
        if self == path:
            raise PermissionError('locked draft')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_marker_unlink)
    updated = replace(old, positions=(
        replace(old.positions[0], procedure='New acknowledged save'),))
    save_local_draft(path, updated, **scope)
    loaded, _baseline = load_local_draft(path, **scope)
    assert loaded == updated


def test_posting_writes_pending_to_free_fallback_while_preserving_obsolete_marker(
        tmp_path, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from spt_desktop.audit_program import (
        AuditDraftError, _local_obsolete_markers, clear_local_draft,
        load_local_draft, local_draft_path, mark_local_draft_posting,
        save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    old = draft()
    save_local_draft(path, old, **scope)
    primary, fallback = _local_obsolete_markers(path)
    original_unlink = Path.unlink

    def locked_path_unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError('locked draft')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_path_unlink)
    clear_local_draft(path)
    assert primary.exists() and fallback.exists()
    monkeypatch.setattr(Path, 'unlink', original_unlink)
    fallback.unlink()

    def locked_marker_unlink(self, *args, **kwargs):
        if self == primary:
            raise PermissionError('locked marker')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_marker_unlink)
    updated = replace(old, positions=(
        replace(old.positions[0], procedure='New saved B'),))
    save_local_draft(path, updated, **scope)
    assert primary.exists() and not fallback.exists()
    previous_bytes = path.read_bytes()
    assert mark_local_draft_posting(path)
    assert primary.read_text(encoding='utf-8').strip().startswith('obsolete:')
    assert fallback.read_text(encoding='utf-8').strip().startswith('pending:')
    assert path.read_bytes() == previous_bytes
    with pytest.raises(AuditDraftError, match='recovery'):
        load_local_draft(path, **scope)
    assert path.read_bytes() == previous_bytes


def test_posting_refuses_when_both_marker_slots_hold_obsolete_markers(
        tmp_path, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from spt_desktop.audit_program import (
        _local_obsolete_markers, clear_local_draft, local_draft_path,
        mark_local_draft_posting, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    old = draft()
    save_local_draft(path, old, **scope)
    markers = _local_obsolete_markers(path)
    original_unlink = Path.unlink

    def locked_path_unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError('locked draft')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_path_unlink)
    clear_local_draft(path)
    assert all(marker.exists() for marker in markers)
    monkeypatch.setattr(Path, 'unlink', original_unlink)

    def locked_marker_unlink(self, *args, **kwargs):
        if self in markers:
            raise PermissionError('locked marker')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_marker_unlink)
    updated = replace(old, positions=(
        replace(old.positions[0], procedure='Blocked pending save'),))
    save_local_draft(path, updated, **scope)
    assert all(marker.exists() for marker in markers)
    previous_bytes = path.read_bytes()
    assert not mark_local_draft_posting(path)
    assert path.read_bytes() == previous_bytes
    assert all(marker.read_text(encoding='utf-8').strip().startswith('obsolete:')
               for marker in markers)


def test_denied_replacement_keeps_obsolete_markers_protecting_previous_generation(
        tmp_path, monkeypatch):
    from dataclasses import replace
    import os
    from pathlib import Path

    from spt_desktop.audit_program import (
        _local_obsolete_markers, clear_local_draft, load_local_draft,
        local_draft_path, save_local_draft,
    )

    scope = {'npwp': '0000000000000000', 'year': '2025', 'case_number': 'SYN-A'}
    path = local_draft_path(tmp_path, **scope)
    old = draft()
    save_local_draft(path, old, **scope)
    markers = _local_obsolete_markers(path)
    original_unlink = Path.unlink

    def locked_path_unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError('locked draft')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_path_unlink)
    clear_local_draft(path)
    assert all(marker.exists() for marker in markers)
    previous_bytes = path.read_bytes()
    monkeypatch.setattr(Path, 'unlink', original_unlink)
    original_replace = os.replace

    def denied_replace(_source, destination):
        if Path(destination) == path:
            raise PermissionError('denied replacement')
        return original_replace(_source, destination)

    monkeypatch.setattr(os, 'replace', denied_replace)
    updated = replace(old, positions=(
        replace(old.positions[0], procedure='Uncommitted save'),))
    with pytest.raises(PermissionError, match='denied replacement'):
        save_local_draft(path, updated, **scope)
    assert path.read_bytes() == previous_bytes
    assert all(marker.exists() for marker in markers)
    assert load_local_draft(path, **scope) is None
