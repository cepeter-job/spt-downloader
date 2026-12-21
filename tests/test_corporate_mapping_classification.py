"""Audit separates approved slots, bound blanks, custody rows and actual gaps."""
from copy import deepcopy

import pytest
from openpyxl import load_workbook

import coretax_badan_template as template
from support_templates import section
from test_corporate_compact_export import export


def raw_table(root='/MainFormData'):
    return {'name': root, 'headers': ['JSON path', 'JSON type', 'Source value'],
            'rows': [[root + '/Number', 'number', '0.0'],
                     [root + '/Flag', 'boolean', False],
                     [root + '/Null', 'null', None]], 'complete': True}


def complete_slots():
    return [{'group': group, 'field': name, 'label': caption,
             'value': ('' if caption in ('Ganti SPT sebelumnya',
                       '18.b. PPh yang kurang atau lebih bayar karena pembetulan')
                       else '1.SYNTHETIC RATE' if name == 'TaxRate' else '1')}
            for group, name, caption in (*template._INDUK_IDENTITY,
                                         *template._INDUK_INCOME, *template._INDUK_CALCULATIONS)]


@pytest.mark.parametrize('defect', [None, 'rate-absent', 'duplicate', 'bad-amount', 'optional-absent'])
def test_slot_dispositions_do_not_promote_partial_or_expose_values(tmp_path, defect):
    fields = complete_slots()
    expected = 27
    status = None
    if defect == 'rate-absent':
        fields = [field for field in fields if field['field'] != 'TaxRate']
        status = 'unbound'
    elif defect == 'duplicate':
        fields.append(deepcopy(next(f for f in fields if f['field'] == 'TaxRate')))
        status = 'ambiguous'
    elif defect == 'bad-amount':
        next(f for f in fields if f['label'] == '9. Penghasilan Kena Pajak')['value'] = 'INVALID AMOUNT'
        status = 'rejected'
    elif defect == 'optional-absent':
        fields = [f for f in fields if f['field'] != 'TinAccountant']
        status = 'unbound'
    if defect:
        expected -= 1
    source = section('Induk', fields=fields, tables=[raw_table()])
    source.update(projection_complete=False, projection_reason='unprojected_induk_captions')
    book, reports = export(tmp_path, [source])
    try:
        report, = reports
        assert report['reviewed_slot_count'] == 27
        assert report['resolved_slot_count'] == expected
        assert report['reviewed_slot_mapping_complete'] is (defect is None)
        assert report['reviewed_mapping_complete'] is (defect is None)
        assert report['reviewed_mapping_status'] == ('complete_with_retained_evidence'
            if defect is None else 'unresolved')
        assert report['bound_blank_slot_count'] == 2
        assert report['rendered_slot_count'] == expected - 2
        assert report['unresolved_slot_count'] == 27 - expected
        assert not report['complete'] and not report['derived_complete']
        assert report['unmapped_tables'] == report['retained_evidence_tables'] == 1
        assert report['unmapped_rows'] == report['retained_evidence_rows'] == 3
        assert report['other_unmapped_tables'] == report['other_unmapped_rows'] == 0
        slots = report['reviewed_slot_dispositions']
        assert all(set(s) == {'group', 'field', 'label', 'status'} for s in slots)
        assert sum(s['status'] == 'bound_blank' for s in slots) == 2
        if status:
            assert sum(s['status'] == status for s in slots) == 1
        else:
            assert {s['status'] for s in slots} == {'rendered', 'bound_blank'}
        assert 'Ganti SPT sebelumnya' not in [row[0].value for row in book['Induk']]
    finally:
        book.close()
    audit = load_workbook(tmp_path / 'resume.xlsx')
    try:
        notes = ' '.join(str(c.value) for row in audit['Audit'] for c in row)
        assert f'Slot template Induk: {expected}/27 terikat' in notes
        assert 'Ganti SPT sebelumnya: slot kosong, bukan jawaban Tidak.' in notes
        assert 'Di luar bukti tersebut: 0 tabel / 0 baris' in notes
        assert ('Tarif Pajak (D11) belum terikat' in notes) is (defect == 'rate-absent')
    finally:
        audit.close()


@pytest.mark.parametrize('form,root', [('induk', '/MainFormData'), ('l11-b', '/L11BFormData')])
@pytest.mark.parametrize('defect', [None, 'duplicate-pending', 'changed-metadata', 'invalid-number', 'extra-footer'])
def test_retained_raw_rows_are_only_exact_subset(form, root, defect):
    raw = raw_table(root)
    if defect == 'invalid-number':
        raw['rows'][0][2] = 'NaN'
    elif defect == 'extra-footer':
        raw['footer'] = [['unexpected']]
    pending = [{**deepcopy(raw), 'complete': False},
               {'name': 'Unknown grid', 'headers': ['A'], 'rows': [['1'], ['2']], 'complete': False}]
    if defect == 'duplicate-pending':
        pending.append(deepcopy(pending[0]))
    elif defect == 'changed-metadata':
        pending[0]['headers'] = ['other', 'type', 'value']
    report = template._clean_report([], pending, form=form, source_tables=[raw])
    assert report['complete'] is False
    assert report['unmapped_tables'] == len(pending)
    assert report['unmapped_rows'] == sum(len(t['rows']) for t in pending)
    if defect is None:
        assert report['retained_evidence_tables'] == 1 and report['retained_evidence_rows'] == 3
        assert report['other_unmapped_tables'] == 1 and report['other_unmapped_rows'] == 2
    else:
        assert 'retained_evidence_tables' not in report
