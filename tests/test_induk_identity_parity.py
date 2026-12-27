"""Independent ordered projection/worksheet identity declaration invariant."""
import pytest

from coretax_badan_template import _INDUK_IDENTITY
from coretax_corporate_projection_induk import INDUK_IDENTITY_FIELDS


def identity_parity(projection, worksheet):
    """Normalize only the outer list/tuple, not row order, captions or owners."""
    return tuple(projection) == tuple(worksheet)


def test_induk_identity_declarations_match_in_order():
    assert len(INDUK_IDENTITY_FIELDS) == len(_INDUK_IDENTITY) == 10
    assert identity_parity(INDUK_IDENTITY_FIELDS, _INDUK_IDENTITY)


@pytest.mark.parametrize('side', ['projection', 'worksheet'])
@pytest.mark.parametrize('mutation', ['owner', 'control', 'caption', 'order', 'missing', 'extra'])
def test_one_sided_identity_drift_is_detected(side, mutation):
    projection = list(INDUK_IDENTITY_FIELDS)
    worksheet = list(_INDUK_IDENTITY)
    changed = projection if side == 'projection' else worksheet
    if mutation in ('owner', 'control', 'caption'):
        row = list(changed[0])
        row[('owner', 'control', 'caption').index(mutation)] = 'SYNTHETIC_CHANGED'
        changed[0] = tuple(row)
    elif mutation == 'order':
        changed[0], changed[1] = changed[1], changed[0]
    elif mutation == 'missing':
        changed.pop()
    else:
        changed.append(changed[0])
    assert not identity_parity(projection, worksheet)
