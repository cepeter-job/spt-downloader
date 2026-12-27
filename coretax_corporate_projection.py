"""Source-bound corporate presentation with separately proved form branches."""
from coretax_contract_literals import PPH_UNDER_OVERPAYMENT_SECTION, TAXPAYER_AGGREGATE_FIELD
from copy import deepcopy  # noqa: F401 - re-exported for moved form slices.
from datetime import datetime, timedelta, timezone  # noqa: F401
from decimal import Decimal, DecimalException, localcontext  # noqa: F401
from fractions import Fraction  # noqa: F401
from hashlib import sha256  # noqa: F401
from itertools import islice  # noqa: F401
import math  # noqa: F401 - re-exported for moved form slices.
import re

from coretax_json import (ORIGIN, CORPORATE_COUNTRY_REFERENCE_URL, JsonSafetyError,  # noqa: F401
                          CORPORATE_L3_REFERENCE_URLS, CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL,
                          CORPORATE_L4_GRID_URL, CORPORATE_L4_FOOTER_URL,
                          CORPORATE_L11A_REFERENCE_URLS, CORPORATE_L11A_GRID_URLS,
                          CORPORATE_REFERENCE_REQUESTS, CORPORATE_L10_REFERENCE_URLS,
                          CORPORATE_L4_REFERENCE_URLS, L4_CATALOG_MAX_BYTES, CORPORATE_L2_REFERENCE_URLS,  # noqa: F401
                          L10A_CATALOG_MAX_BYTES,
                          CORPORATE_L9_REFERENCE_URLS, CORPORATE_INDUK_REFERENCE_URLS,  # noqa: F401
                          INDUK_RATE_CATALOG_MAX_BYTES,
                          CORPORATE_L10A_GRID_URL,
                          _CorporateNumber, _UnsupportedMetadata, _corporate_json,
                          _corporate_request_key, _corporate_integer,
                          _corporate_rows, _corporate_table,
                          _select_reference_version, _reference_consumer_order, _reference_locale)  # noqa: F401
from coretax_masa_bindings import _decimal, _number, _evidence  # noqa: F401
from coretax_build_pins import DECEMBER_7_CORPORATE_BUILDS, load_build_pins, resolve_role_url  # noqa: F401
from coretax_corporate_projection_base import (  # noqa: F401 - re-exported for moved form slices.
    L10C_CONTROL_BUILDS,
    _MAX_INTEGER,
    _closed_form_complete as _closed_form_complete,
    _closed_form_expectation as _closed_form_expectation,
    _corporate_contract_digest as _corporate_contract_digest,
    _corporate_pins,
    _current_urls,
    _l3_digest_add as _l3_digest_add,
    _l3_stream_digest as _l3_stream_digest,
)

# Resolved through the role so a rotation that renames a chunk is followed
# without a release; the reviewed default applies until the overlay records
# a new filename for that role.
CIT_SOURCE = resolve_role_url('cit', ORIGIN + '/returnsheets/id-ID/525.4e63a9d496f5561d.js')
MAIN_SOURCE = resolve_role_url('main', ORIGIN + '/returnsheets/id-ID/main.cc3b47ac53bd3440.js')
VENDOR_SOURCE = resolve_role_url('vendor', ORIGIN + '/returnsheets/id-ID/vendor.c32c4ee39d966e30.js')


BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE))
L7_NEGATIVE_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
L11C_BUILD_DIGESTS = {**BUILD_DIGESTS, **_corporate_pins((VENDOR_SOURCE,))}
L10C_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L1D_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L3_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L11A_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L8_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
L11B_HYDRATED_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
L10B_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)
INDUK_ROOT = 'MainFormData'


