"""Form-oriented slice of coretax_corporate_projection (verbatim move)."""
import re
from copy import deepcopy
from decimal import DecimalException

from coretax_contract_literals import (
    INDUK_ACCOUNTING_METHOD_CAPTIONS,
    INDUK_ACCOUNTING_METHOD_FIELD,
    INDUK_UNPROJECTED_CAPTIONS,
    INDUK_V10_FIELD_CAPTIONS,
    PPH_UNDER_OVERPAYMENT_SECTION,
    TAXPAYER_AGGREGATE_FIELD,
    TAX_YEAR_OR_PART_LABEL,
)
import coretax_corporate_projection as _core
from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _corporate_contract_digest,
    _l3_stream_digest,
)
from coretax_corporate_projection_l4 import L4_REACQUIRED_KIND, L4_ROOT
from coretax_json import (
    CORPORATE_INDUK_REFERENCE_URLS,
    CORPORATE_L4_FOOTER_URL,
    INDUK_RATE_CATALOG_MAX_BYTES,
    ORIGIN,
    _CorporateNumber,
    _UnsupportedMetadata,
    _corporate_rows,
    _corporate_table,
)
from coretax_masa_bindings import _decimal, _evidence, _number, _presence_evidence

# Endgame ownership: bind_corporate_reference_catalogs is imported late from
# the l11c owner at its call site, so the observer/reference tests patch
# coretax_corporate_projection_l11c.bind_corporate_reference_catalogs; the
# project_induk self-calls are bare same-module calls, so completeness/observer
# tests patch this induk module; L4_ROOT/L4_REACQUIRED_KIND import from l4 and
# _presence_evidence from coretax_masa_bindings, matching the other slices.
#
# The compatibility core stays as _core only for the deferred shared-helper /
# dispatcher endgame: the late-bound _current_urls/_corporate_pins pin/url
# verification (observer/pin tests monkeypatch projection._current_urls and
# projection._corporate_pins, and core itself consumes the same base
# re-exports), _core.INDUK_RATE_BUILDS reads, and the core-resident canonical
# definitions bridged below: L7_ROOT (shared with the core apply_projections
# dispatcher and l7), _integer and _l8_integer (core-defined numeric helpers
# shared with l7/l8), INDUK_ROOT (consumed by the core dispatcher Induk branch
# as well as this slice), INDUK_INACTIVE_FIELDS (reused at core module scope by
# INDUK_AMENDMENT_FIELDS) with INDUK_INACTIVE_SELECTORS kept on the same
# cohesive inactive profile, and the INDUK_AMENDMENT_*/_INDUK_* tables. The
# induk-only field tables INDUK_IDENTITY_FIELDS, INDUK_SUBMITTED_FIELDS and
# INDUK_UNPROJECTED_REASON are defined directly in this slice.
INDUK_AMENDMENT_CONTROLS = _core.INDUK_AMENDMENT_CONTROLS
INDUK_AMENDMENT_FIELDS = _core.INDUK_AMENDMENT_FIELDS
INDUK_AMENDMENT_KIND = _core.INDUK_AMENDMENT_KIND
INDUK_CAPTION_KIND = _core.INDUK_CAPTION_KIND
INDUK_FISCAL_FIELDS = _core.INDUK_FISCAL_FIELDS
INDUK_INACTIVE_FIELDS = _core.INDUK_INACTIVE_FIELDS
INDUK_INACTIVE_SELECTORS = _core.INDUK_INACTIVE_SELECTORS
INDUK_LIVE_KIND = _core.INDUK_LIVE_KIND
INDUK_ROOT = _core.INDUK_ROOT
L7_ROOT = _core.L7_ROOT
_INDUK_BASE_IDENTITY = _core._INDUK_BASE_IDENTITY
_INDUK_CONTRACT_KINDS = _core._INDUK_CONTRACT_KINDS
_INDUK_CURRENT_KINDS = _core._INDUK_CURRENT_KINDS
_INDUK_DEPENDENT_KINDS = _core._INDUK_DEPENDENT_KINDS
_INDUK_FISCAL_KINDS = _core._INDUK_FISCAL_KINDS
_INDUK_INDEPENDENT_KINDS = _core._INDUK_INDEPENDENT_KINDS
_INDUK_L13C_ROOT = _core._INDUK_L13C_ROOT
_INDUK_RATE_CODES = _core._INDUK_RATE_CODES
_INDUK_RATE_FIELD = _core._INDUK_RATE_FIELD
_INDUK_RATE_KINDS = _core._INDUK_RATE_KINDS
_INDUK_REVIEWED_KINDS = _core._INDUK_REVIEWED_KINDS
_INDUK_ROTATED_BUILDS = _core._INDUK_ROTATED_BUILDS
_integer = _core._integer
_l8_integer = _core._l8_integer

# The reviewed identity slots, spelled exactly as
# coretax_badan_template._INDUK_IDENTITY declares them. A caption is never a
# binding: every slot below also names the payload control it is read from.
INDUK_IDENTITY_FIELDS = (
    ('HEADER', 'TaxYear', TAX_YEAR_OR_PART_LABEL),
    ('HEADER', 'Status', 'Status'),
    ('HEADER', 'AccountingPeriodStart', 'Periode Pembukuan'),
    ('HEADER', 'AccountingPeriodEnd', 'Periode Pembukuan'),
    ('A. IDENTITAS WAJIB PAJAK', 'Tin', '1. NPWP'),
    ('A. IDENTITAS WAJIB PAJAK', 'Name', '2. Nama'),
    ('B. INFORMASI LAPORAN KEUANGAN', 'TinAccountant', '2.b. NPWP Kantor Akuntan Publik'),
    ('B. INFORMASI LAPORAN KEUANGAN', 'NameAccountant', '2.c. Nama Kantor Akuntan Publik'),
    ('A. IDENTITAS WAJIB PAJAK', 'EmailAddress', '3. Alamat Email'),
    ('A. IDENTITAS WAJIB PAJAK', 'PhoneNumber', '4. Nomor Telepon'),
)
INDUK_UNPROJECTED_REASON = 'unprojected_induk_captions'

# Caption-only template slots bind the actual amount input, NOT the radio
# control whose question shares its label. See the pinned submitted proof.
INDUK_SUBMITTED_FIELDS = (
    ('D. PENGHITUNGAN PPh', 'NetIncomeBeforeTax', '4. Penghasilan Neto Fiskal sebelum Fasilitas Pajak'),
    ('D. PENGHITUNGAN PPh', 'IncomeTaxInAYear', '12. PPh Terutang'),
    ('E. PENGURANG PPh TERUTANG', 'TotalIncomeTaxOverseas', '13. Apakah terdapat kredit pajak yang dibayarkan di luar negeri dan/atau dipotong/pungut oleh pihak lain? / Tidak / Ya'),
    ('E. PENGURANG PPh TERUTANG', 'InstallmentOfIncome', '14. Angsuran PPh Pasal 25'),
    ('E. PENGURANG PPh TERUTANG', 'NoticeOfCollection', '15. Surat Tagihan Pajak PPh Pasal 25 (hanya pokok pajak)'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'UnderpaymentIncomeTax', '17.a. PPh yang Kurang/Lebih Bayar'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'TotalApprovalInstallment', '17.b. Apakah terdapat Surat Keputusan Persetujuan Pengangsuran atau Penundaan Pembayaran Pajak? / Tidak / Ya'),
    (PPH_UNDER_OVERPAYMENT_SECTION, 'IncomeTaxMustPaid', '17.c. PPh yang masih harus dibayar atau lebih dibayar'),
)


def _induk_submitted_fields(kind):
    if kind != INDUK_CAPTION_KIND:
        return INDUK_SUBMITTED_FIELDS
    return tuple((group, name, INDUK_V10_FIELD_CAPTIONS.get(name, caption))
                 for group, name, caption in INDUK_SUBMITTED_FIELDS)


def _induk_inactive_fields(kind):
    if kind != INDUK_CAPTION_KIND:
        return INDUK_INACTIVE_FIELDS
    return tuple((group, name, INDUK_V10_FIELD_CAPTIONS.get(name, caption))
                 for group, name, caption in INDUK_INACTIVE_FIELDS)


def _induk_amendment_fields(kind):
    if kind != INDUK_CAPTION_KIND:
        return INDUK_AMENDMENT_FIELDS
    return tuple((group, name, INDUK_V10_FIELD_CAPTIONS.get(name, caption))
                 for group, name, caption in INDUK_AMENDMENT_FIELDS)


def _induk_accounting_method(main):
    code = main.get('AccountingMethod') if isinstance(main, dict) else None
    if type(code) is not str:
        return None
    caption = INDUK_ACCOUNTING_METHOD_CAPTIONS.get(code)
    if caption is None:
        return None
    group, name, label = INDUK_ACCOUNTING_METHOD_FIELD
    entry = _evidence(code, [INDUK_ROOT, 'AccountingMethod'])
    entry.update(rule='reviewed-accounting-method-code/caption-table',
                 destination={'form': 'Induk', 'field': 'AccountingMethod'})
    return {'group': group, 'field': name, 'label': label, 'value': caption}, entry


def _induk_insert_accounting_method(fields, provenance, main):
    method = _induk_accounting_method(main)
    if method is None:
        return
    field, entry = method
    index = next((i for i, item in enumerate(fields) if item['group'] != 'HEADER'), len(fields))
    fields.insert(index, field)
    provenance.insert(index, entry)


def _induk_current(kind):
    return kind in _INDUK_CURRENT_KINDS


def _induk_replacement_mode_for_payload(kind, proof, payload):
    mode = _induk_replacement_mode(kind, proof)
    if kind in _INDUK_CURRENT_KINDS and mode == 'absent' and payload.get('ReturnSheetModel') != 'NORMAL':
        return 'unproved'
    return mode


def _induk_include_replacement(kind, payload, replacement_mode):
    if kind != INDUK_CAPTION_KIND:
        return True
    return payload.get('ReturnSheetModel') == 'AMENDMENT' and replacement_mode == 'visible'


