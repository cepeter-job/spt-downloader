import json

import pytest

from spt_desktop.kkp_catalog import load_catalog, save_catalog
from spt_desktop.kkp_plan import KkpRefused, TAXES
from spt_desktop.runtime import WORKER_FILES


def test_bundled_choices_are_available_without_settings_refresh(tmp_path):
    assert 'resources/kkp-catalog-default.json' in WORKER_FILES
    entries = load_catalog(tmp_path)
    assert set(entries) == set(TAXES)
    assert {kind: len(worksheets) for kind, worksheets in entries.items()} == {
        'rupiah': 7, 'dolar': 7, 'pph21': 1, 'unifikasi': 1, 'ppn': 2,
    }
    assert {kind: sum(map(len, worksheets.values())) for kind, worksheets in entries.items()} == {
        'rupiah': 7, 'dolar': 7, 'pph21': 3, 'unifikasi': 8, 'ppn': 15,
    }
    assert entries['rupiah']['Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa'] == [
        'Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa',
    ]
    assert {
        'Pajak Penghasilan Pasal 23', 'Pajak Penghasilan Pasal 4 Ayat (2) Final', 'Pajak Penghasilan Pasal 26',
    } <= set(entries['unifikasi']['Kertas Kerja Pemotongan Pajak'])
    assert not list(tmp_path.iterdir())


def test_catalog_refresh_replaces_selected_tax_and_preserves_other_taxes(tmp_path):
    bundled = load_catalog(tmp_path)
    save_catalog(tmp_path, {'unifikasi': {'Worksheet': ['Object A']}, 'ppn': {'PPN': ['Object B']}})
    save_catalog(tmp_path, {'unifikasi': {'New worksheet': ['Object C', 'Object D']}})

    overrides = {
        'unifikasi': {'New worksheet': ['Object C', 'Object D']}, 'ppn': {'PPN': ['Object B']},
    }
    assert load_catalog(tmp_path) == {**bundled, **overrides}
    document = json.loads((tmp_path / 'kkp-catalog.json').read_text(encoding='utf-8'))
    assert document == {'version': 1, 'entries': overrides}


@pytest.mark.parametrize('invalid', [
    {'other': {'Worksheet': ['Object']}},
    {'unifikasi': {}},
    {'unifikasi': {'Worksheet': []}},
    {'unifikasi': {'Worksheet': ['Object', 'Object']}},
    {'unifikasi': {'Worksheet': ['Invalid\nobject']}},
])
def test_failed_catalog_refresh_keeps_previous_catalog(tmp_path, invalid):
    save_catalog(tmp_path, {'unifikasi': {'Worksheet': ['Object']}})
    original = load_catalog(tmp_path)
    with pytest.raises(KkpRefused, match='catalog'):
        save_catalog(tmp_path, invalid)
    assert load_catalog(tmp_path) == original


@pytest.mark.parametrize('invalid', [
    '{"version": 2, "entries": {"unifikasi": {"Worksheet": ["Object"]}}}', '{',
])
def test_unrecognized_local_catalog_falls_back_to_bundled_choices(tmp_path, invalid):
    bundled = load_catalog(tmp_path)
    (tmp_path / 'kkp-catalog.json').write_text(invalid, encoding='utf-8')
    assert load_catalog(tmp_path) == bundled


def test_catalog_read_failure_reports_safe_source_and_preserves_defaults(tmp_path, monkeypatch):
    from spt_desktop import kkp_catalog

    events = []
    monkeypatch.setattr(kkp_catalog.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    bundled = load_catalog(tmp_path)
    assert not events
    (tmp_path / 'kkp-catalog.json').write_text('{', encoding='utf-8')
    assert load_catalog(tmp_path) == bundled
    assert events == [('kkp.catalog_read_failed', {
        'level': 'WARNING', 'kkp_catalog_source': 'local', 'kkp_catalog_read_reason': 'invalid',
    })]


def test_unreadable_bundled_catalog_reports_failure(tmp_path, monkeypatch):
    from spt_desktop import kkp_catalog

    events = []
    monkeypatch.setattr(kkp_catalog, 'resource_root', lambda: tmp_path)
    monkeypatch.setattr(kkp_catalog.diagnostics, 'record', lambda event, **fields: events.append((event, fields)))
    assert load_catalog(tmp_path) == {}
    assert events == [('kkp.catalog_read_failed', {
        'level': 'WARNING', 'kkp_catalog_source': 'bundled', 'kkp_catalog_read_reason': 'missing',
    })]
