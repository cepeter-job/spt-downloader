"""Pinned L3 pure source/auxiliary-footer contracts; runners only."""
from copy import deepcopy
import json

import pytest
from openpyxl import load_workbook

import coretax
import coretax_corporate_projection_l3 as l3_slice
from coretax_json import (CORPORATE_L3_GRID_URL, _UnsupportedMetadata,
                         _corporate_json, _corporate_request_key)
from support_templates import section, source_run


HEADERS = [['NO.', 'PEMOTONG PAJAK / NAMA', 'PEMOTONG PAJAK / NEGARA',
    'TANGGAL TRANSAKSI/PEMBAYARAN PPh', 'JENIS PENGHASILAN', 'PENGHASILAN NETO (RUPIAH)',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / NILAI (Rp)',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / MATA UANG',
    'PPh YANG DIBAYAR/DIPOTONG/TERUTANG DI LUAR NEGERI / NILAI DALAM MATA UANG ASING',
    'JUMLAH KREDIT PAJAK YANG DAPAT DIPERHITUNGKAN (Rp)'],
    ['NO.', 'NAMA PEMOTONG/PEMUNGUT', 'NPWPW PEMOTONG/PEMUNGUT', 'Jenis Pajak',
     'DASAR PENGENAAN PAJAK (Rupiah)', 'PPH YANG DIPOTONG/DIPUNGUT (Rupiah)',
     'BUKTI POTONG/SSP/SSPCP - NOMOR', 'BUKTI POTONG/SSP/SSPCP - TANGGAL']]
SPANS = [[[1, 4, 1, 1, 2, 1]], [[4, 1, 1, 2]] * 3]
LABELS = {'COUNTRY_CODE': {'ZZ': 'SYNTHETIC COUNTRY'},
          'CURRENCY': {'XXX': 'SYNTHETIC CURRENCY'},
          'FOREIGN_INCOME_TYPE_CIT': {'SYNTHETIC-INCOME': 'SYNTHETIC INCOME'},
          'TAX_TYPE_BY_OTHER_PARTIES': {'SYNTHETIC-TAX': 'SYNTHETIC TAX',
                                         'ARTICLE23': 'PPh Pasal 23', 'ARTICLE22': 'PPh Pasal 22'}}
ROOT = 'ListIncomeTaxWithheldByOtherParties'


def inputs():
    overseas = {'Name': 'SYNTHETIC OVERSEAS', 'CountryCode': 'ZZ',
        'DateOfTransaction': '2025-12-01T23:30:00.000Z', 'IncomeCode': 'SYNTHETIC-INCOME',
        'NetIncome': 3, 'PayableRupiah': 2, 'PayableCurrency': 'XXX',
        'AmountForeignCurrency': 12, 'CreditCalculated': 1}
    form = {'IncomeOverseas': [deepcopy(overseas), deepcopy(overseas)],
        'OverseasTotalNetIncome': 6, 'OverseasTotalTaxPayable': 4, 'OverseasTotalTaxCredit': 2,
        'OverseasRefundPreviousYear': 1, 'OverseasTotalCalculatedCurrentYear': 888,
        # The captured successful footer legitimately overwrites these controls.
        'OtherPartiesTotalTaxBase': 999, 'OtherPartiesIncomeTaxWithheld': 999,
        'OtherPartiesIncomeTaxWithheldUsd': 999, 'OtherPartiesOverseasIncomeTax': 777,
        'OtherPartiesTotalCredit': 999, 'OtherPartiesTotalCreditUsd': 999}
    row = {'RecordId': 'SYNTHETIC-ROW', 'Name': 'SYNTHETIC DOMESTIC',
        'TIN': '0000000000000002', 'TaxType': 'SYNTHETIC-TAX', 'TaxBase': 5, 'IncomeTax': 3,
        'WithholdingSlipsNumber': '000001', 'WithholdingSlipsDate': '2025-12-01'}
    pages = [{'offset': 0, 'rows': 10, 'total': 12, 'data': [deepcopy(row) for _ in range(10)]},
             {'offset': 10, 'rows': 10, 'total': 12, 'data': [deepcopy(row) for _ in range(2)]}]
    return form, pages, {'TaxBase': 50, 'IncomeTax': 40, 'IncomeTaxUsd': 0}


def project(form, pages, footer, *, footer_wire=None, **overrides):
    function = getattr(l3_slice, 'project_l3', None)
    assert callable(function), 'L3 pure source projector is not implemented'
    options = {'headers': deepcopy(HEADERS), 'footer_spans': deepcopy(SPANS),
               'tax_type': 'ICT_RCIT', 'locale': 'id-ID', 'timezone_name': 'Asia/Jakarta',
               'labels': deepcopy(LABELS)}
    options.update(overrides)
    captured = _corporate_json(json.dumps(form))
    observed_pages = [{**p, 'data': _corporate_json(json.dumps(p['data']))} for p in pages]
    captured_footer = _corporate_json(json.dumps(footer) if footer_wire is None else footer_wire)
    before = deepcopy((captured, observed_pages, captured_footer, options))
    try:
        return function(captured, pages=observed_pages, footer_payload=captured_footer, **options)
    finally:
        assert (captured, observed_pages, captured_footer, options) == before


def test_absent_overseas_refund_projects_as_zero_not_refusal():
    # No previous-year overseas refund -> OverseasRefundPreviousYear key is
    # omitted; it reads as 0 (empty control), not a closed-shape drift.
    form, pages, footer = inputs()
    del form['OverseasRefundPreviousYear']
    result = project(form, pages, footer)
    a, b = result['tables']
    assert [a['body_row_count'], b['body_row_count']] == [2, 12]


def test_usd_scalars_and_footer_allow_two_decimal_foreign_currency():
    # The *Usd controls are foreign-currency amounts with a 2-decimal fraction;
    # the whole-rupiah controls stay integer. Beyond 2 decimals still refuses.
    form, pages, footer = inputs()
    form['OtherPartiesIncomeTaxWithheldUsd'] = 10736.42
    form['OtherPartiesTotalCreditUsd'] = 10736.42
    footer['IncomeTaxUsd'] = 10736.42
    result = project(form, pages, footer)
    a, b = result['tables']
    assert [a['body_row_count'], b['body_row_count']] == [2, 12]


