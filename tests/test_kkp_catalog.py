import json

import pytest

from spt_desktop.kkp_catalog import load_catalog, save_catalog
from spt_desktop.kkp_plan import KkpRefused


def test_catalog_refresh_replaces_selected_tax_and_preserves_other_taxes(tmp_path):
    save_catalog(tmp_path, {'unifikasi': {'Worksheet': ['Object A']}, 'ppn': {'PPN': ['Object B']}})
    save_catalog(tmp_path, {'unifikasi': {'New worksheet': ['Object C', 'Object D']}})

    assert load_catalog(tmp_path) == {
        'unifikasi': {'New worksheet': ['Object C', 'Object D']}, 'ppn': {'PPN': ['Object B']},
    }
    document = json.loads((tmp_path / 'kkp-catalog.json').read_text(encoding='utf-8'))
    assert set(document) == {'version', 'entries'}


@pytest.mark.parametrize('invalid', [
    {'other': {'Worksheet': ['Object']}},
    {'unifikasi': {}},
    {'unifikasi': {'Worksheet': []}},
    {'unifikasi': {'Worksheet': ['Object', 'Object']}},
    {'unifikasi': {'Worksheet': ['Invalid\nobject']}},
])
def test_failed_catalog_refresh_keeps_previous_catalog(tmp_path, invalid):
    original = {'unifikasi': {'Worksheet': ['Object']}}
    save_catalog(tmp_path, original)
    with pytest.raises(KkpRefused, match='catalog'):
        save_catalog(tmp_path, invalid)
    assert load_catalog(tmp_path) == original


def test_unknown_catalog_version_cannot_supply_preview_choices(tmp_path):
    (tmp_path / 'kkp-catalog.json').write_text(
        '{"version": 2, "entries": {"unifikasi": {"Worksheet": ["Object"]}}}', encoding='utf-8',
    )
    assert load_catalog(tmp_path) == {}
