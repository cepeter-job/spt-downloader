"""Synthetic Coretax working-paper API state for KKP API tests (no intranet)."""
import json
import uuid

from spt_desktop.kkp_api import REFERENCE_TYPES, parse_case, parse_reference, parse_rows

CASE_URL = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/'
            'case-pinned-components/aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa')
CASE_ID = 'aaaaaaaa-aaaa-aaaa-aaaa-aaaaaaaaaaaa'
TAXPAYER_ID = 'bbbbbbbb-bbbb-bbbb-bbbb-bbbbbbbbbbbb'
TAXPAYER_NAME = 'Synthetic taxpayer'
TAXPAYER_TIN = '0000000000000000'


def reference_item(code, caption, parameters=None, valid_to=None):
    return {'ReferenceDataType': None, 'Code': code, 'CodeName': code, 'CodeDescription': caption,
            'AppLanguageId': 'id-ID', 'ValidTo': valid_to,
            'ParameterData': None if parameters is None else json.dumps(parameters), 'ParameterDataList': None}


def reference():
    return [
        {'ReferenceDataType': 'RETURN_SHEET_TYPE', 'Checksum': None, 'Details': [
            reference_item('ICT_WITR', 'SPT Masa  PPh Pasal 21/26', {'DefaultCurrencyCode': 'IDR'}),
            reference_item('VAT_VATR', 'SPT Masa PPN', {'DefaultCurrencyCode': 'IDR'}),
            reference_item('ICT_RCITR', 'SPT PPh Badan Rupiah', {'DefaultCurrencyCode': 'IDR'}),
            reference_item('ICT_DCITR', 'SPT Pajak Penghasilan Badan Dolar', {'DefaultCurrencyCode': 'USD'}),
            reference_item('ICT_WTR', 'SPT Masa PPh Unifikasi', {'DefaultCurrencyCode': 'IDR'}),
        ]},
        {'ReferenceDataType': 'WORKING_PAPER_TYPE', 'Checksum': None, 'Details': [
            reference_item('WP_VAT', 'Kertas Kerja Pajak Pertambahan Nilai', {'TaxReturnTypeCodeList': ['VAT_VATR']}),
            reference_item('WP_LUX', 'Kertas Kerja Pajak Penjualan atas Barang Mewah',
                           {'TaxReturnTypeCodeList': ['VAT_VATR']}),
            reference_item('WP_WH', 'Kertas Kerja Pemotongan Pajak',
                           {'TaxReturnTypeCodeList': ['ICT_WITR', 'ICT_WTR']}),
            reference_item('WP_OLD', 'Kertas Kerja Lama', {'TaxReturnTypeCodeList': ['ICT_WITR']},
                           valid_to='2001-01-01T00:00:00'),
            reference_item('WP_EMPTY', 'Kertas Kerja Tanpa Objek', {'TaxReturnTypeCodeList': ['ICT_WITR']}),
            reference_item('WP_CIT', 'Kertas Kerja PPh Badan Sektor Umum, Perdagangan, dan Jasa',
                           {'TaxReturnTypeCodeList': ['ICT_RCITR', 'ICT_DCITR']}),
        ]},
        {'ReferenceDataType': 'WORKING_PAPER_TYPE_TAX_OBJECT_TYPE', 'Checksum': None, 'Details': [
            reference_item('WP_VAT_TOT01', 'PPN untuk Penyerahan Dalam Negeri',
                           {'WorkingPaperTypeCode': 'WP_VAT', 'TaxReturnTypes': ['VAT_VATR']}),
            reference_item('WP_VAT_TOT02', 'PPN Impor Barang Kena Pajak',
                           {'WorkingPaperTypeCode': 'WP_VAT', 'TaxReturnTypes': ['VAT_VATR']}),
            reference_item('WP_LUX_TOT01', 'Pajak Penjualan atas Barang Mewah dari Impor Barang Kena Pajak',
                           {'WorkingPaperTypeCode': 'WP_LUX', 'TaxReturnTypes': ['VAT_VATR']}),
            reference_item('WP_WH_TOT01', 'Pajak Penghasilan Pasal 21',
                           {'WorkingPaperTypeCode': 'WP_WH', 'TaxReturnTypes': ['ICT_WITR']}),
            reference_item('WP_WH_TOT02', 'Pajak  Penghasilan Pasal 26',
                           {'WorkingPaperTypeCode': 'WP_WH', 'TaxReturnTypes': ['ICT_WITR', 'ICT_WTR']}),
            reference_item('WP_WH_TOT03', 'Pajak Penghasilan Pasal 23',
                           {'WorkingPaperTypeCode': 'WP_WH', 'TaxReturnTypes': ['ICT_WTR']}),
            reference_item('WP_OLD_TOT01', 'Objek lama',
                           {'WorkingPaperTypeCode': 'WP_OLD', 'TaxReturnTypes': ['ICT_WITR']}),
            reference_item('WP_CIT_TOT01', 'Pajak Penghasilan Badan Umum, Perdagangan, dan Jasa',
                           {'WorkingPaperTypeCode': 'WP_CIT', 'TaxReturnTypes': ['ICT_RCITR', 'ICT_DCITR']}),
        ]},
    ]


