"""Form-oriented slice of coretax_corporate_projection."""
import re
from decimal import Decimal, DecimalException

from coretax_corporate_projection_base import (
    _MAX_INTEGER,
    _corporate_pins,
    _current_urls,
)
from coretax_json import _CorporateNumber, _UnsupportedMetadata
from coretax_masa_bindings import _decimal, _number, _presence_evidence

L6_ROOT = 'FiscalYearIncomeTax'
# Approved Angsuran PPh 25 captions in template order (rows 2..8, column B).
L6_FIELDS = (
    ('IncomeAsTheBasisOfInstallment',
     '1. PENGHASILAN YANG MENJADI DASAR PENGHITUNGAN ANGSURAN'),
    ('FiscalLossCompensation',
     '2. KOMPENSASI KERUGIAN FISKAL (Diisi dari Formulir Lampiran-07 Jumlah Kompensasi '
     'Kerugian Fiskal Tahun Pajak Berjalan)'),
    ('TaxableIncome', '3. PENGHASILAN KENA PAJAK'),
    ('IncomeTaxPayable', '4. PPh YANG TERUTANG'),
    ('TaxCreditWitheld',
     '5. KREDIT PAJAK TAHUN PAJAK YANG LALU ATAS PENGHASILAN YANG TERMASUK DALAM '
     'ANGKA 1 YANG DIPOTONG/DIPUNGUT PIHAK LAIN'),
    ('IncomeTaxSelfpaid', '6. PPh YANG HARUS DIBAYAR SENDIRI'),
    ('FollowingFiscalYear', '7. ANGSURAN PPh PASAL 25'),
)
# Non-display edit markers the pinned L6 owner always submits next to the values.
L6_EDIT_FLAGS = ('IncomeAsTheBasisOfInstallmentEdited', 'IncomeTaxPayableEdited',
                 'TaxCreditWitheldEdited')


def _apply_l6(binding, section, observed_forms, *, root, payload, record, event):
    proof = binding['projection']
    builds = proof.get('builds') if isinstance(proof, dict) else None
    cit_url, main_url, vendor_url = _current_urls()
    if (not isinstance(proof, dict) or set(proof) != {'kind', 'builds', 'route'}
            or proof['kind'] != 'corporate-l6-v1'
            or not isinstance(builds, dict) or set(builds) != {cit_url}
            or type(builds[cit_url]) is not str or len(builds[cit_url]) != 64
            or any(character not in '0123456789abcdef' for character in builds[cit_url])
            or builds[cit_url] != _corporate_pins((cit_url,)).get(cit_url)
            or proof['route'] != event['frame_url']
            or binding.get('paths') != [[L6_ROOT]]
            or binding.get('grids') or binding.get('responses') or binding.get('dependencies')):
        raise _UnsupportedMetadata('unverified_corporate_l6_binding')
    literal = record.get('meta', {}).get('Model SPT')
    model = ('NORMAL' if literal == 'Normal' else 'AMENDMENT'
             if isinstance(literal, str) and re.fullmatch(r'Amendment [0-9]{3}', literal) else None)
    if (record.get('source_status') != 'SPT Dilaporkan'
            or payload.get('ReturnSheetStatusCode') != 'SUBMITTED' or model is None
            or payload.get('ReturnSheetModel') != model):
        raise _UnsupportedMetadata('unverified_corporate_l6_submitted_lifecycle')
    fields = record.get('source_fields', {})
    result = project_l6(root.get(L6_ROOT), tax_type=fields.get('TaxTypeCode'), locale='id-ID')
    section['fields'] = result['fields']
    section['tables'] = []
    for entry in result['provenance']:
        entry.update(response_sequence=event['sequence'], container=['Payload', 'CurrentFormData'])
    return {'form': 'L6', 'kind': proof['kind'], 'builds': dict(proof['builds']),
            'route': proof['route'], 'values': result['provenance']}


