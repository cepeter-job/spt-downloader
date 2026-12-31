"""Opt-in L9 group reset: exact observed read queries, never shared offsets."""
from coretax_json import JsonSafetyError, _UnsupportedMetadata, _corporate_integer

MODE = 'observed-group-size-v1'
SIZES = (10, 50, 100)
QUERY_KEYS = {'ReturnSheetRecordId', 'GroupType', 'First', 'Rows', 'SortField',
              'SortOrder', 'Filters', 'LanguageId'}


def valid_query(query, record_id, group):
    return (isinstance(query, dict) and set(query) == QUERY_KEYS
            and query['ReturnSheetRecordId'] == record_id and query['GroupType'] == group
            and type(query['Rows']) is int and query['Rows'] in SIZES
            and type(query['First']) is int and query['First'] >= 0
            and query['First'] % query['Rows'] == 0 and query['SortField'] == ''
            and type(query['SortOrder']) is int and query['SortOrder'] == 1
            and query['Filters'] == [] and query['LanguageId'] == 'id-ID')


def page_shape(query, payload, *, expected_total=None):
    """Classify an original page, preserving null vs empty and rejecting overflow."""
    if not isinstance(payload, dict) or set(payload) != {'Data', 'TotalRecords', 'Index'} or payload['Index'] is not None:
        raise _UnsupportedMetadata('unsupported_l9_initialization_payload')
    total = _corporate_integer(payload['TotalRecords'])
    if not 0 <= total <= 10000:
        raise _UnsupportedMetadata('unsupported_l9_initialization_total')
    if expected_total is not None and total != expected_total:
        raise JsonSafetyError('Corporate L9 group total changed during initialization')
    data = [] if payload['Data'] is None and total == 0 else payload['Data']
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise _UnsupportedMetadata('unsupported_l9_initialization_data')
    if any('GroupType' in row and row['GroupType'] != query['GroupType'] for row in data):
        raise JsonSafetyError('Corporate L9 group row identity contradicts request')
    first, size = query['First'], query['Rows']
    stale = first > 0 and first >= total
    if stale and data or not stale and first + len(data) > total:
        raise JsonSafetyError('Corporate L9 group page rows exceed declared total')
    if len(data) != (0 if stale else min(size, total - first)):
        raise _UnsupportedMetadata('incomplete_l9_initialization_page')
    return total, stale


def same_group_query(query, seed):
    return (valid_query(query, seed['ReturnSheetRecordId'], seed['GroupType'])
            and all(query[k] == seed[k] for k in QUERY_KEYS - {'First'}))


def plan(query, total, max_pages):
    if type(max_pages) is not int or max_pages <= 0:
        return None
    offsets = range(0, max(total, 1), query['Rows'])
    if len(offsets) > min(max_pages, 1000):
        return None
    return [{**query, 'First': first} for first in offsets]
