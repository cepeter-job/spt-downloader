import pytest

from spt_desktop.kkp_plan import KkpRefused, parse_input


CASE = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
        'case-pinned-components/aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')


def config(**overrides):
    return {
        'url': CASE, 'start': '2025-01', 'end': '2025-12',
        'taxes': ['rupiah', 'dolar', 'pph21', 'unifikasi', 'ppn'], **overrides,
    }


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


def test_upfront_unifikasi_choices_bind_all_eight_independent_objects(tmp_path):
    from spt_desktop.kkp_catalog import load_catalog

    objects = load_catalog(tmp_path)['unifikasi']['Kertas Kerja Pemotongan Pajak']
    assert len(objects) == 8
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


@pytest.mark.parametrize('kind', ['pph21', 'unifikasi', 'ppn'])
def test_upfront_masa_choices_accept_multiple_catalog_objects(kind):
    objects = ['Synthetic A', 'Synthetic B', 'Synthetic C', 'Synthetic D']
    job = parse_input(config(taxes=[kind], choices={kind: {'worksheet': 'Worksheet', 'tax_objects': objects}}))
    assert job.choices[0].tax_objects == tuple(objects)


@pytest.mark.parametrize('overrides', [
    {'taxes': ['ppn'], 'choices': {'unifikasi': {'worksheet': 'Worksheet', 'tax_objects': ['A']}}},
    {'taxes': ['rupiah'], 'choices': {'rupiah': {'worksheet': 'Worksheet', 'tax_objects': ['A', 'B']}}},
    {'taxes': ['ppn'], 'choices': {'ppn': {'worksheet': 'Worksheet', 'tax_objects': ['A', 'A']}}},
    {'taxes': ['unifikasi'], 'choices': {'unifikasi': {'worksheet': 'Worksheet', 'tax_objects': []}}},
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


def test_spans_follow_preview_period_order_with_month_offsets():
    job = parse_input(config(start='2025-03', end='2025-04', taxes=['rupiah', 'ppn']))
    assert job.spans() == [('rupiah', 2025 * 12 + 2, 2025 * 12 + 3),
                           ('ppn', 2025 * 12 + 2, 2025 * 12 + 2), ('ppn', 2025 * 12 + 3, 2025 * 12 + 3)]
    assert job.periods() == [('rupiah', 'Maret - April 2025'), ('ppn', 'Maret 2025'), ('ppn', 'April 2025')]


@pytest.mark.parametrize('indices', [[], [0, 0], [True], [-1], [61], 'all', None])
def test_delete_selection_refuses_invalid_indices(indices):
    from spt_desktop.kkp_plan import preview_digest, select_kkp_deletion

    packet = {'step': 'delete', 'rows': [{} for _ in range(61)]}
    with pytest.raises(KkpRefused, match='^consent$'):
        select_kkp_deletion(packet, {
            'delete_indices': indices, 'digest': preview_digest(packet), 'confirm': True})


def test_delete_selection_accepts_all_61_only_with_explicit_confirmation():
    from spt_desktop.kkp_plan import preview_digest, select_kkp_deletion

    packet = {'step': 'delete', 'rows': [{} for _ in range(61)]}
    reply = {'delete_indices': list(reversed(range(61))), 'digest': preview_digest(packet), 'confirm': True}
    assert select_kkp_deletion(packet, reply) == tuple(range(61))
    assert select_kkp_deletion(packet, {**reply, 'confirm': False}) == ()
    with pytest.raises(KkpRefused, match='^consent$'):
        select_kkp_deletion(packet, {**reply, 'digest': 'stale'})


@pytest.mark.parametrize('kind', ['pph21', 'unifikasi', 'ppn'])
def test_live_multi_selection_requires_unique_offered_objects(kind):
    from spt_desktop.kkp_plan import TAXES, select_tax_objects

    packet = {'tax': TAXES[kind], 'options': ['A', 'B', 'C']}
    assert select_tax_objects(packet, {'options': ['A', 'B', 'C']}) == ['A', 'B', 'C']
    for invalid in ([], ['A', 'A'], ['A', 'Foreign worksheet object']):
        with pytest.raises(KkpRefused, match='^selection$'):
            select_tax_objects(packet, {'options': invalid})


def test_full_cross_year_fiscal_range_keeps_badan_intact_and_masa_monthly():
    job = parse_input(config(start='2024-10', end='2025-09'))
    periods = job.periods()
    assert len(periods) == 38
    assert periods[:2] == [('rupiah', 'Oktober 2024 - September 2025'),
                           ('dolar', 'Oktober 2024 - September 2025')]
    for kind in ('pph21', 'unifikasi', 'ppn'):
        months = [caption for tax, caption in periods if tax == kind]
        assert len(months) == 12
        assert months[0] == 'Oktober 2024' and months[-1] == 'September 2025'
    with pytest.raises(KkpRefused, match='^period$'):
        parse_input(config(start='2024-10', end='2025-10'))