L9_DETAIL_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
INDUK_SUBMITTED_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))
# Original fixed-point no-activity submitted profile. These three inputs
# are predicates, never aliases for the blank-name amount caption controls.
INDUK_INACTIVE_SELECTORS = ('IsIncomeSubject', 'IsIncomeExcluded', 'IsIncomeTaxDeduction')
INDUK_INACTIVE_FIELDS = (
    ('C. PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL DAN YANG TIDAK TERMASUK OBJEK PAJAK',
     'TotalIncomeSubject',
     '2. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang dikenakan PPh yang bersifat final? * / Tidak / Ya'),
    ('C. PENGHASILAN YANG DIKENAKAN PPh YANG BERSIFAT FINAL DAN YANG TIDAK TERMASUK OBJEK PAJAK',
     'TotalIncomeExcluded',
     '3. Apakah Wajib Pajak menerima atau memperoleh penghasilan yang tidak termasuk objek pajak? * / Tidak / Ya'),
    ('E. PENGURANG PPh TERUTANG', 'TotalIncomeTaxDeduction',
     '16. Apakah Wajib Pajak memperoleh Fasilitas Pengurangan PPh Badan? * / Tidak / Ya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'UnderpaymentIncomeDueAmended',
     '18.b. PPh yang kurang atau lebih bayar karena pembetulan'),
)




L7_ROOT = 'CalculationOfFiscalLossCompensation'
L2_BUILD_DIGESTS = _corporate_pins((CIT_SOURCE, MAIN_SOURCE, VENDOR_SOURCE))


def _integer(value):
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l7_numeric_type')
    try:
        number = _decimal(value)
        if abs(number) > _MAX_INTEGER or number != number.to_integral_value():
            raise _UnsupportedMetadata('unsupported_corporate_l7_numeric_precision')
        return int(number)
    except DecimalException:
        raise _UnsupportedMetadata('unsupported_corporate_l7_numeric_precision') from None


def _year(value):
    if (type(value) not in (str, _CorporateNumber) or len(value) > 32
            or not re.fullmatch(r'[0-9]+', value) or not 1900 <= int(value) <= 2100):
        raise _UnsupportedMetadata('unsupported_corporate_l7_year')
    return int(value)






def _l8_integer(value):
    if type(value) is not _CorporateNumber:
        raise _UnsupportedMetadata('unsupported_corporate_l8_numeric_type')
    try:
        number = _decimal(value)
    except DecimalException:
        raise _UnsupportedMetadata('unsupported_corporate_l8_numeric_precision') from None
    # Exact integral tokens only: no fractional truncation, no signed zero,
    # no overflow. Negative integers are legitimate (loss-making returns).
    if (abs(number) > _MAX_INTEGER or number != number.to_integral_value()
            or number.is_zero() and number.is_signed()):
        raise _UnsupportedMetadata('unsupported_corporate_l8_numeric_precision')
    return int(number)









































L4_POPULATED_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)





















INDUK_RATE_KIND = 'corporate-induk-submitted-rate-v4'
INDUK_DEPENDENT_KIND = 'corporate-induk-submitted-dependent-v5'
INDUK_FISCAL_KIND = 'corporate-induk-submitted-fiscal-v6'
INDUK_AMENDMENT_KIND = 'corporate-induk-submitted-amendment-v7'
INDUK_INDEPENDENT_KIND = 'corporate-induk-submitted-capabilities-v8'
INDUK_LIVE_KIND = 'corporate-induk-submitted-controls-v9'
_INDUK_INDEPENDENT_KINDS = (INDUK_INDEPENDENT_KIND, INDUK_LIVE_KIND)
_INDUK_FISCAL_KINDS = (INDUK_FISCAL_KIND, INDUK_AMENDMENT_KIND)
_INDUK_DEPENDENT_KINDS = (INDUK_DEPENDENT_KIND, *_INDUK_FISCAL_KINDS)
INDUK_AMENDMENT_FIELDS = (
    (PPH_UNDER_OVERPAYMENT_SECTION, 'ReplacementPrevious', 'Ganti SPT sebelumnya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'UnderpaymentIncomeInAmended',
     '18.a. PPh yang kurang atau lebih bayar pada SPT yang dibetulkan / Ganti SPT sebelumnya'),
    INDUK_INACTIVE_FIELDS[-1],
)
INDUK_AMENDMENT_CONTROLS = ('UnderpaymentIncomeInAmended', 'UnderpaymentIncomeDueAmended',
                            'ReplacementPrevious:absent')
