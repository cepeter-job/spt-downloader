"""Synthetic DOM attachment question and IV.B recap mapping contracts."""
from copy import deepcopy

import pytest

import coretax_badan_template as template
from test_corporate_dom_attachment_headers import _CASES, source
from test_corporate_dom_total_footer import synthetic_table


def case(form):
    return next(item for item in _CASES if item[0] == form)


def question_source(form, label):
    if form == 'L10-C':
        table = {'name': 'Tabel 1', 'group': 'HEADER',
                 'headers': list(template._L10C_CONTROL_HEADERS),
                 'rows': [['1', 'SYNTHETIC', 'SYNTHETIC', 'ID', '123']],
                 'body_row_count': 1, 'source_total': 1, 'pages': 1,
                 'complete': True, 'footer': [], 'footer_spans': []}
        section = source(case(form), [table])
        question = template._L10C_CONTROL_QUESTION
        group = 'PERNYATAAN TRANSAKSI DENGAN PIHAK YANG MERUPAKAN PENDUDUK TAX HAVEN COUNTRY'
        name = 'Question'
    else:
        tables = [
            synthetic_table('L11-B', 11, 1, 1, ['TOTAL', *(['0'] * 12), '75'], [3, *([1] * 13)]),
            synthetic_table('L11-B', 17, 2, 5, ['TOTAL', *(['0'] * 12), '25'], [1] * 14),
            synthetic_table('L11-B', 30, 3, 1, ['TOTAL', *(['0'] * 4)], [1] * 5),
        ]
        for table, group in zip(tables, ('A. PENGHITUNGAN RATA-RATA SALDO UTANG',
                                         'B. PENGHITUNGAN SALDO RATA-RATA MODAL',
                                         'III. PENGHITUNGAN BIAYA PINJAMAN')):
            table['group'] = group
        section = source(case(form), tables)
        question = template._L11B_CONTROL_QUESTION
        group = 'III. PENGHITUNGAN BIAYA PINJAMAN'
        name = 'IsDocumentListForm'
    section['text'] = question + ' Tidak Ya'
    if form == 'L11-B' and label == 'Ya':
        section['text'] += ' Ya, silakan mengisi lampiran 11C'
    section['fields'].append({'group': group, 'field': name, 'label': label,
                              'value': '1' if label == 'Ya' else '0'})
    return section, question


@pytest.mark.parametrize('form', ['L10-C', 'L11-B'])
@pytest.mark.parametrize('label', ['Ya', 'Tidak'])
def test_dom_question_maps_selected_code_and_preserves_original(form, label):
    section, question = question_source(form, label)
    before = deepcopy(section)
    book, sheets = template.template_workbook([])
    try:
        sheet = sheets[form.lower()]
        report = template.render_template_form(sheet, form, [section])
        assert report['mapped_dom_header_fields'] == 2
        assert report['mapped_dom_question_fields'] == 1
        assert report['unmapped_fields'] == report['unmapped_tables'] == report['unmapped_rows'] == 0
        assert report['complete']
        rows = [c.row for c in sheet['A'] if c.value == question]
        assert len(rows) == 1 and sheet.cell(rows[0], 5).value == label
        assert sheet.cell(rows[0], 5).data_type == 's'
        instructions = [c.row for c in sheet['A'] if c.value == 'Ya, silakan mengisi lampiran 11C']
        assert instructions == ([rows[0] + 1] if form == 'L11-B' and label == 'Ya' else [])
        if form == 'L11-B':
            assert sheet['P15'].value == 75 and sheet['N25'].value == 25
            assert sheet['C28'].value == '=P15'
            assert sheet['C29'].value == '=N25'
            assert sheet['D28'].value == '=C28/C29'
        assert section == before
    finally:
        book.close()


@pytest.mark.parametrize('form', ['L10-C', 'L11-B'])
@pytest.mark.parametrize('defect', ['code', 'numeric', 'owner', 'duplicate', 'caption',
                                    'question_missing', 'question_duplicate', 'table_owner',
                                    'partial_table', 'native_marker', 'missing_header'])
