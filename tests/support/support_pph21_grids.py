"""Support-owned PPh21 grid synthetic fixtures (no test module imports)."""
from copy import deepcopy
import json

from coretax_json import _corporate_json
from masa_json_fixtures import page
from support.support_pph21_dom import appendix_table

GRIDS = [('l1a', 'L-IA', 'LIST-IA'), ('l1b-bpa1', 'L-IB', 'BPA1'),
         ('l1b-bpa2', 'L-IB', 'BPA2'), ('l2-bpa1', 'L-II', 'BPA1'),
         ('l2-bpa2', 'L-II', 'BPA2'), ('l3-bp21', 'L-III', 'BP21'),
         ('l3-bp26', 'L-III', 'BP26')]
LOOKUPS = {'TaxCertificate': {'CERT': 'SYNTHETIC CERTIFICATE'},
           'CountryCode': {'ZZ': 'SYNTHETIC COUNTRY'}, 'Status': {'NORMAL': 'SYNTHETIC NORMAL'}}


def fixture(grid, form, group):
    headers = appendix_table(form, group, 0)[0]['headers']
    raw = {'No': '999', 'TIN': '0000000000000002', 'Name': 'SYNTHETIC NAME ',
           'WithholdingSlipsNumber': '000123', 'WithholdingNumber': '000123',
           'WithholdingSlipsDate': '2025-01-02T00:00:00', 'WithholdingDate': '2025-01-02T00:00:00',
           'TaxObjectCode': '00007', 'TaxObject': 'SYNTHETIC OBJECT', 'TaxArticle': 'SYNTHETIC ARTICLE',
           'GrossIncome': 1200, 'IncomeTax': -120, 'TaxRate': 2,
           'TaxCertificate': 'CERT', 'CountryCode': 'ZZ', 'PlaceOfBusinessID': '000009',
           'RevenueCode': '000005', 'Status': 'NORMAL', 'IncomePeriod': '01-12'}
    value = _corporate_json(json.dumps(raw))
    return headers, [page([deepcopy(value)], 2, first=0, size=1),
                     page([deepcopy(value)], 2, first=1, size=1)]