def test_l3b_extended_rows_admit_grid_source_metadata_and_exact_footer_usd_lexeme():
    # The pinned L3-B grid emits grid-sourced rows: IsManually false, a known
    # TableSource, and a bounded nonzero USD lexeme (43 fractional / 28 with >2
    # decimals in the live capture). The footer USD total keeps the portal's
    # exact high-precision lexeme, not a 2-decimal round.
    form, pages, footer = inputs()
    for page in pages:
        for row in page['data']:
            row.update({'IncomeTaxUsd': 16.50003087, 'IsManually': False,
                        'TableSource': 'EBUPOTBPU_GRID', 'Index': 0, 'Action': None})
    footer['IncomeTaxUsd'] = 10736.41742465
    result = project(form, pages, footer)
    a, b = result['tables']
    assert [a['body_row_count'], b['body_row_count']] == [2, 12]
    usd = [p for p in result['provenance']
           if p.get('path') == ['IncomeTaxUsd'] and p.get('source') == 'footer']
    assert usd and usd[0]['value'] == '10736.41742465'


def test_l3b_sixty_row_paged_shape_with_grid_source_metadata():
    # The live L3-B grid is 60 distinct grid-sourced rows across six pages of
    # ten (IsManually false, a known TableSource, a fractional USD lexeme).
    # Verify per-page provenance (last page / last row) and the exact USD
    # footer lexeme — the shape that actually regressed when the guard was
    # narrowed to manual/zero/null rows.
    form, pages, footer = inputs()
    base = pages[0]['data'][0]
    rows = []
    for n in range(60):
        row = deepcopy(base)
        row.update({'RecordId': 'ROW-%02d' % n,
                    'IncomeTaxUsd': 16.5 + n / 10000, 'IsManually': False,
                    'TableSource': ('EBUPOTBPU_GRID', 'TAXPAYER_ACCOUNTING')[n % 2],
                    # Both live TaxType representations in one table: the
                    # catalog code and the bare label without the "PPh "
                    # prefix (source-bound to ARTICLE23).
                    'TaxType': 'Pasal 23' if n % 3 == 0 else 'SYNTHETIC-TAX',
                    'Index': 0, 'Action': None})
        rows.append(row)
    pages = [{'offset': i, 'rows': 10, 'total': 60, 'data': rows[i:i + 10]}
             for i in range(0, 60, 10)]
    footer['IncomeTaxUsd'] = 10736.41742465
    result = project(form, pages, footer)
    a, b = result['tables']
    assert a['body_row_count'] == 2
    assert b['body_row_count'] == 60
    # Distinct row keys are preserved into the per-page grid provenance.
    row_ids = {e['value'] for e in result['provenance']
               if e.get('source') == 'grid' and e.get('path', [])[-1:] == ['RecordId']}
    assert row_ids == {'ROW-%02d' % n for n in range(60)}
    # The last page (index 5) carries the last row (ROW-59).
    assert any(e.get('source') == 'grid' and e.get('page_index') == 5
               and e.get('path') == ['Data', 9, 'RecordId'] and e.get('value') == 'ROW-59'
               for e in result['provenance'])
    # Both admitted grid sources survive into per-row metadata provenance.
    sources = {e['value'] for e in result['provenance']
               if e.get('destination', {}).get('metadata') == 'TableSource'}
    assert sources == {'EBUPOTBPU_GRID', 'TAXPAYER_ACCOUNTING'}
    # The footer USD total keeps the exact 8-decimal lexeme, not a rounded form.
    usd = [p for p in result['provenance']
           if p.get('path') == ['IncomeTaxUsd'] and p.get('source') == 'footer']
    assert usd and usd[0]['value'] == '10736.41742465'
    # Both TaxType representations project: the bare label binds through the
    # source-bound mapping to ARTICLE23's catalog label; the code as-is.
    # Body rows only: the footer rows (JUMLAH / KREDIT) carry no label.
    assert {row[3] for row in b['rows'][:b['body_row_count']]} == {
        'PPh Pasal 23', 'SYNTHETIC TAX'}


def test_l3b_extended_row_rejects_unproved_source_and_unsafe_usd():
    # Fail-closed: an unknown TableSource or a non-boolean IsManually refuses.
    for bad in ({'TableSource': 'UNKNOWN_GRID'}, {'IsManually': 'true'}):
        form, pages, footer = inputs()
        for page in pages:
            for row in page['data']:
                row.update({'IncomeTaxUsd': 16.5, 'IsManually': False,
                            'TableSource': 'EBUPOTBPU_GRID', 'Index': 0, 'Action': None, **bad})
        with pytest.raises(_UnsupportedMetadata):
            project(form, pages, footer)


def test_l3b_tax_type_binds_both_code_and_source_bound_bare_label_representations():
    # Regression: the live L3-B grid emits TaxType in two representations in
    # one table — the catalog code and the bare label without the "PPh "
    # prefix ("Pasal 23"). The source-bound mapping resolves the bare label
    # to ARTICLE23, which must still bind through the observed catalog; both
    # representations project side by side.
    form, pages, footer = inputs()
    pages[0]['data'][0]['TaxType'] = 'Pasal 23'
    result = project(form, pages, footer)
    _, b = result['tables']
    assert b['rows'][0][3] == 'PPh Pasal 23'
    assert b['rows'][1][3] == 'SYNTHETIC TAX'