_INDUK_RATE_KINDS = (INDUK_RATE_KIND, *_INDUK_DEPENDENT_KINDS)
_INDUK_REVIEWED_KINDS = (*_INDUK_RATE_KINDS, *_INDUK_INDEPENDENT_KINDS)
INDUK_FISCAL_FIELDS = (
    ('D. PENGHITUNGAN PPh', 'FiscalNetIncomeAfterTax', '7. Penghasilan Neto Fiskal Setelah Fasilitas Pajak'),
    ('D. PENGHITUNGAN PPh', 'TaxableIncome', '9. Penghasilan Kena Pajak'),
)
INDUK_RATE_BUILDS = dict(L10C_CONTROL_BUILDS)
# The CIT consumer is byte-identical to the original v9 review. The new
# MAIN/VENDOR tuple is reviewed only for Induk's existing v9 controls.
_INDUK_ROTATED_BUILDS = {
    ORIGIN + '/returnsheets/id-ID/525.98aaab04bf61e25a.js':
        'cf75194244f31615e63b0b4ebe6497a85da088005b8574feb5d743a7ec874239',
    ORIGIN + '/returnsheets/id-ID/main.56a6958fa8bb8c88.js':
        '7aff60dd70bb9fdd3c743ad5ea461bd2df6a2b9e85625a168714d374c0bb8055',
    ORIGIN + '/returnsheets/id-ID/vendor.090ea4e2199d5b65.js':
        'dc8528623b2fc4b6ce3503734f1f2c45a2ac0015985f034101c6157e923cae50',
}
_INDUK_RATE_FIELD = ('D. PENGHITUNGAN PPh', 'TaxRate', '11. Tarif Pajak *')
_INDUK_RATE_CODES = frozenset(('TX01', 'TX02', 'TX03', 'TX04'))
















_INDUK_L13C_ROOT = 'L13CListOfTaxFacilityOfCorporateIncomeTaxReduction'












_INDUK_CONTRACT_KINDS = ('corporate-induk-v1', 'corporate-induk-submitted-v2',
                         'corporate-induk-submitted-v3', *_INDUK_REVIEWED_KINDS)
_INDUK_BASE_IDENTITY = ('PeriodYear', 'PeriodMonthStart', 'PeriodMonthEnd', 'ReturnSheetModel',
                        'TIN', 'Name', 'Email', 'PhoneNumber')

















L10A_BUILD_DIGESTS = dict(L11C_BUILD_DIGESTS)






_REVIEWED_UNFILTERED_GRID_SIZES = (10, 50)


def _reviewed_unfiltered_grid_query(query, record_id, offset, *, size=None, reason):
    """Admit the exact observed unfiltered read and one stable page size."""
    if (not isinstance(query, dict) or type(offset) is not int or offset < 0
            or type(query.get('Rows')) is not int or query['Rows'] not in _REVIEWED_UNFILTERED_GRID_SIZES
            or size is not None and query['Rows'] != size
            or offset % query['Rows']):
        raise _UnsupportedMetadata(reason)
    expected = {'ReturnSheetRecordId': record_id, 'First': offset, 'Rows': query['Rows'],
                'SortField': '', 'SortOrder': 1, 'Filters': [], 'LanguageId': 'id-ID'}
    if _corporate_request_key(query) != _corporate_request_key(expected):
        raise _UnsupportedMetadata(reason)
    return expected












































































