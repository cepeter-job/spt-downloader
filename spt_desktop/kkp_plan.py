"""Validate the private KKP batch and reconcile the visible result inventory."""
from collections import Counter
from dataclasses import dataclass
from hashlib import sha256
import json
import re

from . import diagnostics

ORIGIN = 'https://coretax.intranet.pajak.go.id'
GUID = r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}'
CASE_PATH = '/case-management/id-ID/case-pinned-components/'
WORKING_PAPER_PATH = '/case-components-working-paper/id-ID/working-paper/closing-conference/'
MONTHS = ('Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni', 'Juli',
          'Agustus', 'September', 'Oktober', 'November', 'Desember')
TAXES = {
    'rupiah': 'SPT PPh Badan Rupiah',
    'dolar': 'SPT Pajak Penghasilan Badan Dolar',
    'pph21': 'SPT Masa PPh Pasal 21/26',
    'unifikasi': 'SPT Masa PPh Unifikasi',
    'ppn': 'SPT Masa PPN',
}
ANNUAL = frozenset({'rupiah', 'dolar'})
MULTI_OBJECT_TAXES = frozenset({'pph21', 'unifikasi', 'ppn'})
UNIFIKASI_MULTI_OBJECTS = frozenset({
    'Pajak Penghasilan Pasal 23',
    'Pajak Penghasilan Pasal 4 Ayat (2) Final',
    'Pajak Penghasilan Pasal 26',
})
OWNER = 'Audit'
BUSINESS_PROCESS = 'Pemeriksaan'
MAX_GRID_ROWS = 500
MAX_CATALOG_OPTIONS = 100
_MONTH = '(' + '|'.join((*MONTHS, 'Mai')) + ')'


class KkpRefused(ValueError):
    """An input or Coretax observation cannot safely authorize the next write."""

    def __init__(self, reason, *, inventory_stage=None):
        super().__init__(reason)
        self.reason = reason
        self.inventory_stage = inventory_stage


@dataclass(frozen=True)
class KkpChoice:
    tax_kind: str
    worksheet: str
    tax_objects: tuple[str, ...]


@dataclass(frozen=True)
class KkpInput:
    url: str
    start: int
    end: int
    taxes: tuple[str, ...]
    choices: tuple[KkpChoice, ...] = ()
    catalog_refresh: bool = False

    def spans(self):
        """Return (tax kind, first month, last month) in preview order."""
        return [(kind, *((self.start, self.end) if kind in ANNUAL else (month, month)))
                for kind in self.taxes
                for month in (range(self.start, self.end + 1) if kind not in ANNUAL else (self.start,))]

    def periods(self):
        return [(kind, _period(first, last)) for kind, first, last in self.spans()]


def _period(first, last):
    first_year, first_month = divmod(first, 12)
    last_year, last_month = divmod(last, 12)
    start = MONTHS[first_month]
    if first == last:
        return f'{start} {first_year}'
    if first_year != last_year:
        start = f'{start} {first_year}'
    return f'{start} - {MONTHS[last_month]} {last_year}'


def _month(value):
    if not isinstance(value, str) or not re.fullmatch(r'(?:19[0-9]{2}|20[0-9]{2}|2100)-(?:0[1-9]|1[0-2])', value):
        raise KkpRefused('period')
    return int(value[:4]) * 12 + int(value[5:]) - 1


def valid_catalog_label(value):
    return isinstance(value, str) and 0 < len(value) <= 350 and value.strip() == value and value.isprintable()


def valid_tax_objects(kind, objects):
    if (not isinstance(objects, list) or not 1 <= len(objects) <= MAX_CATALOG_OPTIONS
            or not all(valid_catalog_label(obj) for obj in objects) or len(set(objects)) != len(objects)):
        return False
    return (len(objects) == 1 or (kind in MULTI_OBJECT_TAXES
            and (kind != 'unifikasi' or UNIFIKASI_MULTI_OBJECTS.issuperset(objects))))


def select_tax_objects(request, reply):
    kind = next((kind for kind in MULTI_OBJECT_TAXES if TAXES[kind] == request.get('tax')), None)
    objects = reply.get('options')
    offered = request.get('options')
    if (kind is None or set(reply) != {'options'} or not valid_tax_objects(kind, objects)
            or not isinstance(offered, list) or not all(valid_catalog_label(obj) for obj in offered)
            or not set(objects).issubset(offered)):
        raise KkpRefused('selection')
    return objects


def _choices(raw, taxes):
    if not isinstance(raw, dict) or not raw or not set(raw).issubset(taxes):
        raise KkpRefused('choices')
    result = []
    for kind in taxes:
        if kind not in raw:
            continue
        choice = raw[kind]
        if not isinstance(choice, dict) or set(choice) != {'worksheet', 'tax_objects'}:
            raise KkpRefused('choices')
        worksheet, objects = choice['worksheet'], choice['tax_objects']
        if not valid_catalog_label(worksheet) or not valid_tax_objects(kind, objects):
            raise KkpRefused('choices')
        result.append(KkpChoice(kind, worksheet, tuple(objects)))
    return tuple(result)


