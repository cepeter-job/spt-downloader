"""Synthetic hybrid collector contracts; execute on GitHub Windows only.

Keep real source decoding, capture events, manifests and checkpoint reads. Only
browser navigation/DOM observation and financial network I/O are substituted.
"""
from copy import deepcopy
import hashlib
import inspect
import json
from pathlib import Path

import pytest

import coretax_browser as driver
import coretax_json as native
import support_browser_protocol as protocol
import support.support_financial_evidence as financial
import support_json_corpus as corpus

from support_json_hybrid import DOM_SECTIONS, PRIMARY_REQUEST, Scenario, StopRequested, collector

def checkpoint_reader():
    parameter = inspect.signature(driver.read_detail_checkpoint).parameters.get('detail_source')
    assert parameter is not None, 'Missing checkpoint source validation: intentional feature RED'
    assert parameter.default == 'dom'
    return driver.read_detail_checkpoint


def source_fields(result):
    return [row for section in result['records'][0]['sections']
            for table in section.get('tables', []) for row in table['rows']]


def test_default_dom_does_not_enter_private_capture(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch, mode='dom')
    result = driver.collect_details(case.page, case.run, tmp_path)
    assert result['complete'] is True
    assert result['records'][0]['sections'] == DOM_SECTIONS
    assert len(case.dom_calls) == 1
    assert not case.observation_calls
    assert not (tmp_path / 'returns' / 'json').exists()
    case.assert_closed()


@pytest.mark.parametrize('mode', ['', 'JSON-FIRST', 'json', ' dom ', None, True, 1, {}])
def test_invalid_collector_mode_precedes_directories_browser_and_run_mutation(tmp_path, mode):
    target = collector()
    run = {'npwp': corpus.NPWP, 'year': 2025, 'year_basis': 'period', 'records': []}
    original = deepcopy(run)
    folder = tmp_path / 'must-not-exist'
    class ForbiddenPage:
        def __getattribute__(self, key):
            raise AssertionError('Invalid mode reached browser access')
    with pytest.raises(ValueError):
        target(ForbiddenPage(), run, folder, detail_source=mode)
    assert not folder.exists() and run == original


def test_real_capture_and_decoder_supply_json_sections_without_dom_value_capture(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch)
    import coretax_json_capture as capture_module
    real_adapter, real_stream = native.adapt_corporate_detail, capture_module.DetailJsonCapture.iter_bodies
    adapted, streams, packets = [], [], []
    def stream(capture, *args, **kwargs):
        streams.append(capture)
        for packet in real_stream(capture, *args, **kwargs):
            packets.append(packet['context']['sha256'])
            yield packet
    def adapt(bodies, record, scope, observed_forms, *, accept_financial_statement=None):
        adapted.append((record, scope, deepcopy(observed_forms)))
        return real_adapter(bodies, record=record, scope=scope, observed_forms=observed_forms,
                            accept_financial_statement=accept_financial_statement)
    monkeypatch.setattr(capture_module.DetailJsonCapture, 'iter_bodies', stream)
    monkeypatch.setattr(native, 'adapt_corporate_detail', adapt)
    monkeypatch.setattr(driver, 'adapt_corporate_detail', adapt, raising=False)
    result = case.collect()
    # Final aggregation now replays the held source before reusing the checkpoint.
    assert len(streams) == 1 and len(adapted) == 2
    assert adapted[0] == (case.record, corpus.SCOPE, case.forms)
    assert adapted[1][0]['record_id'] == corpus.RECORD_ID
    assert adapted[1][1:] == (corpus.SCOPE, case.forms)
    assert packets == [hashlib.sha256(case.page.exchanges[0]['raw']).hexdigest()]
    assert result['complete'] is True and result['errors'] == []
    assert case.dom_calls == []
    assert case.observation_calls == [corpus.RECORD_ID]
    assert len(case.pdf_calls) == 1
    assert ['/MainFormData/NetIncomeBeforeTax', 'number', '123.4500'] in source_fields(result)
    mode = result['records'][0]['detail_source']
    assert mode['requested'] == 'json-first' and mode['used'] == 'json' and mode['version'] == 1
    capture = mode['capture']
    manifest = json.loads((tmp_path / capture['manifest']).read_text(encoding='utf-8'))
    assert capture['manifest_sha256'] == hashlib.sha256((tmp_path / capture['manifest']).read_bytes()).hexdigest()
    assert manifest['record_id'] == corpus.RECORD_ID and manifest['scope'] == corpus.SCOPE
    assert len(manifest['responses']) == 1 and case.page.body_responses[0].reads == 1
    assert (tmp_path / manifest['responses'][0]['relative_path']).read_bytes() == case.page.exchanges[0]['raw']
    case.assert_closed()


