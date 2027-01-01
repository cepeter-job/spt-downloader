"""Focused parity for the shared template amount writer wrappers."""

from openpyxl import Workbook

from coretax_badan_template import ACCOUNTING, _write_amount as badan_write_amount
from coretax_masa_templates import (
    _write_ppn_amount as masa_ppn_write_amount,
    _write_unifikasi_amount as masa_unifikasi_write_amount,
)
from coretax_pph21 import _write_amount as pph21_write_amount
from coretax_template_cells import _header_key, _write_amount as shared_write_amount


def _cell(value_writer, *args, **kwargs):
    book = Workbook()
    sheet = book.active
    ok = value_writer(sheet, 1, 1, *args, **kwargs)
    cell = sheet['A1']
    result = (ok, cell.value, cell.data_type, cell.number_format)
    book.close()
    return result


def test_pph21_wrapper_matches_shared_strict_contract():
    cases = [
        '1.234,56',
        '-1.234,56',
        '0',
        '',
        None,
        'Rp. 1.234,56',
        '1.234,567',
        '1.234,125',  # 3 decimals rejected by pph21 parser
        'abc',
        5,
        5.5,
    ]
    for value in cases:
        assert _cell(pph21_write_amount, value) == _cell(
            shared_write_amount, value,
            strict_str_roundtrip=True,
        )


def test_badan_wrapper_matches_shared_corporate_contract():
    cases = [
        ('1.234,56', {}),
        ('1.234,125', {}),
        ('1.234,125', {'number_default': True}),
        ('1.234,1250', {'number_default': True}),
        ('-1.234,56', {'subtract': True}),
        ('Rp. | 1.234,56', {}),
        ('Rp.', {}),
        ('', {}),
        (None, {}),
        (1234.125, {'number_default': True}),
        ('abc', {}),
    ]
    for value, kwargs in cases:
        got = _cell(badan_write_amount, value, **kwargs)
        expected = _cell(
            shared_write_amount, value,
            subtract=kwargs.get('subtract', False),
            number_format=ACCOUNTING,
            max_fraction=3 if kwargs.get('number_default') is True else 2,
            currency_marker=True,
            accept_number_types=True,
            blank_strings=('', 'Rp.', 'Rp'),
            normalize_blank_to_none=True,
            strict_str_roundtrip=False,
        )
        assert got == expected, (value, kwargs, got, expected)


def test_pph21_wrapper_does_not_force_accounting_format():
    book = Workbook()
    sheet = book.active
    sheet['A1'].number_format = '0.00'
    assert pph21_write_amount(sheet, 1, 1, '1.234,56') is True
    assert sheet['A1'].number_format == '0.00'
    assert sheet['A1'].value == 1234.56
    book.close()


def test_badan_wrapper_sets_accounting_and_normalizes_blank_marker():
    book = Workbook()
    sheet = book.active
    assert badan_write_amount(sheet, 1, 1, 'Rp.') is True
    assert sheet['A1'].value == ''
    assert sheet['A1'].number_format == ACCOUNTING
    book.close()


def test_badan_currency_marker_spacing_keeps_strict_amount_boundaries():
    assert _cell(badan_write_amount, 'Rp.\t|\u00a0 1.234,50')[:3] == (True, 1234.5, 'n')
    for text in ('Rp. |   ', 'Rp. | 1.234,50 ', 'Rp. | 1.234|50'):
        assert _cell(badan_write_amount, text)[:3] == (False, text, 's')


def test_header_key_removes_only_the_terminal_date_hint():
    assert _header_key('Date\t(DD-MM-YYYY)\u00a0\n Tooltip : Example') == 'date'
    assert _header_key('Date (dd-mm-yyyy) local') == 'dateddmmyyyylocal'
    assert _header_key('Date (dd/mm/yyyy)') == 'dateddmmyyyy'


def test_masa_ppn_wrapper_matches_shared_default_contract():
    cases = [
        '1.234,56',
        '-1.234,56',
        '0',
        '',
        None,
        'Rp. 1.234,56',
        '1.234,567',
        '1.234,125',
        'abc',
        5,
        5.5,
    ]
    for value in cases:
        got = _cell(masa_ppn_write_amount, value)
        expected = _cell(shared_write_amount, value)
        assert got[0] is None
        assert got[1:] == expected[1:], (value, got, expected)


def test_masa_unifikasi_wrapper_keeps_amount_validity_contract():
    cases = [
        ('1.234,56', True),
        ('-1.234,56', True),
        ('0', True),
        ('', True),
        (None, True),
        ('Rp. 1.234,56', False),
        ('1.234,567', False),
        ('abc', False),
        (5, True),
        (5.5, True),
    ]
    for value, valid in cases:
        book = Workbook()
        sheet = book.active
        try:
            assert masa_unifikasi_write_amount(sheet, 1, 1, value) is valid
            expected = _cell(shared_write_amount, value)
            assert (
                sheet['A1'].value,
                sheet['A1'].data_type,
                sheet['A1'].number_format,
            ) == expected[1:]
        finally:
            book.close()
