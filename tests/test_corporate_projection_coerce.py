"""Shared corporate integer coercion keeps every form's reviewed diagnostics.

F5/F1 series: the L3, L1-D and L11-A ``*_integer`` helpers were line-identical
except for their error-code literals. They now bind
``coretax_corporate_projection_base.coerce_integer`` while passing their own
exact type/precision codes, so diagnostics, nullish handling and the 15-digit
bound are pinned. Product execution is GitHub-runner-only; these are synthetic
leaf checks with no browser, capture or workbook.
"""
import pytest

from coretax_json import _CorporateNumber, _UnsupportedMetadata
import coretax_corporate_projection_base as base
import coretax_corporate_projection_l11a as l11a_slice
import coretax_corporate_projection_l1d as l1d_slice
import coretax_corporate_projection_l3 as l3_slice


@pytest.mark.parametrize('coerce,type_code,precision_code', [
    (l3_slice._l3_integer,
     'unsupported_corporate_l3_number_type', 'unsupported_corporate_l3_number_precision'),
    (l1d_slice._l1d_integer,
     'unsupported_corporate_l1d_numeric_type', 'unsupported_corporate_l1d_numeric_precision'),
    (l11a_slice._l11a_integer,
     'unsupported_corporate_l11a_number_type', 'unsupported_corporate_l11a_number_precision'),
], ids=['l3', 'l1d', 'l11a'])
def test_form_integer_helper_preserves_reviewed_codes_nullish_and_bound(
        coerce, type_code, precision_code):
    assert coerce(None, nullish=True) == 0
    assert coerce(_CorporateNumber('123')) == 123

    with pytest.raises(_UnsupportedMetadata, match='^' + type_code + '$'):
        coerce(123)  # a plain int is not the native JSON number token type

    with pytest.raises(_UnsupportedMetadata, match='^' + precision_code + '$'):
        coerce(_CorporateNumber('1.5'))  # fractional token is not an integral value

    with pytest.raises(_UnsupportedMetadata, match='^' + precision_code + '$'):
        coerce(_CorporateNumber('1000000000000000'))  # above the reviewed 15-digit integer bound


def test_shared_coerce_integer_uses_passed_codes_verbatim():
    # Sentinel codes prove the base does not derive a prefix (L1-D uses
    # numeric_* while L3/L11-A use number_*); each form owns its literals.
    with pytest.raises(_UnsupportedMetadata, match='^sentinel_type$'):
        base.coerce_integer(
            123, type_code='sentinel_type', precision_code='sentinel_precision')

    with pytest.raises(_UnsupportedMetadata, match='^sentinel_precision$'):
        base.coerce_integer(
            _CorporateNumber('1.5'), type_code='sentinel_type',
            precision_code='sentinel_precision')

    assert base.coerce_integer(
        None, nullish=True, type_code='t', precision_code='p') == 0
    assert base.coerce_integer(
        _CorporateNumber('42'), type_code='t', precision_code='p') == 42