def test_dom_question_refuses_unproved_binding(form, defect):
    section, question = question_source(form, 'Ya')
    field = section['fields'][-1]
    if defect == 'code':
        field['value'] = '0'
    elif defect == 'numeric':
        field['value'] = 1
    elif defect == 'owner':
        field['group'] = 'FOREIGN'
    elif defect == 'duplicate':
        section['fields'].append(deepcopy(field))
    elif defect == 'caption':
        field['label'] = 'YES'
    elif defect == 'question_missing':
        section['text'] = 'SYNTHETIC'
    elif defect == 'question_duplicate':
        section['text'] += ' ' + question
    elif defect == 'table_owner':
        section['tables'][-1]['group'] = 'FOREIGN'
    elif defect == 'partial_table':
        section['tables'][-1]['complete'] = False
    elif defect == 'native_marker':
        section['projection_complete'] = True
    else:
        section['fields'].pop(0)
    before = deepcopy(section)
    book, sheets = template.template_workbook([])
    try:
        sheet = sheets[form.lower()]
        report = template.render_template_form(sheet, form, [section])
        assert report.get('mapped_dom_question_fields', 0) == 0
        assert not report['complete']
        assert any(i['field'] == field['field'] for i in report['unmapped_field_identities'])
        assert not any(c.value == question for c in sheet['A'])
        assert section == before
    finally:
        book.close()


@pytest.mark.parametrize('label', ['Ya', 'Tidak'])
def test_l11b_refuses_conflicting_conditional_instruction(label):
    section, question = question_source('L11-B', label)
    section['text'] = question + (' Ya, silakan mengisi lampiran 11C' if label == 'Tidak' else '')
    book, sheets = template.template_workbook([])
    try:
        report = template.render_template_form(sheets['l11-b'], 'L11-B', [section])
        assert report.get('mapped_dom_question_fields', 0) == 0
        assert report['unmapped_fields'] == 1
        assert not report['complete']
    finally:
        book.close()


# Exact reviewed identities, with entirely synthetic values.
_RECAP = (
    ('LocationAddress', 'Alamat Lokasi', 'SYNTHETIC ADDRESS'),
    ('NumberOfDecreeOfSpecificAreasDetermination', 'Nomor Surat Keputusan Penetapan Daerah Tertentu', 'SYNTHETIC DECREE'),
    ('', 'Tanggal Surat Keputusan Penetapan Daerah Tertentu', '01-02-2025'),
    ('NumberOfDecreeOfExtensificationOfSpecificAreasDetermination', 'Nomor Surat Keputusan Perpanjangan Penetapan Daerah Tertentu', ''),
    ('', 'Tanggal Surat Keputusan Perpanjangan Penetapan Daerah Tertentu', '03-04-2025'),
    ('', 'Biaya yang dikeluarkan untuk tempat tinggal, termasuk perumahan untuk pegawai dan keluarganya', ''),
    ('', 'Biaya yang dikeluarkan untuk pelayanan kesehatan', ''),
    ('', 'Biaya yang dikeluarkan untuk pendidikan bagi pegawai dan keluarganya', ''),
    ('', 'Biaya yang dikeluarkan untuk peribadatan', ''),
    ('', 'Biaya yang dikeluarkan untuk pengangkutan bagi pegawai dan keluarganya', ''),
    ('', 'Biaya yang dikeluarkan untuk olahraga bagi pegawai dan keluarganya, tidak termasuk golf, power boating, pacuan kuda, dan terbang layang', ''),
    ('', 'Jumlah Biaya yang dikeluarkan', '0'),
)


def recap_fields():
    return [{'group': template._L11A_RECAP_GROUP, 'field': name, 'label': caption, 'value': value}
            for name, caption, value in _RECAP]


