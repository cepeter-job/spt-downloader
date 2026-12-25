"""Leaf shared coercion helpers for the corporate projection form slices.

The form slices originally aliased every shared name from the large
``coretax_corporate_projection`` compatibility module. The cycle-free numeric
coercion lives here so slices can import it directly while each form keeps its
own reviewed diagnostic codes. This is the first step of the F1/F5 series: the
slice alias blocks, export registries and lazy re-export wrappers still exist
and are retired separately.
"""
from coretax_json import _CorporateNumber, _UnsupportedMetadata
from coretax_masa_bindings import _decimal

_MAX_INTEGER = 999999999999999


def coerce_integer(value, *, type_code, precision_code, nullish=False):
    """Validate a native corporate integer using the caller's exact codes.

    Shared by the L3, L1-D and L11-A form helpers, which were line-identical
    except for their diagnostic literals. ``type_code`` and
    ``precision_code`` are passed verbatim rather than derived from a form
    prefix: the forms do not share one stem (L1-D uses ``numeric_type`` and
    ``numeric_precision`` while L3/L11-A use ``number_*``), so derivation would
    change reviewed diagnostics.
    """
    if value is None and nullish:
        return 0
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata(type_code)
    number = _decimal(value)
    if abs(number) > _MAX_INTEGER or number != number.to_integral_value():
        raise _UnsupportedMetadata(precision_code)
    return int(number)