def _induk_reviewed_caption_labels(model):
    captions = [caption for _, _, caption in INDUK_IDENTITY_FIELDS]
    captions.append(INDUK_ACCOUNTING_METHOD_FIELD[2])
    captions.extend(caption for _, _, caption in _induk_submitted_fields(INDUK_CAPTION_KIND))
    captions.extend(caption for _, _, caption in _induk_inactive_fields(INDUK_CAPTION_KIND))
    captions.append(_INDUK_RATE_FIELD[2])
    captions.extend(caption for _, _, caption in INDUK_FISCAL_FIELDS)
    for _, name, caption in _induk_amendment_fields(INDUK_CAPTION_KIND):
        if name == 'ReplacementPrevious' and model != 'AMENDMENT':
            continue
        captions.append(caption)
    return tuple(dict.fromkeys(captions))


def _induk_unprojected_captions(model, fields):
    emitted = {field.get('label') for field in fields if isinstance(field, dict)}
    residual = list(INDUK_UNPROJECTED_CAPTIONS)
    for caption in _induk_reviewed_caption_labels(model):
        if caption not in emitted and caption not in residual:
            residual.append(caption)
    return residual


def _induk_caption_facts(kind, model, fields):
    if kind != INDUK_CAPTION_KIND:
        return {}
    return {'unprojected_captions': _induk_unprojected_captions(model, fields)}


def _apply_induk(binding, section, observed_forms, *, root, payload, record, event,
                 reference_packets=None, auxiliary_packets=None, contracts=None):
    proof = binding['projection']
    if isinstance(proof, dict) and proof.get('kind') in _INDUK_CONTRACT_KINDS[1:]:
        result = _induk_submitted(binding, main=root.get(INDUK_ROOT), root=root,
            payload=payload, record=record, event=event)
    else:
        builds = proof.get('builds') if isinstance(proof, dict) else None
        # Legacy identity-only proof; no new numeric/environment requirement.
        cit_url = _core._current_urls()[0]
        if (not isinstance(proof, dict) or set(proof) != {'kind', 'builds', 'route'}
                or proof['kind'] != 'corporate-induk-v1'
                or not isinstance(builds, dict) or set(builds) != {cit_url}
                or type(builds[cit_url]) is not str or len(builds[cit_url]) != 64
                or any(character not in '0123456789abcdef' for character in builds[cit_url])
                or proof['route'] != event['frame_url']
                or binding.get('paths') != [[INDUK_ROOT]] or 'primary' not in binding):
            raise _UnsupportedMetadata('unverified_corporate_induk_binding')
        literal = record.get('meta', {}).get('Model SPT')
        model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
                 if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
        if (record.get('source_status') != 'SPT Dilaporkan'
                or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
                or payload.get('ReturnSheetModel') != model):
            raise _UnsupportedMetadata('unverified_corporate_induk_submitted_lifecycle')
        result = project_induk(root.get(INDUK_ROOT), tax_type=record.get('source_fields', {}).get('TaxTypeCode'))
    if contracts is not None:
        contracts['Induk'] = _induk_source_contract(root, payload, event, proof['kind'],
                                                    proof=proof, reference_packets=reference_packets,
                                                    observed_forms=observed_forms, auxiliary_packets=auxiliary_packets)
    section['fields'] = result['fields']
    # Eight more amounts are proven; nine declarations are still unresolved.
    section['projection_complete'] = False
    section['projection_reason'] = INDUK_UNPROJECTED_REASON
    for entry in result['provenance']:
        entry.update(response_sequence=event['sequence'], container=(['Payload']
            if entry.get('source') == 'primary' else ['Payload', 'CurrentFormData']))
    rate, dependent, fiscal, amendment = _induk_capabilities(proof['kind'], proof)
    allow_missing = _induk_missing_solely_allowed(proof['kind'], payload)
    replacement_mode = _induk_replacement_mode_for_payload(proof['kind'], proof, payload)
    rate_facts = {}
    if rate:
        rate_facts = {'rate_source': None}
        bound = _induk_rate_catalog(root[INDUK_ROOT], event, proof, reference_packets or {})
        if bound is not None:
            catalog, index, row = bound
            code = root[INDUK_ROOT]['TaxRate']
            group, name, caption = _INDUK_RATE_FIELD
            section['fields'].append({'group': group, 'field': name, 'label': caption,
                                      'value': f"{code[3]}.{row['CodeDescription']}"})
            destination = {'form': 'Induk', 'field': 'TaxRate'}
            result['provenance'].append({**_evidence(code, [INDUK_ROOT, 'TaxRate']),
                'response_sequence': event['sequence'], 'container': ['Payload', 'CurrentFormData'],
                'rule': 'submitted-original-tax-rate-code', 'destination': destination})
            ref_seq = catalog['source']['sequence']
            for key in ('Code', 'CodeDescription'):
                result['provenance'].append({**_evidence(row[key], [catalog['catalog_index'], 'Details', index, key]),
                    'response_sequence': ref_seq, 'container': ['Payload'], 'source': 'rate-catalog',
                    'rule': 'unique-cit-tax-rate-option', 'destination': destination})
            rate_facts['rate_source'] = {'sequence': ref_seq, 'sequences': catalog['sequences'],
                                         'sha256': catalog['source']['sha256'], 'index': index}
            if 'ValidFrom' not in row:
                rate_facts['rate_source']['valid_from_presence'] = 'missing'
                for key in ('ValidFrom', 'ValidTo'):
                    result['provenance'].append({**_presence_evidence(row.get(key),
                        [catalog['catalog_index'], 'Details', index, key], missing=key not in row),
                        'response_sequence': ref_seq, 'container': ['Payload'],
                        'source': 'rate-catalog', 'rule': 'reviewed-cit-tax-rate-validity-presence',
                        'destination': destination})
    if dependent:
        rate_facts['dependent_sources'] = []
        if not result.get('inactive_profile', False):
            operands = _induk_dependent_operands(root, event, observed_forms, auxiliary_packets or {},
                                             allow_missing_solely=allow_missing)
            for group, name, caption in _induk_inactive_fields(proof['kind'])[:3]:
                if name not in operands:
                    continue
                _, originals, footers = operands[name]
                section['fields'].append({'group': group, 'field': '', 'label': caption,
                    'value': _number(root[INDUK_ROOT][name], 0, locale='id-ID')})
                for entry in originals:
                    result['provenance'].append({**entry, 'rule': 'submitted-dependent-fixed-point',
                        'destination': {'form': 'Induk', 'field': '', 'label': caption}})
                rate_facts['dependent_sources'].append({'field': name, 'footers': footers})
    if fiscal:
        rate_facts['fiscal_sources'] = []
        operands = _induk_fiscal_operands(root, payload, event, observed_forms,
                                          allow_missing_solely=allow_missing)
        for group, name, caption in INDUK_FISCAL_FIELDS:
            if name not in operands:
                continue
            _, originals = operands[name]
            section['fields'].append({'group': group, 'field': '', 'label': caption,
                                     'value': _number(root[INDUK_ROOT][name], 0, locale='id-ID')})
            for entry in originals:
                result['provenance'].append({**entry, 'response_sequence': event['sequence'],
                    'container': ['Payload'] if entry.get('source') == 'primary' else ['Payload', 'CurrentFormData'],
                    'rule': 'submitted-fiscal-fixed-point',
                    'destination': {'form': 'Induk', 'field': '', 'label': caption}})
            rate_facts['fiscal_sources'].append(name)
    if amendment:
        operands = _induk_amendment_operands(root[INDUK_ROOT], payload,
                                             inactive=result.get('inactive_profile', False),
                                             replacement_mode=replacement_mode,
                                             include_replacement=_induk_include_replacement(
                                                 proof['kind'], payload, replacement_mode))
        rate_facts['amendment_sources'] = []
        for group, name, caption in _induk_amendment_fields(proof['kind']):
            if name not in operands:
                continue
            amount, originals = operands[name]
            section['fields'].append({'group': group, 'field': '', 'label': caption,
                'value': amount if name == 'ReplacementPrevious' or amount == '' else _number(root[INDUK_ROOT][name], 0, locale='id-ID')})
            for entry in originals:
                result['provenance'].append({**entry, 'response_sequence': event['sequence'],
                    'container': ['Payload'] if entry.get('source') == 'primary' else ['Payload', 'CurrentFormData'],
                    'rule': ('submitted-visible-replacement' if replacement_mode == 'visible'
                              else 'submitted-hidden-replacement') if name == 'ReplacementPrevious'
                    else 'submitted-amendment-fixed-point',
                    'destination': {'form': 'Induk', 'field': '', 'label': caption}})
            rate_facts['amendment_sources'].append(name)
    caption_facts = _induk_caption_facts(proof['kind'], payload.get('ReturnSheetModel'),
                                         section['fields'])
    section.update(caption_facts)
    return {'form': 'Induk', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'inactive_profile': result.get('inactive_profile', False),
            'values': result['provenance'], **rate_facts, **caption_facts,
            **({key: deepcopy(proof[key]) for key in ('locale', 'timezone', 'controls')}
               if proof['kind'] in _INDUK_CONTRACT_KINDS[1:] else {})}


