"""Support-owned PPh21 primary synthetic case (no test module imports)."""
import json

from coretax_json import ORIGIN
from masa_json_fixtures import RECORD, AGGREGATE, NPWP, packet, selected

TAX = 'PPh Pasal 21/26'
ENDPOINT = ORIGIN + '/returnsheet/api/prefillreturnsheet/article-2126'


def case():
    record = selected(TAX)
    record['source_fields'].update(TaxTypeCode='ICT_WIT', ReturnSheetTypeCode='ICT_WITR',
                                   ReturnSheetStatusCode='SUBMITTED', ReturnSheetModel='Normal')
    form = {'RecordId': RECORD, 'ReturnSheetAggregateIdentifier': AGGREGATE,
            'TIN': NPWP, 'TaxType': 'ICT_WIT',
            'TaxPeriodMonth': 1, 'TaxPeriodYear': 2025, 'Status': 'NORMAL',
            'Form1A': {}, 'Form1B': {}, 'Form2': {}, 'Form3': {}}
    outer = {'TIN': NPWP, 'PeriodMonth': 1, 'PeriodYear': 2025,
             'ReturnSheetModel': 'NORMAL', 'ReturnSheetStatusCode': 'SUBMITTED',
             'IsMigrated': False, 'FormData': json.dumps(form), 'PreviousFormData': None}
    return record, outer, form


def source(outer):
    item = packet(TAX, outer, request={'RecordId': RECORD, 'onManualClick': False})
    item['context']['url'] = ENDPOINT
    return item
