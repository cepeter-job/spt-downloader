"""Shared corporate coercion keeps every form's reviewed diagnostics.

F5/F1 series: the L3, L1-D and L11-A ``*_integer`` helpers, the L3/L1-D/L1-A
ordered-sum callbacks and the L4/L3/L11-A text closures were line-identical
except for their error-code literals. They now bind
``coretax_corporate_projection_base`` helpers while passing their own exact
codes, so diagnostics, nullish handling, the 15-digit bound, ordered-sum
overflow and blank-text normalization are pinned. Product execution is
GitHub-runner-only; these are synthetic leaf checks with no browser, capture
or workbook.
"""
import pytest

from coretax_json import _CorporateNumber, _UnsupportedMetadata
import coretax_corporate_projection_base as base
import coretax_corporate_projection_l11a as l11a_slice
import coretax_corporate_projection_l1d as l1d_slice
import coretax_corporate_projection_l3 as l3_slice
import coretax_corporate_projection_l4 as l4_slice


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
    assert coerce(_CorporateNumber('999999999999999')) == 999999999999999
    assert coerce(_CorporateNumber('-999999999999999')) == -999999999999999

    with pytest.raises(_UnsupportedMetadata, match='^' + type_code + '$'):
        coerce(123)  # a plain int is not the native JSON number token type

    with pytest.raises(_UnsupportedMetadata, match='^' + type_code + '$'):
        coerce(None)  # nullish defaults to False: blank is not zero unless requested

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


@pytest.mark.parametrize('sum_fn,code', [
    (l3_slice._l3_sum, 'unsafe_corporate_l3_ordered_sum'),
    (l1d_slice._l1d_sum, 'unsafe_corporate_l1d_ordered_sum'),
], ids=['l3', 'l1d'])
def test_ordered_sum_wrappers_accumulate_and_enforce_reviewed_bound(sum_fn, code):
    assert sum_fn([]) == 0
    assert sum_fn([1, 2, 3]) == 6
    assert sum_fn([999999999999999]) == 999999999999999  # exact positive bound is allowed
    assert sum_fn([-999999999999999]) == -999999999999999  # exact negative bound is allowed

    with pytest.raises(_UnsupportedMetadata, match='^' + code + '$'):
        sum_fn([999999999999999, 1])  # crosses the bound only after the second addition

    with pytest.raises(_UnsupportedMetadata, match='^' + code + '$'):
        sum_fn([-999999999999999, -1])


def test_shared_coerce_ordered_sum_passes_code_verbatim():
    assert base.coerce_ordered_sum([1, 2], code='sentinel_sum') == 3
    with pytest.raises(_UnsupportedMetadata, match='^sentinel_sum$'):
        base.coerce_ordered_sum([10**15], code='sentinel_sum')


def test_l4_text_wrapper_normalizes_blank_and_pins_reviewed_code():
    assert l4_slice._l4_text(None) == ''
    assert l4_slice._l4_text('TAX ID') == 'TAX ID'
    with pytest.raises(_UnsupportedMetadata, match='^unsupported_corporate_l4_text$'):
        l4_slice._l4_text(123)  # a non-string native value is not an accepted text cell


def test_shared_coerce_text_passes_code_verbatim():
    assert base.coerce_text(None, code='sentinel_text') == ''
    assert base.coerce_text('ok', code='sentinel_text') == 'ok'
    with pytest.raises(_UnsupportedMetadata, match='^sentinel_text$'):
        base.coerce_text(123, code='sentinel_text')
