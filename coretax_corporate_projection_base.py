"""Leaf shared helpers for the corporate projection form slices.

The form slices originally aliased every shared name from the large
``coretax_corporate_projection`` compatibility module. The cycle-free coercion
helpers, canonical-JSON contract/digest and closed-form completeness
predicates, the shared build-pin/URL resolution runtime and the current-Induk
visibility predicate live here so slices can import them directly while each
form keeps its own reviewed diagnostic codes. The compatibility core
re-imports these shared helpers so its existing callers and lazy slice bridge
are unchanged. This is part of the F1/F5 series: the slice alias blocks, export
registries and lazy re-export wrappers still exist and are retired separately.
"""
import json
from hashlib import sha256

from coretax_build_pins import DECEMBER_7_CORPORATE_BUILDS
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


# Reviewed December 7, 2026 control builds shared by l10c, l11b and Induk.
# The static expectation stays separate from the overlay-aware runtime pins
# in _corporate_pins/load_build_pins, which follow mid-run and test overrides.
L10C_CONTROL_BUILDS = dict(DECEMBER_7_CORPORATE_BUILDS)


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


def _corporate_contract_digest(value):
    # Only already-validated JSON DTOs. Type-sensitive canonical bytes also
    # distinguish bool from int and preserve the order of duplicate rows.
    return sha256(json.dumps(value, ensure_ascii=True, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode('ascii')).hexdigest()


def _l3_digest_add(digest, item):
    """Hash one canonical JSON item; newline cannot occur unescaped in JSON."""
    digest.update(json.dumps(item, ensure_ascii=True, sort_keys=True,
                             separators=(',', ':'), allow_nan=False).encode('ascii'))
    digest.update(b'\n')


def _l3_stream_digest(items):
    digest = sha256()
    for item in items:
        _l3_digest_add(digest, item)
    return digest.hexdigest()


# Closed primary-source form contracts. Expected rows and evidence are
# enumerated from admitted original operands, not from projector results.
def _closed_form_expectation(kind, event, *, tables, fields, values, section_facts=None, report_facts=None):
    table_contracts = []
    for table in tables:
        table_contracts.append({
            'name': table['name'], 'rows': len(table['rows']),
            'metadata_digest': _corporate_contract_digest({k: v for k, v in table.items() if k != 'rows'}),
            'rows_digest': _l3_stream_digest(table['rows'])})
    return {'version': 1, 'kind': kind, 'primary_sequence': event['sequence'],
            'tables': table_contracts, 'fields_count': len(fields),
            'fields_digest': _corporate_contract_digest(fields),
            'ledger_count': len(values), 'ledger_digest': _l3_stream_digest(values),
            'section_facts': section_facts or {}, 'report_facts': report_facts or {}}


def _closed_form_complete(section, report, contract, coverage, events, binding, *, primary_sequence, kinds):
    if (not isinstance(section, dict) or not isinstance(report, dict)
            or section.get('name') != report.get('form') or report.get('kind') not in kinds
            or not isinstance(contract, dict) or type(contract.get('version')) is not int or contract['version'] != 1
            or contract.get('kind') != report['kind'] or type(primary_sequence) is not int or primary_sequence <= 0
            or type(contract.get('primary_sequence')) is not int or contract['primary_sequence'] != primary_sequence
            or not isinstance(coverage, dict) or coverage.get('complete') is not True
            or not isinstance(events, list) or not isinstance(binding, dict)):
        return False
    try:
        proof = (binding['raw_negative_projection'] if report['kind'] == 'corporate-l7-stable-negative-v1'
                 else binding['projection'])
        if any(report.get(k) != proof.get(k) for k in ('kind', 'builds', 'route')):
            return False
        event_map = {}
        for item in events:
            if not isinstance(item, dict) or type(item.get('sequence')) is not int or item['sequence'] in event_map:
                return False
            event_map[item['sequence']] = item
        if primary_sequence not in event_map:
            return False
        tables, expected, fields, values = section['tables'], contract['tables'], section['fields'], report['values']
        if (not isinstance(tables, list) or not isinstance(expected, list) or len(tables) != len(expected)
                or not isinstance(fields, list) or not isinstance(values, list)
                or type(contract.get('fields_count')) is not int or contract['fields_count'] != len(fields)
                or type(contract.get('ledger_count')) is not int or contract['ledger_count'] != len(values)
                or _corporate_contract_digest(fields) != contract.get('fields_digest')):
            return False
        for table, spec in zip(tables, expected, strict=True):
            if (not isinstance(table, dict) or not isinstance(spec, dict)
                    or table.get('name') != spec.get('name') or not isinstance(table.get('rows'), list)
                    or type(spec.get('rows')) is not int or len(table['rows']) != spec['rows']
                    or _corporate_contract_digest({k: v for k, v in table.items() if k != 'rows'}) != spec.get('metadata_digest')
                    or _l3_stream_digest(table['rows']) != spec.get('rows_digest')):
                return False
        # Optional profile facts are exact, not merely truthy. Unknown or
        # newly introduced facts cannot silently change the reviewed report.
        report_facts = {k: v for k, v in report.items() if k not in ('form', 'kind', 'builds', 'route', 'values')}
        section_facts = {k: section[k] for k in ('projection_complete', 'projection_reason',
                          'projection_unresolved_fields', 'l11b_der_display') if k in section}
        if (_corporate_contract_digest(report_facts) != _corporate_contract_digest(contract['report_facts'])
                or _corporate_contract_digest(section_facts) != _corporate_contract_digest(contract['section_facts'])):
            return False
        for entry in values:
            seq = entry['response_sequence']
            if type(seq) is not int or seq not in event_map:
                return False
            if entry.get('container') == ['Payload', 'CurrentFormData'] and seq != primary_sequence:
                return False
        return _l3_stream_digest(values) == contract.get('ledger_digest')
    except (KeyError, IndexError, TypeError, ValueError, AttributeError, OverflowError, RecursionError):
        return False