def _induk_amendment_operands(main, payload, *, inactive, replacement_mode='absent',
                              include_replacement=True):
    """Submitted display fixed points; never invent a checkbox or prior return."""
    model = payload.get('ReturnSheetModel')
    if (model not in ('NORMAL', 'AMENDMENT') or main.get('Status') != model
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED'
            or any(key not in payload or payload[key] is not None
                   for key in ('PreviousFormData', 'LastSubmittedFormData'))):
        return {}
    base = [{**_evidence(payload[key], [key]), 'source': 'primary'} for key in (
        'ReturnSheetModel', 'ReturnSheetStatusCode', 'PreviousFormData', 'LastSubmittedFormData')]
    base.append(_evidence(main['Status'], [INDUK_ROOT, 'Status']))
    result = {}
    # Legacy absent proof retains its historical blank. The v9 observer
    # distinguishes the actual disabled Amendment checkbox from absence.
    # An unproved checkbox never blocks independently owned F18 amounts.
    if (include_replacement and replacement_mode in ('absent', 'visible')
            and (replacement_mode != 'visible' or model == 'AMENDMENT')
            and payload.get('IsShowReplacementPrevious') is False
            and main.get('ReplacementPrevious') is False):
        result['ReplacementPrevious'] = ('Tidak' if replacement_mode == 'visible' else '', [*base,
            {**_evidence(False, ['IsShowReplacementPrevious']), 'source': 'primary'},
            _evidence(False, [INDUK_ROOT, 'ReplacementPrevious'])])
    try:
        previous = _l8_integer(main.get('UnderpaymentIncomeInAmended'))
    except (_UnsupportedMetadata, DecimalException):
        return result
    if model == 'NORMAL' and previous != 0:
        return result
    previous_evidence = _evidence(main['UnderpaymentIncomeInAmended'],
                                 [INDUK_ROOT, 'UnderpaymentIncomeInAmended'])
    result['UnderpaymentIncomeInAmended'] = (previous, [*base, previous_evidence])
    # V3 already emitted its historical explicit null F18b slot. Preserve
    # its exact field/ledger order rather than producing a duplicate.
    if inactive:
        return result
    if model == 'NORMAL':
        if 'UnderpaymentIncomeDueAmended' in main and main['UnderpaymentIncomeDueAmended'] is None:
            result['UnderpaymentIncomeDueAmended'] = ('', [*base, previous_evidence,
                _evidence(None, [INDUK_ROOT, 'UnderpaymentIncomeDueAmended'])])
        return result
    try:
        current = _l8_integer(main.get('UnderpaymentIncomeTax'))
        due = _l8_integer(main.get('UnderpaymentIncomeDueAmended'))
    except (_UnsupportedMetadata, DecimalException):
        return result
    if abs(current - previous) <= _MAX_INTEGER and due == current - previous:
        result['UnderpaymentIncomeDueAmended'] = (due, [*base, previous_evidence,
            _evidence(main['UnderpaymentIncomeTax'], [INDUK_ROOT, 'UnderpaymentIncomeTax']),
            _evidence(main['UnderpaymentIncomeDueAmended'], [INDUK_ROOT, 'UnderpaymentIncomeDueAmended'])])
    return result


def _induk_capabilities(kind, proof):
    """Legacy descriptors remain cumulative; v8 owns independent control groups."""
    if kind not in _INDUK_INDEPENDENT_KINDS:
        return (kind in _INDUK_RATE_KINDS, kind in _INDUK_DEPENDENT_KINDS,
                kind in _INDUK_FISCAL_KINDS, kind == INDUK_AMENDMENT_KIND)
    controls = proof.get('controls', []) if isinstance(proof, dict) else []
    # UnderpaymentIncomeDueAmended already belongs to the v3 prefix.
    # Inspect only the extension, so that base control cannot imply F18.
    prefix_length = len(INDUK_SUBMITTED_FIELDS) + len(INDUK_INACTIVE_FIELDS)
    controls = controls[prefix_length:] if isinstance(controls, list) else []
    return (('TaxRate' in controls or kind in _INDUK_CURRENT_KINDS
             and 'TaxRate:acquired' in controls), True,
            any(name in controls for _, name, _ in INDUK_FISCAL_FIELDS),
            any(name in controls for name in (*INDUK_AMENDMENT_CONTROLS, 'ReplacementPrevious:visible')))


def _induk_dependent_amount(value):
    # Original JSON number; exact whole Rupiah and non-negative, including
    # the live 0.0 lexeme. Never accept bool, numeric strings or signed zero.
    try:
        amount = _integer(value)
        return amount if amount >= 0 and not (amount == 0 and _decimal(value).is_signed()) else None
    except (_UnsupportedMetadata, DecimalException):
        return None


def _induk_dependent_operands(root, event, observed_forms, auxiliary_packets, *, allow_missing_solely=False):
    """Closed callback fixed points, with every original operand bound.

    The existing L4 projection must also pass its independent contract in the
    same adapter. Nothing here authorizes a new packet or unreviewed L13-C.
    """
    main = root[INDUK_ROOT]
    if (type(main.get('IsIncomeUnder')) is not _CorporateNumber
            or main['IsIncomeUnder'] != '0'
            or ('IsIncomeSolely' not in main and not allow_missing_solely)
            or main.get('IsIncomeSolely') is not None):
        return {}
    l4 = root.get(L4_ROOT)
    l13c = root.get(_INDUK_L13C_ROOT)
    l4_owners = [form for form in observed_forms if form.get('name') == 'L4']
    l13c_present = any(form.get('name') == 'L13-C' for form in observed_forms)
    strong_l4 = (len(l4_owners) == 1 and isinstance(l4, dict)
                 and l4_owners[0].get('projection', {}).get('kind') in
                     ('corporate-l4-populated-v2', L4_REACQUIRED_KIND)
                 and l4_owners[0].get('paths') == [[L4_ROOT]])
    result = {}
    seq = event['sequence']
    for index, (group, name, caption) in enumerate(INDUK_INACTIVE_FIELDS[:3]):
        selector = INDUK_INACTIVE_SELECTORS[index]
        flag = main.get(selector)
        amount = _induk_dependent_amount(main.get(name))
        if type(flag) is not _CorporateNumber or flag not in ('0', '1') or amount is None:
            continue
        operands = []
        footers = []
        if flag == '0':
            # Original absent/null attachment + unchanged zero: every
            # applicable initial/selector callback has that same fixed point.
            attachment = _INDUK_L13C_ROOT if index == 2 else L4_ROOT
            if amount != 0 or (l13c if index == 2 else l4) is not None:
                continue
            if (l13c_present if index == 2 else bool(l4_owners)):
                continue
            operands.append(_presence_evidence(root.get(attachment), [attachment],
                                               missing=attachment not in root))
        elif index == 0 and strong_l4:
            # The Rupiah owner is already required by the submitted Induk
            # lifecycle (ICT_RCIT). Both child footer request profiles must
            # reconcile to the saved amount and the original L4 stored total.
            if _induk_dependent_amount(l4.get('TotalTaxBase')) != amount:
                continue
            packets = sorted((packet for key, packet in auxiliary_packets.items()
                              if key[0] == CORPORATE_L4_FOOTER_URL),
                             key=lambda packet: packet['event']['sequence'])
            if not packets or any(
                    not isinstance(packet['payload'], dict)
                    or _induk_dependent_amount(packet['payload'].get('TaxBase')) != amount
                    or packet['event'].get('method') != 'POST'
                    or type(packet['event'].get('status')) is not int
                    or not 200 <= packet['event']['status'] < 300
                    or any(packet['event'].get(key) != event.get(key)
                           for key in ('attempt', 'record_id', 'frame_url', 'component_lifetime'))
                    for packet in packets):
                continue
            # Require the actual unfiltered Induk callback request, not just
            # the attachment's period-qualified footer.
            if not any(packet['event'].get('request_json') ==
                       {'ReturnSheetRecordId': event['record_id']} for packet in packets):
                continue
            operands.append(_evidence(l4['TotalTaxBase'], [L4_ROOT, 'TotalTaxBase']))
            for packet in packets:
                source = packet['event']
                footers.append({'sequence': source['sequence'], 'sha256': source['sha256']})
                operands.append({**_evidence(packet['payload']['TaxBase'], ['TaxBase']),
                    'source': 'dependent-footer', 'response_sequence': source['sequence'],
                    'container': ['Payload']})
        elif index == 1 and strong_l4:
            body = l4.get('ListOfIncomeExcludedFromIncomeTax')
            if (not isinstance(body, list) or not body or not isinstance(body[0], dict)
                    or 'GrossIncome' not in body[0]
                    or type(body[0]['GrossIncome']) is not _CorporateNumber
                    or _induk_dependent_amount(l4.get('TotalGrossIncome')) != amount):
                continue
            operands.extend([
                _evidence(l4['TotalGrossIncome'], [L4_ROOT, 'TotalGrossIncome']),
                _evidence(body[0]['GrossIncome'], [L4_ROOT, 'ListOfIncomeExcludedFromIncomeTax', 0, 'GrossIncome'])])
        else:
            # Active E16 requires a separately reviewed L13-C owner.
            continue
        operands = [_induk_solely_evidence(main, key)
                    for key in (selector, name, 'IsIncomeUnder', 'IsIncomeSolely')] + operands
        result[name] = (amount, [{**entry, 'response_sequence': entry.get('response_sequence', seq),
            'container': entry.get('container', ['Payload', 'CurrentFormData'])} for entry in operands], footers)
    return result


def _induk_expected_controls(kind, proof):
    rate, _, fiscal, amendment = _induk_capabilities(kind, proof)
    controls = [name for _, name, _ in INDUK_SUBMITTED_FIELDS]
    if kind in ('corporate-induk-submitted-v3', *_INDUK_REVIEWED_KINDS):
        controls.extend(name for _, name, _ in INDUK_INACTIVE_FIELDS)
    if rate:
        controls.append('TaxRate:acquired' if kind in _INDUK_CURRENT_KINDS
                        and 'TaxRate:acquired' in proof['controls'] else 'TaxRate')
    if fiscal:
        controls.extend(name for _, name, _ in INDUK_FISCAL_FIELDS)
    if amendment:
        if kind in _INDUK_CURRENT_KINDS:
            controls.extend(INDUK_AMENDMENT_CONTROLS[:2])
            if 'ReplacementPrevious:visible' in proof['controls']:
                controls.append('ReplacementPrevious:visible')
            elif 'ReplacementPrevious:absent' in proof['controls']:
                controls.append('ReplacementPrevious:absent')
        else:
            controls.extend(INDUK_AMENDMENT_CONTROLS)
    if kind == INDUK_CAPTION_KIND:
        controls.append('AccountingMethod')
    return controls


