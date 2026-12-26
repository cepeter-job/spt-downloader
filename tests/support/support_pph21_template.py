"""Support-owned PPh21 template constants and synthetic row builder."""
from pathlib import Path

REFERENCE = Path(__file__).parent.parent / 'fixtures' / 'pph21_format.xlsx'
INDUK_HEADERS = ['NO.', 'URAIAN', 'KAP-KJS', 'JUMLAH (Rp)']


def row(marker='SYNTHETIC EMPLOYEE', *, ia=False):
    values = ['1', '0000000000000002', marker, 'SYNTHETIC-WITHHOLDING-001',
              '02-01-2025', '21-100-01', '1.234,50', '123,45',
              'SYNTHETIC FACILITY', 'SYNTHETIC COUNTRY', '0000000000000002000001',
              '411121-100', 'SYNTHETIC STATUS']
    return values[:7] + ['10,00'] + values[7:] if ia else values
