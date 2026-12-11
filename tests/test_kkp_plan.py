from collections import Counter

import pytest

from spt_desktop.kkp_plan import (
    GridRow, KkpRefused, KkpRow, parse_input, preview_batch, verify_created,
)


CASE = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
        'case-pinned-components/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')


def config(**overrides):
    return {
        'url': CASE, 'start': '2025-01', 'end': '2025-12',
        'taxes': ['rupiah', 'dolar', 'pph21', 'unifikasi', 'ppn'], **overrides,
    }


def grid_row(row, identifier='', business='Pemeriksaan'):
    return GridRow(identifier, ('', business, *row.key))


def test_full_year_expands_to_two_annual_and_thirty_six_monthly_forms():
    job = parse_input(config())
    periods = job.periods()
    assert len(periods) == 38
    assert periods[:2] == [('rupiah', 'Januari - Desember 2025'),
                            ('dolar', 'Januari - Desember 2025')]
    assert periods[2:14] == [('pph21', f'{month} 2025') for month in (
        'Januari', 'Februari', 'Maret', 'April', 'Mei', 'Juni',
        'Juli', 'Agustus', 'September', 'Oktober', 'November', 'Desember')]


def test_cross_year_range_keeps_both_years_and_includes_end_month():
    job = parse_input(config(start='2025-11', end='2026-02', taxes=['rupiah', 'ppn']))
    assert job.periods() == [
        ('rupiah', 'November 2025 - Februari 2026'), ('ppn', 'November 2025'),
        ('ppn', 'Desember 2025'), ('ppn', 'Januari 2026'), ('ppn', 'Februari 2026'),
    ]


def test_upfront_unifikasi_choices_bind_all_three_independent_objects():
    objects = ['Pajak Penghasilan Pasal 23', 'Pajak Penghasilan Pasal 4 Ayat (2) Final',
               'Pajak Penghasilan Pasal 26']
    job = parse_input(config(taxes=['unifikasi'], choices={
        'unifikasi': {'worksheet': 'Kertas Kerja Pemotongan Pajak', 'tax_objects': objects},
    }))
    assert len(job.periods()) == 12
    assert job.choices[0].tax_kind == 'unifikasi'
    assert job.choices[0].tax_objects == tuple(objects)
    assert not job.catalog_refresh


def test_upfront_choices_can_cover_only_the_checked_taxes_with_a_catalog():
    job = parse_input(config(taxes=['ppn', 'rupiah'], choices={
        'rupiah': {'worksheet': 'Worksheet', 'tax_objects': ['Object']},
    }))
    assert job.taxes == ('rupiah', 'ppn')
    assert [choice.tax_kind for choice in job.choices] == ['rupiah']
    assert not job.catalog_refresh


@pytest.mark.parametrize('kind', ['pph21', 'ppn'])
def test_upfront_masa_choices_accept_multiple_catalog_objects(kind):
    objects = ['Synthetic A', 'Synthetic B', 'Synthetic C', 'Synthetic D']
    job = parse_input(config(taxes=[kind], choices={kind: {'worksheet': 'Worksheet', 'tax_objects': objects}}))
    assert job.choices[0].tax_objects == tuple(objects)


@pytest.mark.parametrize('overrides', [
    {'taxes': ['ppn'], 'choices': {'unifikasi': {'worksheet': 'Worksheet', 'tax_objects': ['A']}}},
    {'taxes': ['rupiah'], 'choices': {'rupiah': {'worksheet': 'Worksheet', 'tax_objects': ['A', 'B']}}},
    {'taxes': ['ppn'], 'choices': {'ppn': {'worksheet': 'Worksheet', 'tax_objects': ['A', 'A']}}},
    {'taxes': ['unifikasi'], 'choices': {'unifikasi': {'worksheet': 'Worksheet', 'tax_objects': ['A', 'B']}}},
    {'taxes': ['unifikasi'], 'choices': {'unifikasi': {'worksheet': 'Worksheet',
        'tax_objects': ['Pajak Penghasilan Pasal 23', 'Pajak Penghasilan Pasal 23']}}},
    {'taxes': ['ppn'], 'choices': {}},
    {'taxes': ['ppn'], 'choices': None},
    {'taxes': ['ppn'], 'catalog_refresh': False},
    {'taxes': ['ppn'], 'catalog_refresh': True, 'choices': {
        'ppn': {'worksheet': 'Worksheet', 'tax_objects': ['Object']}}},
])
def test_catalog_refresh_and_upfront_choices_cannot_widen_checked_tax_scope(overrides):
    with pytest.raises(KkpRefused):
        parse_input(config(**overrides))


def test_catalog_refresh_has_no_creation_selection():
    job = parse_input(config(taxes=['unifikasi'], catalog_refresh=True))
    assert job.catalog_refresh is True
    assert job.choices == ()


@pytest.mark.parametrize('overrides', [
    {'url': CASE + '?extra=1'}, {'url': CASE + '#extra'}, {'url': CASE + '?'},
    {'url': CASE.replace('https:', 'http:')}, {'url': CASE.replace('.go.id', '.go.id.example')},
    {'url': CASE.replace('https://', 'https://user@')}, {'url': ' ' + CASE},
    {'taxes': ['ppn', 'ppn']}, {'taxes': []}, {'taxes': ['other']},
    {'start': '2025-00'}, {'start': '2025-02', 'end': '2025-01'},
    {'start': '2024-12', 'end': '2025-12'},
])
def test_rejects_unreviewed_routes_and_period_inputs(overrides):
    with pytest.raises(KkpRefused):
        parse_input(config(**overrides))


