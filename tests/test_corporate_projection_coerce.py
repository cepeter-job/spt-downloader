"""Shared corporate coercion keeps every form's reviewed diagnostics.

F5/F1 series: the L3, L1-D, L11-A and L11-C ``*_integer`` validation bodies,
the L3/L1-D/L1-A ordered-sum callbacks and the L4/L3/L11-A text closures were
line-identical except for their error-code literals. They now bind
``coretax_corporate_projection_base`` helpers while passing their own exact
codes, so diagnostics, nullish handling, the 15-digit bound, ordered-sum
first-crossing overflow, Decimal accumulation and blank-text normalization
are pinned. The leaf's optional ``nullish`` switch is exposed by L3/L1-D/L11-A;
L11-C deliberately does not expose it and keeps its reviewed external None
handling (body/render ternaries; the unguarded total site raises the type
code). Product execution is GitHub-runner-only; these are synthetic leaf
checks with no browser, capture or workbook.
"""
from decimal import Decimal

import pytest

from coretax_json import _CorporateNumber, _UnsupportedMetadata
import coretax_corporate_projection as projection
import coretax_corporate_projection_base as base
import coretax_corporate_projection_l11a as l11a_slice
import coretax_corporate_projection_l11b as l11b_slice
import coretax_corporate_projection_l11c as l11c_slice
import coretax_corporate_projection_l1d as l1d_slice
import coretax_corporate_projection_l3 as l3_slice
import coretax_corporate_projection_l4 as l4_slice
import coretax_corporate_projection_l9 as l9_slice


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


def test_l11c_integer_wrapper_keeps_external_nullish_and_reviewed_codes():
    # The l11c wrapper has no nullish switch: the body/render call sites turn
    # None into 0 externally, while the unguarded total-reconciliation site
    # lets None raise the type code. The base default (nullish=False) keeps
    # both paths identical to the original inline helper.
    assert l11c_slice._l11c_integer(_CorporateNumber('123')) == 123
    assert l11c_slice._l11c_integer(_CorporateNumber('999999999999999')) == 999999999999999
    assert l11c_slice._l11c_integer(_CorporateNumber('-999999999999999')) == -999999999999999

    with pytest.raises(TypeError):
        # The one-argument wrapper must not leak the bound helper's optional
        # nullish keyword to callers.
        l11c_slice._l11c_integer(_CorporateNumber('123'), nullish=True)

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsupported_corporate_l11c_number_type$'):
        l11c_slice._l11c_integer(123)  # a plain int is not the native JSON token type

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsupported_corporate_l11c_number_type$'):
        # _CorporateNumber is a str subclass; a real Decimal is still the wrong
        # exact type, so the strict type check rejects it instead of converting.
        l11c_slice._l11c_integer(Decimal('123'))

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsupported_corporate_l11c_number_type$'):
        l11c_slice._l11c_integer(None)

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsupported_corporate_l11c_number_precision$'):
        l11c_slice._l11c_integer(_CorporateNumber('1.5'))  # fractional token is not integral

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsupported_corporate_l11c_number_precision$'):
        l11c_slice._l11c_integer(_CorporateNumber('1000000000000000'))  # over the 15-digit bound


@pytest.mark.parametrize('wrapper,type_code', [
    (l3_slice._l3_integer, 'unsupported_corporate_l3_number_type'),
    (l1d_slice._l1d_integer, 'unsupported_corporate_l1d_numeric_type'),
    (l11a_slice._l11a_integer, 'unsupported_corporate_l11a_number_type'),
], ids=['l3', 'l1d', 'l11a'])
def test_nullish_integer_wrappers_keep_reviewed_interface(wrapper, type_code):
    # L3/L1-D/L11-A expose exactly the original (value, *, nullish=False)
    # interface: the nullish switch keeps its reviewed None-becomes-zero
    # behavior, while the bound helper's refuse_signed_zero knob stays
    # internal to the leaf and must not leak to callers.
    assert wrapper(_CorporateNumber('123')) == 123
    assert wrapper(None, nullish=True) == 0

    with pytest.raises(_UnsupportedMetadata, match='^' + type_code + '$'):
        wrapper(None)  # nullish defaults to False: None is not zero unless requested

    with pytest.raises(TypeError):
        wrapper(_CorporateNumber('123'), refuse_signed_zero=True)