def test_incomplete_json_grid_falls_back_as_one_record_without_blocking_error(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch)
    request = {'ReturnSheetRecordId': corpus.RECORD_ID, 'GroupType': 'Group 1',
               'First': 0, 'Rows': 10, 'SortField': '', 'SortOrder': 1, 'Filters': {}, 'LanguageId': 'id-ID'}
    endpoint = corpus.ORIGIN + '/returnsheet/api/loadcit/l9-table-1-grid'
    case.forms[0]['grids'] = [{'name': 'SYNTHETIC L9 GROUP', 'endpoint': endpoint,
                               'pages': [{'request_json': request, 'offset': 0}]}]
    raw = corpus.wire({'IsSuccessful': True, 'Payload': {
        'Data': [corpus.source_row() for _ in range(10)], 'TotalRecords': 60, 'Index': None}}).encode()
    case.page.exchanges.append({'url': endpoint, 'post': request, 'raw': raw})
    result = case.collect()
    assert result['complete'] is True and result['errors'] == []
    assert result['records'][0]['sections'] == DOM_SECTIONS
    assert len(case.dom_calls) == 1
    mode = result['records'][0]['detail_source']
    assert mode['used'] == 'dom' and 'incomplete_corporate_grid_source' in mode['reason']
    assert not any('/MainFormData/' in str(row) for row in source_fields(result))
    case.assert_closed()


def test_unknown_native_masa_retains_audited_whole_dom_fallback(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch, tax_kind='PPN',
                    raw=b'{"IsSuccessful":true,"Payload":{"UnknownNativeMasa":[]}}')
    result = case.collect()
    assert result['complete'] is True and result['errors'] == []
    assert result['records'][0]['sections'] == DOM_SECTIONS and len(case.dom_calls) == 1
    mode = result['records'][0]['detail_source']
    assert mode['requested'] == 'json-first' and mode['used'] == 'dom' and mode['reason']
    assert case.pdf_calls == []
    case.assert_closed()


@pytest.mark.parametrize('failure', ['foreign_record', 'http401', 'http403', 'secret_body'])
def test_unsafe_source_never_uses_dom_or_publishes_complete(tmp_path, monkeypatch, failure):
    collector()
    form = corpus.current_form()
    status = 200
    if failure == 'foreign_record':
        form['ReturnSheetRecordIdentifier'] = corpus.FOREIGN_ID
    if failure == 'secret_body':
        form['MainFormData']['password'] = 'SYNTHETIC-NOT-A-CREDENTIAL'
    if failure.startswith('http'):
        status = int(failure[4:])
    case = Scenario(tmp_path, monkeypatch, raw=corpus.primary(form)['body'], status=status)
    with pytest.raises(native.JsonSafetyError):
        case.collect()
    assert case.dom_calls == [] and case.pdf_calls == []
    assert case.run['complete'] is False and not case.record.get('capture_complete')
    assert case.record.get('sections', []) == []
    case.assert_closed()


def test_stop_during_body_read_does_not_trigger_dom_and_releases_capture(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch)
    case.cancel_on_body = True
    with pytest.raises(StopRequested):
        case.collect()
    assert case.dom_calls == [] and case.pdf_calls == []
    assert not case.record.get('capture_complete') and case.run['complete'] is False
    case.assert_closed()


def test_fresh_foreign_row_rejected_before_private_capture_or_view(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch)
    case.page.rows[0]['TaxpayerAggregateIdentifier'] = corpus.FOREIGN_ID
    result = case.collect()
    assert result['complete'] is False and case.page.view_calls == 0
    assert case.dom_calls == [] and case.observation_calls == [] and case.pdf_calls == []
    assert not (tmp_path / 'returns' / 'json').exists()
    assert not any(case.page.context.listeners.values())