PERIODS = [reference_item('01012025', 'Januari 2025'), reference_item('02022025', 'Februari 2025'),
           reference_item('03032025', 'Maret 2025'), reference_item('01122025', 'Januari - Desember 2025')]


def case_payload(*, process='AUDIT', client=None):
    client = {'WORKING_PAPER_CONTEXT': json.dumps({'DocumentsGenerated': False})} if client is None else client
    return {'BusinessProcessCode': process, 'MainTaxpayerIdentifier': TAXPAYER_ID,
            'MainTaxpayerName': TAXPAYER_NAME, 'MainTaxpayerTin': TAXPAYER_TIN,
            'Context': json.dumps({'Items': [{'Key': 'Client', 'Value': json.dumps(client), 'IsMerge': False}]})}


def server_row(period, *, tax='VAT_VATR', worksheet='WP_VAT', tax_object='WP_VAT_TOT01', process='AUDIT',
               taxpayer=(TAXPAYER_ID, TAXPAYER_TIN, TAXPAYER_NAME), owner_id=None):
    base_id = str(uuid.uuid4())
    return {
        'BaseData': {'AggregateIdentifier': str(uuid.uuid4()), 'RecordId': base_id,
                     'TaxpayerAggregateIdentifier': taxpayer[0], 'TaxpayerTin': taxpayer[1],
                     'TaxpayerName': taxpayer[2], 'TaxReturnType': tax, 'WorkingPaperType': worksheet,
                     'TaxObjectType': tax_object, 'TaxPeriod': period, 'WorkingPaperStatus': 'CREATED',
                     'Currency': 'IDR', 'WorkingPaperData': '{}'},
        'OwnerData': {'RecordId': owner_id or str(uuid.uuid4()), 'BaseDataRecordId': base_id,
                      'BusinessProcess': process, 'WorkingPaperOwner': 'Audit', 'CaseAggregateIdentifier': CASE_ID},
    }


class FakeApi:
    """In-memory stand-in for KkpApi with the observed live server behavior."""

    def __init__(self, *, rows=(), case=None, create_mode='ok', periods=PERIODS):
        self.case_id = CASE_ID
        self.dispatch_attempted = False
        self.case = case_payload() if case is None else case
        self.server = list(rows)
        self.create_mode = create_mode
        self.periods = periods
        self.creates, self.contexts, self.calls = [], [], []
        self.on_list = None
        self.on_create = None

    def read_case(self):
        self.calls.append('case')
        return parse_case(self.case)

    def read_reference(self):
        self.calls.append('reference')
        return parse_reference(reference(), REFERENCE_TYPES)

    def read_periods(self, codes):
        self.calls.append('period')
        group = {'ReferenceDataType': 'PERIOD', 'Details': [p for p in self.periods if p['Code'] in codes]}
        return parse_reference([group], ('PERIOD',))['PERIOD']

    def list_rows(self, *, retry_pre_dispatch=False, for_delete=False):
        self.calls.append('list')
        if self.on_list is not None:
            self.on_list(self)
        return parse_rows(json.loads(json.dumps(self.server)), CASE_ID, for_delete=for_delete)

    def save_working_paper_context(self):
        self.calls.append('context')
        self.contexts.append(True)
        self.case = {**self.case, 'Context': case_payload()['Context']}

    def create(self, payload):
        self.calls.append('create')
        self.dispatch_attempted = True
        self.creates.append(payload)
        if self.on_create is not None:
            self.on_create(self)
        base, owner = payload['BaseData'], payload['OwnerData']
        created = server_row(base['TaxPeriod'], tax=base['TaxReturnType'], worksheet=base['WorkingPaperType'],
                             tax_object=base['TaxObjectType'], owner_id=owner['RecordId'])
        if self.create_mode == 'replaced':
            created['OwnerData']['RecordId'] = str(uuid.uuid4())
        if self.create_mode == 'wrong_row':
            created['BaseData']['TaxObjectType'] = 'WP_VAT_TOT02'
        if self.create_mode in ('ok', 'replaced', 'wrong_row', 'uncertain_created'):
            self.server.append(created)
        return {'rejected': 'rejected', 'uncertain_created': 'uncertain'}.get(self.create_mode, 'ok')

    def wait(self, _milliseconds):
        self.calls.append('wait')