def test_l11b_amount_wrapper_keeps_one_argument_interface():
    # The original L11-B helper took only the value: neither nullish nor
    # refuse_signed_zero is admitted, and None raises the reviewed type code.
    assert l11b_slice._l11b_amount(_CorporateNumber('123')) == 123

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsupported_corporate_l11b_amount_type$'):
        l11b_slice._l11b_amount(None)

    with pytest.raises(TypeError):
        l11b_slice._l11b_amount(_CorporateNumber('123'), nullish=True)

    with pytest.raises(TypeError):
        l11b_slice._l11b_amount(_CorporateNumber('123'), refuse_signed_zero=True)


def test_ordered_sum_raises_at_first_crossing_before_later_cancellation():
    # The bound is checked after every addition, not against the final total.
    # [MAX, +1, -1] ends exactly at MAX, but the +1 crosses after the second add
    # and raises before the trailing -1 can cancel it.
    crossing_then_cancel = [999999999999999, 1, -1]

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsafe_corporate_l3_ordered_sum$'):
        l3_slice._l3_sum(crossing_then_cancel)

    with pytest.raises(_UnsupportedMetadata,
                       match='^unsafe_corporate_l1d_ordered_sum$'):
        l1d_slice._l1d_sum(crossing_then_cancel)

    with pytest.raises(_UnsupportedMetadata, match='^sentinel_ordered_sum$'):
        base.coerce_ordered_sum(crossing_then_cancel, code='sentinel_ordered_sum')

    # Control: cancellation before the crossing never exceeds the bound and
    # returns the exact final total, pinning order rather than only end value.
    reordered = [999999999999999, -1, 1]
    assert l3_slice._l3_sum(reordered) == 999999999999999
    assert l1d_slice._l1d_sum(reordered) == 999999999999999
    assert base.coerce_ordered_sum(reordered, code='sentinel_ordered_sum') == 999999999999999


def test_ordered_sum_preserves_decimal_accumulation_without_int_cast():
    # Balance-form totals can be Decimal; the shared loop must accumulate and
    # return the Decimal result instead of casting the accumulator to int.
    values = [Decimal('100.50'), Decimal('200.25'), Decimal('-0.75')]
    result = base.coerce_ordered_sum(values, code='sentinel_decimal_sum')
    assert result == Decimal('300.00')
    assert isinstance(result, Decimal)

    # The per-add bound still applies to Decimal accumulation, at first crossing.
    with pytest.raises(_UnsupportedMetadata, match='^sentinel_decimal_sum$'):
        base.coerce_ordered_sum(
            [Decimal('999999999999999'), Decimal('1')], code='sentinel_decimal_sum')


@pytest.mark.parametrize('coerce,code', [
    (projection._integer, 'unsupported_corporate_l7_numeric_precision'),
    (projection._l8_integer, 'unsupported_corporate_l8_numeric_precision'),
    (l9_slice._l9_amount, 'unsupported_corporate_l9_amount_precision'),
], ids=['l7', 'l8', 'l9'])
@pytest.mark.parametrize('token', ['1e1000000', '-1e1000000'])
def test_extreme_exponent_tokens_use_the_reviewed_precision_refusal(coerce, code, token):
    # Decimal('1e1000000') is finite, but abs() overflows the default context
    # (Emax 999999). L7/L8/L9 historically mapped that DecimalException to
    # their reviewed precision code; the bound helpers keep that mapping.
    with pytest.raises(_UnsupportedMetadata, match='^' + code + '$'):
        coerce(_CorporateNumber(token))