def test_json_eligibility_does_not_complete_a_failed_financial_download(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch, financial_complete=False)
    result = case.collect()
    assert result['complete'] is False and result['errors']
    assert result['records'][0]['detail_source']['used'] == 'json'
    assert result['records'][0]['capture_complete'] is False
    assert result['records'][0]['attachments'][0]['status'] == 'PARTIAL'
    assert case.dom_calls == [] and len(case.pdf_calls) == 1
    assert ['/MainFormData/NetIncomeBeforeTax', 'number', '123.4500'] in source_fields(result)
    case.assert_closed()


@pytest.mark.parametrize('mutation', ['version', 'requested_mode', 'used_source', 'manifest_hash', 'body_bytes'])
def test_json_checkpoint_rejects_changed_source_descriptor_or_custody(tmp_path, monkeypatch, mutation):
    collector()
    reader = checkpoint_reader()
    case = Scenario(tmp_path, monkeypatch)
    result = case.collect()
    assert result['complete'] is True and result['records'][0]['detail_source']['used'] == 'json'
    checkpoint = tmp_path / 'returns' / '0001.json'
    saved = json.loads(checkpoint.read_text(encoding='utf-8'))
    mode = saved['detail_source']
    if mutation == 'version':
        mode['version'] = 999
    elif mutation == 'requested_mode':
        mode['requested'] = 'JSON-FIRST'
    elif mutation == 'used_source':
        mode['used'] = 'csv'
    elif mutation == 'manifest_hash':
        mode['capture']['manifest_sha256'] = '0' * 64
    else:
        manifest = json.loads((tmp_path / mode['capture']['manifest']).read_text())
        body = tmp_path / manifest['responses'][0]['relative_path']
        raw = body.read_bytes()
        changed = raw.replace(b'SYNTHETIC COMPANY', b'CHANGED!! COMPANY')
        assert len(changed) == len(raw) and changed != raw
        body.write_bytes(changed)
    checkpoint.write_text(json.dumps(saved), encoding='utf-8')
    with pytest.raises((native.JsonSafetyError, RuntimeError, ValueError)):
        reader(checkpoint, result['records'][0], corpus.SCOPE, detail_source='json-first')


def test_compatible_json_checkpoint_reuses_sections_without_new_browser_or_pdf(tmp_path, monkeypatch):
    collector()
    checkpoint_reader()
    case = Scenario(tmp_path, monkeypatch)
    result = case.collect()
    original_sections = deepcopy(result['records'][0]['sections'])
    checkpoint = tmp_path / 'returns' / '0001.json'
    saved_bytes = checkpoint.read_bytes()
    second = Scenario(tmp_path, monkeypatch)
    resumed = second.collect()
    assert resumed['complete'] is True and second.page.navigated == []
    assert second.dom_calls == second.pdf_calls == second.observation_calls == []
    assert resumed['records'][0]['sections'] == original_sections
    assert checkpoint.read_bytes() == saved_bytes


def test_reused_dom_checkpoint_malformed_source_reason_keeps_worker_progress_bounded(
        tmp_path, monkeypatch):
    collector()
    reader = checkpoint_reader()
    case = Scenario(tmp_path, monkeypatch, mode='json-first')
    case.forms = []
    result = case.collect()
    assert result['complete'] is True
    assert result['records'][0]['detail_source']['used'] == 'dom'
    checkpoint = tmp_path / 'returns' / '0001.json'
    saved = json.loads(checkpoint.read_text(encoding='utf-8'))
    saved['detail_source']['source_reason'] = []
    checkpoint.write_text(json.dumps(saved), encoding='utf-8')
    second = Scenario(tmp_path, monkeypatch, mode='json-first')
    second.forms = []
    resumed = second.collect()
    assert resumed['complete'] is True and second.page.navigated == []
    restored = reader(checkpoint, resumed['records'][0], corpus.SCOPE, detail_source='json-first')
    assert restored['detail_source']['source_reason'] == []
    from spt_desktop import worker
    from spt_desktop.event_messages import annotate_message
    from spt_desktop.events import Progress
    emitted = []
    progress = Progress('synthetic-checkpoint-reuse', emitted.append)
    worker._report_detail_fallback(progress, restored, 1, 1, 1, 'json-first', set())
    assert len(emitted) == 1
    coded = annotate_message(emitted[0], 'export')
    assert coded['message_code'] == 'progress.detail_fallback'