def test_l3b_pasal22_projection_and_native_seed_parity():
    from coretax_l3b_native import native_l3b_first_page_matches

    form, pages, footer = inputs()
    rows = pages[0]['data'][:3]
    for row, token in zip(rows, ('ARTICLE22', 'Pasal 22', 'Pasal 23'), strict=True):
        row['TaxType'] = token
    result = project(form, pages, footer)
    display = result['tables'][1]['rows'][:3]
    assert [row[3] for row in display] == ['PPh Pasal 22', 'PPh Pasal 22', 'PPh Pasal 23']
    captured = deepcopy(display)
    captured[1][3], captured[2][3] = 'Pasal 22', 'Pasal 23'
    labels = LABELS['TAX_TYPE_BY_OTHER_PARTIES']
    assert native_l3b_first_page_matches(display, rows, captured, labels)
    assert display[1][3] == 'PPh Pasal 22'
    # The alias cannot replace a different source representation or any other cell.
    captured[0][3] = 'Pasal 22'
    assert not native_l3b_first_page_matches(display, rows, captured, labels)
    captured[0][3] = 'PPh Pasal 22'
    captured[1][4] = '0' if display[1][4] != '0' else '1'
    assert not native_l3b_first_page_matches(display, rows, captured, labels)
    missing = deepcopy(LABELS)
    del missing['TAX_TYPE_BY_OTHER_PARTIES']['ARTICLE22']
    with pytest.raises(_UnsupportedMetadata, match='missing_corporate_l3_reference_label'):
        project(form, pages, footer, labels=missing)


def test_l3b_bare_label_refuses_without_mapping_or_catalog_entry():
    form, pages, footer = inputs()
    pages[0]['data'][0]['TaxType'] = 'Pasal 99'
    with pytest.raises(_UnsupportedMetadata):
        project(form, pages, footer)
    # The mapping resolves 'Pasal 23' to ARTICLE23; without that catalog
    # entry the resolved code stays unbound — nothing is fabricated.
    form, pages, footer = inputs()
    pages[0]['data'][0]['TaxType'] = 'Pasal 23'
    labels = deepcopy(LABELS)
    del labels['TAX_TYPE_BY_OTHER_PARTIES']['ARTICLE23']
    with pytest.raises(_UnsupportedMetadata):
        project(form, pages, footer, labels=labels)


def test_l3_uses_actual_current_offline_and_paged_fields_and_authoritative_footer():
    form, pages, footer = inputs()
    before = deepcopy((form, pages, footer))
    result = project(form, pages, footer)
    assert (form, pages, footer) == before
    a, b = result['tables']
    assert [a['body_row_count'], b['body_row_count']] == [2, 12]
    assert a['rows'][0] == ['1', 'SYNTHETIC OVERSEAS', 'SYNTHETIC COUNTRY', '02-12-2025',
        'SYNTHETIC INCOME', '3', '2', 'SYNTHETIC CURRENCY', '12,00', '1']
    assert a['rows'][1] == ['2', *a['rows'][0][1:]]
    assert a['footer'] == [['', 'JUMLAH', '6', '4', '', '2']]
    assert a['footer_spans'] == SPANS[0]
    assert b['rows'][0] == ['1', 'SYNTHETIC DOMESTIC', '0000000000000002',
        'SYNTHETIC TAX', '5', '3', '000001', '01-12-2025']
    # NO. must run continuously across pages (1..12), matching the DOM grid;
    # a per-page restart would renumber the second page back to 1.
    assert [r[0] for r in b['rows'][:12]] == [str(i) for i in range(1, 13)]
    assert b['footer'] == [['JUMLAH', '50', '40', ''],
        ['KREDIT PAJAK LUAR NEGERI', '', '1', ''], ['JUMLAH KREDIT PAJAK', '', '41', '']]
    assert b['footer_spans'] == SPANS[1]
    assert all(t['complete'] and t['source_total'] == t['body_row_count'] for t in (a, b))
    assert {(f['field'], f['label'], f['value']) for f in result['fields']} == {
        ('OverseasRefundPreviousYear',
         'PENGEMBALIAN/PENGURANGAN PAJAK PENGHASILAN LUAR NEGERI (PASAL 24) YANG TELAH DIKREDITKAN UNTUK TAHUN SEBELUMNYA', '1'),
        ('OverseasTotalCalculatedCurrentYear',
         'JUMLAH PAJAK PENGHASILAN YANG DIBAYAR DI LUAR NEGERI YANG DAPAT DIPERHITUNGKAN DALAM TAHUN BERJALAN', '888')}
    evidence = result['provenance']
    assert any(e['source'] == 'current' and e['path'] == [ROOT, 'IncomeOverseas', 1, 'Name']
               and e['value'] == 'SYNTHETIC OVERSEAS' for e in evidence)
    assert any(e['source'] == 'grid' and e['page_index'] == 1
               and e['path'] == ['Data', 0, 'WithholdingSlipsNumber'] and e['value'] == '000001'
               for e in evidence)
    assert any(e['source'] == 'footer' and e['path'] == ['IncomeTax']
               and e['type'] == 'number' and e['value'] == '40'
               for e in evidence)
    # Final credits derive from the model's actual operands, not saved888/777/999.
    assert any(e['source'] == 'current' and e['path'] == [ROOT, 'OverseasRefundPreviousYear']
               and e['type'] == 'number' and e['value'] == '1' for e in evidence)
    for field in ('OverseasTotalCalculatedCurrentYear', 'OtherPartiesOverseasIncomeTax',
                  'OtherPartiesTotalTaxBase', 'OtherPartiesIncomeTaxWithheld',
                  'OtherPartiesIncomeTaxWithheldUsd', 'OtherPartiesTotalCredit', 'OtherPartiesTotalCreditUsd'):
        assert any(e['source'] == 'current' and e['path'] == [ROOT, field]
                   and e['type'] == 'number' and e['value'] == str(form[field]) for e in evidence)


@pytest.mark.parametrize('lexeme', ['40.0', '4e1'])
def test_l3_preserves_exact_footer_numeric_lexemes_while_rendering_the_same_value(lexeme):
    form, pages, footer = inputs()
    result = project(form, pages, footer,
        footer_wire='{"TaxBase":50,"IncomeTax":' + lexeme + ',"IncomeTaxUsd":0}')
    assert result['tables'][1]['footer'][0] == ['JUMLAH', '50', '40', '']
    assert any(e['source'] == 'footer' and e['path'] == ['IncomeTax']
               and e['type'] == 'number' and e['value'] == lexeme for e in result['provenance'])


