"""Display and ordering rules shared by the SPT inventory views."""

import re

from .ui_copy import copy_text
from .inventory_ranking import _SELECTION_MONTHS, _selection_detail_key


def _selection_period_label(tax, period):
    """Display captions only; source periods still own search, sorting and capture."""
    if tax.casefold() == 'pph badan':
        return copy_text('selection.period.label.tahunan')
    number = re.fullmatch(r'0?[1-9]|1[0-2]', period)
    code = re.fullmatch(r'(0[1-9]|1[0-2])\1(?:19|20|21)[0-9]{2}', period)
    if number or code:
        return _SELECTION_MONTHS[int(period if number else code[1]) - 1]
    caption = re.fullmatch(r'([a-z]+) [0-9]{4}', period.casefold())
    if caption:
        for month in _SELECTION_MONTHS:
            if caption[1] == month.casefold():
                return month
    return period


def _selection_rows(records):
    if not isinstance(records, list):
        raise ValueError('Invalid inventory')
    rows, identifiers = {}, set()
    for ordinal, record in enumerate(records):
        if not isinstance(record, dict):
            raise ValueError('Invalid inventory record')
        identifier, meta = record.get('record_id'), record.get('meta', {})
        if (not isinstance(identifier, str) or not identifier or len(identifier) > 512
                or identifier in identifiers or not isinstance(meta, dict)):
            raise ValueError('Invalid inventory identifier or metadata')
        identifiers.add(identifier)
        tax, period, model = (str(meta.get(field, '')) for field in ('Jenis Pajak', 'Masa Pajak', 'Model SPT'))
        values = (tax, _selection_period_label(tax, period), model, identifier)
        # Source identifiers remain data, never Tcl widget paths or item names.
        rows[f'record-{ordinal}'] = (identifier, values, ' '.join((tax, period, model, identifier, values[1])).casefold(),
                                    _selection_detail_key(period, model))
    return rows