@pytest.mark.parametrize('defect', [
    'historical', 'version', 'manifest-binding', 'missing-observation',
    'changed-projection', 'missing-contract', 'changed-evidence', 'claimed-complete',
])
def test_corporate_checkpoint_replays_current_contract_before_reuse(tmp_path, monkeypatch, defect):
    case = Scenario(tmp_path, monkeypatch)
    result = case.collect()
    assert result['complete'] is True
    checkpoint = tmp_path / 'returns' / '0001.json'
    saved = json.loads(checkpoint.read_text(encoding='utf-8'))
    audit = saved['detail_source']
    registry = audit['corporate_registry']
    if defect == 'historical':
        audit.pop('corporate_registry')
    elif defect == 'version':
        registry['version'] = 0
    elif defect == 'manifest-binding':
        registry['manifest_sha256'] = '0' * 64
    elif defect == 'missing-observation':
        registry['forms'][0].pop('projection')
    elif defect == 'changed-projection':
        saved['sections'][0]['fields'].pop()
    elif defect == 'missing-contract':
        audit['json']['field_contracts'].pop('Induk')
    elif defect == 'changed-evidence':
        audit['json']['projections'][0]['values'].pop()
    elif defect == 'claimed-complete':
        audit['projection']['complete'] = False
    checkpoint.write_text(json.dumps(saved), encoding='utf-8')
    original = checkpoint.read_bytes()
    with pytest.raises(native.JsonSafetyError):
        driver.read_detail_checkpoint(checkpoint, result['records'][0], corpus.SCOPE,
                                      detail_source='json-first')
    assert checkpoint.read_bytes() == original


def test_corporate_checkpoint_cannot_restore_retired_provider_pins(tmp_path, monkeypatch):
    from coretax_build_pins import DECEMBER_7_CORPORATE_BUILDS, load_build_pins
    from coretax_json_capture import checkpoint_bodies

    case = Scenario(tmp_path, monkeypatch)
    route = (f'{corpus.ORIGIN}/returnsheets/id-ID/corporate-income-tax-return/'
             f'{corpus.TAXPAYER_ID}/{corpus.RECORD_ID}/ICT_RCIT/{corpus.AGGREGATE_ID}?view=true')
    case.page.popup.url = route
    case.forms[0]['projection'] = corpus.induk_projection(route)
    result = case.collect()
    assert result['complete'] is True
    checkpoint = tmp_path / 'returns' / '0001.json'
    saved = json.loads(checkpoint.read_text(encoding='utf-8'))
    audit = saved['detail_source']
    manifest_ref = audit['capture']['manifest']
    manifest_path = tmp_path / manifest_ref
    manifest = json.loads(manifest_path.read_bytes())
    identity = {key: manifest[key] for key in ('attempt', 'record_id', 'source_url', 'detail_url')}
    manifest['clock_interval'] = {
        'attempt': identity['attempt'], 'start_ms': 0, 'end_ms': 1, 'timezone': 'Asia/Jakarta',
    }
    manifest['component_lifetime'] = {
        **identity, 'kind': 'corporate-submitted-spa-v1', 'transition_count': 1,
        'same_document': True, 'source_owner': True, 'detail_owner': True,
    }
    pins = load_build_pins()
    current_builds = {url: pins[url] for url in native._current_corporate_reference_sources()}
    providers = manifest['corporate_reference_providers'] = {
        **identity, 'kind': 'corporate-reference-providers-v1',
        'builds': current_builds,
    }

    def write_fixture():
        manifest_bytes = json.dumps(manifest).encode('utf-8')
        manifest_path.write_bytes(manifest_bytes)
        digest = hashlib.sha256(manifest_bytes).hexdigest()
        audit['capture'] = {**manifest, 'manifest': manifest_ref, 'manifest_sha256': digest}
        audit['corporate_registry']['manifest_sha256'] = digest
        checkpoint.write_text(json.dumps(saved), encoding='utf-8')
        return manifest_bytes

    write_fixture()
    packets = checkpoint_bodies(tmp_path, audit['capture'], saved, corpus.SCOPE)
    assert len(packets) == 1
    assert packets[0]['context']['component_lifetime'] == manifest['component_lifetime']
    assert packets[0]['context']['corporate_reference_providers']['builds'] == current_builds

    providers['builds'] = DECEMBER_7_CORPORATE_BUILDS
    manifest_bytes = write_fixture()
    original = checkpoint.read_bytes()

    with pytest.raises(native.JsonSafetyError, match='Captured corporate reference providers are invalid'):
        driver.read_detail_checkpoint(checkpoint, result['records'][0], corpus.SCOPE,
                                      detail_source='json-first')
    assert checkpoint.read_bytes() == original
    assert manifest_path.read_bytes() == manifest_bytes


