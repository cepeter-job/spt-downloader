"""Support-owned Unifikasi reference catalogs (no test module imports)."""

TYPES = ('EBUPOT_TAX_CERTIFICATE', 'EBUPOT_PAYMENT_METHOD', 'EBUPOTSP_TAX_OBJECT',
         'EBUPOTCY_TAX_OBJECT', 'PERIOD')


def catalogs():
    return [{'ReferenceDataType': kind, 'language': 'id-ID', 'Details': [
        {'Code': '01012025' if kind == 'PERIOD' else 'SYNTHETIC',
         'CodeDescription': 'Januari 2025' if kind == 'PERIOD' else 'SYNTHETIC LABEL',
         'ValidTo': None}]} for kind in TYPES]