def test_dom_recap_preserves_dates_blanks_zero_and_original_named_controls():
    fields = recap_fields()
    section = {'fields': fields}
    before = deepcopy(section)
    book, sheets = template.template_workbook([])
    try:
        sheet = sheets['l11-a']
        remaining = template._l11a_recap_extension(sheet, fields, dom_section=section)
        assert not remaining
        labels = {c.value.strip(): c.row for c in sheet['A'] if isinstance(c.value, str)}
        assert list(sorted(labels[c] for _, c, _ in _RECAP)) == [
            labels[c] for _, c, _ in _RECAP]
        for index, (_, caption, value) in enumerate(_RECAP):
            cell = sheet.cell(labels[caption], 10)
            assert cell.value == (0 if index == 11 else value)
            if index in (2, 4):
                assert cell.data_type == 's'
        assert section == before
        assert labels[_RECAP[-1][1]] < labels['V. DAFTAR DEBITUR NON-PERFORMING LOAN']
    finally:
        book.close()


@pytest.mark.parametrize('defect', ['owner', 'caption', 'duplicate', 'named_conflict', 'date', 'money',
                                    'numeric', 'missing_value', 'no_dom'])
def test_dom_recap_refuses_unproved_unnamed_control(defect):
    fields = recap_fields()
    field = fields[2] if defect == 'date' else fields[5]
    if defect == 'owner':
        field['group'] = 'FOREIGN'
    elif defect == 'caption':
        field['label'] += '!'
    elif defect == 'duplicate':
        fields.append(deepcopy(field))
    elif defect == 'named_conflict':
        fields.append({**field, 'field': 'ResidencyCost', 'group': 'FOREIGN'})
    elif defect == 'date':
        field['value'] = '31-02-2025'
    elif defect == 'money':
        field['value'] = '=1+1'
    elif defect == 'numeric':
        field['value'] = 7
    elif defect == 'missing_value':
        field.pop('value')
    section = {'fields': fields}
    before = deepcopy(section)
    book, sheets = template.template_workbook([])
    try:
        sheet = sheets['l11-a']
        remaining = template._l11a_recap_extension(
            sheet, fields, dom_section=None if defect == 'no_dom' else section)
        assert any(item is field for item in remaining)
        assert section == before
    finally:
        book.close()


@pytest.mark.parametrize('defect', [None, 'owner', 'partial', 'native', 'missing_header'])
def test_dom_recap_export_requires_reviewed_complete_section(defect):
    book, sheets = template.template_workbook([])
    try:
        sheet = sheets['l11-a']
        groups = (
            'I. DAFTAR NOMINATIF BIAYA PROMOSI DAN PENJUALAN, SERTA PENGGANTIAN ATAU IMBALAN DALAM BENTUK NATURA DAN/ATAU KENIKMATAN',
            'II. DAFTAR NOMINATIF BIAYA ENTERTAINMENT',
            'III. DAFTAR PIUTANG YANG NYATA-NYATA TIDAK DAPAT DITAGIH',
            'IV.A DAFTAR SARANA DAN FASILITAS SERTA PENYUSUTANNYA',
            'V. DAFTAR DEBITUR NON-PERFORMING LOAN',
        )
        tables = []
        for index, (group, header_row) in enumerate(zip(groups, (3, 7, 296, 300, 304)), 1):
            headers = [c.value for c in sheet[header_row] if c.value is not None]
            tables.append({'name': f'Tabel {index}', 'group': group,
                           'headers': headers, 'rows': [], 'body_row_count': 0,
                           'source_total': 0, 'pages': 1, 'complete': True,
                           'footer': [], 'footer_spans': []})
        section = source(case('L11-A'), tables)
        section['fields'].extend(recap_fields())
        if defect == 'owner':
            tables[3]['group'] = 'FOREIGN'
        elif defect == 'partial':
            tables[3]['complete'] = False
        elif defect == 'native':
            section['projection_complete'] = True
        elif defect == 'missing_header':
            section['fields'].pop(0)
        before = deepcopy(section)
        report = template.render_template_form(sheet, 'L11-A', [section])
        assert section == before
        if defect is None:
            assert report['mapped_dom_recap_fields'] == 9
            assert report['unmapped_fields'] == report['unmapped_tables'] == 0
            assert report['complete']
        else:
            assert report.get('mapped_dom_recap_fields', 0) == 0
            assert report['unmapped_fields'] >= 9
            assert not report['complete']
    finally:
        book.close()