@pytest.mark.parametrize('mode', ['dom', 'json-first'])
def test_old_dom_checkpoint_remains_readable_and_is_not_relabelled_json(tmp_path, monkeypatch, mode):
    target = collector()
    reader = checkpoint_reader()
    monkeypatch.setattr(driver, 'wait_idle', lambda page, **kwargs: None)
    run = protocol.run_fixture()
    protocol.write_checkpoint(tmp_path, run['records'][0])
    path = tmp_path / 'returns' / '0001.json'
    original = path.read_bytes()
    page = protocol.SourcePage()
    result = target(page, run, tmp_path, detail_source=mode)
    assert result['complete'] is True and page.navigated == []
    assert result['records'][0]['sections'][0]['name'] == 'Synthetic saved section'
    assert path.read_bytes() == original
    saved = reader(path, run['records'][0], corpus.SCOPE, detail_source=mode)
    assert saved.get('detail_source', {}).get('used', 'dom') == 'dom'


@pytest.mark.parametrize('target', ['manifest', 'body'])
def test_capture_checkpoint_rejects_escape_before_reading_outside_path(tmp_path, monkeypatch, target):
    collector()
    reader = checkpoint_reader()
    case = Scenario(tmp_path, monkeypatch)
    assert case.collect()['complete'] is True
    checkpoint = tmp_path / 'returns' / '0001.json'
    saved = json.loads(checkpoint.read_text(encoding='utf-8'))
    descriptor = saved['detail_source']['capture']
    manifest_path = tmp_path / descriptor['manifest']
    manifest_bytes = manifest_path.read_bytes()
    manifest = json.loads(manifest_bytes)
    outside = tmp_path.parent / (tmp_path.name + '-outside-' + target + '.json')
    if target == 'manifest':
        outside.write_bytes(manifest_bytes)
        descriptor['manifest'] = '../' + outside.name
    else:
        outside.write_bytes((tmp_path / manifest['responses'][0]['relative_path']).read_bytes())
        manifest['responses'][0]['relative_path'] = '../' + outside.name
        changed = json.dumps(manifest).encode()
        manifest_path.write_bytes(changed)
        descriptor['manifest_sha256'] = hashlib.sha256(changed).hexdigest()
    checkpoint.write_text(json.dumps(saved), encoding='utf-8')
    import builtins
    import io
    import os
    from contextlib import contextmanager
    import coretax_json_capture as capture_module
    from spt_desktop import output_windows as custody
    accessed = []
    def guard(path):
        if isinstance(path, (str, bytes, os.PathLike)) and Path(os.fsdecode(path)).resolve() == outside.resolve():
            accessed.append(path)
            raise AssertionError('Checkpoint escaped the declared job directory')
    real_open, real_builtin, real_io, real_locked = Path.open, builtins.open, io.open, custody.locked_file
    def safe_open(path, *args, **kwargs):
        guard(path)
        return real_open(path, *args, **kwargs)
    def safe_builtin(path, *args, **kwargs):
        guard(path)
        return real_builtin(path, *args, **kwargs)
    def safe_io(path, *args, **kwargs):
        guard(path)
        return real_io(path, *args, **kwargs)
    @contextmanager
    def safe_locked(path, *args, **kwargs):
        guard(path)
        with real_locked(path, *args, **kwargs) as stream:
            yield stream
    monkeypatch.setattr(Path, 'open', safe_open)
    monkeypatch.setattr(builtins, 'open', safe_builtin)
    monkeypatch.setattr(io, 'open', safe_io)
    monkeypatch.setattr(custody, 'locked_file', safe_locked)
    monkeypatch.setattr(capture_module, 'locked_file', safe_locked)
    monkeypatch.setattr(driver, 'locked_file', safe_locked, raising=False)
    with pytest.raises((native.JsonSafetyError, RuntimeError, ValueError)):
        reader(checkpoint, case.record, corpus.SCOPE, detail_source='json-first')
    assert accessed == []


