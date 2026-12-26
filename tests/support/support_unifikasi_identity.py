"""Support-owned Unifikasi identity synthetic case (no test module imports)."""
import json

from masa_json_fixtures import packet
from masa_projection_fixture import native_case


def source_case(model='Normal'):
    case = native_case('PPh Unifikasi')
    case['record']['meta']['Model SPT'] = model
    case['record']['source_fields'].update(ReturnSheetModel=model, ReturnSheetStatusCode='SUBMITTED',
                                          TaxTypeCode='ICT_WT', ReturnSheetTypeCode='ICT_WTR')
    data = json.loads(case['packets'][0]['body'])['Payload']
    data.update(ReturnSheetStatusCode='SUBMITTED',
                ReturnSheetModel='NORMAL' if model == 'Normal' else 'AMENDMENT')
    case['packets'][0] = packet('PPh Unifikasi', data)
    return case