def parse_input(payload):
    scope = {'url', 'start', 'end', 'taxes'}
    if (not isinstance(payload, dict)
            or set(payload) not in (scope, scope | {'choices'}, scope | {'catalog_refresh'})):
        raise KkpRefused('input')
    url = payload['url']
    if not isinstance(url, str) or not re.fullmatch(re.escape(ORIGIN + CASE_PATH) + GUID, url):
        raise KkpRefused('route')
    start, end = _month(payload['start']), _month(payload['end'])
    if not 0 <= end - start < 12:
        raise KkpRefused('period')
    taxes = payload['taxes']
    if (not isinstance(taxes, list) or not taxes or not all(isinstance(k, str) and k in TAXES for k in taxes)
            or len(taxes) != len(set(taxes))):
        raise KkpRefused('taxes')
    ordered = tuple(kind for kind in TAXES if kind in taxes)
    if 'catalog_refresh' in payload and payload['catalog_refresh'] is not True:
        raise KkpRefused('input')
    choices = _choices(payload['choices'], ordered) if 'choices' in payload else ()
    return KkpInput(url, start, end, ordered, choices, catalog_refresh='catalog_refresh' in payload)


@dataclass(frozen=True)
class KkpRow:
    tax: str
    period: str
    worksheet: str
    tax_object: str

    @property
    def key(self):
        return OWNER, self.tax, self.period, self.worksheet, self.tax_object


@dataclass(frozen=True)
class GridRow:
    """Complete observed grid row, including the business and action columns."""

    identifier: str
    cells: tuple[str, ...]


def _period_identity(caption):
    cross_year = re.fullmatch(rf'{_MONTH} ([0-9]{{4}}) - {_MONTH} ([0-9]{{4}})', caption)
    if cross_year:
        first, start_year, last, end_year = cross_year.groups()
    else:
        trailing = re.fullmatch(rf'{_MONTH}(?: - {_MONTH})? ([0-9]{{4}})', caption)
        leading = re.fullmatch(rf'([0-9]{{4}}) {_MONTH}(?: - {_MONTH})?', caption)
        if trailing:
            first, last, start_year = trailing.groups()
        elif leading:
            start_year, first, last = leading.groups()
        else:
            raise KkpRefused('grid_period')
        last = last or first
        end_year = start_year
    return (first if first != 'Mai' else 'Mei', start_year,
            last if last != 'Mai' else 'Mei', end_year)


def _matches(observed, target):
    _, process, owner, tax, caption, worksheet, tax_object = observed.cells
    if (owner, tax, worksheet, tax_object) != (
            OWNER, target.tax, ' '.join(target.worksheet.split()), ' '.join(target.tax_object.split())):
        return False
    if _period_identity(caption) != _period_identity(target.period):
        return False
    if process != BUSINESS_PROCESS:
        raise KkpRefused('grid_process')
    return True


def _match_count(snapshot, row):
    return sum(count for observed, count in snapshot.items() if _matches(observed, row))


def preview_digest(packet):
    canonical = json.dumps(packet, ensure_ascii=True, sort_keys=True, separators=(',', ':'))
    return sha256(canonical.encode('ascii')).hexdigest()


def preview_batch(rows, existing):
    counts = [_match_count(existing, row) for row in rows]
    if len({row.key for row in rows}) != len(rows) or any(count > 1 for count in counts):
        raise KkpRefused('duplicate')
    if sum(existing.values()) + counts.count(0) > MAX_GRID_ROWS:
        raise KkpRefused('grid_limit')
    return [{'tax': row.tax, 'period': row.period, 'worksheet': row.worksheet,
             'tax_object': row.tax_object, 'exists': count == 1}
            for row, count in zip(rows, counts, strict=True)]


def verify_created(before, after, row):
    added = after - before
    if (_match_count(before, row) or before - after or sum(added.values()) != 1
            or _match_count(added, row) != 1):
        raise KkpRefused('result')


def record_inventory_difference(expected, observed, stage):
    # Pair exact visible rows first. Only report counts of changes and fixed
    # column names. Neither the DOM row identifiers nor the cells leave memory.
    removed = expected - observed
    added = observed - expected
    before_cells = Counter(row.cells for row in removed.elements())
    after_cells = Counter(row.cells for row in added.elements())
    missing = before_cells - after_cells
    extra = after_cells - before_cells
    changed_columns = []
    if missing and extra and all(len(cells) == len(diagnostics.KKP_GRID_COLUMNS)
                                 for cells in (*missing, *extra)):
        for index, name in enumerate(diagnostics.KKP_GRID_COLUMNS):
            if (Counter(cells[index] for cells in missing.elements())
                    != Counter(cells[index] for cells in extra.elements())):
                changed_columns.append(name)
    diagnostics.record('kkp.inventory_difference', level='WARNING', operation='kkp',
                       kkp_inventory_stage=stage, kkp_expected_rows=expected.total(),
                       kkp_observed_rows=observed.total(), kkp_missing_rows=missing.total(),
                       kkp_extra_rows=extra.total(), kkp_identifier_only_rows=(before_cells & after_cells).total(),
                       kkp_different_columns=','.join(changed_columns))


def require_inventory(expected, observed, stage, *, reason='inventory_changed'):
    if observed != expected:
        record_inventory_difference(expected, observed, stage)
        raise KkpRefused(reason, inventory_stage=stage)


def execute_batch(rows, baseline, confirmed, snapshot, create, check_cancel, on_verified):
    """Carry the exact reviewed inventory through one attempt per new row."""
    if confirmed is not True:
        raise KkpRefused('consent')
    for index, row in enumerate(rows, 1):
        with diagnostics.detail_context(ordinal=index):
            check_cancel()
            with diagnostics.measure('kkp_pre_row_inventory', operation='kkp'):
                observed = snapshot()
                if index == 1 and observed < baseline:
                    # A new tab can initially show a strict subset while loading.
                    record_inventory_difference(baseline, observed, 'verification_retry')
                    check_cancel()
                    observed = snapshot()
                require_inventory(baseline, observed, 'verification')
            if not _match_count(baseline, row):
                check_cancel()
                observed = create(row, baseline)
                verify_created(baseline, observed, row)
                baseline = observed
            on_verified(index)