def l6_projection_complete(section, report, *, primary_sequence):
    """Check the published L6 fields against the reviewed typed projection ledger.

    This consumes only an already source-verified adapter result; it grants no
    source admission or new pin authority. The existing L6 projector owns
    numeric formatting, reconciliations and its one reviewed null/absent
    compensation policy. A ledger name alone cannot satisfy this contract.
    """
    if (not isinstance(section, dict) or section.get('name') != 'L6'
            or section.get('tables') != [] or not isinstance(report, dict)
            or report.get('form') != 'L6' or report.get('kind') != 'corporate-l6-v1'
            or type(primary_sequence) is not int or primary_sequence <= 0):
        return False
    keys = [name for name, _ in L6_FIELDS] + list(L6_EDIT_FLAGS)
    values = report.get('values')
    if not isinstance(values, list) or len(values) != len(keys):
        return False
    source = {}
    for name, entry in zip(keys, values, strict=True):
        if (not isinstance(entry, dict) or entry.get('path') != [L6_ROOT, name]
                or entry.get('container') != ['Payload', 'CurrentFormData']
                or type(entry.get('response_sequence')) is not int
                or entry['response_sequence'] != primary_sequence or 'value' not in entry):
            return False
        value, kind = entry['value'], entry.get('type')
        if name in L6_EDIT_FLAGS:
            if kind != 'boolean' or type(value) is not bool:
                return False
        elif name == 'FiscalLossCompensation' and kind == 'missing' and value is None:
            continue
        elif name == 'FiscalLossCompensation' and kind == 'null' and value is None:
            # Preserve only the already reviewed L6 zero-default policy.
            pass
        elif (kind == 'number' and type(value) is str and len(value) <= 128
                and re.fullmatch(r'-?(?:0|[1-9][0-9]*)(?:[.][0-9]+)?(?:[eE][+-]?[0-9]+)?', value)):
            value = _CorporateNumber(value)
        else:
            return False
        source[name] = value
    try:
        expected = project_l6(source, tax_type='ICT_RCIT', locale='id-ID')
    except (_UnsupportedMetadata, DecimalException):
        # Unsupported or malformed ledger evidence is incomplete, not authority.
        return False
    expected_values = [{**entry, 'response_sequence': primary_sequence,
                        'container': ['Payload', 'CurrentFormData']}
                       for entry in expected['provenance']]
    return section.get('fields') == expected['fields'] and values == expected_values


def project_l6(form, *, tax_type, locale):
    """Project the approved Angsuran PPh 25 worksheet; caller must prove binding.

    Every displayed amount is a literal payload control the pinned owner binds
    to the sheet, and the two subtractions the owner performs are re-checked
    exactly. Nothing is invented for an absent control.
    """
    if tax_type != 'ICT_RCIT' or locale != 'id-ID' or not isinstance(form, dict):
        raise _UnsupportedMetadata('unsupported_corporate_l6_structure')
    expected = {name for name, _ in L6_FIELDS} | set(L6_EDIT_FLAGS)
    if set(form) - expected or not expected - {'FiscalLossCompensation'} <= set(form):
        raise _UnsupportedMetadata('unsupported_corporate_l6_source_shape')
    if any(type(form[name]) is not bool for name in L6_EDIT_FLAGS):
        raise _UnsupportedMetadata('unsupported_corporate_l6_edit_flag')
    amounts = {}
    for name, _ in L6_FIELDS:
        value = form.get(name)
        if name == 'FiscalLossCompensation' and value is None:
            amounts[name] = Decimal(0)
            continue
        if type(value) is not _CorporateNumber:
            raise _UnsupportedMetadata('unsupported_corporate_l6_amount_type')
        number = _decimal(value)
        if number < 0:
            raise _UnsupportedMetadata('unsupported_corporate_l6_negative_amount')
        # The reviewed ICT_RCIT control displays whole rupiah. Do not round
        # fractional/unsafe source values into a different captured amount.
        if number != number.to_integral_value() or number > _MAX_INTEGER:
            raise _UnsupportedMetadata('unsupported_corporate_l6_amount_precision')
        amounts[name] = number
    if amounts['TaxableIncome'] != max(
            Decimal(0), amounts['IncomeAsTheBasisOfInstallment'] - amounts['FiscalLossCompensation']):
        raise _UnsupportedMetadata('unreconciled_corporate_l6_taxable_income')
    if amounts['IncomeTaxSelfpaid'] != max(
            Decimal(0), amounts['IncomeTaxPayable'] - amounts['TaxCreditWitheld']):
        raise _UnsupportedMetadata('unreconciled_corporate_l6_self_paid_tax')
    fields, provenance = [], []
    for name, caption in L6_FIELDS:
        value = form.get(name)
        fields.append({'group': '', 'field': name, 'label': caption,
                       'value': '0' if value is None else _number(value, 0, locale=locale)})
        entry = _presence_evidence(value, [L6_ROOT, name], missing=name not in form)
        entry.update(rule='literal-installment-control',
                     destination={'form': 'L6', 'field': name})
        provenance.append(entry)
    for name in L6_EDIT_FLAGS:
        provenance.append({'path': [L6_ROOT, name], 'type': 'boolean',
                           'value': form[name], 'rule': 'retained-edit-flag',
                           'destination': {'form': 'L6', 'hidden_control': name}})
    return {'fields': fields, 'provenance': provenance}
