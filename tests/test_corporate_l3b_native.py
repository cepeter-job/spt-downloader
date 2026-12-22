"""Native L3-B API-first helpers."""
import json

import pytest

from support_isolated_browser import browser as browser
from test_corporate_l3_projection import LABELS, inputs

import coretax_l3b_native as native


def reply(payload):
    return {'status': 200, 'raw': json.dumps({'IsSuccessful': True, 'Payload': payload})}


@pytest.mark.parametrize('defect', [
    'foreign-origin', 'wrong-status', 'wrong-type', 'wrong-taxpayer', 'missing-taxpayer',
    'invalid-return', 'invalid-aggregate', 'invalid-period', 'zero-year', 'query',
    'fragment', 'other-list', 'invalid-fields', 'trailing-slash', None,
])
def test_reviewed_url_requires_bound_submitted_identity(defect):
    from coretax_json import ORIGIN

    record = {'record_id': 'return-id', 'source_status': 'SPT Dilaporkan',
              'list_url': ORIGIN + '/returnsheets/id-ID/submitted-returnsheets/taxpayer',
              'source_fields': {'TaxTypeCode': 'ICT_RCIT', 'AggregateIdentifier': 'aggregate',
                                'TaxpayerAggregateIdentifier': 'taxpayer', 'TaxPeriodCode': '01122025'}}
    fields = record['source_fields']
    if defect == 'foreign-origin':
        record['list_url'] = record['list_url'].replace(ORIGIN, 'https://example.invalid')
    elif defect == 'wrong-status':
        record['source_status'] = 'other'
    elif defect == 'wrong-type':
        fields['TaxTypeCode'] = 'other'
    elif defect == 'wrong-taxpayer':
        fields['TaxpayerAggregateIdentifier'] = 'other'
    elif defect == 'missing-taxpayer':
        del fields['TaxpayerAggregateIdentifier']
    elif defect == 'invalid-return':
        record['record_id'] = 'a/b'
    elif defect == 'invalid-aggregate':
        fields['AggregateIdentifier'] = 'a/b'
    elif defect == 'invalid-period':
        fields['TaxPeriodCode'] = '012025'
    elif defect == 'zero-year':
        fields['TaxPeriodCode'] = '01120000'
    elif defect == 'query':
        record['list_url'] += '?x=1'
    elif defect == 'fragment':
        record['list_url'] += '#x'
    elif defect == 'other-list':
        record['list_url'] = record['list_url'].replace('submitted-returnsheets', 'draft-returnsheets')
    elif defect == 'invalid-fields':
        record['source_fields'] = []
    elif defect == 'trailing-slash':
        record['list_url'] += '/'
    expected = (ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/taxpayer/'
                'return-id/ICT_RCIT/aggregate?view=true', '2025')
    assert native._reviewed_url(record) == (expected if defect in (None, 'trailing-slash') else None)


def test_name_projection_matches_real_table_js_and_not_python_whitespace(browser):
    import coretax_browser as driver

    # Include the ECMAScript/Python differences, controls and combining text.
    # Only synthetic cells are constructed; no portal traffic.
    names = [
        ('  PT   EXAMPLE  ', 'PT EXAMPLE'),
        ('PT\tEXAMPLE', 'PT EXAMPLE'),
        ('PT\r\nEXAMPLE', 'PT EXAMPLE'),
        ('PT\u00a0EXAMPLE', 'PT EXAMPLE'),
        ('\ufeffPT\u2028\u2029EXAMPLE\ufeff', 'PT EXAMPLE'),
        ('PT\u0085EXAMPLE', 'PT\u0085EXAMPLE'),
        ('PT\u001c\u001d\u001e\u001fEXAMPLE', 'PT\u001c\u001d\u001e\u001fEXAMPLE'),
        ('PT\u200bEXAMPLE', 'PT\u200bEXAMPLE'),
        ('PT e\u0301', 'PT e\u0301'),
        ('PT \uff21', 'PT \uff21'),
        ('pt EXAMPLE', 'pt EXAMPLE'),
        ('\t\u00a0\ufeff', ''),
        ('', ''),
        ('<PT> & EXAMPLE', '<PT> & EXAMPLE'),
    ]
    for code in (9, 10, 11, 12, 13, 28, 29, 30, 31, 32, 133, 160, 5760,
                 6158, *range(8192, 8204), 8232, 8233, 8239, 8287, 12288, 65279):
        char = chr(code)
        raw = char + 'A' + char + 'B' + char
        expected = 'A B' if code in (9, 10, 11, 12, 13, 32, 160, 5760,
                                     *range(8192, 8203), 8232, 8233, 8239, 8287,
                                     12288, 65279) else raw
        names.append((raw, expected))

    context = browser.new_context()
    try:
        page = context.new_page()
        page.set_content('<table><tbody></tbody></table>')
        page.evaluate("""names => {
          const body=document.querySelector('tbody');
          for(const name of names){
            const cell=body.insertRow().insertCell();
            cell.style.whiteSpace='pre';
            const title=document.createElement('span');
            title.className='p-column-title';
            title.textContent='not part of the name';
            const span=document.createElement('span');
            span.textContent=name;
            cell.append(title);
            cell.append(span);
          }
        }""", [raw for raw, _ in names])
        actual = page.locator('table').evaluate(driver.TABLE_JS)['rows']
        assert actual == [[expected] for _, expected in names]
        assert [native._project_dom_name(raw) for raw, _ in names] == [
            expected for _, expected in names]
    finally:
        context.close()


def test_native_l3_name_remains_source_preserving():
    _, pages, _ = inputs()
    raw = {**pages[0]['data'][0], 'Name': ' PRIVATE\t\u00a0NAME '}
    source, = native._payload(reply([raw])['raw'])
    labels = LABELS['TAX_TYPE_BY_OTHER_PARTIES']
    result, _ = native.project_l3_domestic_row(source, 1, labels)
    assert result[1] == raw['Name']
