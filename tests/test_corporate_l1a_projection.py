"""Synthetic coverage for the submitted corporate L1-A projection."""
import json

import pytest

from coretax_json import _corporate_json, _UnsupportedMetadata


CODES = (
    4002, 4003, 4004, 4011, 4012, 4013, 4020, 5001, 5003, 5007, 5008, 5009, 5020,
    4300, 4199, *range(5311, 5323), 5399, 5400, 4500, 4501, 4503, 4511, 4599, 4600,
    5405, 5409, 5421, 5499, 5500, 4700,
)
AMOUNTS = ('Amount', 'NonTaxableObject', 'SubjectToFinalTax', 'NonFinal',
           'PositiveFiscalCorrection', 'NegativeFiscalCorrection', 'FinalAmount')


def source():
    def node(code):
        return {'AccountCode': code, 'Description': f'Synthetic account {code}',
                **dict.fromkeys(AMOUNTS, 0), 'CorrectionCode': ['A01', 'A01'],
                'RowOptions': {'IsShowAdd': False, 'IsShowEdit': code not in
                               (4004, 4020, 5020, 4300, 5400, 4500, 4600, 5500, 4700),
                               'IsShowDelete': False}}

    rows = [dict(Data=node(code), Children=[]) for code in reversed(CODES)]
    rows[-1]['Data']['Amount'] = 1250
    rows[-1]['Data']['NonTaxableObject'] = 200
    for item in rows:
        data = item['Data']
        if data['AccountCode'] == 5312:
            data['NonTaxableObject'] = data['SubjectToFinalTax'] = None
        if not data['RowOptions']['IsShowEdit']:
            data['CorrectionCode'] = None
    footer = node(4800)
    footer['RowOptions']['IsShowEdit'] = False
    footer['CorrectionCode'] = None
    return {
        'L1aTreeData': rows,
        'L1aTreeTotalRow': footer,
        'L1aAssets': {'AC1101': 1234, 'AC1131': 4, 'AC1700': 1230, 'AC1122': None},
        'L1aLiabilitiesAndEquity': {'AC2102': 30, 'AC2999': 30, 'AC3102': 1200,
                                   'AC3299': 1200, 'AC3300': 1230},
    }


def project(form):
    from coretax_corporate_projection_l1a import project_l1a

    return project_l1a(_corporate_json(json.dumps(form)))


def test_l1a_keeps_three_tables_masks_and_sparse_currency_controls():
    raw = source()
    next(n['Data'] for n in raw['L1aTreeData'] if n['Data']['AccountCode'] == 4004)['CorrectionCode'] = None
    result = project(raw)
    tables = result['tables']
    assert [table['body_row_count'] for table in tables] == [47, 33, 29]
    assert [table['footer'][0][0] for table in tables] == ['4800', '1700', '3300']
    income = {row[0]: row for row in tables[0]['rows']}
    assert income['4002'][2:4] == ['1.250', '200']
    assert income['4002'][8] == 'A01; A01'
    assert income['4004'][3:5] == ['', '']
    assert income['4004'][6:9] == ['', '', '']
    assets = {row[0]: row[2] for row in tables[1]['rows']}
    assert assets['1101'] == 'Rp. | 1.234'
    assert assets['1122'] == 'Rp.'
    assert assets['1123'] == 'Rp.'
    evidence = {tuple(item['path']): item['type'] for item in result['provenance']}
    assert evidence[('L1aFormData', 'L1aAssets', 'AC1122')] == 'null'
    assert evidence[('L1aFormData', 'L1aAssets', 'AC1123')] == 'missing'


def test_l1a_admits_observed_account_strings_without_losing_source_type():
    raw = source()
    original = project(raw)['tables']
    for node in raw['L1aTreeData']:
        node['Data']['AccountCode'] = str(node['Data']['AccountCode'])
    raw['L1aTreeTotalRow']['AccountCode'] = '4800'
    result = project(raw)
    assert result['tables'] == original
    accounts = [item for item in result['provenance'] if item['path'][-1] == 'AccountCode']
    assert len(accounts) == len(CODES) + 1
    assert {item['type'] for item in accounts} == {'string'}
    assert {item['value'] for item in accounts} == {str(code) for code in (*CODES, 4800)}


@pytest.mark.parametrize('bad', ['04002', ' 4002', '4002.0', '４００２', True, 4002.0])
def test_l1a_refuses_noncanonical_account_codes(bad):
    raw = source()
    raw['L1aTreeData'][-1]['Data']['AccountCode'] = bad
    with pytest.raises(_UnsupportedMetadata, match='unsupported_corporate_l1a_account'):
        project(raw)


@pytest.mark.parametrize('fault', ['duplicate', 'unknown_balance_code', 'bad_total', 'unsafe_number'])
def test_l1a_refuses_unsupported_original(fault):
    raw = source()
    if fault == 'duplicate':
        raw['L1aTreeData'].append(raw['L1aTreeData'][0])
    elif fault == 'unknown_balance_code':
        raw['L1aAssets']['AC9999'] = 0
    elif fault == 'bad_total':
        raw['L1aAssets']['AC1700'] += 1
    else:
        raw['L1aAssets']['AC1101'] = 1.25
    with pytest.raises(_UnsupportedMetadata, match='corporate_l1a'):
        project(raw)
