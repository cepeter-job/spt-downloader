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


def stub_corporate_identity(monkeypatch):
    import coretax_browser
    import coretax_json

    monkeypatch.setattr(coretax_browser, 'verify_detail_url', lambda *a: None)
    monkeypatch.setattr(coretax_browser, 'list_taxpayer_id', lambda url: 'SYNTHETIC-ID')
    monkeypatch.setattr(coretax_json, '_corporate_selected', lambda *a: {})
    monkeypatch.setattr(coretax_json, '_check_corporate_route', lambda *a: None)


def stub_empty_corporate_view(monkeypatch):
    from types import SimpleNamespace

    import coretax_corporate

    stub_corporate_identity(monkeypatch)
    monkeypatch.setattr(coretax_corporate, '_tabs',
                        lambda page: (object(), SimpleNamespace(count=lambda: 0)))


def observe_corporate_worker(page, tmp_path, approved):
    import coretax_corporate
    from spt_desktop import diagnostics

    record = {'list_url': 'https://synthetic.invalid/list', 'record_id': 'SYNTHETIC-ID'}
    with diagnostics.session(tmp_path, 'worker') as log:
        forms = coretax_corporate.observe_forms(
            page, record, ('synthetic', 2025, 'period'), object(), approved_digest=approved)
        assert log.flush()
    return forms


def assert_projection_dispatch_refusal(
        monkeypatch, driver, adapter, record, forms, result, mode, used, *, form_name):
    import pytest

    held_url = corpus.held_detail_url(record)
    page = corpus.HeldDetailPage(held_url)

    class Capture:
        def request_observations(self):
            return []

        def drain(self, **kwargs):
            return {'complete': True, 'reasons': [], 'detail_url': held_url}

        def iter_bodies(self, **kwargs):
            return iter(())

    dom_calls, events = [], []
    sentinel = {'name': 'DOM SENTINEL'}

    def dom(*args, **kwargs):
        dom_calls.append(True)
        return {'sections': [sentinel], 'capture_complete': True, 'attachments': [], 'errors': []}

    def unexpected_financial(*args, **kwargs):
        pytest.fail(f'Incomplete {form_name} reached native publication')

    monkeypatch.setattr(driver, 'observe_corporate_forms', lambda *args, **kwargs: forms)
    monkeypatch.setattr(adapter, 'adapt_corporate_detail', lambda *args, **kwargs: result)
    monkeypatch.setattr(driver, 'capture_detail', dom)
    monkeypatch.setattr(driver, 'capture_financial_detail', unexpected_financial)
    monkeypatch.setattr(driver.diagnostics, 'record', lambda event, **kwargs: events.append((event, kwargs)))
    actual = driver._hybrid_detail(page, record, corpus.SCOPE, None, Capture(), 1, None, detail_source=mode)
    audit = actual['detail_source']
    assert audit['used'] == used and audit['coverage']['complete'] is True
    assert audit['projection']['complete'] is False
    assert dom_calls == ([True] if mode == 'json-first' else [])
    assert actual['sections'] == ([sentinel] if mode == 'json-first' else [])
    assert actual['capture_complete'] is (mode == 'json-first')
    assert any(event == 'detail.source' and data.get('source_reason') == 'projection_incomplete'
               for event, data in events)


def verified_projection_workbook(tmp_path, record, section):
    from copy import deepcopy
    from openpyxl import load_workbook

    import coretax

    record.update(capture_complete=True, sections=[section])
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'inventory_complete': True,
           'complete': True, 'errors': [], 'records': [record]}
    before = deepcopy(section)
    coretax.save_output(run, tmp_path)
    coretax.verify_outputs(run, tmp_path)
    assert section == before
    name, = [n for n in run['output_files'] if n != 'resume.xlsx']
    book = load_workbook(tmp_path / name)
    return run, book


def spy_on_corporate_projection(monkeypatch, driver, adapter):
    from copy import deepcopy

    forms_seen, decoded = [], []
    original_observe, original_adapt = driver.observe_corporate_forms, adapter.adapt_corporate_detail

    def observe(*args, **kwargs):
        forms = original_observe(*args, **kwargs)
        forms_seen.append(deepcopy(forms))
        return forms

    def project(*args, **kwargs):
        result = original_adapt(*args, **kwargs)
        decoded.append(deepcopy(result))
        return result

    monkeypatch.setattr(driver, 'observe_corporate_forms', observe)
    monkeypatch.setattr(adapter, 'adapt_corporate_detail', project)
    return forms_seen, decoded, original_adapt


