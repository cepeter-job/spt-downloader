"""Synthetic source-only L1-D contracts; execution belongs to GitHub runners."""
from copy import deepcopy
import importlib
import json

import pytest

from coretax_json import _corporate_json, _UnsupportedMetadata
from support_observer_fixture_data import (L1D_TREE_FIELDS as TREE_FIELDS, L1D_ORDER as ORDER,  # noqa: F401
    L1D_CODES as CODES,  # noqa: F401
    L1D_ASSETS as ASSETS, L1D_ASSET_CALC as ASSET_CALC,  # noqa: F401
    L1D_DEBTS as DEBTS, L1D_DEBT_CALC as DEBT_CALC, L1D_EQUITY as EQUITY,  # noqa: F401
    L1D_HEADERS as HEADERS, L1D_SPANS as SPANS, l1d_source as source)  # noqa: F401



def project(raw=None, *, migrated=False, headers=None, spans=None):
    helper = getattr(importlib.import_module('coretax_corporate_projection_l1d'), 'project_l1d', None)
    assert callable(helper), 'Source-bound L1-D projector is absent'
    captured = _corporate_json(json.dumps(source() if raw is None else raw))
    before = deepcopy(captured)
    try:
        return helper(captured, migrated=migrated, headers=deepcopy(HEADERS if headers is None else headers),
            footer_spans=deepcopy(SPANS if spans is None else spans),
            tax_type='ICT_RCIT', locale='id-ID', timezone_name='Asia/Jakarta')
    finally:
        assert captured == before, 'Projection must preserve the parsed source as well as captured bytes'


def tree_row(raw, code):
    return next(row['Data'] for row in raw['L1dTreeData'] if row['Data']['AccountCode'] == code)


def test_flatten_order_uses_unique_codes_not_source_order_and_keeps_5322():
    raw = source()
    raw['L1dTreeData'].reverse()
    before = deepcopy(raw)
    result = project(raw)
    table, assets, debts = result['tables']
    assert raw == before
    actual = [row[0] if row[0] else row[1] for row in table['rows'][:table['body_row_count']]]
    assert actual == ORDER
    assert table['body_row_count'] == 35 and table['source_total'] == 35
    assert table['footer_spans'] == SPANS[0]
    assert table['footer'] == [['4800', 'Laba (Rugi) Sebelum Pajak', *(['0'] * 6), '', '0']]
    for index, item in enumerate((table, assets, debts), 1):
        assert item['source_structure'] == {'form': 'L1-D', 'component': f'rsh-citr-l1d-grid{index}',
            'groups': ['A. LAPORAN LABA RUGI' if index == 1 else 'B. LAPORAN POSISI KEUANGAN']}
    assert any(entry['path'][-1] == 'AccountCode' and entry['value'] == '5322'
               for entry in result['provenance'])


@pytest.mark.parametrize('defect', ['missing-5322', 'duplicate-code', 'bad-children', 'empty-tree'])
def test_ambiguous_or_default_tree_does_not_get_an_invented_body(defect):
    raw = source()
    if defect == 'missing-5322':
        raw['L1dTreeData'] = [r for r in raw['L1dTreeData'] if r['Data']['AccountCode'] != '5322']
    elif defect == 'duplicate-code':
        raw['L1dTreeData'].append(deepcopy(raw['L1dTreeData'][0]))
    elif defect == 'bad-children':
        raw['L1dTreeData'][0]['Children'] = {}
    else:
        raw['L1dTreeData'] = []
    with pytest.raises(_UnsupportedMetadata):
        project(raw)


def test_four_masks_match_consumer_while_correction_codes_keep_order_and_duplicates():
    raw = source()
    for code in ('4021', '4013', '4300'):
        tree_row(raw, code).update({field: 7 for field in TREE_FIELDS})
    tree_row(raw, '4021')['BlockFields'] = {'NonTaxableObject': True, 'CorrectionCode': True}
    result = project(raw)
    rows = {row[0]: row for row in result['tables'][0]['rows']}
    assert rows['4021'][2:] == ['7', '', '7', '7', '7', '7', '0001; 0001', '7']
    assert rows['4013'][2:] == ['7', '', '', '7', '7', '7', '0001; 0001', '7']
    assert rows['4300'][2:] == ['7', '', '', '7', '', '', '0001; 0001', '7']


@pytest.mark.parametrize('migrated', [False, True])
def test_tree_footer_has_seven_captured_totals_and_separate_migration_rule(migrated):
    raw = source()
    for field in TREE_FIELDS:
        tree_row(raw, '4500')[field] = 4
        tree_row(raw, '4700')[field] = 9
        raw['L1dTreeTotalRow'][field] = 101 if migrated else 13
    result = project(raw, migrated=migrated)
    footer = result['tables'][0]['footer'][0]
    assert [footer[i] for i in (2, 3, 4, 5, 6, 7, 9)] == ['101' if migrated else '13'] * 7
    assert sum(entry['path'][:2] == ['L1dFormData', 'L1dTreeTotalRow']
               for entry in result['provenance']) == 7