@pytest.mark.parametrize('case', ['a-empty', 'b-null', 'b-empty'])
def test_l3_keeps_distinct_offline_and_active_grid_empty_date_consumers(case):
    form, pages, footer = inputs()
    if case == 'a-empty':
        form['IncomeOverseas'][0]['DateOfTransaction'] = ''
        assert project(form, pages, footer)['tables'][0]['rows'][0][3] == ''
    elif case == 'b-null':
        pages[0]['data'][0]['WithholdingSlipsDate'] = None
        assert project(form, pages, footer)['tables'][1]['rows'][0][7] == ''
    else:
        pages[0]['data'][0]['WithholdingSlipsDate'] = ''
        with pytest.raises(_UnsupportedMetadata):
            project(form, pages, footer)


@pytest.mark.parametrize('empty', [None, []])
def test_l3_explicit_empty_bodies_need_complete_zero_page_and_reported_totals(empty):
    form, _, _ = inputs()
    form.update(IncomeOverseas=empty, OverseasTotalNetIncome=0, OverseasTotalTaxPayable=0,
                OverseasTotalTaxCredit=0, OverseasRefundPreviousYear=None)
    result = project(form, [{'offset': 0, 'rows': 10, 'total': 0, 'data': []}],
                     {'TaxBase': 0, 'IncomeTax': 0, 'IncomeTaxUsd': 0})
    assert [t['body_row_count'] for t in result['tables']] == [0, 0]
    assert result['tables'][0]['footer'] == [['', 'JUMLAH', '0', '0', '', '0']]
    assert result['tables'][1]['footer'][-1] == ['JUMLAH KREDIT PAJAK', '', '0', '']


@pytest.mark.parametrize('defect', ['tax-type', 'locale', 'timezone', 'header', 'span',
    'missing-root-field', 'missing-overseas', 'string-money', 'bool-money', 'fraction-money',
    'unsafe-money', 'unsafe-intermediate', 'reported-mismatch', 'unsafe-refund',
    'missing-footer', 'footer-string', 'footer-bool', 'unsafe-credit', 'missing-page',
    'gap', 'changed-total', 'unsafe-offset', 'missing-actual-income-tax', 'singular-slip',
    'missing-label', 'numeric-code', 'invalid-date', 'year0001'])
def test_unproved_l3_source_arithmetic_pages_or_metadata_remains_unsupported(defect):
    form, pages, footer = inputs()
    overrides = {}
    if defect in ('tax-type', 'locale'):
        overrides[defect.replace('-', '_')] = 'SYNTHETIC-UNPROVED'
    elif defect == 'timezone':
        overrides['timezone_name'] = 'UTC'
    elif defect == 'header':
        overrides['headers'] = deepcopy(HEADERS)
        overrides['headers'][1][5] = 'SYNTHETIC UNUSED ALIAS'
    elif defect == 'span':
        overrides['footer_spans'] = [[[4, 1, 1, 2, 1]], SPANS[1]]
    elif defect == 'missing-root-field':
        del form['OverseasTotalNetIncome']
    elif defect == 'missing-overseas':
        del form['IncomeOverseas']
    elif defect in ('string-money', 'bool-money', 'fraction-money', 'unsafe-money'):
        form['IncomeOverseas'][0]['NetIncome'] = {
            'string-money': '3', 'bool-money': True, 'fraction-money': 0.1,
            'unsafe-money': 1000000000000000}[defect]
    elif defect == 'unsafe-intermediate':
        for value in (999999999999999, 1, -1):
            row = deepcopy(form['IncomeOverseas'][0])
            row['NetIncome'] = value
            if value == 999999999999999:
                form['IncomeOverseas'] = []
            form['IncomeOverseas'].append(row)
        form.update(OverseasTotalNetIncome=999999999999999, OverseasTotalTaxPayable=6,
                    OverseasTotalTaxCredit=3)
    elif defect == 'reported-mismatch':
        form['OverseasTotalNetIncome'] = 7
    elif defect == 'unsafe-refund':
        form['OverseasRefundPreviousYear'] = -999999999999999
    elif defect == 'missing-footer':
        footer = None
    elif defect in ('footer-string', 'footer-bool'):
        footer['IncomeTax'] = '40' if defect == 'footer-string' else True
    elif defect == 'unsafe-credit':
        footer['IncomeTax'] = 999999999999999
    elif defect == 'missing-page':
        pages.pop()
    elif defect == 'gap':
        pages[1]['offset'] = 11
    elif defect == 'changed-total':
        pages[1]['total'] = 13
    elif defect == 'unsafe-offset':
        pages[0]['offset'] = False
    elif defect == 'missing-actual-income-tax':
        row = pages[0]['data'][0]
        row['IncomeTaxWithheld'] = row.pop('IncomeTax')
    elif defect == 'singular-slip':
        row = pages[0]['data'][0]
        row['WithholdingSlipNumber'] = row.pop('WithholdingSlipsNumber')
    elif defect == 'missing-label':
        overrides['labels'] = deepcopy(LABELS)
        overrides['labels']['CURRENCY'] = {}
    elif defect == 'numeric-code':
        form['IncomeOverseas'][0]['CountryCode'] = 0
    elif defect == 'invalid-date':
        form['IncomeOverseas'][0]['DateOfTransaction'] = '2025-02-30'
    elif defect == 'year0001':
        form['IncomeOverseas'][0]['DateOfTransaction'] = '0001-01-01'
    before = deepcopy((form, pages, footer, overrides))
    with pytest.raises(_UnsupportedMetadata):
        project(form, pages, footer, **overrides)
    assert (form, pages, footer, overrides) == before


