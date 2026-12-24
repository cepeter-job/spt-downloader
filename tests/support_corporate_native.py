"""Shared synthetic corporate native request, envelope and catalog builders."""
import support_json_corpus as corpus


def request(first, *, record_id=None, period_year=None, rows=10, sort_field='',
            sort_order=1, filters=None, language='id-ID'):
    value = {'ReturnSheetRecordId': record_id if record_id is not None else corpus.RECORD_ID}
    if period_year is not None:
        value['PeriodYear'] = str(period_year)
    value.update({'First': first, 'Rows': rows, 'SortField': sort_field,
                  'SortOrder': sort_order, 'Filters': [] if filters is None else filters,
                  'LanguageId': language})
    return value


def catalog(kind, entries, *, parameter_data=None, as_list=True):
    details = []
    for code, text in entries:
        row = {'Code': code, 'CodeDescription': text, 'ValidFrom': None, 'ValidTo': None}
        if parameter_data is not None:
            row['ParameterData'] = parameter_data
        details.append(row)
    item = {'ReferenceDataType': kind, 'language': 'id-ID', 'Details': details}
    return [item] if as_list else item


def envelope(form, *, model='Normal', extra=None, error_code=None):
    payload = {'TIN': corpus.NPWP, 'PeriodYear': 2025, 'IsDraft': True,
               'ReturnSheetStatusCode': 'SUBMITTED',
               'ReturnSheetModel': 'NORMAL' if model == 'Normal' else 'AMENDMENT',
               'PreviousFormData': None, 'LastSubmittedFormData': None}
    if extra:
        payload.update(extra)
    payload['CurrentFormData'] = corpus.wire(form)
    value = {'IsSuccessful': True}
    if error_code is not None:
        value['ErrorCode'] = error_code
    value['Payload'] = payload
    return value