def apply_projections(sections, observed_forms, *, root, payload, record, event, country_packets=None,
                      reference_packets=None, auxiliary_packets=None, grid_packets=None, contracts=None):
    """Replace only explicitly declared semantic sections after packet safety."""
    # Endgame: the lazy core wrappers are removed. Resolve each form slice at
    # call time (not module top level) so core never imports a slice during its
    # own initialization: slices back-edge to core for the deferred resident
    # helpers, and a top-level core->slice import would close a cycle. These
    # call-time from-imports are the direct owners and stay monkeypatchable on
    # the owning slice module (the observer/project tests patch that owner).
    from coretax_corporate_projection_induk import _apply_induk
    from coretax_corporate_projection_l10a import _apply_l10a
    from coretax_corporate_projection_l10b import _apply_l10b
    from coretax_corporate_projection_l10c import _apply_l10c
    from coretax_corporate_projection_l11a import _apply_l11a
    from coretax_corporate_projection_l11b import _apply_l11b
    from coretax_corporate_projection_l11c import _apply_l11c
    from coretax_corporate_projection_l1a import _apply_l1a
    from coretax_corporate_projection_l1d import _apply_l1d
    from coretax_corporate_projection_l2 import _apply_l2
    from coretax_corporate_projection_l3 import _apply_l3
    from coretax_corporate_projection_l4 import _apply_l4
    from coretax_corporate_projection_l6 import _apply_l6
    from coretax_corporate_projection_l7 import (
        _l7_negative_profile, _l7_source_contract, project_l7)
    from coretax_corporate_projection_l8 import _apply_l8
    from coretax_corporate_projection_l9 import _apply_l9
    projected = []
    for binding, section in zip(observed_forms, sections):
        if 'projection' not in binding:
            continue  # Preserve old evidence-leaf captures and caller contracts.
        # An Induk binding that also declares extra evidence roots is left as
        # plain evidence: only the reviewed single-root form is projected.
        if binding['name'] == 'Induk':
            if binding.get('paths') == [[INDUK_ROOT]]:
                projected.append(_apply_induk(binding, section, observed_forms, root=root,
                    payload=payload, record=record, event=event, reference_packets=reference_packets or {},
                    auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L10-A':
            projected.append(_apply_l10a(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event, grid_packets=grid_packets or {},
                reference_packets=reference_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L6':
            projected.append(_apply_l6(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event))
            continue
        if binding['name'] == 'L2':
            projected.append(_apply_l2(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event, reference_packets=reference_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L10-B':
            projected.append(_apply_l10b(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event))
            continue
        if binding['name'] == 'L11-A':
            projected.append(_apply_l11a(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {},
                auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L3':
            projected.append(_apply_l3(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {},
                auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L1-A':
            projected.append(_apply_l1a(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L1-D':
            projected.append(_apply_l1d(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L8':
            projected.append(_apply_l8(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L4':
            projected.append(_apply_l4(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, auxiliary_packets=auxiliary_packets or {},
                reference_packets=reference_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L9':
            projected.append(_apply_l9(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {},
                auxiliary_packets=auxiliary_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L11-C':
            projected.append(_apply_l11c(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, country_packets=country_packets or {}, contracts=contracts))
            continue
        if binding['name'] == 'L11-B':
            projected.append(_apply_l11b(binding, section, observed_forms, root=root,
                payload=payload, record=record, event=event, contracts=contracts))
            continue
        if binding['name'] == 'L10-C':
            projected.append(_apply_l10c(binding, section, observed_forms, root=root, payload=payload,
                record=record, event=event, reference_packets=reference_packets or {}, contracts=contracts))
            continue
        proof = binding['projection']
        if (binding['name'] != 'L7' or not isinstance(proof, dict)
                or set(proof) != {'kind', 'builds', 'route', 'locale', 'tables'}
                or proof['kind'] != 'corporate-l7-v1'
                or proof['builds'] != _corporate_pins(_current_urls()[:2])
                or proof['route'] != event['frame_url'] or proof['locale'] != 'id-ID'
                or not isinstance(proof['tables'], list) or len(proof['tables']) != 1
                or binding.get('paths') != [[L7_ROOT]] or binding.get('grids', [])
                or binding.get('responses', []) or binding.get('dependencies', [])):
            raise _UnsupportedMetadata('unsupported_corporate_semantic_binding')
        fields = record.get('source_fields', {})
        route = (ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
            str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), record['record_id'],
                                    fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))))
        literal_model = record.get('meta', {}).get('Model SPT')
        model = ('NORMAL' if literal_model == 'Normal' else 'AMENDMENT'
                 if isinstance(literal_model, str) and re.fullmatch(r'Amendment [0-9]{3}', literal_model) else None)
        if (proof['route'] not in (route, route + '?view=true') or record.get('source_status') != 'SPT Dilaporkan'
                or payload.get('ReturnSheetStatusCode') != 'SUBMITTED'
                or model is None or payload.get('ReturnSheetModel') != model
                or fields.get('ReturnSheetModel') != literal_model
                or 'Induk' not in [form['name'] for form in observed_forms[:observed_forms.index(binding)]]):
            raise _UnsupportedMetadata('unverified_corporate_l7_submitted_lifecycle')
        if 'PreviousFormData' not in payload:
            raise _UnsupportedMetadata('missing_corporate_l7_previous_encoding')
        previous = payload['PreviousFormData']
        if previous is not None:
            if type(previous) is not str:
                raise _UnsupportedMetadata('unsupported_corporate_l7_previous_encoding')
            try:
                previous = _corporate_json(previous)
            except JsonSafetyError:
                raise _UnsupportedMetadata('unsupported_corporate_l7_previous_encoding') from None
            if previous is not None and not isinstance(previous, dict):
                raise _UnsupportedMetadata('unsupported_corporate_l7_previous_shape')
        table = proof['tables'][0]
        if (not isinstance(table, dict) or set(table) != {'component', 'headers', 'footer_spans'}
                or table['component'] != 'rsh-citr-l7-grid1'):
            raise _UnsupportedMetadata('unverified_corporate_l7_grid_owner')
        main = root.get('MainFormData')
        if not isinstance(main, dict):
            raise _UnsupportedMetadata('unsupported_corporate_l7_source_shape')
        negative = _integer(main.get('NetIncomeBeforeTax')) < 0
        if negative:
            proof = _l7_negative_profile(binding, root=root, payload=payload, record=record,
                                         event=event, route=route, table=table)
        result = project_l7(root.get(L7_ROOT), main_form=root.get('MainFormData'),
            period_year=payload.get('PeriodYear'), headers=table['headers'], footer_spans=table['footer_spans'],
            tax_type=fields.get('TaxTypeCode'), locale=proof['locale'])
        section['tables'] = [result['table']]
        if negative:
            # Typed originals retain their actual source owner. Absence is not
            # a null leaf and therefore belongs only in the presence report.
            for values, prefix, owner, keys in (
                    (main, ['MainFormData'], 'current',
                     ('TaxYear', 'IsIncomeUnder', 'IsIncomeSolely', 'IsCarriedForward')),
                    (root, [], 'current', ('TaxType',)),
                    (payload, [], 'primary', ('PeriodYear', 'ReturnSheetStatusCode',
                     'ReturnSheetModel', 'PreviousFormData', 'LastSubmittedFormData'))):
                for key in keys:
                    entry = _evidence(values[key], prefix + [key])
                    entry.update(source=owner, rule='retained-original-raw-negative-predicate',
                                 destination={'table': 'L7', 'control': 'stable-raw-negative'})
                    result['provenance'].append(entry)
        for entry in result['provenance']:
            entry.update(response_sequence=event['sequence'], container=(['Payload']
                if entry.get('source') == 'primary' else ['Payload', 'CurrentFormData']))
        if contracts is not None:
            contracts['L7'] = _l7_source_contract(root, payload, event, proof['kind'])
        projected.append({'form': 'L7', 'kind': proof['kind'], 'builds': dict(proof['builds']),
                          'route': proof['route'], 'values': result['provenance'],
                          **({'presence_facts': [{'response_sequence': event['sequence'],
                              'container': ['Payload'], 'path': ['IsCarriedForward'], 'present': False,
                              'rule': 'outer-carry-absent/current-induk-enable'}]} if negative else {})})
    return projected



















def _active_grid_payload(source):
    """The pinned Data/TotalRecords consumer ignores only this null envelope slot."""
    return (isinstance(source, dict) and set(source) in (
        {'Data', 'TotalRecords'}, {'Data', 'TotalRecords', 'Index'})
        and source.get('Index') is None)


def _unused_grid_index(source, event, form):
    if 'Index' not in source:
        return []
    return [{**_evidence(None, ['Index']), 'response_sequence': event['sequence'],
             'container': ['Payload'], 'rule': 'unused-null-envelope-index',
             'destination': {'table': form, 'metadata': 'Index'}}]