def test_interrupted_checkpoint_commit_preserves_previous_partial_bytes(tmp_path, monkeypatch):
    collector()
    checkpoint_reader()
    first = Scenario(tmp_path, monkeypatch, financial_complete=False)
    assert first.collect()['complete'] is False
    checkpoint = tmp_path / 'returns' / '0001.json'
    previous = checkpoint.read_bytes()
    retry = Scenario(tmp_path, monkeypatch)
    import os
    actual_replace = os.replace
    commits = []
    def replace(source, target, *args, **kwargs):
        if Path(target) == checkpoint:
            commits.append((source, target))
            raise OSError('SYNTHETIC CHECKPOINT COMMIT INTERRUPTION')
        return actual_replace(source, target, *args, **kwargs)
    monkeypatch.setattr(os, 'replace', replace)
    try:
        result = retry.collect()
    except OSError:
        assert retry.run['complete'] is False
    else:
        assert result['complete'] is False
    assert commits, 'Checkpoint was written without atomic publication'
    assert checkpoint.read_bytes() == previous
    assert not list(checkpoint.parent.glob('*.tmp'))
    retry.assert_closed()


def test_partial_json_financial_checkpoint_is_retried_and_not_stuck_partial(tmp_path, monkeypatch):
    collector()
    checkpoint_reader()
    first = Scenario(tmp_path, monkeypatch, financial_complete=False)
    initial = first.collect()
    assert initial['complete'] is False and initial['records'][0]['detail_source']['used'] == 'json'
    second = Scenario(tmp_path, monkeypatch)
    result = second.collect()
    assert result['complete'] is True and len(second.pdf_calls) == 1
    assert result['records'][0]['attachments'][0]['status'] == 'COMPLETE'
    item = result['records'][0]['attachments'][0]
    assert (tmp_path / item['relative_path']).read_bytes() == financial.PDF
    second.assert_closed()


@pytest.mark.parametrize('mutation', ['missing', 'same_size_changed'])
def test_complete_json_checkpoint_does_not_trust_pdf_metadata_without_intact_bytes(tmp_path, monkeypatch, mutation):
    collector()
    checkpoint_reader()
    first = Scenario(tmp_path, monkeypatch)
    result = first.collect()
    assert result['complete'] is True
    item = result['records'][0]['attachments'][0]
    pdf = tmp_path / item['relative_path']
    if mutation == 'missing':
        pdf.unlink()
    else:
        previous = pdf.read_bytes()
        changed = previous.replace(b'1 0 obj', b'9 0 obj')
        assert len(changed) == len(previous) and changed != previous
        pdf.write_bytes(changed)
    second = Scenario(tmp_path, monkeypatch)
    try:
        resumed = second.collect()
    except (native.JsonSafetyError, RuntimeError, ValueError):
        assert second.run['complete'] is False
    else:
        if resumed['complete']:
            assert len(second.pdf_calls) == 1, 'Unverified COMPLETE PDF metadata was reused'
            assert pdf.read_bytes() == financial.PDF
        else:
            assert resumed['errors']
    assert second.dom_calls == [], 'A PDF custody error cannot silently switch data source'



def test_later_unsafe_packet_is_not_hidden_by_an_earlier_safe_ineligible_packet(tmp_path, monkeypatch):
    collector()
    case = Scenario(tmp_path, monkeypatch, raw=b'{"IsSuccessful":true,"Payload":{}}')
    foreign = corpus.current_form()
    foreign['ReturnSheetRecordIdentifier'] = corpus.FOREIGN_ID
    case.page.exchanges.append({'raw': corpus.primary(foreign)['body'], 'url': corpus.PRIMARY_URL,
                                'post': deepcopy(PRIMARY_REQUEST)})
    with pytest.raises(native.JsonSafetyError):
        case.collect()
    assert case.run['complete'] is False and not case.record.get('capture_complete')
    assert case.dom_calls == [] and case.pdf_calls == []
    case.assert_closed()