def _induk_fiscal_operands(root, payload, event, observed_forms, *, allow_missing_solely=False):
    """Original D7/D9 fixed points, not computed replacement amounts.

    V6 admits only inactive L13A/B and either inactive absent L7 or an
    independently admitted stable-negative L7 owner. All other profiles
    remain unresolved. The registry still validates every enabled form.
    """
    main = root[INDUK_ROOT]
    if (type(main.get('IsIncomeUnder')) is not _CorporateNumber or main['IsIncomeUnder'] != '0'
            or ('IsIncomeSolely' not in main and not allow_missing_solely)
            or main.get('IsIncomeSolely') is not None):
        return {}
    def number(key):
        return _l8_integer(main.get(key))

    def flag(key, token):
        return (type(main.get(key)) is _CorporateNumber and main[key] == token
                and (key not in payload or type(payload[key]) is _CorporateNumber
                     and payload[key] == token))

    def absent_attachment(key, owner):
        return root.get(key) is None and not any(form.get('name') == owner for form in observed_forms)

    attachments = (('L13AListOfTaxFacilityInInvestment', 'L13-A'),
                   ('L13BListOfAdditionalGrossIncomeDeduction', 'L13-B'))
    if (not flag('IsNetIncomeReduction', '0') or not flag('IsGrossIncomeVocational', '0')
            or any(not absent_attachment(key, owner) for key, owner in attachments)):
        return {}
    try:
        net, reduction, vocational, fiscal = map(number, ('NetIncomeBeforeTax', 'TotalNetIncomeReduction',
            'TotalGrossIncomeVocational', 'FiscalNetIncomeAfterTax'))
    except (_UnsupportedMetadata, DecimalException):
        return {}
    if reduction != 0 or vocational != 0 or fiscal != net - reduction - vocational:
        return {}
    originals = [_induk_solely_evidence(main, key) for key in (
        'IsIncomeUnder', 'IsIncomeSolely', 'IsNetIncomeReduction', 'IsGrossIncomeVocational',
        'NetIncomeBeforeTax', 'TotalNetIncomeReduction', 'TotalGrossIncomeVocational', 'FiscalNetIncomeAfterTax')]
    originals.extend(_presence_evidence(root.get(key), [key], missing=key not in root)
                     for key, _ in attachments)
    for key in ('IsNetIncomeReduction', 'IsGrossIncomeVocational'):
        originals.append({**_presence_evidence(payload.get(key), [key], missing=key not in payload),
                          'source': 'primary'})
    result = {'FiscalNetIncomeAfterTax': (fiscal, originals)}
    try:
        carry, taxable = map(number, ('TotalCarriedForward', 'TaxableIncome'))
    except (_UnsupportedMetadata, DecimalException):
        return result
    if carry < 0 or taxable < 0 or abs(fiscal - carry) > _MAX_INTEGER:
        return result
    l7 = root.get(L7_ROOT)
    l7_owners = [form for form in observed_forms if form.get('name') == 'L7']
    if flag('IsCarriedForward', '0') and carry == 0 and absent_attachment(L7_ROOT, 'L7'):
        carry_original = _presence_evidence(l7, [L7_ROOT], missing=L7_ROOT not in root)
    elif (flag('IsCarriedForward', '1') and net < 0 and isinstance(l7, dict)
          and len(l7_owners) == 1 and l7_owners[0].get('paths') == [[L7_ROOT]]
          and isinstance(l7_owners[0].get('raw_negative_projection'), dict)
          and l7_owners[0]['raw_negative_projection'].get('kind') == 'corporate-l7-stable-negative-v1'
          and l7_owners[0]['raw_negative_projection'].get('builds') == _core.INDUK_RATE_BUILDS
          and event.get('corporate_l7_lifetime') is not None and 'IsCarriedForward' not in payload):
        try:
            if _l8_integer(l7.get('TotalFiscalLossCompensationYearCurrent')) != carry:
                return result
        except (_UnsupportedMetadata, DecimalException):
            return result
        carry_original = _evidence(l7['TotalFiscalLossCompensationYearCurrent'],
                                   [L7_ROOT, 'TotalFiscalLossCompensationYearCurrent'])
    else:
        return result
    # In this integral domain, truncation toward zero then clamp equals
    # floor on nonnegative differences and zero otherwise. The 15-digit
    # bound avoids JS number rounding across a thousand boundary.
    expected = 0 if fiscal < 0 else max(0, fiscal - carry) // 1000 * 1000
    if taxable != expected:
        return result
    result['TaxableIncome'] = (taxable, [
        *originals, *[_evidence(main[key], [INDUK_ROOT, key])
                      for key in ('IsCarriedForward', 'TotalCarriedForward', 'TaxableIncome')],
        carry_original, {**_presence_evidence(payload.get('IsCarriedForward'), ['IsCarriedForward'],
                                              missing='IsCarriedForward' not in payload), 'source': 'primary'}])
    return result


def _induk_inactive_profile(main):
    """Exact original fixed point: three selectors and amounts are 0, last null."""
    if not isinstance(main, dict):
        return False
    for key in (*INDUK_INACTIVE_SELECTORS,
                *(name for _, name, _ in INDUK_INACTIVE_FIELDS[:3])):
        if key not in main or type(main[key]) is not _CorporateNumber or main[key] != '0':
            return False
    last = INDUK_INACTIVE_FIELDS[-1][1]
    return last in main and main[last] is None


def _induk_missing_solely_allowed(kind, payload):
    # Exact submitted Amendment profile, under numeric zero. The reviewed
    # consumer resets deductions only for solely == 1; undefined is not 1.
    return kind in _INDUK_CURRENT_KINDS and payload.get('ReturnSheetModel') == 'AMENDMENT'


def _induk_rate_catalog(main, event, proof, packets):
    """Exact captured singleton; active packets additionally require sealed acquisition custody."""
    code = main.get('TaxRate')
    if type(code) is not str or code not in _INDUK_RATE_CODES:
        return None
    endpoint = CORPORATE_INDUK_REFERENCE_URLS['CIT_TAX_RATE']
    sequences = sorted(n for n, packet in packets.items() if packet['event']['url'] == endpoint)
    if not sequences:
        return None
    acquired = (event.get('corporate_reference_providers') or {}).get('induk_rate_acquisition')
    active = 'TaxRate:acquired' in proof['controls']
    if active:
        if (proof['kind'] not in _INDUK_CURRENT_KINDS or len(sequences) != 1
                or acquired != {endpoint: sequences[0]}
                or not 0 < packets[sequences[0]]['event']['bytes'] <= INDUK_RATE_CATALOG_MAX_BYTES):
            return None
    elif acquired:
        return None
    refs = [{'endpoint': endpoint, 'method': 'GET', 'sequences': sequences}]
    try:
        from coretax_corporate_projection_l11c import bind_corporate_reference_catalogs
        catalog = bind_corporate_reference_catalogs(refs, packets, kinds=('CIT_TAX_RATE',),
            event=event, builds=proof['builds'])['CIT_TAX_RATE']
    except _UnsupportedMetadata:
        # Optional display permission only; transport/custody contradictions
        # (JsonSafetyError) still propagate, never swallowed as a missing label.
        return None
    rows = catalog['raw_catalog']['Details']
    # This child consumes the dropdown options themselves, not the active-
    # version helper. Limit to the reviewed unique open-ended option profile.
    if (not rows or len(rows) > 4 or catalog['requires_vendor']
            or any(row['Code'] not in _INDUK_RATE_CODES or 'ValidTo' not in row
                   or row['ValidTo'] is not None for row in rows)):
        return None
    # Preserve the old explicit-null profile for every existing descriptor.
    # Only v9's exact reviewed consumer admits the live four-option snapshot
    # whose ValidFrom leaves are all absent. The dropdown sorts/prefixes
    # Code and CodeDescription, never reads validity; no missing date default.
    if not all('ValidFrom' in row and row['ValidFrom'] is None for row in rows):
        if (proof['kind'] not in _INDUK_CURRENT_KINDS or len(rows) != len(_INDUK_RATE_CODES)
                or {row['Code'] for row in rows} != _INDUK_RATE_CODES
                or any('ValidFrom' in row for row in rows)):
            return None
    matches = [(i, row) for i, row in enumerate(rows) if row['Code'] == code]
    if len(matches) != 1:
        return None
    index, row = matches[0]
    desc = row['CodeDescription']
    from coretax_json import _CIT_INVALID_XML
    # Avoid already-prefixed cached descriptions, invalid XML, and unsafe
    # strings; original catalogue description stays unmodified.
    if (len(desc) > 32765 or desc != desc.strip() or re.match(r'^[0-9]+\.', desc)
            or not re.match(r'^[A-Za-z]', desc) or _CIT_INVALID_XML.search(desc)):
        return None
    return catalog, index, row


def _induk_rate_source_valid(report, events, proof, source, rate_source, expected):
    """Return the missing-start marker when valid, or None when invalid."""
    if rate_source is None:
        return False
    if not isinstance(rate_source, dict):
        return None
    expected_rate_keys = {'sequence', 'sequences', 'sha256', 'index'}
    missing_rate_start = 'valid_from_presence' in rate_source
    if missing_rate_start:
        if (report['kind'] not in _INDUK_CURRENT_KINDS
                or rate_source['valid_from_presence'] != 'missing'):
            return None
        expected_rate_keys.add('valid_from_presence')
    if (set(rate_source) != expected_rate_keys
            or type(rate_source['sequence']) is not int or type(rate_source['index']) is not int
            or rate_source['index'] < 0
            or (missing_rate_start and rate_source['index'] >= len(_INDUK_RATE_CODES))
            or not isinstance(rate_source['sequences'], list)
            or not rate_source['sequences'] or any(type(n) is not int for n in rate_source['sequences'])
            or rate_source['sequences'] != sorted(set(rate_source['sequences']))
            or rate_source['sequence'] != rate_source['sequences'][0]):
        return None
    candidates = [item for item in events if item.get('url') == CORPORATE_INDUK_REFERENCE_URLS['CIT_TAX_RATE']]
    if (sorted(item['sequence'] for item in candidates) != rate_source['sequences']
            or any(item.get('method') != 'GET' or item.get('request_json') is not None
                   or type(item.get('status')) is not int or not 200 <= item['status'] < 300
                   or item.get('sha256') != rate_source['sha256'] for item in candidates)):
        return None
    acquired = (source.get('corporate_reference_providers') or {}).get('induk_rate_acquisition')
    if 'TaxRate:acquired' in proof['controls']:
        if (report['kind'] not in _INDUK_CURRENT_KINDS or len(candidates) != 1
                or acquired != {CORPORATE_INDUK_REFERENCE_URLS['CIT_TAX_RATE']:
                                rate_source['sequence']}
                or type(candidates[0].get('bytes')) is not int
                or not 0 < candidates[0]['bytes'] <= INDUK_RATE_CATALOG_MAX_BYTES):
            return None
    elif acquired:
        return None
    expected.append(_INDUK_RATE_FIELD)
    return missing_rate_start