@pytest.mark.parametrize('field', TREE_FIELDS)
def test_nonmigrated_reported_tree_total_must_reconcile(field):
    raw = source()
    raw['L1dTreeTotalRow'][field] = 1
    with pytest.raises(_UnsupportedMetadata):
        project(raw)


def test_balance_sheet_totals_keep_captured_values_after_exact_signed_reconciliation():
    raw = source()
    assets = raw['L1dAssets']
    for number, code in enumerate(ASSETS, 1):
        assets['AC' + code] = number
    assets['AC1700'] = sum((-1 if c.startswith('-') else 1) * assets['AC' + c.lstrip('-')]
                          for c in ASSET_CALC)
    debts = raw['L1dLiabilitiesAndEquity']
    for number, code in enumerate([*DEBTS, *EQUITY], 1):
        debts['AC' + code] = number
    debts['AC2999'] = sum(debts['AC' + code] for code in DEBT_CALC)
    debts['AC3299'] = sum(debts['AC' + code] for code in EQUITY)
    debts['AC3300'] = debts['AC2999'] + debts['AC3299']
    result = project(raw)
    assert result['tables'][1]['footer'][0] == ['1700', 'Jumlah Aset', str(assets['AC1700'])]
    assert result['tables'][2]['footer'][0] == ['3300', 'Jumlah Liabilitas dan Ekuitas', str(debts['AC3300'])]
    for field in ('AC1700', 'AC2999', 'AC3299', 'AC3300'):
        assert any(entry['path'][-1] == field for entry in result['provenance'])


@pytest.mark.parametrize('container,field', [('L1dAssets', 'AC1700'),
    ('L1dLiabilitiesAndEquity', 'AC2999'), ('L1dLiabilitiesAndEquity', 'AC3299'),
    ('L1dLiabilitiesAndEquity', 'AC3300')])
def test_missing_or_mismatched_reported_balance_sheet_total_is_unsupported(container, field):
    raw = source()
    raw[container][field] = 1
    with pytest.raises(_UnsupportedMetadata):
        project(raw)
    del raw[container][field]
    with pytest.raises(_UnsupportedMetadata):
        project(raw)


@pytest.mark.parametrize('value', [True, '7', 1.5, 1000000000000000])
def test_unsupported_arithmetic_types_never_become_tax_values(value):
    raw = source()
    raw['L1dAssets']['AC1101'] = value
    with pytest.raises(_UnsupportedMetadata):
        project(raw)


def test_ordered_asset_overflow_is_not_hidden_by_a_safe_final_total():
    raw = source()
    raw['L1dAssets'].update(AC1101=999999999999999, AC1122=1, AC1131=1,
                          AC1700=999999999999999)
    with pytest.raises(_UnsupportedMetadata):
        project(raw)


@pytest.mark.parametrize('migrated', [None, 0, 'false'])
def test_migration_flag_is_never_inferred(migrated):
    with pytest.raises(_UnsupportedMetadata):
        project(migrated=migrated)


@pytest.mark.parametrize('value', [None, 'missing'])
def test_missing_or_null_raw_masks_are_terminal_false_without_source_defaults(value):
    raw = source()
    for row in raw['L1dTreeData']:
        if value == 'missing':
            del row['Data']['BlockFields']
        else:
            row['Data']['BlockFields'] = None
    before = deepcopy(raw)
    assert project(raw)['tables'] == project()['tables']
    assert raw == before


def test_submitted_inert_and_overwritten_metadata_do_not_replace_retained_source():
    raw = source()
    for row in raw['L1dTreeData']:
        row['Data']['RowOptions'] = {'IsShowEdit': True, 'IsShowDelete': True}
        row['Data']['StyleOptions'] = {'Style': None, 'DescriptionStyle': None}
        row['Data']['BlockFields']['CorrectionCode'] = {'SYNTHETIC_UNUSED': True}
    changed = tree_row(raw, '5311')
    changed['StyleOptions'] = {'Style': 'display:none', 'DescriptionStyle': 'visibility:hidden'}
    changed['BlockFields']['NonTaxableObject'] = 'SYNTHETIC OVERWRITTEN MASK'
    before = deepcopy(raw)
    assert project(raw)['tables'] == project()['tables']
    assert raw == before


@pytest.mark.parametrize('field', ['Style', 'DescriptionStyle'])
def test_effective_unknown_caption_css_stays_unsupported(field):
    raw = source()
    tree_row(raw, '4021')['StyleOptions'] = {field: 'display:none'}
    with pytest.raises(_UnsupportedMetadata):
        project(raw)


@pytest.mark.parametrize('children', [None, 'missing', []])
@pytest.mark.parametrize('expanded', [None, 'missing', False, True])
def test_leaf_omissions_and_expansion_metadata_do_not_remove_flattened_rows(children, expanded):
    raw = source()
    for row in raw['L1dTreeData']:
        if children == 'missing':
            del row['Children']
        else:
            row['Children'] = children
        if expanded == 'missing':
            del row['Expanded']
        else:
            row['Expanded'] = expanded
    assert project(raw)['tables'] == project()['tables']