def record_direct_probe(fixture, request):
    query = request.post_data_json
    fixture.requests.append((request.url, request.method))
    fixture.direct.append(query['First'])
    fixture.direct_queries.append(query)
    return query


def observe_direct_refusal(observer, fixture, page, capture, asset, defect):
    import pytest

    from coretax_json import JsonSafetyError

    def observe():
        return observer.observe_forms(page, fixture.record, corpus.SCOPE, capture,
            approved_digest=fixture.pins[asset], max_pages=1 if defect == 'page-cap' else 1000)

    if defect in ('changed-total', 'changed-total-bad-shape'):
        with pytest.raises(JsonSafetyError, match='total changed'):
            observe()
        return False
    assert observe() is None
    manifest = capture.drain()
    if defect == 'auth':
        assert 'authorization-rejected' in manifest['reasons']
    return True


def assert_catalog_custody(tmp_path, *, record, page_type, detail_url, scope, base, kind, catalog_rows):
    import json

    from coretax_json_capture import DetailJsonCapture, checkpoint_bodies
    from support_json_network import Context, exchange

    context = Context()
    page = page_type(context, detail_url)
    record['detail_url'] = detail_url
    raw = json.dumps({'IsSuccessful': True, 'Payload': catalog_rows}).encode()
    with DetailJsonCapture(context, page, record, scope, tmp_path) as capture:
        response = exchange(context, page, raw=raw, method='GET', url=base + kind)
        capture.bind_detail_page(page)
        saved = capture.drain()
        assert saved['complete'] and saved['counts']['accepted'] == 1
        bodies = list(capture.iter_bodies())
        assert response.reads == 1 and bodies[0]['body'] == raw
        assert checkpoint_bodies(tmp_path, saved, record, scope) == bodies
    return raw


def _catalog_variant_url(base, kind, defect):
    url = base + kind
    if defect == 'encoded':
        return url.replace(kind, '%' + format(ord(kind[0]), '02X') + kind[1:])
    if defect == 'locale':
        return url.replace('/id-ID/', '/en-US/')
    if defect == 'description':
        return base.rsplit('/id-ID/', 1)[0] + '/getdescription'
    suffix = {'batch': ',COUNTRY_CODE', 'checksum': '+SYNTHETIC', 'query': '?SYNTHETIC=1', 'slash': '/'}
    return url + suffix.get(defect, '')


def assert_catalog_transport_refused(
        tmp_path, *, record, page_type, detail_url, scope, base, kind, defect):
    from coretax_json_capture import DetailJsonCapture
    from support_json_network import Context, Frame, Request, Response, exchange

    context = Context()
    page = page_type(context, detail_url)
    url, target, options = _catalog_variant_url(base, kind, defect), page, {}
    if defect == 'post': options['method'] = 'POST'
    elif defect == 'body': options['post'] = {'SYNTHETIC': True}
    elif defect == 'subframe': options['frame'] = Frame(page, parent=page.main_frame)
    elif defect == 'other-tax': record['source_fields']['TaxTypeCode'] = 'VAT_VAT'
    elif defect == 'other-sheet': record['source_fields']['ReturnSheetTypeCode'] = 'VAT_VATR'
    elif defect == 'foreign-tab': target = page_type(context, detail_url)
    # Build the document request before emitting it to the capture.
    if defect == 'resource':
        req = Request(page, url=url, method='GET')
        req.resource_type = 'document'
    with DetailJsonCapture(context, page, record, scope, tmp_path) as capture:
        if defect == 'resource':
            response = Response(req)
            context.emit('request', req)
            context.emit('response', response)
            context.emit('requestfinished', req)
        else:
            response = exchange(context, target, url=url, method=options.pop('method', 'GET'), **options)
        capture.bind_detail_page(page)
        assert capture.drain()['responses'] == []
        assert response.reads == 0 and capture.request_observations() == []