def _induk_replacement_mode(kind, proof):
    if kind not in _INDUK_CURRENT_KINDS:
        return 'absent'
    if 'ReplacementPrevious:visible' in proof['controls']:
        return 'visible'
    if 'ReplacementPrevious:absent' in proof['controls']:
        return 'absent'
    return 'unproved'


def _induk_solely_evidence(main, key):
    return _presence_evidence(main.get(key), [INDUK_ROOT, key], missing=key not in main)


def _induk_identity_contract(main, kind, seq):
    fields, values, identity_states = [], [], []

    def add(entry):
        values.append({**entry, 'response_sequence': seq,
                       'container': ['Payload', 'CurrentFormData']})

    for group, name, caption in INDUK_IDENTITY_FIELDS:
        value = main.get(name)
        state = ('missing' if name not in main else 'null' if value is None else
                 'blank' if not str(value).strip() else 'present')
        identity_states.append({'field': name, 'state': state})
        if state == 'present':
            entry = _evidence(value, [INDUK_ROOT, name])
            fields.append({'group': group, 'field': name, 'label': caption, 'value': entry['value']})
            add({**entry, 'rule': 'literal-identity-control',
                 'destination': {'form': 'Induk', 'field': name}})
    if kind == INDUK_CAPTION_KIND:
        method = _induk_accounting_method(main)
        if method is not None:
            field, entry = method
            index = next((i for i, item in enumerate(fields) if item['group'] != 'HEADER'), len(fields))
            fields.insert(index, field)
            values.insert(index, {**entry, 'response_sequence': seq,
                                  'container': ['Payload', 'CurrentFormData']})
    return fields, values, identity_states


def _induk_source_entry(values, seq, entry, *, outer=False):
    values.append({**entry, 'response_sequence': seq,
                   'container': ['Payload'] if outer else ['Payload', 'CurrentFormData']})


def _induk_submitted_source_fields(main, kind, seq, fields, values):
    for group, name, caption in _induk_submitted_fields(kind):
        value = main[name]
        defaulted = value is None and name in (
            'InstallmentOfIncome', 'NoticeOfCollection', 'TotalApprovalInstallment')
        if name == 'NetIncomeBeforeTax' and _integer(value) < 0:
            for key in ('IsIncomeUnder', 'IsIncomeSolely'):
                _induk_source_entry(values, seq, {
                    **_presence_evidence(main.get(key), [INDUK_ROOT, key],
                                         missing=key not in main),
                    'rule': 'submitted-negative-main/no-solely-reset',
                    'destination': {'form': 'Induk', 'control': 'negative-main-stability'}})
        display = ('0' if defaulted else '' if value is None
                   else _number(value, 0, locale='id-ID'))
        fields.append({'group': group, 'field': '', 'label': caption, 'value': display})
        _induk_source_entry(values, seq, {
            **_evidence(value, [INDUK_ROOT, name]),
            'rule': ('submitted-nullish-zero/input-number-id-0' if defaulted
                     else 'submitted-control/input-number-id-0'),
            'destination': {'form': 'Induk', 'field': '', 'label': caption}})


def _induk_inactive_source(main, kind, seq, fields, values):
    for key in INDUK_INACTIVE_SELECTORS:
        _induk_source_entry(values, seq, {
            **_evidence(main[key], [INDUK_ROOT, key]),
            'rule': 'submitted-original-inactive-selector',
            'destination': {'form': 'Induk', 'control': 'inactive-profile'}})
    for group, name, caption in _induk_inactive_fields(kind):
        last = name == INDUK_INACTIVE_FIELDS[-1][1]
        fields.append({'group': group, 'field': '', 'label': caption,
                       'value': '' if last else '0'})
        _induk_source_entry(values, seq, {
            **_evidence(main[name], [INDUK_ROOT, name]),
            'rule': ('submitted-original-normal-null' if last
                     else 'submitted-original-inactive-zero'),
            'destination': {'form': 'Induk', 'field': '', 'label': caption}})


def _induk_submitted_source_outer(payload, root, seq, values):
    for name in (*_INDUK_BASE_IDENTITY, 'IsMigrated', 'ReturnSheetStatusCode',
                 'PreviousFormData', 'LastSubmittedFormData'):
        _induk_source_entry(values, seq, {
            **_evidence(payload[name], [name]), 'source': 'primary',
            'rule': 'retained-original-submitted-predicate',
            'destination': {'form': 'Induk', 'control': 'submitted-profile'}}, outer=True)
    _induk_source_entry(values, seq, {
        **_evidence(root['TaxType'], ['TaxType']),
        'rule': 'retained-original-submitted-predicate',
        'destination': {'form': 'Induk', 'control': 'submitted-profile'}})


def _induk_submitted_source(main, payload, root, kind, seq, inactive,
                            fields, values):
    _induk_submitted_source_fields(main, kind, seq, fields, values)
    if inactive:
        _induk_inactive_source(main, kind, seq, fields, values)
    _induk_submitted_source_outer(payload, root, seq, values)


def _induk_rate_source(main, event, proof, reference_packets, seq, fields,
                       values, facts):
    facts['rate_source'] = None
    bound = _induk_rate_catalog(main, event, proof, reference_packets or {})
    if bound is None:
        return
    catalog, index, row = bound
    code = main['TaxRate']
    # Independent expectation from the original unique option and original
    # control; never consume the producer's field/ledger.
    group, name, caption = _INDUK_RATE_FIELD
    fields.append({'group': group, 'field': name, 'label': caption,
                   'value': code[3] + '.' + row['CodeDescription']})
    destination = {'form': 'Induk', 'field': 'TaxRate'}
    _induk_source_entry(values, seq, {
        **_evidence(code, [INDUK_ROOT, 'TaxRate']),
        'rule': 'submitted-original-tax-rate-code',
        'destination': destination})
    ref_seq = catalog['source']['sequence']
    for key in ('Code', 'CodeDescription'):
        values.append({**_evidence(row[key], [catalog['catalog_index'], 'Details', index, key]),
            'response_sequence': ref_seq, 'container': ['Payload'],
            'source': 'rate-catalog', 'rule': 'unique-cit-tax-rate-option',
            'destination': destination})
    facts['rate_source'] = {'sequence': ref_seq, 'sequences': catalog['sequences'],
                            'sha256': catalog['source']['sha256'], 'index': index}
    if 'ValidFrom' in row:
        return
    facts['rate_source']['valid_from_presence'] = 'missing'
    for key in ('ValidFrom', 'ValidTo'):
        values.append({**_presence_evidence(row.get(key),
            [catalog['catalog_index'], 'Details', index, key], missing=key not in row),
            'response_sequence': ref_seq, 'container': ['Payload'],
            'source': 'rate-catalog', 'rule': 'reviewed-cit-tax-rate-validity-presence',
            'destination': destination})


def _induk_dependent_source(root, event, observed_forms, auxiliary_packets,
                            kind, inactive, allow_missing, fields, values, facts):
    # Independently enumerate the display/ledger requirements from validated
    # original operands; v3's existing fixed point is untouched.
    operands = _induk_dependent_operands(root, event, observed_forms,
                                         auxiliary_packets or {},
                                         allow_missing_solely=allow_missing)
    facts['dependent_sources'] = []
    if inactive:
        return
    for group, name, caption in _induk_inactive_fields(kind)[:3]:
        if name not in operands:
            continue
        amount, originals, footers = operands[name]
        fields.append({'group': group, 'field': '', 'label': caption,
                       'value': format(amount, ',d').replace(',', '.')})
        values.extend({**entry, 'rule': 'submitted-dependent-fixed-point',
            'destination': {'form': 'Induk', 'field': '', 'label': caption}}
            for entry in originals)
        facts['dependent_sources'].append({'field': name, 'footers': footers})


def _induk_fiscal_source(root, payload, event, observed_forms, allow_missing,
                         seq, fields, values, facts):
    operands = _induk_fiscal_operands(root, payload, event, observed_forms,
                                      allow_missing_solely=allow_missing)
    facts['fiscal_sources'] = []
    for group, name, caption in INDUK_FISCAL_FIELDS:
        if name not in operands:
            continue
        amount, originals = operands[name]
        fields.append({'group': group, 'field': '', 'label': caption,
                       'value': format(amount, ',d').replace(',', '.')})
        for entry in originals:
            _induk_source_entry(values, seq, {
                **entry, 'rule': 'submitted-fiscal-fixed-point',
                'destination': {'form': 'Induk', 'field': '', 'label': caption}},
                outer=entry.get('source') == 'primary')
        facts['fiscal_sources'].append(name)


def _induk_amendment_source_rule(name, replacement_mode):
    if name != 'ReplacementPrevious':
        return 'submitted-amendment-fixed-point'
    return ('submitted-visible-replacement' if replacement_mode == 'visible'
            else 'submitted-hidden-replacement')


def _induk_amendment_source(main, payload, kind, inactive, replacement_mode,
                            seq, fields, values, facts):
    operands = _induk_amendment_operands(
        main, payload, inactive=inactive, replacement_mode=replacement_mode,
        include_replacement=_induk_include_replacement(kind, payload, replacement_mode))
    facts['amendment_sources'] = []
    for group, name, caption in _induk_amendment_fields(kind):
        if name not in operands:
            continue
        amount, originals = operands[name]
        display = (amount if name == 'ReplacementPrevious' or amount == ''
                   else format(amount, ',d').replace(',', '.'))
        fields.append({'group': group, 'field': '', 'label': caption, 'value': display})
        for entry in originals:
            _induk_source_entry(values, seq, {
                **entry, 'rule': _induk_amendment_source_rule(name, replacement_mode),
                'destination': {'form': 'Induk', 'field': '', 'label': caption}},
                outer=entry.get('source') == 'primary')
        facts['amendment_sources'].append(name)