@pytest.mark.parametrize('model', ['Normal', 'Amendment 002'])
def test_l3_final_saved_export_preserves_all_footers_and_maps_overseas_controls(tmp_path, model):
    result = project(*inputs())
    run = source_run('PPh Badan', [section('L3', fields=result['fields'], tables=result['tables'])])
    run['records'][0]['meta']['Model SPT'] = model
    original_fields = deepcopy(result['fields'])
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    assert run['records'][0]['sections'][0]['fields'] == original_fields
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    assert model in name
    book = load_workbook(tmp_path / name)
    try:
        sheet = book['L3']
        assert sheet['D3'].value == '02-12-2025'
        assert sheet['I3'].value == '12,00'  # Number2 display remains literal source rendering.
        assert sheet['A6'].value == result['fields'][0]['label'] and sheet['J6'].value == 1
        assert sheet['A7'].value == result['fields'][1]['label'] and sheet['J7'].value == 888
        assert 'A6:I6' in sheet.merged_cells and 'A7:I7' in sheet.merged_cells
        assert sheet['A8'].value is None and sheet['A9'].value == 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN'
        captions = [(cell.row, cell.value) for row in sheet for cell in row if cell.column == 1
                    and cell.value in ('JUMLAH', 'KREDIT PAJAK LUAR NEGERI', 'JUMLAH KREDIT PAJAK')]
        assert [label for _, label in captions] == ['JUMLAH', 'JUMLAH',
            'KREDIT PAJAK LUAR NEGERI', 'JUMLAH KREDIT PAJAK']
        btotal, overseas, credit = [row for row, _ in captions[1:]]
        assert sheet.cell(btotal, 5).value == 50 and sheet.cell(btotal, 6).value == 40
        assert sheet.cell(overseas, 5).value is None and sheet.cell(overseas, 6).value == 1
        assert sheet.cell(credit, 6).value == 41
        assert sheet.cell(btotal - 1, 3).value == '0000000000000002'
        assert sheet.cell(btotal - 1, 7).value == '000001'
        assert 'Rp' in sheet.cell(btotal, 6).number_format
        assert '0.00' not in sheet.cell(btotal, 6).number_format
        assert not any(cell.value == 'Data sumber tambahan / belum dipetakan' for row in sheet for cell in row)
    finally:
        book.close()
    report, = [r for r in run['template_mapping'] if r['form'] == 'L3']
    assert report['unmapped_fields'] == 0 and report['complete']
    assert report['unmapped_rows'] == report['unmapped_tables'] == 0


def test_l3_initialization_partition_adopted_probe_plan_publishes_pages():
    # The observer proved one uniform 100-row page sequence read strictly
    # after the single verified 10-row seed: pages publish, seed stays a
    # dependency.
    seed = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}
    pages = [{'ReturnSheetRecordId': 'R', 'First': index * 100, 'Rows': 100}
             for index in range(3)]
    published, initialization = l3_slice._l3_initialization_partition(
        pages + [seed], {'pagination_initialization': [seed]})
    assert published == pages and initialization == [seed]


def test_l3_initialization_partition_legacy_old_size_stays_dependency():
    # A prior UI old-size packet (Rows 500 at First 4500) is an explicit
    # dependency, never a published page.
    old = {'ReturnSheetRecordId': 'R', 'First': 4500, 'Rows': 500}
    seed = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}
    published, initialization = l3_slice._l3_initialization_partition(
        [seed, old], {'pagination_initialization': [old]})
    assert published == [seed] and initialization == [old]


def test_l3_initialization_partition_historical_checkpoint_replay_without_proof():
    # Historical 10-row checkpoints carry no pagination_initialization key;
    # every request is a canonical page.
    seeds = [{'ReturnSheetRecordId': 'R', 'First': index * 10, 'Rows': 10}
             for index in range(2)]
    published, initialization = l3_slice._l3_initialization_partition(seeds, {})
    assert published == seeds and initialization == []


