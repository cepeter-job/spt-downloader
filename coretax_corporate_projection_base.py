"""Leaf shared helpers for the corporate projection form slices.

The form slices originally aliased every shared name from the large
``coretax_corporate_projection`` compatibility module. The cycle-free coercion
helpers, the shared build-pin/URL resolution runtime and the current-Induk
visibility predicate live here so slices can import them directly while each
form keeps its own reviewed diagnostic codes. The compatibility core
re-imports these shared helpers so its existing callers and lazy slice bridge
are unchanged. This is part of the F1/F5 series: the slice alias blocks, export
registries and lazy re-export wrappers still exist and are retired separately.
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


def coerce_ordered_sum(values, *, code):
    """Accumulate an ordered form total, refusing once it exceeds the bound.

    Shared by the L3, L1-D and L1-A ordered-sum callbacks, which were
    line-identical except for their diagnostic literals. The bound is checked
    after every addition, matching the reviewed per-form loops. Inputs are
    already validated integers (or balance-form Decimals); the accumulator
    type and returned value are otherwise untouched.
    """
    result = 0
    for value in values:
        result += value
        if abs(result) > _MAX_INTEGER:
            raise _UnsupportedMetadata(code)
    return result


def coerce_text(value, *, code):
    """Normalize a nullable text cell and reject non-string native tokens.

    Shared by the L4 module helper and the matching L3/L11-A local closures,
    which were identical except for their diagnostic literals. ``None`` is the
    blank-cell sentinel and becomes ``''``. The simpler
    ``'' if value is None else value`` closures only pass blanks through and
    deliberately do not use this validating helper.
    """
    if value is None:
        return ''
    if type(value) is not str:
        raise _UnsupportedMetadata(code)
    return value


def _corporate_pins(urls):
    # Imported inside the call so a test or a mid-run overlay that replaces
    # ``load_build_pins`` is followed; a module-level import would freeze the
    # reviewed snapshot and silently ignore the override.
    from coretax_build_pins import load_build_pins
    pins = load_build_pins()
    return {url: pins[url] for url in urls if url in pins}


def _current_urls():
    """Resolve the three corporate roles at call time.

    A rotation can move a chunk mid-run; the observer re-measures and records
    the new filename, so a consumer holding import-time URLs would compare the
    fresh proof against a retired URL and refuse.
    """
    from coretax_json import _current_corporate_reference_sources
    return _current_corporate_reference_sources()


def _current_induk_visibility(payload, main, flag, proof):
    """Pinned callback plus an owned enabled form may bind an absent outer flag."""
    current = main.get(flag) if isinstance(main, dict) else None
    if type(current) is not _CorporateNumber or _decimal(current) != 1:
        return False
    if flag not in payload:
        return proof.get('visibility_binding') == 'current-induk-enabled-v1'
    outer = payload[flag]
    return type(outer) is _CorporateNumber and _decimal(outer) == 1