def _induk_source_contract(root, payload, event, kind, *, proof=None, reference_packets=None,
                           observed_forms=(), auxiliary_packets=None):
    """Exact reviewed control requirements plus full original MainFormData custody.

    This checks the existing admitted projection, not the unresolved template
    captions. Missing, null and blank optional identities remain distinguishable.
    Expectations are built from original operands, not project_induk output.
    """
    main = root[INDUK_ROOT]
    seq = event['sequence']
    fields, values, identity_states = _induk_identity_contract(main, kind, seq)
    submitted = kind != 'corporate-induk-v1'
    inactive = (kind in ('corporate-induk-submitted-v3', *_INDUK_REVIEWED_KINDS)
                and _induk_inactive_profile(main))
    if submitted:
        _induk_submitted_source(main, payload, root, kind, seq, inactive,
                                fields, values)
    rate, dependent, fiscal, amendment = _induk_capabilities(kind, proof)
    allow_missing = _induk_missing_solely_allowed(kind, payload)
    replacement_mode = _induk_replacement_mode_for_payload(kind, proof, payload)
    facts = {}
    if rate:
        _induk_rate_source(main, event, proof, reference_packets, seq, fields,
                           values, facts)
    if dependent:
        _induk_dependent_source(root, event, observed_forms, auxiliary_packets,
                                kind, inactive, allow_missing, fields, values, facts)
    if fiscal:
        _induk_fiscal_source(root, payload, event, observed_forms,
                             allow_missing, seq, fields, values, facts)
    if amendment:
        _induk_amendment_source(main, payload, kind, inactive, replacement_mode,
                                seq, fields, values, facts)
    raw_rows = []
    _corporate_rows(main, (INDUK_ROOT,), raw_rows)
    raw_table = _corporate_table('/' + INDUK_ROOT, raw_rows)
    caption_facts = _induk_caption_facts(kind, payload.get('ReturnSheetModel'), fields)
    return {'version': 1, 'kind': kind, 'primary_sequence': seq, **facts,
            **caption_facts, 'identity_states': identity_states,
            'inactive_profile': inactive,
            'field_count': len(fields), 'fields_digest': _corporate_contract_digest(fields),
            'ledger_count': len(values), 'ledger_digest': _l3_stream_digest(values),
            'custody_count': len(raw_rows), 'custody_digest': _corporate_contract_digest(raw_table)}


_INDUK_SUBMITTED_IDENTITY = (
    ('PeriodYear', 'TaxYear'), ('PeriodMonthStart', 'AccountingPeriodStart'),
    ('PeriodMonthEnd', 'AccountingPeriodEnd'), ('ReturnSheetModel', 'Status'),
    ('TIN', 'Tin'), ('Name', 'Name'), ('Email', 'EmailAddress'),
    ('PhoneNumber', 'PhoneNumber'))


def _induk_submitted_route(record, fields):
    return ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD),
                                 record['record_id'], fields.get('TaxTypeCode'),
                                 fields.get('AggregateIdentifier'))) + '?view=true'


def _induk_submitted_proof_shape_ok(proof):
    if set(proof) != {'kind', 'builds', 'route', 'locale', 'timezone', 'controls'}:
        return False
    if proof.get('kind') not in ('corporate-induk-submitted-v2',
                                 'corporate-induk-submitted-v3', *_INDUK_REVIEWED_KINDS):
        return False
    if proof.get('kind') in _INDUK_REVIEWED_KINDS and not induk_rate_reviewed(
            proof.get('builds'), kind=proof['kind']):
        return False
    return isinstance(proof.get('builds'), dict)


def _induk_submitted_pin_values_ok(mapping):
    return all(type(value) is str and re.fullmatch(r'[a-f0-9]{64}', value)
               for value in mapping.values())


def _induk_submitted_binding_ok(proof, pins, urls, route, event, binding,
                                expected_controls):
    if set(pins) != urls or set(proof['builds']) != urls:
        return False
    if not (_induk_submitted_pin_values_ok(pins)
            and _induk_submitted_pin_values_ok(proof['builds'])):
        return False
    if proof['builds'] != pins:
        return False
    if proof['route'] != route or proof['route'] != event['frame_url']:
        return False
    if proof['locale'] != 'id-ID' or proof['timezone'] != 'Asia/Jakarta':
        return False
    if proof['controls'] != expected_controls:
        return False
    if binding.get('paths') != [[INDUK_ROOT]] or 'primary' not in binding:
        return False
    return not any(binding.get(key) for key in ('grids', 'responses', 'dependencies'))


def _induk_submitted_model(literal):
    if literal == 'Normal':
        return 'NORMAL'
    if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal):
        return 'AMENDMENT'
    return None


def _induk_submitted_lifecycle_ok(record, event, fields, payload, root, main):
    if event.get('component_lifetime') is None:
        return False
    if fields.get('TaxTypeCode') != 'ICT_RCIT':
        return False
    if fields.get('ReturnSheetTypeCode') != 'ICT_RCITR':
        return False
    literal = record.get('meta', {}).get('Model SPT')
    model = _induk_submitted_model(literal)
    if model is None or fields.get('ReturnSheetModel') != literal:
        return False
    if record.get('source_status') != 'SPT Dilaporkan':
        return False
    if payload.get('ReturnSheetModel') != model:
        return False
    if payload.get('ReturnSheetStatusCode') != 'SUBMITTED':
        return False
    if payload.get('IsMigrated') is not False or root.get('TaxType') != 'ICT_RCIT':
        return False
    if any(key not in payload or payload[key] is not None
           for key in ('PreviousFormData', 'LastSubmittedFormData')):
        return False
    return isinstance(main, dict)


def _induk_submitted_identity_ok(payload, main, identity):
    for outer, inner in identity:
        if outer not in payload or inner not in main:
            return False
        if payload[outer] is None or type(payload[outer]) is not type(main[inner]):
            return False
        if payload[outer] != main[inner]:
            return False
    return True


def _induk_negative_main_predicates(main):
    # The only submitted writer that could clear a negative main is the
    # synchronous solely==1 reset. Both original patches exclude that trigger
    # in this closed profile.
    if (type(main.get('IsIncomeUnder')) is not _CorporateNumber
            or main['IsIncomeUnder'] != '0'
            or main.get('IsIncomeSolely') is not None):
        raise _UnsupportedMetadata('unsupported_corporate_induk_submitted_number')
    predicates = []
    for key in ('IsIncomeUnder', 'IsIncomeSolely'):
        predicate = _presence_evidence(main.get(key), [INDUK_ROOT, key],
                                       missing=key not in main)
        predicate.update(rule='submitted-negative-main/no-solely-reset',
                         destination={'form': 'Induk',
                                      'control': 'negative-main-stability'})
        predicates.append(predicate)
    return predicates


def _induk_submitted_number(main, name, value):
    defaulted = value is None and name in (
        'InstallmentOfIncome', 'NoticeOfCollection', 'TotalApprovalInstallment')
    if value is None and name != 'NetIncomeBeforeTax':
        return ('0' if defaulted else ''), defaulted, []
    try:
        number = _integer(value)
        if number == 0 and _decimal(value).is_signed():
            raise _UnsupportedMetadata('unsupported_corporate_induk_submitted_number')
        predicates = (_induk_negative_main_predicates(main)
                      if name == 'NetIncomeBeforeTax' and number < 0 else [])
        return _number(value, 0, locale='id-ID'), defaulted, predicates
    except (_UnsupportedMetadata, DecimalException):
        raise _UnsupportedMetadata('unsupported_corporate_induk_submitted_number') from None


def _induk_submitted_apply_fields(main, proof, fields, result):
    for group, name, caption in _induk_submitted_fields(proof['kind']):
        if name not in main:
            raise _UnsupportedMetadata('unsupported_corporate_induk_submitted_presence')
        value = main[name]
        rendered, defaulted, predicates = _induk_submitted_number(main, name, value)
        result['provenance'].extend(predicates)
        result['fields'].append({'group': group, 'field': '', 'label': caption,
                                 'value': rendered})
        entry = _evidence(value, [INDUK_ROOT, name])
        entry.update(rule=('submitted-nullish-zero/input-number-id-0' if defaulted
                           else 'submitted-control/input-number-id-0'),
                     destination={'form': 'Induk', 'field': '', 'label': caption})
        result['provenance'].append(entry)


def _induk_submitted_inactive_provenance(main, proof, result):
    # _induk_inactive_profile already proved the exact original fixed point:
    # the three selectors and three amounts are original zero number tokens
    # and the amendment difference is an explicit null. Emit only; never
    # re-derive or coerce the values here.
    for key in INDUK_INACTIVE_SELECTORS:
        entry = _evidence(main[key], [INDUK_ROOT, key])
        entry.update(rule='submitted-original-inactive-selector',
                     destination={'form': 'Induk', 'control': 'inactive-profile'})
        result['provenance'].append(entry)
    inactive_fields = _induk_inactive_fields(proof['kind'])
    last = inactive_fields[-1][1]
    for group, name, caption in inactive_fields:
        value = main[name]
        result['fields'].append({'group': group, 'field': '', 'label': caption,
                                 'value': '' if name == last else '0'})
        entry = _evidence(value, [INDUK_ROOT, name])
        entry.update(rule=('submitted-original-normal-null' if name == last
                           else 'submitted-original-inactive-zero'),
                     destination={'form': 'Induk', 'field': '', 'label': caption})
        result['provenance'].append(entry)


def _induk_submitted_retained_provenance(payload, root, identity, result):
    for name in dict.fromkeys([outer for outer, _ in identity] +
            ['IsMigrated', 'ReturnSheetStatusCode', 'PreviousFormData',
             'LastSubmittedFormData']):
        entry = ({'path': [name], 'type': 'boolean', 'value': False}
                 if name == 'IsMigrated' else _evidence(payload[name], [name]))
        entry.update(rule='retained-original-submitted-predicate', source='primary',
                     destination={'form': 'Induk', 'control': 'submitted-profile'})
        result['provenance'].append(entry)
    entry = _evidence(root['TaxType'], ['TaxType'])
    entry.update(rule='retained-original-submitted-predicate',
                 destination={'form': 'Induk', 'control': 'submitted-profile'})
    result['provenance'].append(entry)


