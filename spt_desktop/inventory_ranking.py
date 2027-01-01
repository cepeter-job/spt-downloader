"""UI-free ranking and period rules for inspected SPT inventory records."""

import re


_SELECTION_MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
                     'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')


def _selection_detail_key(period, model):
    months = tuple(month.casefold() for month in _SELECTION_MONTHS)
    monthly = re.fullmatch(r'([a-z]+) ([0-9]{4})', period.casefold())
    annual = re.fullmatch(r'(?:januari - desember )?([0-9]{4})', period.casefold())
    if monthly and monthly[1] in months:
        year, month = int(monthly[2]), months.index(monthly[1]) + 1
    elif annual:
        year, month = int(annual[1]), 13
    else:
        # Unknown periods are incomparable: even their models keep source order.
        return (1,)
    return (0, year, month, _selection_model_key(model))


def _selection_model_key(model):
    if model.casefold() == 'normal':
        return (0,)
    amendment = re.fullmatch(r'(?:pembetulan (?:ke-)?|amendment )([0-9]+)', model.casefold())
    if amendment:
        # Decimal length/text avoids integer limits without altering source values.
        number = amendment[1].lstrip('0') or '0'
        return (1, len(number), number)
    return (2,)


def _selection_latest_period(tax, period, fallback_year):
    """Recognize source syntax only; never group by its shortened display label."""
    key = _selection_detail_key(period, 'Normal')
    annual = tax.casefold() == 'pph badan'
    if key[0] == 0 and key[1] and (key[2] == 13) == annual:
        return (key[1], 1, 12) if annual else (key[1], key[2], key[2])
    code = re.fullmatch(r'(0[1-9]|1[0-2])(0[1-9]|1[0-2])([0-9]{4})', period)
    if code and int(code[3]) and (
            (annual and (code[1], code[2]) == ('01', '12')) or (not annual and code[1] == code[2])):
        return (int(code[3]), int(code[1]), int(code[2]))
    if (not annual and re.fullmatch(r'0?[1-9]|1[0-2]', period)
            and re.fullmatch(r'[0-9]{4}', fallback_year) and int(fallback_year)):
        return (int(fallback_year), int(period), int(period))
    return None


def _selection_latest_iids(records, scope_year=''):
    """Rank recognized source periods, retaining every original value and ID."""
    groups, unresolved = {}, set()
    for ordinal, record in enumerate(records):
        iid, meta = f'record-{ordinal}', record['meta'] if 'meta' in record else {}
        tax, period, model = (meta.get(field, '') for field in ('Jenis Pajak', 'Masa Pajak', 'Model SPT'))
        year = meta.get('Tahun Pajak', '')
        if not all(isinstance(value, str) and value for value in (tax, period)):
            unresolved.add(iid)
            continue
        valid_year = ('Tahun Pajak' not in meta or (
            isinstance(year, str) and re.fullmatch(r'[0-9]{4}', year) and int(year)))
        period_key = _selection_latest_period(tax, period, year if valid_year and year else scope_year)
        if period_key is None:
            unresolved.add(iid)
            continue
        group = (tax.casefold(), *period_key)
        rank = _selection_model_key(model) if isinstance(model, str) else (2,)
        if not valid_year or (year and int(year) != period_key[0]):
            rank = (2,)
            if valid_year and year:
                # Either conflicting year must remain manual, including its aliases.
                groups.setdefault((tax.casefold(), int(year), *period_key[1:]), []).append((iid, rank))
        groups.setdefault(group, []).append((iid, rank))
    latest = set()
    for members in groups.values():
        if any(rank[0] == 2 for _, rank in members):
            unresolved.update(iid for iid, _ in members)
            continue
        highest = max(rank for _, rank in members)
        latest.update(iid for iid, rank in members if rank == highest)
    return latest, unresolved