@pytest.mark.parametrize('proof,requests', [
    # Mixed page sizes in the adopted branch are never a uniform plan.
    ({'pagination_initialization': [{'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}]},
     [{'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 100},
      {'ReturnSheetRecordId': 'R', 'First': 100, 'Rows': 50}]),
    # Misaligned offsets cannot publish.
    ({'pagination_initialization': [{'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}]},
     [{'ReturnSheetRecordId': 'R', 'First': 30, 'Rows': 100}]),
    # A 500-row packet is not an adopted probe size.
    ({'pagination_initialization': [{'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}]},
     [{'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 500}]),
    # The seed dependency must be the verified First-0 10-row request.
    ({'pagination_initialization': [{'ReturnSheetRecordId': 'R', 'First': 10, 'Rows': 10}]},
     [{'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 100}]),
])
def test_l3_initialization_partition_refuses_unproved_adoptions(proof, requests):
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_initialization_partition(requests, proof)


def test_l3_initialization_partition_excludes_rejected_probes():
    # A failed 100 probe followed by an adopted 50 plan: the rejected probe is
    # negative evidence in the projection, never a page or a dependency.
    seed = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}
    rejected = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 100}
    pages = [{'ReturnSheetRecordId': 'R', 'First': index * 50, 'Rows': 50}
             for index in range(2)]
    published, initialization = l3_slice._l3_initialization_partition(
        pages + [rejected, seed],
        {'pagination_initialization': [seed], 'rejected_probes': [rejected]})
    assert published == pages and initialization == [seed]


def test_l3_initialization_partition_legacy_survives_rejected_probe():
    # A failed probe next to a genuine legacy old-size packet: only the old
    # packet stays an explicit dependency.
    old = {'ReturnSheetRecordId': 'R', 'First': 4500, 'Rows': 500}
    seed = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}
    rejected = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 100}
    published, initialization = l3_slice._l3_initialization_partition(
        [seed, old, rejected],
        {'pagination_initialization': [old], 'rejected_probes': [rejected]})
    assert published == [seed] and initialization == [old]


def test_l3_initialization_partition_fallback_publishes_only_seed_pages():
    # A failed probe followed by the 10-row fallback: the rejected probe is
    # excluded and the canonical 10-row pages publish with no dependency.
    seed = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}
    tail = {'ReturnSheetRecordId': 'R', 'First': 10, 'Rows': 10}
    stray = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 100}
    published, initialization = l3_slice._l3_initialization_partition(
        [seed, tail, stray],
        {'pagination_initialization': [], 'rejected_probes': [stray]})
    assert published == [seed, tail] and initialization == []


def test_l3b_initialization_proof_separates_rejected_probes():
    # Observer side: a failed 100 probe followed by an adopted 50 plan keeps
    # the rejected probe as negative evidence, distinct from the seed
    # dependency and the adopted pages. Rejection comes from exact owned
    # receipts, never from request shape alone.
    from coretax_corporate import _l3b_initialization_proof

    seed = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 10}
    rejected = {'ReturnSheetRecordId': 'R', 'First': 0, 'Rows': 100}
    pages = [{'ReturnSheetRecordId': 'R', 'First': index * 50, 'Rows': 50}
             for index in range(2)]
    requests = pages + [rejected, seed]
    # Observation order: the seed first, then the rejected probe, then the
    # adopted pages. The capture records both probe outcomes explicitly.
    sequences = {json.dumps(seed, sort_keys=True): 2,
                 json.dumps(rejected, sort_keys=True): 3,
                 **{json.dumps(q, sort_keys=True): 4 + index for index, q in enumerate(pages)}}
    receipts = [{'query': rejected, 'adopted': False},
                {'query': pages[0], 'adopted': True}]
    proof = _l3b_initialization_proof(requests, sequences, adopted=pages[0], receipts=receipts)
    assert proof == {'pagination_initialization': [seed], 'rejected_probes': [rejected]}

    # Without an owned failure receipt the same probe-shaped read is NOT
    # rejected: it stays legacy initialization and the projection fails
    # closed on its invalid packet.
    proof = _l3b_initialization_proof(requests, sequences, adopted=pages[0])
    assert proof['rejected_probes'] == []
    assert rejected in proof['pagination_initialization']

    # A legacy old-size packet observed before the seed stays initialization;
    # a receipt-backed failed probe after the seed is rejected.
    old = {'ReturnSheetRecordId': 'R', 'First': 4500, 'Rows': 500}
    requests = [old, seed, rejected]
    sequences = {json.dumps(old, sort_keys=True): 2,
                 json.dumps(seed, sort_keys=True): 3,
                 json.dumps(rejected, sort_keys=True): 4}
    proof = _l3b_initialization_proof(
        requests, sequences,
        receipts=[{'query': rejected, 'adopted': False}])
    assert proof == {'pagination_initialization': [old], 'rejected_probes': [rejected]}

    # Fully adopted plan: no rejected probes, seed is the only dependency.
    pages100 = [{'ReturnSheetRecordId': 'R', 'First': index * 100, 'Rows': 100}
                for index in range(2)]
    requests = pages100 + [seed]
    sequences = {json.dumps(seed, sort_keys=True): 2,
                 **{json.dumps(q, sort_keys=True): 3 + index for index, q in enumerate(pages100)}}
    assert _l3b_initialization_proof(
        requests, sequences, adopted=pages100[0],
        receipts=[{'query': pages100[0], 'adopted': True}]) == {
        'pagination_initialization': [seed], 'rejected_probes': []}

    # A failed 100 probe followed by the 10-row fallback: the probe is
    # rejected negative evidence and the 10-row pages stay publishable.
    tail = [{'ReturnSheetRecordId': 'R', 'First': index * 10, 'Rows': 10}
            for index in range(1, 3)]
    requests = tail + [rejected, seed]
    sequences = {json.dumps(seed, sort_keys=True): 2,
                 json.dumps(rejected, sort_keys=True): 3,
                 **{json.dumps(q, sort_keys=True): 4 + index for index, q in enumerate(tail)}}
    proof = _l3b_initialization_proof(
        requests, sequences,
        receipts=[{'query': rejected, 'adopted': False}])
    assert proof == {'pagination_initialization': [], 'rejected_probes': [rejected]}

    # Live shape: a legacy old-size packet observed before the seed stays an
    # explicit dependency while a fully adopted 100-row plan publishes pages.
    # The seed and the legacy packet are both initialization; only the plan's
    # pages are published.
    old = {'ReturnSheetRecordId': 'R', 'First': 50, 'Rows': 50}
    pages100 = [{'ReturnSheetRecordId': 'R', 'First': index * 100, 'Rows': 100}
                for index in range(2)]
    requests = pages100 + [old, seed]
    sequences = {json.dumps(old, sort_keys=True): 2,
                 json.dumps(seed, sort_keys=True): 3,
                 **{json.dumps(q, sort_keys=True): 4 + index for index, q in enumerate(pages100)}}
    proof = _l3b_initialization_proof(
        requests, sequences, adopted=pages100[0],
        receipts=[{'query': pages100[0], 'adopted': True}])
    assert proof == {'pagination_initialization': [seed, old], 'rejected_probes': []}
    published, initialization = l3_slice._l3_initialization_partition(
        requests, proof)
    assert published == sorted(pages100, key=lambda q: q['First'])
    assert initialization == [seed, old]


def test_live_reset_packet_stays_initialization_dependency():
    # Live shape: the persistent paginator opens at 50 rows, the UI size change
    # leaves a 10-row packet at the old offset, then First resets to the 10-row
    # seed. Both pre-seed reset packets stay explicit dependencies while the
    # adopted 100-row plan publishes pages.
    from coretax_corporate import _l3b_initialization_proof

    total = 120
    seed = _probe_query(0, 10)
    legacy = _probe_query(50, 50)
    reset = _probe_query(50, 10)
    pages = [_probe_query(0, 100), _probe_query(100, 100)]
    requests = [seed, reset, legacy, *pages]
    rows = [{'RecordId': f'S{i}'} for i in range(total)]
    sequences = {
        json.dumps(seed, sort_keys=True): 4,
        json.dumps(reset, sort_keys=True): 3,
        json.dumps(legacy, sort_keys=True): 2,
        **{json.dumps(query, sort_keys=True): 5 + index
           for index, query in enumerate(pages)},
    }
    proof = _l3b_initialization_proof(
        requests, sequences, adopted=pages[0],
        receipts=[{'query': pages[0], 'adopted': True}])
    assert proof['rejected_probes'] == []
    assert proof['pagination_initialization'][0] == seed
    assert {json.dumps(q, sort_keys=True) for q in proof['pagination_initialization']} == {
        json.dumps(q, sort_keys=True) for q in (seed, legacy, reset)}
    published, initialization = l3_slice._l3_initialization_partition(
        requests, proof)
    assert published == pages
    assert initialization == proof['pagination_initialization']
    packets = {
        (CORPORATE_L3_GRID_URL, _corporate_request_key(legacy)):
            _probe_packet(2, total=total, rows=50, seed_rows=rows[50:100]),
        (CORPORATE_L3_GRID_URL, _corporate_request_key(reset)):
            _probe_packet(3, total=total, rows=10, seed_rows=rows[50:60]),
        (CORPORATE_L3_GRID_URL, _corporate_request_key(seed)):
            _probe_packet(4, total=total, rows=10, seed_rows=rows[:10]),
    }
    page_info = [
        {'offset': 0, 'rows': 100, 'total': total, 'data': rows[:100]},
        {'offset': 100, 'rows': 100, 'total': total, 'data': rows[100:]},
    ]
    receipts = l3_slice._l3_initialization_receipts(
        initialization, pages, page_info, [{'sequence': 5}, {'sequence': 6}], packets)
    assert {receipt['sequence'] for receipt in receipts} == {2, 3, 4}


def test_l3_initialization_receipts_accept_legacy_packet_with_adopted_plan():
    # Live shape: the persistent paginator's earlier 50-row packet at a high
    # offset precedes the 10-row seed, and the adopted 100-row plan publishes
    # pages. Both the seed and the legacy packet stay explicit dependencies
    # with own receipts; the published pages are validated separately.
    total = 120
    seed = _probe_query(0, 10)
    legacy = _probe_query(50, 50)
    pages = [_probe_query(0, 100), _probe_query(100, 100)]
    rows = [{'RecordId': f'S{i}'} for i in range(total)]
    seed_rows = rows[:10]
    legacy_rows = rows[50:100]
    packets = {
        (CORPORATE_L3_GRID_URL, _corporate_request_key(legacy)):
            _probe_packet(2, total=total, rows=50, seed_rows=legacy_rows),
        (CORPORATE_L3_GRID_URL, _corporate_request_key(seed)):
            _probe_packet(3, total=total, rows=10, seed_rows=seed_rows),
    }
    page_info = [
        {'offset': 0, 'rows': 100, 'total': total, 'data': rows[:100]},
        {'offset': 100, 'rows': 100, 'total': total, 'data': rows[100:]},
    ]
    page_sources = [{'sequence': 4}, {'sequence': 5}]
    receipts = l3_slice._l3_initialization_receipts(
        [seed, legacy], pages, page_info, page_sources, packets)
    assert [r['sequence'] for r in receipts] == [3, 2]
    assert [r['query_digest'] for r in receipts] == [
        l3_slice._corporate_contract_digest(seed),
        l3_slice._corporate_contract_digest(legacy)]


def test_l3_initialization_receipts_reject_legacy_packet_after_seed():
    # Replay/adaptation must enforce the same pre-seed boundary as the observer:
    # a matching legacy packet observed after the verified seed is not
    # initialization evidence, even when its rows reconcile exactly.
    total = 120
    seed = _probe_query(0, 10)
    legacy = _probe_query(50, 50)
    pages = [_probe_query(0, 100), _probe_query(100, 100)]
    rows = [{'RecordId': f'S{i}'} for i in range(total)]
    packets = {
        (CORPORATE_L3_GRID_URL, _corporate_request_key(legacy)):
            _probe_packet(3, total=total, rows=50, seed_rows=rows[50:100]),
        (CORPORATE_L3_GRID_URL, _corporate_request_key(seed)):
            _probe_packet(2, total=total, rows=10, seed_rows=rows[:10]),
    }
    page_info = [
        {'offset': 0, 'rows': 100, 'total': total, 'data': rows[:100]},
        {'offset': 100, 'rows': 100, 'total': total, 'data': rows[100:]},
    ]
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_initialization_receipts(
            [seed, legacy], pages, page_info, [{'sequence': 4}, {'sequence': 5}], packets)


@pytest.mark.parametrize('page_sequences,accepted', [
    ([4, 5], True),
    ([4, 2], False),
])
def test_l3_initialization_receipts_require_seed_before_every_adopted_page(
        page_sequences, accepted):
    # The replay/adaptation boundary compares the seed with the earliest
    # adopted page, not only the offset-zero page. A retained tail page observed
    # before the seed is not a fresh API read.
    total = 120
    seed = _probe_query(0, 10)
    pages = [_probe_query(0, 100), _probe_query(100, 100)]
    rows = [{'RecordId': f'S{i}'} for i in range(total)]
    packets = {
        (CORPORATE_L3_GRID_URL, _corporate_request_key(seed)):
            _probe_packet(3, total=total, rows=10, seed_rows=rows[:10]),
    }
    page_info = [
        {'offset': 0, 'rows': 100, 'total': total, 'data': rows[:100]},
        {'offset': 100, 'rows': 100, 'total': total, 'data': rows[100:]},
    ]
    page_sources = [{'sequence': sequence} for sequence in page_sequences]
    if accepted:
        receipts = l3_slice._l3_initialization_receipts(
            [seed], pages, page_info, page_sources, packets)
        assert [receipt['sequence'] for receipt in receipts] == [3]
    else:
        with pytest.raises(_UnsupportedMetadata):
            l3_slice._l3_initialization_receipts(
                [seed], pages, page_info, page_sources, packets)


def test_l3_initialization_receipts_keep_legacy_reverse_page_order_exempt():
    # Historical Rows=10 reverse traversal has no adopted seed; legacy
    # initialization packets remain bounded by the offset-zero page as before.
    total = 120
    old = _probe_query(50, 50)
    seed = _probe_query(0, 10)
    pages = [_probe_query(offset, 10) for offset in range(0, total, 10)]
    rows = [{'RecordId': f'S{i}'} for i in range(total)]
    packets = {
        (CORPORATE_L3_GRID_URL, _corporate_request_key(old)):
            _probe_packet(5, total=total, rows=50, seed_rows=rows[50:100]),
    }
    page_info = [
        {'offset': offset, 'rows': 10, 'total': total,
         'data': rows[offset:offset + 10]}
        for offset in range(0, total, 10)
    ]
    page_sources = [{'sequence': 3}] * len(page_info)
    page_sources[0] = {'sequence': 8}
    receipts = l3_slice._l3_initialization_receipts(
        [old], pages, page_info, page_sources, packets)
    assert [receipt['sequence'] for receipt in receipts] == [5]


@pytest.mark.parametrize('page_sequences,accepted', [
    ([4, 5], True),
    ([4, 2], False),
])
def test_saved_contract_initialization_receipts_require_seed_before_every_page(
        page_sequences, accepted):
    seed = _probe_query(0, 10)
    digest = l3_slice._corporate_contract_digest(seed)
    receipts = [{'sequence': 3, 'query_digest': digest}]
    pages = [{'sequence': sequence} for sequence in page_sequences]
    bound_calls = []

    def bound(sequence, url, query_digest):
        bound_calls.append(sequence)
        return sequence == 3 and query_digest == digest

    result = l3_slice._l3_initialization_receipts_valid(
        [seed], receipts, contract={'pagination_initialization': receipts},
        pages=pages, bound=bound)
    assert result is accepted
    if accepted:
        assert bound_calls == [3]
    else:
        assert bound_calls == []


def _probe_query(first=0, rows=100, **over):
    query = {'ReturnSheetRecordId': 'R', 'PeriodYear': '2025', 'First': first, 'Rows': rows,
             'SortField': 'WithholdingSlipsDate', 'SortOrder': 1, 'Filters': [],
             'LanguageId': 'id-ID'}
    query.update(over)
    return query


def _probe_packet(sequence, total=999, rows=100, seed_rows=None):
    data = list(seed_rows or [])
    if len(data) < rows:
        data.extend({'RecordId': f'X{i}'} for i in range(len(data), rows))
    payload = _corporate_json(json.dumps({'Data': data[:rows], 'TotalRecords': total}))
    return {'event': {'sequence': sequence}, 'payload': payload}


def _probe_fixture(probe=None, *, probe_packet=None, total=120, tail=True,
                   probe_total=999, probe_rows=100):
    """Adopted 50 plan after a failed 100 probe: requests, init, pages, packets."""
    seed = _probe_query(0, 10)
    rejected = probe if probe is not None else _probe_query(0, 100)
    pages = [_probe_query(0, 50), _probe_query(50, 50)]
    seed_rows = [{'RecordId': f'S{i}'} for i in range(10)]
    if probe_packet is None:
        probe_packet = _probe_packet(3, total=probe_total, rows=probe_rows,
                                     seed_rows=seed_rows)
    packets = {
        (CORPORATE_L3_GRID_URL, _corporate_request_key(seed)):
            _probe_packet(2, total=total, rows=10, seed_rows=seed_rows),
        (CORPORATE_L3_GRID_URL, _corporate_request_key(rejected)):
            probe_packet,
        (CORPORATE_L3_GRID_URL, _corporate_request_key(pages[1])):
            _probe_packet(4, total=total, rows=50),
    }
    return [rejected], pages, [seed], [{'total': total}], packets, seed_rows


def test_rejected_probe_receipt_accepts_exact_failed_attempt():
    rejected, pages, init, page_info, packets, _ = _probe_fixture()
    assert l3_slice._l3_rejected_probe_receipts(
        rejected, pages, init, page_info, packets) is None


@pytest.mark.parametrize('mutate', [
    lambda q: q.update(PeriodYear='2024'),
    lambda q: q.update(Filters=[{'k': 1}]),
    lambda q: q.update(SortField='Other'),
    lambda q: q.update(First=50),
    lambda q: q.update(Rows=200),
    lambda q: q.update(ReturnSheetRecordId='OTHER'),
])
def test_rejected_probe_receipt_refuses_noncanonical_query(mutate):
    bad = _probe_query(0, 100)
    mutate(bad)
    rejected, pages, init, page_info, packets, _ = _probe_fixture(probe=bad)
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_rejected_probe_receipts(
            rejected, pages, init, page_info, packets)


def test_rejected_probe_receipt_refuses_page_key_collision():
    # A rejected probe that equals a published page request cannot suppress
    # that page's canonical validation.
    page_query = _probe_query(0, 50)
    rejected, pages, init, page_info, packets, _ = _probe_fixture(probe=page_query)
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_rejected_probe_receipts(
            rejected, pages, init, page_info, packets)


def test_rejected_probe_receipt_requires_captured_packet():
    rejected, pages, init, page_info, packets, _ = _probe_fixture()
    packets.pop(next(k for k in packets if k[1] == _corporate_request_key(rejected[0])))
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_rejected_probe_receipts(
            rejected, pages, init, page_info, packets)


def test_rejected_probe_receipt_requires_seed_ordering():
    # Probe packet sequenced before the seed packet: not an owned post-seed attempt.
    rejected, pages, init, page_info, packets, _ = _probe_fixture(
        probe_packet=_probe_packet(1))
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_rejected_probe_receipts(
            rejected, pages, init, page_info, packets)


def test_rejected_probe_receipt_refuses_contradictory_valid_page():
    # A probe reply that is a complete adoptable page (matching total and
    # seed prefix) contradicts the recorded rejection.
    rejected, pages, init, page_info, packets, seed_rows = _probe_fixture(
        probe_total=120, probe_rows=100)
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_rejected_probe_receipts(
            rejected, pages, init, page_info, packets)


def test_rejected_probe_receipt_refuses_small_total():
    rejected, pages, init, page_info, packets, _ = _probe_fixture(total=50)
    with pytest.raises(_UnsupportedMetadata):
        l3_slice._l3_rejected_probe_receipts(
            rejected, pages, init, page_info, packets)