def _induk_submitted(binding, *, main, root, payload, record, event):
    """Only stable submitted controls; editing arithmetic is NOT executed here."""
    proof = binding['projection']
    current_urls = _core._current_urls()
    pins = _core._corporate_pins(current_urls)
    urls = set(current_urls)
    fields = record.get('source_fields', {})
    route = _induk_submitted_route(record, fields)
    # Disabled controls also describe a read-only submitted record, so v3 evidence
    # alone never selects the inactive projection: the original fixed point decides.
    claimed_v3 = proof.get('kind') in ('corporate-induk-submitted-v3', *_INDUK_REVIEWED_KINDS)
    inactive = claimed_v3 and _induk_inactive_profile(main)
    expected_controls = _induk_expected_controls(proof.get('kind'), proof)
    if not _induk_submitted_proof_shape_ok(proof):
        raise _UnsupportedMetadata('unverified_corporate_induk_submitted_binding')
    if not _induk_submitted_binding_ok(proof, pins, urls, route, event, binding,
                                       expected_controls):
        raise _UnsupportedMetadata('unverified_corporate_induk_submitted_binding')
    if not _induk_submitted_lifecycle_ok(record, event, fields, payload, root, main):
        raise _UnsupportedMetadata('unverified_corporate_induk_submitted_lifecycle')
    # getDataFromBaseForm overwrites these eight identities after setFormData.
    # Admit only identical original typed values, preserving both owners.
    identity = _INDUK_SUBMITTED_IDENTITY
    if not _induk_submitted_identity_ok(payload, main, identity):
        raise _UnsupportedMetadata('unsupported_corporate_induk_submitted_identity')
    result = project_induk(main, tax_type=fields['TaxTypeCode'],
                           include_accounting_method=proof['kind'] == INDUK_CAPTION_KIND)
    _induk_submitted_apply_fields(main, proof, fields, result)
    if inactive:
        _induk_submitted_inactive_provenance(main, proof, result)
    result['inactive_profile'] = inactive
    _induk_submitted_retained_provenance(payload, root, identity, result)
    return result


def _induk_expected_identity_contract(rows, states, kind):
    by_path = {row[0]: row for row in rows}
    expected = []
    for state, (group, name, caption) in zip(states, INDUK_IDENTITY_FIELDS, strict=True):
        raw = by_path.get('/' + INDUK_ROOT + '/' + name)
        status = ('missing' if raw is None else 'null' if raw[1] == 'null' else
                  'blank' if not str(raw[2]).strip() else 'present')
        if state != {'field': name, 'state': status}:
            return None
        if status == 'present':
            expected.append((group, name, caption))
    if kind == INDUK_CAPTION_KIND:
        raw = by_path.get('/' + INDUK_ROOT + '/AccountingMethod')
        if raw is not None and raw[1] == 'string' and raw[2] in INDUK_ACCOUNTING_METHOD_CAPTIONS:
            index = next((i for i, item in enumerate(expected) if item[0] != 'HEADER'), len(expected))
            expected.insert(index, INDUK_ACCOUNTING_METHOD_FIELD)
    return expected


def _induk_caption_contract_complete(section, report, contract, kind):
    if kind != INDUK_CAPTION_KIND:
        return ('unprojected_captions' not in section
                and 'unprojected_captions' not in report
                and 'unprojected_captions' not in contract)
    captions = report.get('unprojected_captions')
    return (isinstance(captions, list)
            and captions == contract.get('unprojected_captions')
            and captions == section.get('unprojected_captions'))


def _induk_proof_controls_without_caption(kind, proof):
    controls = list(proof.get('controls', []))
    if kind == INDUK_CAPTION_KIND and controls and controls[-1] == 'AccountingMethod':
        return controls[:-1]
    return controls


def _induk_complete_section_report_ok(section, report):
    if not isinstance(section, dict) or section.get('name') != 'Induk':
        return False
    if section.get('projection_complete') is not False:
        return False
    if section.get('projection_reason') != INDUK_UNPROJECTED_REASON:
        return False
    if not isinstance(report, dict) or report.get('form') != 'Induk':
        return False
    return report.get('kind') in _INDUK_CONTRACT_KINDS


def _induk_complete_contract_ok(report, contract, primary_sequence):
    if not isinstance(contract, dict) or type(contract.get('version')) is not int:
        return False
    if contract['version'] != 1 or contract.get('kind') != report['kind']:
        return False
    if type(primary_sequence) is not int or primary_sequence <= 0:
        return False
    if type(contract.get('primary_sequence')) is not int or contract['primary_sequence'] != primary_sequence:
        return False
    if type(contract.get('inactive_profile')) is not bool:
        return False
    if report.get('inactive_profile') is not contract['inactive_profile']:
        return False
    if contract['inactive_profile'] and report['kind'] not in (
            'corporate-induk-submitted-v3', *_INDUK_REVIEWED_KINDS):
        return False
    return True


def _induk_complete_header_ok(section, report, contract, coverage, events,
                              binding, primary_sequence):
    if not _induk_complete_section_report_ok(section, report):
        return False
    if not _induk_complete_contract_ok(report, contract, primary_sequence):
        return False
    if not isinstance(coverage, dict) or coverage.get('complete') is not True:
        return False
    if not isinstance(events, list) or not isinstance(binding, dict):
        return False
    return _induk_caption_contract_complete(
        section, report, contract, report.get('kind'))


def _induk_complete_containers_ok(section, report, contract):
    fields, tables, values = (section.get('fields'), section.get('tables'),
                              report.get('values'))
    states = contract.get('identity_states')
    return (isinstance(fields, list) and bool(fields)
            and isinstance(tables, list) and len(tables) == 1
            and isinstance(values, list) and isinstance(states, list)
            and len(states) == len(INDUK_IDENTITY_FIELDS))


def _induk_complete_proof(report, binding):
    proof = binding.get('projection')
    if not isinstance(proof, dict):
        return None
    if binding.get('paths') != [[INDUK_ROOT]]:
        return None
    keys = ('kind', 'route', 'builds', 'locale', 'timezone', 'controls')
    if any(report.get(key) != proof.get(key) for key in keys):
        return None
    return proof


def _induk_complete_primary(events, binding, primary_sequence):
    primary = [item for item in events if isinstance(item, dict)
               and type(item.get('sequence')) is int
               and item['sequence'] == primary_sequence]
    if len(primary) != 1:
        return None
    source = primary[0]
    request = binding.get('primary')
    if not isinstance(request, dict):
        return None
    if 'endpoint' not in request or 'request_json' not in request:
        return None
    if source.get('url') != request['endpoint'] or source.get('method') != 'POST':
        return None
    status = source.get('status')
    if type(status) is not int or not 200 <= status < 300:
        return None
    if (_corporate_contract_digest(source.get('request_json'))
            != _corporate_contract_digest(request['request_json'])):
        return None
    return source


def _induk_complete_custody(report, contract, tables):
    table = tables[0]
    if not isinstance(table, dict):
        return None
    if (table.get('name') != '/' + INDUK_ROOT
            or table.get('headers') != ['JSON path', 'JSON type', 'Source value']
            or table.get('complete') is not True):
        return None
    rows = table.get('rows')
    if not isinstance(rows, list):
        return None
    if type(contract.get('custody_count')) is not int or contract['custody_count'] != len(rows):
        return None
    if _corporate_contract_digest(table) != contract.get('custody_digest'):
        return None
    return rows


def _induk_complete_expected(report, contract, rows, proof):
    # Cross-check optional identity presence against exact retained original
    # scalar rows, and require the corresponding reviewed slot only when present.
    expected = _induk_expected_identity_contract(
        rows, contract['identity_states'], report['kind'])
    if expected is None:
        return None
    if report['kind'] != 'corporate-induk-v1':
        expected.extend((group, '', caption)
                        for group, _, caption in _induk_submitted_fields(report['kind']))
    if contract['inactive_profile']:
        expected.extend((group, '', caption)
                        for group, _, caption in _induk_inactive_fields(report['kind']))
    if report['kind'] in _INDUK_INDEPENDENT_KINDS and (
            not induk_rate_reviewed(proof.get('builds'), kind=proof.get('kind'))
            or proof.get('controls') != _induk_expected_controls(report['kind'], proof)):
        return None
    return expected


def _induk_complete_rate(report, contract, events, proof, source, expected):
    if (not induk_rate_reviewed(proof.get('builds'), kind=proof.get('kind'))
            or 'rate_source' not in contract or 'rate_source' not in report
            or report['rate_source'] != contract['rate_source']):
        return None
    rate_source = contract['rate_source']
    validated = _induk_rate_source_valid(
        report, events, proof, source, rate_source, expected)
    if validated is None:
        return None
    return rate_source, validated


def _induk_complete_dependent_receipt(name, receipt, events, primary_event,
                                      dependent_footers):
    if not isinstance(receipt, dict) or set(receipt) != {'field', 'footers'}:
        return False
    if not isinstance(receipt['footers'], list):
        return False
    if name != 'TotalIncomeSubject' and receipt['footers']:
        return False
    for footer in receipt['footers']:
        if not isinstance(footer, dict):
            return False
        if (set(footer) != {'sequence', 'sha256'}
                or type(footer.get('sequence')) is not int
                or footer['sequence'] in dependent_footers):
            return False
        source = [item for item in events if isinstance(item, dict)
                  and item.get('sequence') == footer['sequence']]
        if (len(source) != 1 or source[0].get('url') != CORPORATE_L4_FOOTER_URL
                or source[0].get('method') != 'POST'
                or source[0].get('sha256') != footer.get('sha256')
                or type(source[0].get('status')) is not int
                or not 200 <= source[0]['status'] < 300
                or any(source[0].get(key) != primary_event.get(key)
                       for key in ('attempt', 'record_id', 'frame_url',
                                   'component_lifetime'))):
            return False
        dependent_footers.add(footer['sequence'])
    return True


