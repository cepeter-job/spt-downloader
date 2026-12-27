"""Synthetic coverage of audit program draft boundaries."""

import json

import pytest

from spt_desktop.audit_program import AuditDocument, AuditPosition


CASE_URL = (
    'https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
    '00000000-0000-4000-8000-000000000001'
)


def draft():
    from spt_desktop.audit_program import AuditDraft, AuditPosition, WORKING_PAPERS

    paper = WORKING_PAPERS[0]
    return AuditDraft(
        case_url=CASE_URL,
        document_version='Normal',
        purpose='Tujuan sintetis',
        period_start='2025-01',
        period_end='2025-12',
        working_papers=(paper,),
        positions=(AuditPosition(paper, 'SPT sintetis', 'Pos sintetis', procedure='Baris 1\nBaris 2'),),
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
    assert record['positions'][0]['return_type'] == {'code': None, 'caption': 'SPT sintetis'}
    assert isinstance(record['catalog_digest'], str) and len(record['catalog_digest']) == 64
    assert record['documents_to_borrow'] == [
        {'document': 'Buku besar sintetis', 'remark': 'Salinan sintetis'},
        {'document': 'Catatan rapat sintetis', 'remark': ''},
    ]

    updated = replace(original, document_version='Perubahan Selanjutnya', purpose='Tujuan pengganti')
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
    record['purpose'] = {'code': None, 'caption': 'Tujuan sintetis'}
    record['positions'][0]['return_type'] = {'code': None, 'caption': 'SPT sintetis'}
    record['positions'][0]['method'] = {'code': None, 'caption': 'Langsung manual'}
    record['positions'][0]['technique'] = [{'code': None, 'caption': 'Wawancara bebas'}]
    path.write_text(json.dumps(record), encoding='utf-8')
    # Free text that matches neither a catalog key nor a caption is not a
    # mapping collision and keeps loading as the stored caption.
    loaded = load_draft(path)
    assert loaded.purpose == 'Tujuan sintetis'
    assert loaded.positions[0].return_type == 'SPT sintetis'
    assert loaded.positions[0].method == 'Langsung manual'
    assert loaded.positions[0].technique == 'Wawancara bebas'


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


def test_position_requires_its_selected_working_paper(tmp_path):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDraftError, WORKING_PAPERS, save_draft

    original = draft()
    position = replace(original.positions[0], working_paper=WORKING_PAPERS[1])
    with pytest.raises(AuditDraftError, match='position'):
        save_draft(tmp_path / 'draft.json', replace(original, positions=(position,)))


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
    partial = AuditDraft(purpose='Template sintetis', period_start='2025-01', period_end='2025-12',
                         business_process='Catatan template')
    save_template(path, partial)
    record = json.loads(path.read_text(encoding='utf-8'))
    assert record['schema_version'] == 2
    assert record['purpose'] == {'code': None, 'caption': 'Template sintetis'}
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