def test_dom_request_does_not_silently_reuse_json_sections_from_a_different_mode(tmp_path, monkeypatch):
    collector()
    checkpoint_reader()
    first = Scenario(tmp_path, monkeypatch)
    assert first.collect()['complete'] is True
    second = Scenario(tmp_path, monkeypatch, mode='dom')
    try:
        result = second.collect()
    except (native.JsonSafetyError, RuntimeError, ValueError):
        assert second.run['complete'] is False
    else:
        assert result['complete'] is True
        assert len(second.dom_calls) == 1 and result['records'][0]['sections'] == DOM_SECTIONS
        assert result['records'][0]['detail_source']['used'] == 'dom'


@pytest.mark.parametrize('missing_grid', [False, True], ids=['native-detail', 'dom-detail-fallback'])
def test_verified_primary_financial_statement_reaches_attachment_discovery(tmp_path, monkeypatch, missing_grid):
    form = corpus.current_form()
    document = {
        'DocumentId': 'SYNTHETIC_FINANCIAL_ID',
        'DocumentAggregateIdentifier': 'SYNTHETIC_FINANCIAL_AGGREGATE',
        'DocumentType': 'CIT_DOC_001',
        'FileName': 'synthetic-financial.pdf',
        'CreationDate': '2025-01-01',
    }
    form['FinancialStatement'] = [document]
    form['OtherDocuments'] = [dict(document, FileName='synthetic-unrelated.pdf')]
    case = Scenario(tmp_path, monkeypatch, raw=corpus.primary(form)['body'])
    if missing_grid:
        case.forms[0]['grids'] = [{
            'name': 'SYNTHETIC UNLOADED GRID',
            'endpoint': corpus.ORIGIN + '/returnsheet/api/loadcit/l9-table-1-grid',
            'pages': [{'request_json': {'First': 0}, 'offset': 0}],
        }]
    result = case.collect()
    assert result['complete'] is True
    assert result['records'][0]['detail_source']['used'] == ('dom' if missing_grid else 'json')
    assert len(case.pdf_calls) == 1
    assert case.pdf_calls[0].get('financial_statement') == {
        'document_url': corpus.FRAME_URL, 'filenames': ('synthetic-financial.pdf',),
    }
    assert 'financial_statement' not in result['records'][0]['detail_source']
    assert case.page.body_responses[0].reads == 1
    case.assert_closed()


@pytest.mark.parametrize('bad_source', ['empty', 'duplicate', 'failed-response', 'path', 'non-pdf',
                                        'audit-opinion', 'other-numbered'])
def test_unusable_financial_statement_retains_ordinary_discovery(tmp_path, monkeypatch, bad_source):
    form = corpus.current_form()
    document = {
        'DocumentId': 'SYNTHETIC_ID',
        'DocumentAggregateIdentifier': 'SYNTHETIC_AGGREGATE',
        'DocumentType': 'CIT_DOC_001',
        'FileName': 'synthetic-financial.pdf',
        'CreationDate': '2025-01-01',
    }
    form['FinancialStatement'] = {
        'empty': [], 'duplicate': [document, dict(document, DocumentId='SYNTHETIC_ID_2')],
        'failed-response': [document],
        'path': [dict(document, FileName='synthetic/synthetic-financial.pdf')],
        'non-pdf': [dict(document, FileName='synthetic-financial.xlsx')],
        'audit-opinion': [dict(document, DocumentType='CIT_DOC_003')],
        'other-numbered': [dict(document, DocumentType='CIT_DOC_002')],
    }[bad_source]
    wire = json.loads(corpus.primary(form)['body'])
    if bad_source == 'failed-response':
        wire['IsSuccessful'] = False
    case = Scenario(tmp_path, monkeypatch, raw=json.dumps(wire).encode())
    result = case.collect()
    assert result['complete'] is True
    assert len(case.pdf_calls) == 1
    assert 'financial_statement' not in case.pdf_calls[0]
    case.assert_closed()