def _induk_complete_dependent(report, contract, proof, events, primary_event,
                              expected):
    deps = contract.get('dependent_sources')
    if (not isinstance(deps, list) or deps != report.get('dependent_sources')
            or (contract['inactive_profile'] and deps)):
        return None
    if not all(isinstance(item, dict) for item in deps):
        return None
    names = [item.get('field') for item in deps]
    inactive_fields = _induk_inactive_fields(report['kind'])
    if names != [name for _, name, _ in inactive_fields[:3] if name in names]:
        return None
    dependent_footers = set()
    for group, name, caption in inactive_fields[:3]:
        if name not in names:
            continue
        expected.append((group, '', caption))
        receipt = deps[names.index(name)]
        if not _induk_complete_dependent_receipt(
                name, receipt, events, primary_event, dependent_footers):
            return None
    return dependent_footers


def _induk_complete_fiscal(report, contract, proof, amendment, expected):
    fiscal_sources = contract.get('fiscal_sources')
    fiscal_controls = _induk_proof_controls_without_caption(report['kind'], proof)
    if amendment:
        amendment_count = (2 if report['kind'] in _INDUK_CURRENT_KINDS
                           and _induk_replacement_mode(report['kind'], proof) == 'unproved'
                           else 3)
        fiscal_controls = fiscal_controls[:-amendment_count]
    if (fiscal_sources not in ([], ['FiscalNetIncomeAfterTax'],
                               ['FiscalNetIncomeAfterTax', 'TaxableIncome'])
            or fiscal_sources != report.get('fiscal_sources')
            or fiscal_controls[-2:] != [name for _, name, _ in INDUK_FISCAL_FIELDS]):
        return False
    expected.extend((group, '', caption) for group, name, caption in INDUK_FISCAL_FIELDS
                    if name in fiscal_sources)
    return True


def _induk_complete_amendment(report, contract, proof, expected):
    names = contract.get('amendment_sources')
    amendment_fields = _induk_amendment_fields(report['kind'])
    if not isinstance(names, list) or names != report.get('amendment_sources'):
        return False
    if names != [name for _, name, _ in amendment_fields if name in names]:
        return False
    if ('UnderpaymentIncomeDueAmended' in names
            and (contract['inactive_profile']
                 or 'UnderpaymentIncomeInAmended' not in names)):
        return False
    if (report['kind'] not in _INDUK_CURRENT_KINDS
            and proof.get('controls', [])[-3:] != list(INDUK_AMENDMENT_CONTROLS)):
        return False
    if (report['kind'] in _INDUK_CURRENT_KINDS and 'ReplacementPrevious' in names
            and _induk_replacement_mode(report['kind'], proof) == 'unproved'):
        return False
    expected.extend((group, '', caption) for group, name, caption in amendment_fields
                    if name in names)
    return True


def _induk_complete_fields_ok(fields, contract, expected):
    if not all(isinstance(field, dict) for field in fields):
        return False
    actual = [(field.get('group'), field.get('field'), field.get('label'))
              for field in fields]
    return (actual == expected
            and type(contract.get('field_count')) is int
            and contract['field_count'] == len(fields)
            and _corporate_contract_digest(fields) == contract.get('fields_digest'))


def _induk_complete_rate_value(entry, rate_source, missing_rate_start,
                               rate_catalog_keys):
    if (not isinstance(rate_source, dict)
            or type(entry.get('response_sequence')) is not int
            or entry['response_sequence'] != rate_source.get('sequence')
            or entry.get('container') != ['Payload']):
        return False
    allowed = (('Code', 'CodeDescription', 'ValidFrom', 'ValidTo')
               if missing_rate_start else ('Code', 'CodeDescription'))
    key = next((key for key in allowed if entry.get('path') ==
                [0, 'Details', rate_source.get('index'), key]), None)
    if key is None:
        return False
    if key in ('ValidFrom', 'ValidTo') and (
            entry.get('type') != ('missing' if key == 'ValidFrom' else 'null')
            or 'value' not in entry or entry['value'] is not None
            or entry.get('rule') != 'reviewed-cit-tax-rate-validity-presence'
            or entry.get('destination') != {'form': 'Induk', 'field': 'TaxRate'}):
        return False
    rate_catalog_keys.append(key)
    return True


def _induk_complete_values(values, contract, primary_sequence, rate_source,
                           missing_rate_start, dependent_footers):
    if not all(isinstance(entry, dict) for entry in values):
        return False
    rate_catalog_keys = []
    for entry in values:
        if entry.get('source') == 'dependent-footer':
            if (type(entry.get('response_sequence')) is not int
                    or entry['response_sequence'] not in dependent_footers
                    or entry.get('path') != ['TaxBase']
                    or entry.get('container') != ['Payload']):
                return False
            continue
        if entry.get('source') == 'rate-catalog':
            if not _induk_complete_rate_value(
                    entry, rate_source, missing_rate_start, rate_catalog_keys):
                return False
            continue
        container = (['Payload'] if entry.get('source') == 'primary'
                     else ['Payload', 'CurrentFormData'])
        if (type(entry.get('response_sequence')) is not int
                or entry['response_sequence'] != primary_sequence
                or entry.get('container') != container):
            return False
    expected_rate_entries = ([] if rate_source is None else
                             ['Code', 'CodeDescription', 'ValidFrom', 'ValidTo']
                             if missing_rate_start else ['Code', 'CodeDescription'])
    return (rate_catalog_keys == expected_rate_entries
            and type(contract.get('ledger_count')) is int
            and contract['ledger_count'] == len(values)
            and _l3_stream_digest(values) == contract.get('ledger_digest'))


def _induk_complete_context(section, report, contract, coverage, events,
                            binding, primary_sequence):
    if not _induk_complete_header_ok(section, report, contract, coverage,
                                     events, binding, primary_sequence):
        return None
    if not _induk_complete_containers_ok(section, report, contract):
        return None
    fields, tables = section['fields'], section['tables']
    values = report['values']
    proof = _induk_complete_proof(report, binding)
    if proof is None:
        return None
    primary_event = _induk_complete_primary(events, binding, primary_sequence)
    if primary_event is None:
        return None
    rows = _induk_complete_custody(report, contract, tables)
    if rows is None:
        return None
    expected = _induk_complete_expected(report, contract, rows, proof)
    if expected is None:
        return None
    return fields, values, proof, primary_event, expected


def _induk_complete_rate_group(rate, report, contract, events, proof,
                               primary_event, expected):
    if not rate:
        if 'rate_source' in report or 'rate_source' in contract:
            return None
        return None, False
    return _induk_complete_rate(
        report, contract, events, proof, primary_event, expected)


def _induk_complete_dependent_group(dependent, report, contract, proof,
                                    events, primary_event, expected):
    if not dependent:
        if 'dependent_sources' in report or 'dependent_sources' in contract:
            return None
        return set()
    return _induk_complete_dependent(
        report, contract, proof, events, primary_event, expected)


def _induk_complete_fiscal_group(fiscal, report, contract, proof, amendment,
                                 expected):
    if not fiscal:
        return ('fiscal_sources' not in report
                and 'fiscal_sources' not in contract)
    return _induk_complete_fiscal(report, contract, proof, amendment, expected)


def _induk_complete_amendment_group(amendment, report, contract, proof,
                                    expected):
    if not amendment:
        return ('amendment_sources' not in report
                and 'amendment_sources' not in contract)
    return _induk_complete_amendment(report, contract, proof, expected)


def induk_projection_complete(section, report, contract, coverage, events, binding, *, primary_sequence):
    """Require every reviewed Induk control while retaining partial mapping."""
    context = _induk_complete_context(section, report, contract, coverage,
                                      events, binding, primary_sequence)
    if context is None:
        return False
    fields, values, proof, primary_event, expected = context
    rate, dependent, fiscal, amendment = _induk_capabilities(report['kind'], proof)
    rate_group = _induk_complete_rate_group(
        rate, report, contract, events, proof, primary_event, expected)
    if rate_group is None:
        return False
    rate_source, missing_rate_start = rate_group
    dependent_footers = _induk_complete_dependent_group(
        dependent, report, contract, proof, events, primary_event, expected)
    if dependent_footers is None:
        return False
    if not _induk_complete_fiscal_group(
            fiscal, report, contract, proof, amendment, expected):
        return False
    if not _induk_complete_amendment_group(
            amendment, report, contract, proof, expected):
        return False
    if not _induk_complete_fields_ok(fields, contract, expected):
        return False
    return _induk_complete_values(values, contract, primary_sequence,
                                  rate_source, missing_rate_start,
                                  dependent_footers)


def induk_rate_reviewed(builds, *, kind=INDUK_LIVE_KIND):
    return isinstance(builds, dict) and (
        builds == _core.INDUK_RATE_BUILDS or kind in _INDUK_CURRENT_KINDS
        and builds == _INDUK_ROTATED_BUILDS)


def project_induk(main, *, tax_type, include_accounting_method=False):
    """Project the reviewed Induk identity slots; caller must prove the binding.

    Only slots whose payload control is present and scalar are emitted. A
    caption without a proven payload key is never guessed: the reviewed
    template decorations (``_INDUK_INCOME``/``_INDUK_CALCULATIONS``) stay
    unprojected, so the caller must report the section as partial.
    """
    if tax_type != 'ICT_RCIT' or not isinstance(main, dict):
        raise _UnsupportedMetadata('unsupported_corporate_induk_structure')
    fields, provenance = [], []
    for group, name, caption in INDUK_IDENTITY_FIELDS:
        if name not in main:
            continue
        value = main[name]
        # Only reviewed scalar controls: a JSON string or a number token. The
        # _CorporateNumber subclass marks number tokens; bool/list/dict/null
        # are never coerced into an identity value.
        if value is None:
            continue
        if not isinstance(value, str):
            raise _UnsupportedMetadata('unsupported_corporate_induk_identity_type')
        entry = _evidence(value, [INDUK_ROOT, name])
        text = entry['value']
        if not text or not str(text).strip():
            continue
        fields.append({'group': group, 'field': name, 'label': caption, 'value': text})
        entry.update(rule='literal-identity-control',
                     destination={'form': 'Induk', 'field': name})
        provenance.append(entry)
    if include_accounting_method:
        _induk_insert_accounting_method(fields, provenance, main)
    return {'fields': fields, 'provenance': provenance}
