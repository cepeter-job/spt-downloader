"""Focused regressions for the module-level compaction wrappers."""
import pytest
from openpyxl import Workbook

import coretax_masa_templates as masa
import coretax_pph21 as pph21


def _sheet(rows=4):
    book = Workbook()
    sheet = book.active
    for row in range(1, rows + 1):
        sheet.cell(row, 1, f'row-{row}')
    return book, sheet


def test_pph21_lia_compaction_removes_row_three_and_converts_accounting():
    book, sheet = _sheet()
    sheet['A3'].value = None
    sheet['B1'].number_format = '_-"Rp"* #,##0.00_-'
    try:
        pph21._compact_layout(sheet, 'l-ia', set())
        assert [sheet.cell(row, 1).value for row in range(1, 4)] == ['row-1', 'row-2', 'row-4']
        assert sheet['B1'].number_format == '_-"Rp"* #,##0_-'
    finally:
        book.close()


def test_masa_compaction_removes_declared_row_and_converts_accounting():
    book, sheet = _sheet()
    sheet['A2'].value = None
    sheet['B1'].number_format = '_-"Rp"* #,##0.00_-'
    try:
        masa._compact_layout(sheet, {2})
        assert [sheet.cell(row, 1).value for row in range(1, 4)] == ['row-1', 'row-3', 'row-4']
        assert sheet['B1'].number_format == '_-"Rp"* #,##0_-'
    finally:
        book.close()


@pytest.mark.parametrize('module, call', [
    (masa, lambda sheet: masa._compact_layout(sheet, {2})),
    (pph21, lambda sheet: pph21._compact_layout(sheet, 'l-ib', set())),
])
def test_compaction_wrappers_refuse_nonempty_deleted_rows(module, call):
    book, sheet = _sheet()
    try:
        with pytest.raises(ValueError, match='baris berisi data'):
            call(sheet)
    finally:
        book.close()
