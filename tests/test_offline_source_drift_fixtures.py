"""Targeted additional synthetic schema drift at the adapter boundary."""
from copy import deepcopy
import hashlib
import json

import pytest

from test_pph21_branch_summary import adapt, branch_case


@pytest.mark.parametrize('defect', [
    'missing-money', 'missing-count', 'string-money', 'null-money', 'boolean-count',
])
def test_branch_required_schema_drift_refuses_native(defect):
    record, bodies, forms = branch_case()
    packet = bodies[-1]
    envelope = json.loads(packet['body'])
    row = envelope['Payload']['Data'][0]
    if defect == 'missing-money':
        del row['SumGrossIncomeBpmp']
    elif defect == 'missing-count':
        del row['CountBpmp']
    elif defect == 'string-money':
        row['SumGrossIncomeBpmp'] = '123456'
    elif defect == 'null-money':
        row['SumGrossIncomeBpmp'] = None
    else:
        row['CountBpmp'] = True
    raw = json.dumps(envelope).encode()
    packet['body'] = raw
    packet['context'].update(bytes=len(raw), sha256=hashlib.sha256(raw).hexdigest())
    before = deepcopy((record, bodies, forms))

    result = adapt(record, bodies, forms)

    assert not result['eligible']
    assert not result['coverage']['complete']
    assert result['sections'] == []
    assert (record, bodies, forms) == before