def test_result_verification_requires_exactly_one_new_matching_row():
    target = KkpRow('SPT Masa PPN', 'Januari 2025', 'Worksheet', 'Object')
    new = grid_row(target, 'new')
    context = KkpRow('SPT Masa PPN', 'Februari 2025', 'Worksheet', 'Object')
    other = grid_row(context, 'existing')
    before = Counter({other: 1})
    verify_created(before, Counter({other: 1, new: 1}), target)
    for after in (before, Counter({new: 1}), Counter({other: 2, new: 1}),
                  Counter({other: 1, new: 2}),
                  Counter({grid_row(context, 'existing', 'Different business'): 1, new: 1})):
        with pytest.raises(KkpRefused):
            verify_created(before, after, target)


def test_existing_exact_match_is_excluded_and_duplicate_is_refused():
    first = KkpRow('SPT Masa PPN', 'Januari 2025', 'Worksheet', 'Object')
    second = KkpRow('SPT Masa PPN', 'Februari 2025', 'Worksheet', 'Object')
    assert [entry['exists'] for entry in preview_batch(
        [first, second], Counter({grid_row(first): 1}))] == [True, False]
    with pytest.raises(KkpRefused):
        preview_batch([first, second], Counter({grid_row(first): 2}))


def test_reviewed_period_spelling_does_not_allow_duplicate_creation():
    target = KkpRow('SPT Masa PPN', 'Mei 2025', 'Worksheet', 'Object')
    alternate = KkpRow('SPT Masa PPN', '2025 Mai', 'Worksheet', 'Object')
    assert preview_batch([target], Counter({grid_row(alternate): 1}))[0]['exists']


@pytest.mark.parametrize('mode, reads, differences, reason', [
    ('recovered', 2, [('verification_retry', 0, 1, 0, 0, '')], 'before_dispatch'),
    ('short', 2, [('verification_retry', 0, 1, 0, 0, ''),
                  ('verification', 0, 1, 0, 0, '')], 'inventory_changed'),
    ('identifier', 1, [('verification', 1, 0, 0, 1, '')], 'inventory_changed'),
    ('changed', 1, [('verification', 1, 1, 1, 0, 'tax_object')], 'inventory_changed'),
    ('added', 1, [('verification', 2, 0, 1, 0, '')], 'inventory_changed'),
])
def test_first_kkp_verification_rereads_only_a_shorter_subset(
        mode, reads, differences, reason, monkeypatch):
    from spt_desktop import kkp_plan

    existing = KkpRow('SPT Masa PPN', 'Januari 2025', 'Worksheet', 'Object')
    missing = KkpRow('SPT Masa PPN', 'Februari 2025', 'Worksheet', 'Object')
    baseline = Counter({grid_row(existing, 'synthetic-primary'): 1})
    changed = KkpRow(existing.tax, existing.period, existing.worksheet, 'Different object')
    first = {
        'recovered': Counter(),
        'short': Counter(),
        'identifier': Counter({grid_row(existing, 'synthetic-verifier'): 1}),
        'changed': Counter({grid_row(changed, 'synthetic-primary'): 1}),
        'added': baseline + Counter({grid_row(missing): 1}),
    }[mode]
    observed = []
    log = []

    def snapshot():
        observed.append('read')
        return baseline if mode == 'recovered' and len(observed) == 2 else first

    def record(event, **fields):
        assert event == 'kkp.inventory_difference'
        assert fields['kkp_expected_rows'] == 1
        log.append(tuple(fields[name] for name in (
            'kkp_inventory_stage', 'kkp_observed_rows', 'kkp_missing_rows',
            'kkp_extra_rows', 'kkp_identifier_only_rows', 'kkp_different_columns')))

    def before_dispatch(row, expected):
        assert mode == 'recovered'
        assert row == missing and expected == baseline
        raise KkpRefused('before_dispatch')

    monkeypatch.setattr(kkp_plan.diagnostics, 'record', record)
    with pytest.raises(KkpRefused, match=reason):
        kkp_plan.execute_batch([missing], baseline, True, snapshot, before_dispatch,
                               lambda: None, lambda _: pytest.fail('verified a write'))
    assert len(observed) == reads
    assert log == differences


def test_stop_after_inventory_read_prevents_the_next_write():
    from spt_desktop.kkp_plan import execute_batch

    stopped = False
    writes = []

    def snapshot():
        nonlocal stopped
        stopped = True
        return Counter()

    def check_cancel():
        if stopped:
            raise KkpRefused('stopped')

    def create(row, baseline):
        writes.append(row)
        return baseline + Counter({grid_row(row): 1})

    row = KkpRow('SPT Masa PPN', 'Januari 2025', 'Worksheet', 'Object')
    with pytest.raises(KkpRefused, match='stopped'):
        execute_batch([row], Counter(), True, snapshot, create, check_cancel, lambda _n: None)
    assert writes == []


def test_batch_stops_after_first_unconfirmed_write_and_does_not_retry():
    from spt_desktop.kkp_plan import execute_batch

    rows = [KkpRow('SPT Masa PPN', f'{month} 2025', 'Worksheet', 'Object')
            for month in ('Januari', 'Februari')]
    clicks = []
    verified = []

    def create(row, _baseline):
        clicks.append(row)
        return Counter()

    with pytest.raises(KkpRefused, match='consent'):
        execute_batch(rows, Counter(), False, Counter, create, lambda: None, verified.append)
    assert clicks == []

    with pytest.raises(KkpRefused, match='result'):
        execute_batch(rows, Counter(), True, Counter, create, lambda: None, verified.append)
    assert clicks == rows[:1]
    assert verified == []
