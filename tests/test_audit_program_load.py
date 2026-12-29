"""Synthetic coverage of Audit Program live-load packets and controller start."""

import copy

import pytest


CASE_URL = (
    'https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
    '00000000-0000-4000-8000-000000000001'
)


def draft():
    from spt_desktop.audit_program import AuditDraft, AuditPosition, WORKING_PAPERS

    paper = WORKING_PAPERS[0]
    return AuditDraft(
        case_url=CASE_URL,
        document_version='Normal',
        purpose='Menguji Kepatuhan',
        period_start='2025-01',
        period_end='2025-12',
        working_papers=(paper,),
        positions=(AuditPosition(paper, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01'),),
    )


class _FakeRequests:
    def __init__(self, folder, requests_seen, reply):
        self.folder = folder
        self._requests_seen = requests_seen
        self._reply = reply

    def request(self, kind, packet, percent, *, timeout=600):
        self._requests_seen.append((kind, packet, percent, timeout))
        return self._reply(packet)


class _FakeContext:
    def __init__(self, closed, error=None):
        self._closed = closed
        self._error = error

    def close(self):
        self._closed.append(True)
        if self._error is not None:
            raise self._error


class _FakePage:
    def __init__(self, page, url, check_cancel):
        self.case_id = '00000000-0000-4000-8000-000000000001'

    def frame_ids(self):
        return ('00000000-0000-4000-8000-000000000002',
                '00000000-0000-4000-8000-000000000003')


class _FakeApi:
    def __init__(self, portal, check_cancel, case_id):
        pass

    def routing_binding(self, sub_process_id):
        return ('00000000-0000-4000-8000-000000000004',
                '00000000-0000-4000-8000-000000000003')

    def view(self, sub_process_id, workflow_step_id):
        from test_audit_program_payload import view_payload

        return view_payload()


def test_load_packet_round_trips_one_draft():
    from spt_desktop.audit_program import draft_to_record, load_packet_draft

    original = draft()
    packet = {'step': 'loaded', 'draft': draft_to_record(original)}
    assert load_packet_draft(packet) == original
    guarded = {**packet, 'digest': 'a' * 64, 'overlay': {},
               'catalog_digest': 'b' * 64}
    assert load_packet_draft(guarded) == original
    with pytest.raises(ValueError):
        load_packet_draft({'step': 'other', 'draft': packet['draft']})
    with pytest.raises(ValueError):
        load_packet_draft({'step': 'loaded', 'draft': {**packet['draft'], 'extra': True}})
    with pytest.raises(ValueError):
        load_packet_draft({**packet, 'digest': 'a' * 64})
    with pytest.raises(ValueError):
        load_packet_draft({**packet, 'overlay': {}})
    with pytest.raises(ValueError):
        load_packet_draft({**packet, 'digest': 'nothex', 'overlay': {},
                           'catalog_digest': 'b' * 64})
    with pytest.raises(ValueError):
        load_packet_draft({**packet, 'digest': 'a' * 64, 'overlay': []})
    with pytest.raises(ValueError):
        load_packet_draft({**packet, 'digest': 'a' * 64, 'overlay': {}})
    with pytest.raises(ValueError):
        load_packet_draft({**packet, 'digest': 'a' * 64, 'overlay': {},
                           'catalog_digest': 'nothex'})


def test_load_packet_validates_optional_lampiran_identities():
    from spt_desktop.audit_program import draft_to_record, load_packet_draft

    original = draft()
    packet = {'step': 'loaded', 'draft': draft_to_record(original)}
    identity = {
        'document_number': 'SYNTHETIC-1',
        'filename': 'loaded.pdf',
        'aggregate_id': '00000000-0000-4000-8000-0000000000a1',
        'fingerprint': 'a' * 64,
    }
    assert load_packet_draft({**packet, 'lampirans': [identity]}) == original
    for bad in (
            None, 'row', [None], [{}], [{'document_number': 'A'}],
            [{'document_number': 'A', 'filename': 'a.pdf', 'aggregate_id': 'not-a-guid',
              'fingerprint': 'a' * 64, 'extra': True}],
            [{key: value for key, value in identity.items() if key != 'fingerprint'}],
            [{**identity, 'fingerprint': 'not-a-digest'}],
            [{'document_number': '', 'filename': 'a.pdf',
              'aggregate_id': identity['aggregate_id'], 'fingerprint': 'a' * 64}],
            [{'document_number': 'A', 'filename': '../a.pdf',
              'aggregate_id': identity['aggregate_id'], 'fingerprint': 'a' * 64}],
            [identity, {**identity, 'document_number': 'SYNTHETIC-2'}]):
        with pytest.raises(ValueError):
            load_packet_draft({**packet, 'lampirans': bad})


def _lampiran_row(aggregate, document='SYNTHETIC-1', filename='loaded.pdf'):
    return {
        'DocumentNumber': document,
        'SupportingDocumentName': filename,
        'SupportingDocumentAggregateIdentifier': aggregate,
    }


def _lampiran_identity(row):
    from spt_desktop.audit_program_payload import lampiran_row_fingerprint

    return {
        'document_number': row['DocumentNumber'],
        'filename': row['SupportingDocumentName'],
        'aggregate_id': row['SupportingDocumentAggregateIdentifier'],
        'fingerprint': lampiran_row_fingerprint(row),
    }


def test_controller_validates_optional_lampiran_deletions_in_save_reply(tmp_path):
    import copy

    from spt_desktop.audit_program import catalog_digest, draft_to_record
    from spt_desktop.audit_program_catalog import load_bundled_catalog, save_catalog
    from spt_desktop.controller import _validate_audit_program_save_reply

    request = {'case_url': CASE_URL}
    expected_case = (CASE_URL, CASE_URL.rsplit('/', 1)[-1].lower())
    record = draft_to_record(draft())
    identity = {
        'document_number': 'SYNTHETIC-1',
        'filename': 'loaded.pdf',
        'aggregate_id': '00000000-0000-4000-8000-0000000000a1',
        'fingerprint': 'a' * 64,
    }
    base = {'confirm': True, 'draft': record,
            'catalog_digest': catalog_digest(load_bundled_catalog())}
    assert _validate_audit_program_save_reply(base, request, tmp_path, expected_case) == 1
    assert _validate_audit_program_save_reply(
        {**base, 'lampiran_deletions': [identity]}, request, tmp_path, expected_case) == 1
    for bad in (
            'bad', [{}], [{'document_number': 'A'}],
            [{'document_number': 'A', 'filename': 'a.pdf', 'aggregate_id': 'bad',
              'fingerprint': 'a' * 64}],
            [{**identity, 'fingerprint': 'bad'}],
            [identity, identity]):
        with pytest.raises(ValueError, match='save reply'):
            _validate_audit_program_save_reply(
                {**base, 'lampiran_deletions': bad}, request, tmp_path, expected_case)
    with pytest.raises(ValueError, match='save reply'):
        _validate_audit_program_save_reply(
            {**base, 'lampiran_deletions': [identity], 'extra': True},
            request, tmp_path, expected_case)
    with pytest.raises(ValueError, match='save reply'):
        _validate_audit_program_save_reply(
            {'confirm': True, 'draft': record}, request, tmp_path, expected_case)
    changed = copy.deepcopy(load_bundled_catalog())
    changed['techniques']['AUDIT_TECHNIQUES_10'] = 'Wawancara'
    changed['techniques']['AUDIT_TECHNIQUES_14'] = 'Wawancara lama'
    save_catalog(tmp_path, changed)
    with pytest.raises(ValueError, match='catalog'):
        _validate_audit_program_save_reply(base, request, tmp_path, expected_case)


def test_controller_starts_audit_program_with_background_mode(tmp_path, monkeypatch):
    from spt_desktop.controller import JobController

    calls = []
    controller = JobController(tmp_path, lambda _event: None)

    def start_worker(arguments, browser, headless, operation, *, start_payload=None):
        calls.append((arguments, browser, headless, operation, start_payload))
        return 'synthetic-audit'

    monkeypatch.setattr(controller, '_start_worker', start_worker)
    assert controller.start_audit_program(
        CASE_URL, 'chrome', False, account='SYNTHETIC_ACCOUNT') == 'synthetic-audit'
    assert calls == [
        (['--audit-program'], 'chrome', False, 'audit_program',
         {'url': CASE_URL, 'account': 'SYNTHETIC_ACCOUNT'}),
    ]
    with pytest.raises(ValueError):
        controller.start_audit_program('https://example.com/case', 'msedge', True)
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', 'yes')
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, account='   ')
    digest = 'a' * 64
    assert controller.start_audit_program(
        CASE_URL, 'msedge', True, account='SYNTHETIC_ACCOUNT', save=True,
        digest=digest, overlay={}) == 'synthetic-audit'
    assert calls[-1] == (
        ['--audit-program'], 'msedge', True, 'audit_program',
        {'url': CASE_URL, 'account': 'SYNTHETIC_ACCOUNT', 'mode': 'save',
         'digest': digest, 'overlay': {}})
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, save='yes')
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, sync_catalog=True, save=True)
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, save=True)
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, save=True,
                                       digest='nothex', overlay={})
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, save=True,
                                       digest=digest, overlay=[])
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, sync_catalog=True,
                                       digest=digest, overlay={})


def _load_api_for(view_factory):
    class _LoadApi(_FakeApi):
        def view(self, sub_process_id, workflow_step_id):
            if view_factory is not None:
                return view_factory()
            return super().view(sub_process_id, workflow_step_id)

    return _LoadApi


def _run_worker_load(monkeypatch, tmp_path, reply, *, draft_error=None, view_factory=None):
    from contextlib import contextmanager
    from spt_desktop import audit_program_load as load
    from spt_desktop.audit_program import draft_to_record

    original = draft()
    events = []
    requests_seen = []
    closed = []
    folder = tmp_path / 'requests'
    folder.mkdir()

    @contextmanager
    def fake_profile(root, kind):
        yield tmp_path / 'profile'

    @contextmanager
    def fake_ca(playwright):
        yield object()

    def fake_auth(playwright, profile, browser, headless, emit, check_cancel, *, account=None):
        return _FakeContext(closed), object()

    def fake_draft(payload, url, catalog=None):
        if draft_error is not None:
            raise draft_error
        return original

    def fake_record(*args, **kwargs):
        return None

    def no_cancel():
        pass

    def fake_playwright():
        return object()

    monkeypatch.setattr(load, 'temporary_profile', fake_profile)
    monkeypatch.setattr(load, 'system_ca_manager', fake_ca)
    monkeypatch.setattr(load, 'authenticate_owned', fake_auth)
    monkeypatch.setattr(load, 'AuditProgramPage', _FakePage)
    monkeypatch.setattr(load, 'AuditProgramApi', _load_api_for(view_factory))
    monkeypatch.setattr(load, 'draft_from_view_payload', fake_draft)
    monkeypatch.setattr(load.diagnostics, 'record', fake_record)
    code = load.run_audit_program_load(
        {'url': CASE_URL, 'account': ''}, tmp_path, 'synthetic-job', 'msedge', True,
        events.append, no_cancel, _FakeRequests(folder, requests_seen, reply),
        playwright_factory=fake_playwright)
    return code, events, requests_seen, closed, draft_to_record(
        original, require_positions=False, require_papers=False)


def test_worker_load_delivers_one_validated_draft_without_write(tmp_path, monkeypatch):
    from spt_desktop.audit_program import catalog_digest
    from spt_desktop.audit_program_catalog import load_bundled_catalog
    from spt_desktop.audit_program_payload import overlay_digest, overlay_snapshot
    from spt_desktop.kkp_plan import preview_digest
    from test_audit_program_payload import view_payload

    code, events, requests_seen, closed, record = _run_worker_load(
        monkeypatch, tmp_path,
        lambda packet: {'received': True, 'digest': preview_digest(packet)})
    assert code == 0
    assert requests_seen == [
        ('audit_program', {'step': 'loaded', 'draft': record,
                           'digest': overlay_digest(view_payload()),
                           'overlay': overlay_snapshot(view_payload()),
                           'lampirans': [],
                           'catalog_digest': catalog_digest(load_bundled_catalog())},
         5, 600),
    ]
    assert closed == [True]
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'COMPLETE'
    assert events[-1]['percent'] == 100
    assert events[-1]['stage'] == 'audit_program'
    assert not (tmp_path / 'requests').exists()


def test_worker_load_carries_only_well_formed_unique_lampiran_identities(
        tmp_path, monkeypatch):
    from test_audit_program_payload import view_payload
    from spt_desktop.kkp_plan import preview_digest

    first = _lampiran_row('00000000-0000-4000-8000-0000000000a1')
    second = _lampiran_row('00000000-0000-4000-8000-0000000000A2',
                           document='SYNTHETIC-2', filename='second.pdf')
    second_lower = {**second, 'SupportingDocumentAggregateIdentifier':
                    second['SupportingDocumentAggregateIdentifier'].lower()}
    ambiguous = _lampiran_row('00000000-0000-4000-8000-0000000000a3',
                              document='SYNTHETIC-3', filename='third.pdf')

    def factory():
        payload = view_payload()
        payload['Data']['Lampirans'] = [
            first,
            second_lower,
            ambiguous,
            {**ambiguous, 'DocumentNumber': 'DUPLICATE-AGGREGATE'},
            {'DocumentNumber': 'LEGACY-1', 'SupportingDocumentName': 'legacy.pdf'},
            {'DocumentNumber': 'BAD-GUID', 'SupportingDocumentName': 'bad.pdf',
             'SupportingDocumentAggregateIdentifier': 'not-a-guid'},
        ]
        return payload

    code, events, requests_seen, closed, _ = _run_worker_load(
        monkeypatch, tmp_path,
        lambda packet: {'received': True, 'digest': preview_digest(packet)},
        view_factory=factory)
    assert code == 0 and closed == [True]
    assert requests_seen[0][1]['lampirans'] == [
        _lampiran_identity(first),
        _lampiran_identity(second_lower),
    ]


def test_worker_load_reports_cancelled_when_editor_declines(tmp_path, monkeypatch):
    code, events, requests_seen, closed, _ = _run_worker_load(
        monkeypatch, tmp_path, lambda packet: {'received': False})
    assert code == 4
    assert len(requests_seen) == 1
    assert closed == [True]
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'CANCELLED'
    assert events[-1]['percent'] == 5


def test_worker_load_progress_message_uses_reviewed_code(tmp_path, monkeypatch):
    from spt_desktop.event_messages import annotate_message
    from spt_desktop.kkp_plan import preview_digest

    code, events, _, closed, _ = _run_worker_load(
        monkeypatch, tmp_path,
        lambda packet: {'received': True, 'digest': preview_digest(packet)})
    assert code == 0 and closed == [True]
    progress = next(event for event in events if event['type'] == 'progress')
    assert progress['message'] == 'Memuat data Program Pemeriksaan dari Coretax…'
    assert annotate_message(progress, 'audit_program')['message_code'] == (
        'audit_program.loading')


def test_worker_load_mapping_refusal_points_operator_at_sync(tmp_path, monkeypatch):
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.event_messages import annotate_message

    code, events, requests_seen, closed, _ = _run_worker_load(
        monkeypatch, tmp_path, lambda packet: {'received': True, 'digest': 'x'},
        draft_error=AuditProgramRefused('mapping'))
    assert code == 3
    assert closed == [True]
    assert requests_seen == []
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Jenis SPT atau pilihan referensi tidak dikenal. '
        'Jalankan Sync Data Coretax untuk memperbarui daftar referensi.')
    assert annotate_message(events[-1], 'audit_program')['message_code'] == (
        'audit_program.mapping_blocked')


def test_controller_refuses_packet_for_another_case(tmp_path):
    from dataclasses import replace
    import io
    from types import SimpleNamespace
    from spt_desktop.audit_program import draft_to_record
    from spt_desktop.controller import JobController
    from spt_desktop.interaction import _write_message

    controller = JobController(tmp_path, lambda _event: None)
    job_id = 'synthetic-audit'
    request_id = 'a' * 32
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = job_id
    controller.process = SimpleNamespace(poll=lambda: None, stdin=io.StringIO())
    controller._pending_request = (job_id, 'audit_program', request_id)
    controller._audit_program_case = (CASE_URL, CASE_URL.rsplit('/', 1)[-1].lower())
    wrong = replace(draft(), case_url=CASE_URL[:-1] + '2')
    packet = {'step': 'loaded',
              'draft': draft_to_record(wrong, require_positions=False, require_papers=False)}
    _write_message(tmp_path / 'jobs' / job_id, job_id, request_id, packet)
    event = {'job_id': job_id, 'type': 'audit_program_required', 'request_id': request_id}
    with pytest.raises(ValueError, match='case'):
        controller.read_request(event)


def _reference_groups():
    from spt_desktop.audit_program_api import WORKING_PAPER_SPECS
    from spt_desktop.audit_program_catalog import (
        POSITION_REFERENCE_TYPES, REFERENCE_TYPES, load_bundled_catalog,
    )

    entries = load_bundled_catalog()
    groups = [
        {'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None, 'ParameterData': None}
            for code, caption in entries[section].items()
        ]}
        for section, kind in REFERENCE_TYPES.items()
    ]
    prefixes = {spec.code: f'EWS_{spec.account_prefix}_'
                for spec in WORKING_PAPER_SPECS}
    for paper, kind in POSITION_REFERENCE_TYPES.items():
        prefix = prefixes[paper]
        groups.append({'ReferenceDataType': kind, 'Details': [
            {'Code': code, 'CodeDescription': caption, 'ValidTo': None,
             'ParameterData': None}
            for code, caption in entries['position_codes'].items()
            if code.startswith(prefix)
        ]})
    return groups


def test_controller_starts_audit_program_catalog_sync(tmp_path, monkeypatch):
    from spt_desktop.controller import JobController

    calls = []
    controller = JobController(tmp_path, lambda _event: None)

    def start_worker(arguments, browser, headless, operation, *, start_payload=None):
        calls.append((arguments, browser, headless, operation, start_payload))
        return 'synthetic-sync'

    monkeypatch.setattr(controller, '_start_worker', start_worker)
    assert controller.start_audit_program(
        CASE_URL, 'msedge', True, account='SYNTHETIC_ACCOUNT', sync_catalog=True) == 'synthetic-sync'
    assert calls == [
        (['--audit-program'], 'msedge', True, 'audit_program',
         {'url': CASE_URL, 'account': 'SYNTHETIC_ACCOUNT', 'mode': 'sync_catalog'}),
    ]
    with pytest.raises(ValueError):
        controller.start_audit_program(CASE_URL, 'msedge', True, sync_catalog='yes')


def _run_worker_sync(tmp_path, monkeypatch, *, check_cancel=None, close_error=None):
    from contextlib import contextmanager
    from spt_desktop import audit_program_load as load

    events = []
    closed = []
    folder = tmp_path / 'requests'
    folder.mkdir()

    class SyncApi:
        def __init__(self, portal, check_cancel, case_id):
            pass

        def read_reference(self):
            from spt_desktop.audit_program_catalog import REFERENCE_TYPE_NAMES, parse_reference

            return parse_reference(_reference_groups(), REFERENCE_TYPE_NAMES)

    @contextmanager
    def fake_profile(root, kind):
        yield tmp_path / 'profile'

    @contextmanager
    def fake_ca(playwright):
        yield object()

    def fake_auth(playwright, profile, browser, headless, emit, check_cancel, *, account=None):
        return _FakeContext(closed, close_error), object()

    def no_cancel():
        pass

    def fake_playwright():
        return object()

    monkeypatch.setattr(load, 'temporary_profile', fake_profile)
    monkeypatch.setattr(load, 'system_ca_manager', fake_ca)
    monkeypatch.setattr(load, 'authenticate_owned', fake_auth)
    monkeypatch.setattr(load, 'AuditProgramPage', _FakePage)
    monkeypatch.setattr(load, 'AuditProgramApi', SyncApi)
    monkeypatch.setattr(load.diagnostics, 'record', lambda *args, **kwargs: None)
    code = load.run_audit_program_load(
        {'url': CASE_URL, 'account': '', 'mode': 'sync_catalog'}, tmp_path, 'synthetic-sync',
        'msedge', True, events.append, check_cancel or no_cancel,
        _FakeRequests(folder, [], lambda packet: {}), playwright_factory=fake_playwright)
    return code, events, closed


def _sync_staged_file(tmp_path):
    return tmp_path / 'jobs' / 'synthetic-sync' / 'audit-program-catalog.staged.json'


def test_worker_sync_stages_catalog_without_write_until_commit(tmp_path, monkeypatch):
    from spt_desktop.audit_program_catalog import commit_staged_catalog, load_catalog

    code, events, closed = _run_worker_sync(tmp_path, monkeypatch)
    assert code == 0
    assert closed == [True]
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'COMPLETE'
    assert events[-1]['percent'] == 100
    assert events[-1]['stage'] == 'audit_program'
    assert _sync_staged_file(tmp_path).is_file()
    assert not (tmp_path / 'audit-program-catalog.json').exists()
    assert not (tmp_path / 'requests').exists()

    commit_staged_catalog(tmp_path, 'synthetic-sync')
    assert not _sync_staged_file(tmp_path).exists()
    assert load_catalog(tmp_path)['working_papers']


def test_worker_sync_stop_before_publication_preserves_catalog(tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled
    from spt_desktop.audit_program_catalog import load_bundled_catalog, save_catalog

    save_catalog(tmp_path, load_bundled_catalog())
    published = tmp_path / 'audit-program-catalog.json'
    before = published.read_bytes()
    calls = []

    def stop_after_stage():
        calls.append(True)
        if len(calls) > 1:
            raise CaptureCancelled('Stop requested')

    code, events, closed = _run_worker_sync(
        tmp_path, monkeypatch, check_cancel=stop_after_stage)
    assert code == 4
    assert closed == [True]
    assert events[-1]['status'] == 'CANCELLED'
    assert published.read_bytes() == before
    assert not _sync_staged_file(tmp_path).exists()


def test_worker_sync_close_failure_preserves_catalog(tmp_path, monkeypatch):
    from spt_desktop.audit_program_catalog import load_bundled_catalog, save_catalog

    save_catalog(tmp_path, load_bundled_catalog())
    published = tmp_path / 'audit-program-catalog.json'
    before = published.read_bytes()
    code, events, closed = _run_worker_sync(
        tmp_path, monkeypatch, close_error=OSError('synthetic close failure'))
    assert code == 3
    assert closed == [True]
    assert events[-1]['status'] == 'BLOCKED'
    assert published.read_bytes() == before
    assert not _sync_staged_file(tmp_path).exists()


def _finish_sync_controller(tmp_path, events, *, job_id='synthetic-sync', exit_code=0,
                            cancel=False):
    import io
    from types import SimpleNamespace
    from spt_desktop.controller import JobController

    controller = JobController(tmp_path, events.append)
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = job_id
    controller._audit_program_sync = True
    controller._audit_program_case = (CASE_URL, CASE_URL.rsplit('/', 1)[-1].lower())
    controller._percent = 90
    controller.process = SimpleNamespace(
        returncode=exit_code, poll=lambda: exit_code, stdin=io.StringIO(),
        stdout=None, stderr=None)
    controller._terminal = {
        'job_id': job_id, 'type': 'terminal', 'stage': 'audit_program',
        'status': 'COMPLETE', 'percent': 100, 'output': None,
        'message': 'Daftar referensi selesai.',
    }
    if cancel:
        controller._cancel.set()
    controller._finish(exit_code)
    return controller


def test_controller_publishes_staged_catalog_only_after_verified_complete(tmp_path):
    from spt_desktop.audit_program_catalog import (
        load_bundled_catalog, load_catalog, save_catalog, stage_catalog,
    )

    seed = load_bundled_catalog()
    save_catalog(tmp_path, seed)
    changed = load_bundled_catalog()
    changed['methods']['AUDIT_METHODS_01'] = 'Langsung setelah sinkron'
    stage_catalog(tmp_path, 'synthetic-sync', changed)
    events = []
    _finish_sync_controller(tmp_path, events)
    assert events[-1]['status'] == 'COMPLETE'
    assert load_catalog(tmp_path)['methods']['AUDIT_METHODS_01'] == 'Langsung setelah sinkron'
    assert not _sync_staged_file(tmp_path).exists()


def test_controller_stopped_or_rejected_sync_preserves_catalog(tmp_path):
    from spt_desktop.audit_program_catalog import (
        load_bundled_catalog, save_catalog, stage_catalog,
    )

    seed = load_bundled_catalog()
    save_catalog(tmp_path, seed)
    published = tmp_path / 'audit-program-catalog.json'
    before = published.read_bytes()
    changed = load_bundled_catalog()
    changed['methods']['AUDIT_METHODS_01'] = 'Langsung setelah sinkron'

    for label, options in (
            ('stopped', {'cancel': True}),
            ('exit mismatch', {'exit_code': 1})):
        job = f'synthetic-{label.replace(" ", "-")}'
        stage_catalog(tmp_path, job, changed)
        events = []
        _finish_sync_controller(
            tmp_path, events, job_id=job, exit_code=options.get('exit_code', 0),
            cancel=options.get('cancel', False))
        assert events[-1]['status'] in ('CANCELLED', 'ERROR')
        assert published.read_bytes() == before
        assert not (tmp_path / 'jobs' / job / 'audit-program-catalog.staged.json').exists()


class _SaveApi:
    saved = []
    views = []
    view_payload = None
    readback_mismatch = False
    readback_document_mismatch = False
    readback_detail_drift = None
    readback_taxpayer = None
    readback_tin = None
    readback_protected = False
    save_outcome = 'ok'
    view_drift = None
    consent_drift = None

    def __init__(self, portal, check_cancel, case_id):
        self.dispatch_attempted = False

    def routing_binding(self, sub_process_id):
        return ('00000000-0000-4000-8000-000000000004',
                '00000000-0000-4000-8000-000000000003')

    def view(self, sub_process_id, workflow_step_id):
        self.views.append((sub_process_id, workflow_step_id))
        if not self.saved:
            payload = self.view_payload()
            if self.view_drift is not None:
                self.view_drift(payload)
            if len(self.views) == 2 and self.consent_drift is not None:
                self.consent_drift(payload)
            return payload
        readback = {**self.view_payload(), 'Data': copy.deepcopy(self.saved[-1]['Data'])}
        if self.readback_mismatch:
            readback['Data']['StartTaxablePeriod'] = '01012024'
            readback['Data']['EndTaxablePeriod'] = '12122024'
        if self.readback_document_mismatch:
            readback['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] = []
        if self.readback_detail_drift is not None:
            self.readback_detail_drift(readback['Data'])
        if self.readback_taxpayer is not None:
            readback['Data']['Taxpayer'] = self.readback_taxpayer
        if self.readback_tin is not None:
            readback['Data']['Tin'] = self.readback_tin
        if self.readback_protected:
            readback['Data']['Lampirans'] = [
                {'DocumentNumber': 'SYNTHETIC-CHANGED',
                 'SupportingDocumentName': 'Changed protected row'},
            ]
        return readback

    def save(self, payload):
        self.saved.append(payload)
        self.dispatch_attempted = True
        return self.save_outcome


def _run_worker_save(monkeypatch, tmp_path, *, confirm=True, save_outcome='ok',
                     readback_mismatch=False, documents=None,
                     readback_document_mismatch=False, readback_detail_drift=None,
                     readback_taxpayer=None, detail_rows=None,
                     readback_tin=None, readback_protected=False, close_error=None,
                     view_drift=None, consent_drift=None, reply_draft=None,
                     reply_deletions=None, view_factory=None, changed_catalog=None,
                     reply_catalog_digest=None):
    tmp_path.mkdir(parents=True, exist_ok=True)
    from contextlib import contextmanager
    from test_audit_program_payload import (
        CASE_URL as PAYLOAD_CASE_URL, draft as payload_draft, view_payload,
    )
    from spt_desktop import audit_program_load as load
    from spt_desktop.audit_program import catalog_digest, draft_to_record
    from spt_desktop.audit_program_catalog import load_catalog, save_catalog
    from spt_desktop.audit_program_payload import overlay_digest, overlay_snapshot

    assert PAYLOAD_CASE_URL == CASE_URL
    authoritative = payload_draft()
    if documents is not None:
        authoritative = payload_draft(documents_to_borrow=documents)
    if detail_rows is not None:
        from dataclasses import replace

        authoritative = replace(authoritative, detail_rows=detail_rows)
    record = draft_to_record(authoritative)
    events, requests_seen, self_closed = [], [], []
    folder = tmp_path / 'requests'
    folder.mkdir(parents=True)

    @contextmanager
    def fake_profile(root, kind):
        yield tmp_path / 'profile'

    @contextmanager
    def fake_ca(playwright):
        yield object()

    def fake_auth(playwright, profile, browser, headless, emit, check_cancel, *, account=None):
        return _FakeContext(self_closed, close_error), object()

    class ConfiguredApi(_SaveApi):
        saved = []
        views = []
        readback_mismatch = False
        readback_document_mismatch = False
        readback_detail_drift = None
        readback_taxpayer = None
        readback_tin = None
        readback_protected = False
        save_outcome = 'ok'
        view_drift = None
        consent_drift = None

    payload_source = view_factory if view_factory is not None else view_payload
    ConfiguredApi.saved = []
    ConfiguredApi.views = []
    ConfiguredApi.view_payload = staticmethod(payload_source)
    ConfiguredApi.readback_mismatch = readback_mismatch
    ConfiguredApi.readback_document_mismatch = readback_document_mismatch
    ConfiguredApi.readback_detail_drift = (
        staticmethod(readback_detail_drift)
        if readback_detail_drift is not None else None)
    ConfiguredApi.readback_taxpayer = readback_taxpayer
    ConfiguredApi.readback_tin = readback_tin
    ConfiguredApi.readback_protected = readback_protected
    ConfiguredApi.save_outcome = save_outcome
    ConfiguredApi.view_drift = staticmethod(view_drift) if view_drift is not None else None
    ConfiguredApi.consent_drift = (
        staticmethod(consent_drift) if consent_drift is not None else None)
    reply_payload = {
        'confirm': True,
        'draft': reply_draft if reply_draft is not None else record,
        'catalog_digest': (reply_catalog_digest if reply_catalog_digest is not None
                           else catalog_digest(load_catalog(tmp_path))),
    } if confirm else {'confirm': False}
    if confirm and reply_deletions is not None:
        reply_payload['lampiran_deletions'] = reply_deletions
    if changed_catalog is not None:
        save_catalog(tmp_path, changed_catalog)

    def no_cancel():
        pass

    def fake_playwright():
        return object()

    monkeypatch.setattr(load, 'temporary_profile', fake_profile)
    monkeypatch.setattr(load, 'system_ca_manager', fake_ca)
    monkeypatch.setattr(load, 'authenticate_owned', fake_auth)
    monkeypatch.setattr(load, 'AuditProgramPage', _FakePage)
    monkeypatch.setattr(load, 'AuditProgramApi', ConfiguredApi)
    monkeypatch.setattr(load.diagnostics, 'record', lambda *args, **kwargs: None)
    baseline = payload_source()
    code = load.run_audit_program_load(
        {'url': CASE_URL, 'account': '', 'mode': 'save',
         'digest': overlay_digest(baseline), 'overlay': overlay_snapshot(baseline)},
        tmp_path, 'synthetic-save',
        'msedge', True, events.append, no_cancel,
        _FakeRequests(folder, requests_seen, lambda _packet: reply_payload),
        playwright_factory=fake_playwright)
    return code, events, requests_seen, ConfiguredApi.saved, ConfiguredApi.views, self_closed


def test_worker_post_saves_confirms_and_reads_back(tmp_path, monkeypatch):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path)
    assert code == 0 and closed == [True]
    assert requests_seen[0][0] == 'audit_program_save'
    assert requests_seen[0][1] == {
        'step': 'confirm_save', 'case_url': CASE_URL,
        'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
        'diff': {'added': 0, 'removed': 0, 'changed': 0}}
    assert requests_seen[0][2] == 60 and requests_seen[0][3] == 60
    assert len(saved) == 1 and saved[0]['RequestingAction'] == 'Save'
    assert len(views) == 3
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'COMPLETE'
    assert events[-1]['percent'] == 100
    assert events[-1]['message'] == 'Program Pemeriksaan berhasil diposting ke Coretax.'
    assert not (tmp_path / 'requests').exists()


def test_worker_post_deletes_staged_lampiran_rows_and_verifies_readback(
        tmp_path, monkeypatch):
    from test_audit_program_payload import view_payload

    removed = _lampiran_row('00000000-0000-4000-8000-0000000000a1')
    kept = _lampiran_row('00000000-0000-4000-8000-0000000000a2',
                         document='SYNTHETIC-2', filename='kept.pdf')
    legacy = {'DocumentNumber': 'LEGACY-1', 'SupportingDocumentName': 'legacy.pdf'}
    other = _lampiran_row('00000000-0000-4000-8000-0000000000a3',
                          document='SYNTHETIC-3', filename='other.pdf')

    def factory():
        payload = view_payload()
        payload['Data']['Lampirans'] = [copy.deepcopy(removed), copy.deepcopy(kept),
                                         copy.deepcopy(legacy), copy.deepcopy(other)]
        return payload

    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, view_factory=factory,
        reply_deletions=[_lampiran_identity(removed)])
    assert code == 0 and closed == [True]
    assert requests_seen[0][1] == {
        'step': 'confirm_save', 'case_url': CASE_URL,
        'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
        'diff': {'added': 0, 'removed': 0, 'changed': 0}}
    assert len(saved) == 1 and len(views) == 3
    assert saved[0]['Data']['Lampirans'] == [kept, legacy, other]
    assert events[-1]['status'] == 'COMPLETE'


@pytest.mark.parametrize('drift', ['view_drift', 'consent_drift'])
def test_worker_post_refuses_stale_lampiran_identity_without_write(
        tmp_path, monkeypatch, drift):
    from test_audit_program_payload import view_payload

    removed = _lampiran_row('00000000-0000-4000-8000-0000000000a1')

    def factory():
        payload = view_payload()
        payload['Data']['Lampirans'] = [copy.deepcopy(removed)]
        return payload

    def rename_after_load(payload):
        if payload['Data']['Lampirans']:
            payload['Data']['Lampirans'][0]['SupportingDocumentName'] = 'renamed.pdf'

    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, view_factory=factory, **{drift: rename_after_load},
        reply_deletions=[_lampiran_identity(removed)])
    assert code == 3 and closed == [True]
    assert saved == []
    assert len(views) == (1 if drift == 'view_drift' else 2)
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum posting.')


@pytest.mark.parametrize('drift', ['view_drift', 'consent_drift'])
def test_worker_post_refuses_target_row_supporting_document_change(
        tmp_path, monkeypatch, drift):
    from test_audit_program_payload import view_payload

    removed = _lampiran_row('00000000-0000-4000-8000-0000000000a1')
    removed['SupportingDocument'] = 'loaded.pdf'
    identity = _lampiran_identity(removed)

    def factory():
        payload = view_payload()
        payload['Data']['Lampirans'] = [copy.deepcopy(removed)]
        return payload

    def change_supporting_document(payload):
        if payload['Data']['Lampirans']:
            payload['Data']['Lampirans'][0]['SupportingDocument'] = 'changed.pdf'

    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, view_factory=factory,
        **{drift: change_supporting_document}, reply_deletions=[identity])
    assert code == 3 and closed == [True]
    assert saved == []
    assert len(views) == (1 if drift == 'view_drift' else 2)
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum posting.')


@pytest.mark.parametrize('deletions', [
    'bad', [{}], [{'document_number': 'A', 'filename': 'a.pdf', 'aggregate_id': 'bad',
                   'fingerprint': 'a' * 64}],
    [_lampiran_identity(_lampiran_row('00000000-0000-4000-8000-0000000000a1')),
     _lampiran_identity(_lampiran_row('00000000-0000-4000-8000-0000000000A1',
                                      document='SYNTHETIC-2'))],
])
def test_worker_post_refuses_malformed_lampiran_deletions_before_write(
        tmp_path, monkeypatch, deletions):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, reply_deletions=deletions)
    assert code == 3 and closed == [True]
    assert len(requests_seen) == 1 and saved == [] and len(views) == 1
    assert events[-1]['status'] == 'BLOCKED'


def test_worker_post_deletion_readback_drift_is_partial(tmp_path, monkeypatch):
    from test_audit_program_payload import view_payload

    removed = _lampiran_row('00000000-0000-4000-8000-0000000000a1')
    kept = _lampiran_row('00000000-0000-4000-8000-0000000000a2',
                         document='SYNTHETIC-2', filename='kept.pdf')

    def factory():
        payload = view_payload()
        payload['Data']['Lampirans'] = [copy.deepcopy(removed), copy.deepcopy(kept)]
        return payload

    # A readback whose Lampirans differ from the post-removal rows is PARTIAL.
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, view_factory=factory,
        readback_protected=True, reply_deletions=[_lampiran_identity(removed)])
    assert code == 2 and events[-1]['status'] == 'PARTIAL'
    assert len(saved) == 1 and len(views) == 3


def test_worker_post_refuses_duplicate_draft_until_repaired(tmp_path, monkeypatch):
    """A duplicate consent draft is refused with a clear reason before any
    write; after the operator removes the duplicate, the same posting
    succeeds."""
    import shutil

    from test_audit_program_payload import draft as payload_draft
    from spt_desktop.audit_program import draft_to_record

    record = draft_to_record(payload_draft())
    duplicate = {**record, 'positions': record['positions'] * 2}
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, reply_draft=duplicate)
    assert code == 3 and closed == [True]
    assert saved == [] and len(views) == 1
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'BLOCKED'
    assert 'pos ganda' in events[-1]['message']

    shutil.rmtree(tmp_path / 'requests', ignore_errors=True)
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, reply_draft=record)
    assert code == 0 and closed == [True]
    assert len(saved) == 1
    assert events[-1]['status'] == 'COMPLETE'


def test_worker_post_overlays_borrow_documents_and_verifies_readback(tmp_path, monkeypatch):
    from spt_desktop.audit_program import AuditDocument

    document = AuditDocument('Synthetic book', 'Synthetic remark')
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, documents=(document,))
    assert code == 0 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert saved[0]['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] == [
        {'DocumentRequiredBasedOnAuditProgram': 'Synthetic book',
         'Remark': 'Synthetic remark'},
    ]
    assert events[-1]['status'] == 'COMPLETE'

    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path / 'mismatch-document', documents=(document,),
        readback_document_mismatch=True)
    assert code == 2 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert events[-1]['status'] == 'PARTIAL'


def test_worker_post_maps_borrow_document_caption_to_code_and_verifies_readback(
        tmp_path, monkeypatch):
    from spt_desktop.audit_program import AuditDocument, borrow_document_label

    code_value = 'AUDIT_DATA_REQUEST_ADR01'
    document = AuditDocument(borrow_document_label(code_value), 'Synthetic remark')
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, documents=(document,))
    assert code == 0 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert saved[0]['Data']['NamaBukuCatatanDanDokumenYangDipinjams'] == [
        {'DocumentRequiredBasedOnAuditProgram': code_value,
         'Remark': 'Synthetic remark'},
    ]
    assert events[-1]['status'] == 'COMPLETE'


@pytest.mark.parametrize(('drift', 'label'), [
    (lambda data: data.__setitem__(
        'DetailTujuanTeknikDanProsedurPemeriksaans', []), 'missing'),
    (lambda data: data['DetailTujuanTeknikDanProsedurPemeriksaans'][0].__setitem__(
        'ActivityPurpose', 'Changed purpose'), 'changed'),
    (lambda data: data['DetailTujuanTeknikDanProsedurPemeriksaans'].append(
        {'ActivityPurpose': 'Extra purpose', 'AuditTechniques1s': [],
         'AuditProcedures1': None}), 'extra'),
])
def test_worker_post_readback_must_match_detail_rows(
        tmp_path, monkeypatch, drift, label):
    from spt_desktop.audit_program import AuditDetail

    loaded_rows = (AuditDetail('Loaded purpose', 'Wawancara', 'Loaded procedure'),)
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path / label, detail_rows=loaded_rows,
        readback_detail_drift=drift)
    assert code == 2 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert saved[0]['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'] == [
        {'ActivityPurpose': 'Loaded purpose',
         'AuditTechniques1s': ['AUDIT_TECHNIQUES_14'],
         'AuditProcedures1': 'Loaded procedure'},
    ]
    assert events[-1]['status'] == 'PARTIAL'
    assert events[-1]['message'].startswith(
        'Hasil posting Program Pemeriksaan belum dapat dipastikan.')


def test_worker_post_preserves_loaded_detail_rows_and_readback_drift_is_partial(
        tmp_path, monkeypatch):
    """Loaded Detail Tujuan rows round-trip through the editable draft and
    payload overlay; any readback drift is PARTIAL."""
    from spt_desktop.audit_program import AuditDetail

    def reorder(data):
        data['DetailTujuanTeknikDanProsedurPemeriksaans'][0][
            'AuditTechniques1s'] = ['AUDIT_TECHNIQUES_10', 'AUDIT_TECHNIQUES_14']

    loaded_rows = (AuditDetail('Loaded purpose', 'Wawancara; Konfirmasi',
                               'Loaded procedure'),)
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, detail_rows=loaded_rows,
        readback_detail_drift=reorder)
    assert code == 2 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert saved[0]['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'][0][
        'AuditTechniques1s'] == ['AUDIT_TECHNIQUES_14', 'AUDIT_TECHNIQUES_10']
    assert events[-1]['status'] == 'PARTIAL'


def test_worker_post_refuses_catalog_drift_before_dispatch(
        tmp_path, monkeypatch):
    import copy

    from spt_desktop.audit_program import AuditDetail
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    old_catalog = load_bundled_catalog()
    changed = copy.deepcopy(old_catalog)
    changed['techniques']['AUDIT_TECHNIQUES_10'] = 'Wawancara'
    changed['techniques']['AUDIT_TECHNIQUES_14'] = 'Wawancara lama'
    loaded_rows = (AuditDetail('Loaded purpose', 'Wawancara', 'Loaded procedure'),)
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, detail_rows=loaded_rows,
        changed_catalog=changed)
    assert code == 3 and closed == [True]
    assert saved == [] and len(views) == 1
    assert requests_seen[0][0] == 'audit_program_save'
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Jenis SPT atau pilihan referensi tidak dikenal. '
        'Jalankan Sync Data Coretax untuk memperbarui daftar referensi.')


def test_worker_post_readback_must_refuse_duplicate_detail_codes(
        tmp_path, monkeypatch):
    """A repeated readback code loses its multiplicity in the decoded caption
    text, so the decode refuses it and the outcome stays PARTIAL instead of
    accepting [A, A, B] as a match for the posted [A, B]."""
    from spt_desktop.audit_program import AuditDetail

    def duplicate(data):
        data['DetailTujuanTeknikDanProsedurPemeriksaans'][0][
            'AuditTechniques1s'] = ['AUDIT_TECHNIQUES_14', 'AUDIT_TECHNIQUES_14',
                                    'AUDIT_TECHNIQUES_10']

    loaded_rows = (AuditDetail('Loaded purpose', 'Wawancara; Konfirmasi',
                               'Loaded procedure'),)
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, detail_rows=loaded_rows,
        readback_detail_drift=duplicate)
    assert code == 2 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert events[-1]['status'] == 'PARTIAL'


def test_decode_techniques_refuses_repeated_codes():
    from spt_desktop.audit_program_api import AuditProgramRefused
    from spt_desktop.audit_program_payload import _decode_techniques

    with pytest.raises(AuditProgramRefused, match='mapping'):
        _decode_techniques(['AUDIT_TECHNIQUES_14', 'AUDIT_TECHNIQUES_14'])


@pytest.mark.parametrize(('changes', 'label'), [
    ({'readback_taxpayer': 'Synthetic changed taxpayer'}, 'taxpayer'),
    ({'readback_tin': '0000000000000001'}, 'tin'),
    ({'readback_protected': True}, 'protected'),
])
def test_worker_post_readback_must_preserve_identity_and_protected_fields(
        tmp_path, monkeypatch, changes, label):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path / label, **changes)
    assert code == 2 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert events[-1]['status'] == 'PARTIAL'
    assert events[-1]['message'].startswith(
        'Hasil posting Program Pemeriksaan belum dapat dipastikan.')


def test_worker_post_declines_confirmation_without_write(tmp_path, monkeypatch):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, confirm=False)
    assert code == 4 and closed == [True]
    assert len(requests_seen) == 1 and not saved and len(views) == 1
    assert events[-1]['status'] == 'CANCELLED'
    assert events[-1]['message'] == 'Posting Program Pemeriksaan dihentikan.'


def _plan_row_drift(payload):
    payload['Data'][
        'IdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
    ].append({'ReturnSheetType2Normal': 'ICT_RCITR',
              'TaxReturnsAccounts2Normal': 'EWS_ICT_CI_GTS_TOT01_ACC02'})


def _uraian_row_drift(payload):
    payload['Data'][
        'UraianIdentifikasiMasalahDanPosSptTahunanPPhBadanSektorUmumPerdaganganDanJasaYangDiperiksas'
    ][0]['AuditMethods2A'] = 'AUDIT_METHODS_01'


def _borrow_row_drift(payload):
    payload['Data']['NamaBukuCatatanDanDokumenYangDipinjams'].append(
        {'DocumentRequiredBasedOnAuditProgram': 'Synthetic newer document', 'Remark': None})


def _taxpayer_drift(payload):
    payload['Data']['Taxpayer'] = 'Synthetic changed taxpayer'


def _period_drift(payload):
    payload['Data']['StartTaxablePeriod'] = '01012024'


@pytest.mark.parametrize('view_drift', [
    _plan_row_drift, _uraian_row_drift, _borrow_row_drift, _taxpayer_drift,
    _period_drift,
])
def test_worker_post_refuses_stale_coretax_view_without_write(
        tmp_path, monkeypatch, view_drift):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path / view_drift.__name__, view_drift=view_drift)
    assert code == 3 and closed == [True]
    assert not requests_seen and not saved and len(views) == 1
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum posting.')


@pytest.mark.parametrize('consent_drift', [_plan_row_drift, _period_drift])
def test_worker_post_rechecks_coretax_after_consent_and_refuses_drift(
        tmp_path, monkeypatch, consent_drift):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path / consent_drift.__name__, consent_drift=consent_drift)
    assert code == 3 and closed == [True]
    assert len(requests_seen) == 1 and not saved and len(views) == 2
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum posting.')


def test_worker_post_uncertain_or_mismatched_is_partial(tmp_path, monkeypatch):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, save_outcome='uncertain')
    assert code == 2 and events[-1]['status'] == 'PARTIAL'
    assert events[-1]['percent'] < 100
    assert events[-1]['message'].startswith('Hasil posting Program Pemeriksaan belum dapat dipastikan.')
    assert len(saved) == 1 and len(views) == 2

    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path / 'mismatch', readback_mismatch=True)
    assert code == 2 and events[-1]['status'] == 'PARTIAL'
    assert len(views) == 3


def test_worker_post_rejected_is_blocked_without_readback(tmp_path, monkeypatch):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, save_outcome='rejected')
    assert code == 3 and events[-1]['status'] == 'BLOCKED'
    assert len(saved) == 1 and len(views) == 2
    assert events[-1]['message'].startswith('Posting Program Pemeriksaan belum berhasil.')


def test_worker_post_cleanup_failure_after_dispatch_emits_error(tmp_path, monkeypatch):
    code, events, requests_seen, saved, views, closed = _run_worker_save(
        monkeypatch, tmp_path, close_error=OSError('synthetic close failure'))
    assert code == 1 and closed == [True]
    assert len(saved) == 1 and len(views) == 3
    assert events[-1]['type'] == 'terminal'
    assert events[-1]['status'] == 'ERROR'
    assert events[-1]['message'] == 'Posting Program Pemeriksaan gagal.'


@pytest.mark.parametrize(('status', 'exit_code', 'cancel', 'consent', 'expected', 'code'), [
    ('COMPLETE', 0, True, True, 'COMPLETE', None),
    ('PARTIAL', 2, True, True, 'PARTIAL', None),
    ('BLOCKED', 3, False, True, 'BLOCKED', None),
    ('ERROR', 1, False, True, 'PARTIAL', 'audit_program.post_controller.partial'),
    ('ERROR', 1, True, True, 'PARTIAL', 'audit_program.post_controller.partial'),
    ('ERROR', 1, False, False, 'ERROR', None),
    ('CANCELLED', 4, True, True, 'PARTIAL', 'audit_program.post_controller.partial'),
    ('CANCELLED', 4, False, True, 'PARTIAL', 'audit_program.post_controller.partial'),
    (None, 1, True, True, 'PARTIAL', 'audit_program.post_controller.partial'),
    (None, 1, False, True, 'PARTIAL', 'audit_program.post_controller.partial'),
    ('CANCELLED', 4, True, False, 'CANCELLED', 'audit_program.post_controller.cancelled'),
])
def test_controller_post_confirmation_stop_preserves_complete_or_partial_uncertainty(
        tmp_path, status, exit_code, cancel, consent, expected, code):
    import io
    from types import SimpleNamespace
    from spt_desktop.controller import JobController

    events = []
    job_id = 'synthetic-save-finish'
    controller = JobController(tmp_path, events.append)
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = job_id
    controller._audit_program_save = True
    controller._audit_program_save_consent = consent
    controller._audit_program_case = (CASE_URL, CASE_URL.rsplit('/', 1)[-1].lower())
    controller._percent = 60
    controller.process = SimpleNamespace(
        returncode=exit_code, poll=lambda: exit_code, stdin=io.StringIO(),
        stdout=None, stderr=None)
    if status is not None:
        controller._enqueue({
            'job_id': job_id, 'type': 'terminal', 'stage': 'audit_program',
            'status': status, 'percent': 100 if status == 'COMPLETE' else 99,
            'output': None, 'message': 'Synthetic terminal',
        })
    if cancel:
        controller._cancel.set()
    controller._finish(exit_code)
    terminal = events[-1]
    assert terminal['status'] == expected
    if code is None:
        assert 'message_code' not in terminal
    else:
        assert terminal['message_code'] == code
    assert controller._audit_program_save_consent is False


@pytest.mark.parametrize(('status', 'exit_code'), [('CANCELLED', 4), (None, 1)])
def test_controller_transport_exception_after_save_signal_delivery_fences_terminal(
        tmp_path, status, exit_code):
    import json
    from types import SimpleNamespace
    from spt_desktop.audit_program import catalog_digest, draft_to_record
    from spt_desktop.audit_program_catalog import load_bundled_catalog
    from spt_desktop.controller import JobController
    from spt_desktop.interaction import _write_message

    class DeliverThenRaise:
        def __init__(self):
            self.lines = []
            self._raise_flush = True

        def write(self, line):
            self.lines.append(line)
            return len(line)

        def flush(self):
            if self._raise_flush:
                self._raise_flush = False
                raise OSError('synthetic flush failure after delivery')

        def close(self):
            pass

        def getvalue(self):
            return ''.join(self.lines)

    events = []
    job_id = 'synthetic-save-transport'
    request_id = 'b' * 32
    controller = JobController(tmp_path, events.append)
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = job_id
    controller._audit_program_save = True
    controller._audit_program_case = (CASE_URL, CASE_URL.rsplit('/', 1)[-1].lower())
    controller._percent = 60
    transport = DeliverThenRaise()
    controller.process = SimpleNamespace(
        returncode=None, poll=lambda: None, stdin=transport, stdout=None, stderr=None)
    controller._pending_request = (job_id, 'audit_program_save', request_id)
    packet = {'step': 'confirm_save', 'case_url': CASE_URL,
              'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
              'diff': {'added': 0, 'removed': 0, 'changed': 0}}
    _write_message(tmp_path / 'jobs' / job_id, job_id, request_id, packet)
    reply = {'confirm': True, 'draft': draft_to_record(draft()),
             'catalog_digest': catalog_digest(load_bundled_catalog())}
    assert controller.respond('audit_program_save', request_id, reply) is False
    assert controller._audit_program_save_consent is True
    assert controller._cancel.is_set()
    lines = [json.loads(line) for line in transport.getvalue().splitlines()]
    assert lines[0] == {
        'job_id': job_id, 'command': 'audit_program_save', 'request_id': request_id}
    assert {'job_id': job_id, 'command': 'stop'} in lines[1:]
    if status is not None:
        controller._enqueue({
            'job_id': job_id, 'type': 'terminal', 'stage': 'audit_program',
            'status': status, 'percent': 10, 'output': None,
            'message': 'Synthetic terminal',
        })
    controller.process.returncode = exit_code
    controller.process.poll = lambda: exit_code
    controller._finish(exit_code)
    terminal = events[-1]
    assert terminal['status'] == 'PARTIAL'
    assert terminal['message_code'] == 'audit_program.post_controller.partial'
    assert controller._audit_program_save_consent is False


def test_acquire_runtime_prepare_refuses_when_cancelled():
    """The shared runtime lock wait honors Stop without leaking the lock."""
    from spt_desktop import controller

    # A Stop before the acquire completes refuses even when the lock is free.
    assert controller._acquire_runtime_prepare(lambda: True) is False
    # A Stop that arrives while waiting for a held lock refuses too.
    with controller._RUNTIME_PREPARE_LOCK:
        assert controller._acquire_runtime_prepare(lambda: True) is False
    # Without cancellation the lock is acquired and must be released.
    assert controller._acquire_runtime_prepare(lambda: False) is True
    controller._RUNTIME_PREPARE_LOCK.release()


class _UploadConfiguredApi:
    saved = []
    uploads = []
    views = []
    routes = []
    baseline = None
    view_drift = None
    consent_drift = None
    post_upload_drift = None
    readback_drift = None
    routing_changed = False
    post_upload_route_changed = False
    upload_outcome = 'ok'
    upload_file_name = None
    upload_document_number = 'DN-SYNTHETIC-1'
    save_outcome = 'ok'
    on_upload = None

    def __init__(self, portal, check_cancel, case_id):
        self.case_id = case_id
        self.upload_attempted = False
        self.dispatch_attempted = False

    def routing_binding(self, sub_process_id):
        self.routes.append(sub_process_id)
        threshold = (3 if self.post_upload_route_changed else
                     4 if self.routing_changed else None)
        if threshold is not None and len(self.routes) >= threshold:
            return ('00000000-0000-4000-8000-000000000098',
                    '00000000-0000-4000-8000-000000000003')
        return ('00000000-0000-4000-8000-000000000004',
                '00000000-0000-4000-8000-000000000003')

    def view(self, sub_process_id, workflow_step_id):
        self.views.append((sub_process_id, workflow_step_id))
        if not self.saved:
            data = copy.deepcopy(self.baseline)
            if len(self.views) == 1 and self.view_drift is not None:
                self.view_drift(data)
            if len(self.views) == 2 and self.consent_drift is not None:
                self.consent_drift(data)
            if len(self.views) == 3 and self.post_upload_drift is not None:
                self.post_upload_drift(data)
            return data
        readback = copy.deepcopy(self.baseline)
        readback['Data'] = copy.deepcopy(self.saved[-1]['Data'])
        if self.readback_drift is not None:
            self.readback_drift(readback)
        return readback

    def upload(self, *, file_bytes, filename, document_number, date_text=None,
               upload_fields=None):
        from spt_desktop.audit_program_api import _upload_response_outcome

        self.upload_attempted = True
        self.uploads.append((file_bytes, filename, document_number))
        self.upload_field_calls.append(upload_fields)
        if self.on_upload is not None:
            self.on_upload()
        if self.upload_outcome != 'ok':
            return self.upload_outcome, None
        result = {'status': 200, 'json': {
            'IsSuccessful': True, 'ErrorType': 0, 'ErrorCode': 0, 'Message': None,
            'Payload': {
                'DocumentTypeCode': 'AUD20053',
                'DocumentTypeConfigurationAggregateIdentifier':
                    '732d2025-b914-408e-893a-6dcd57225201',
                'DocumentStatus': 'APPROVED',
                'DocumentClassification': 'STANDARD',
                'BusinessProcess': 'AUDIT',
                'CaseAggregateIdentifier': self.case_id,
                'AggregateIdentifier': '00000000-0000-4000-8000-000000000099',
                'DocumentNumber': self.upload_document_number,
                'FileName': self.upload_file_name or filename,
                'Version': 1,
                'DocumentOriginality': 'Original',
                'LanguageId': 'id-ID',
            },
        }}
        outcome, _status, record = _upload_response_outcome(
            result, self.case_id, filename)
        return outcome, record

    def save(self, envelope):
        self.dispatch_attempted = True
        self.saved.append(envelope)
        return self.save_outcome


def _upload_baseline(filename, *, pre_same_name, pre_aggregate_id, pre_drift):
    from test_audit_program_payload import view_payload

    baseline = view_payload()
    if pre_same_name:
        baseline['Data']['Lampirans'] = [
            {'DocumentNumber': 'SYNTHETIC-EXISTING', 'SupportingDocumentName': filename},
        ]
    if pre_aggregate_id is not None:
        baseline['Data']['Lampirans'][0][
            'SupportingDocumentAggregateIdentifier'] = pre_aggregate_id
    if pre_drift is not None:
        pre_drift(baseline)
    return baseline


def _run_worker_upload(monkeypatch, tmp_path, *, confirm=True, upload_outcome='ok',
                       save_outcome='ok', view_drift=None, consent_drift=None,
                       post_upload_drift=None, readback_drift=None,
                       routing_changed=False, post_upload_route_changed=False,
                       pre_same_name=False, pre_aggregate_id=None, pre_drift=None,
                       file_bytes=b'%PDF synthetic', filename='Lampiran Uji.pdf',
                       label='Nomor Uji', upload_fields=None, on_request=None, on_upload=None,
                       close_error=None, check_cancel=None, upload_file_name=None,
                       upload_document_number='DN-SYNTHETIC-1'):
    from contextlib import contextmanager
    from test_audit_program_payload import CASE_URL as PAYLOAD_CASE_URL
    from spt_desktop import audit_program_load as load
    from spt_desktop.audit_program_payload import overlay_digest, overlay_snapshot

    assert PAYLOAD_CASE_URL == CASE_URL
    tmp_path.mkdir(parents=True, exist_ok=True)
    source = tmp_path / filename
    source.write_bytes(file_bytes)
    baseline = _upload_baseline(
        filename, pre_same_name=pre_same_name, pre_aggregate_id=pre_aggregate_id,
        pre_drift=pre_drift)
    events, requests_seen, closed = [], [], []
    folder = tmp_path / 'requests'
    folder.mkdir(parents=True)

    @contextmanager
    def fake_profile(root, kind):
        yield tmp_path / 'profile'

    @contextmanager
    def fake_ca(playwright):
        yield object()

    def fake_auth(playwright, profile, browser, headless, emit, check_cancel, *, account=None):
        return _FakeContext(closed, close_error), object()

    api_class = _UploadConfiguredApi
    api_class.saved, api_class.uploads, api_class.views, api_class.routes = [], [], [], []
    api_class.upload_field_calls = []
    api_class.baseline = baseline
    api_class.view_drift = staticmethod(view_drift) if view_drift is not None else None
    api_class.consent_drift = staticmethod(consent_drift) if consent_drift is not None else None
    api_class.post_upload_drift = (
        staticmethod(post_upload_drift) if post_upload_drift is not None else None)
    api_class.readback_drift = (
        staticmethod(readback_drift) if readback_drift is not None else None)
    api_class.routing_changed = routing_changed
    api_class.post_upload_route_changed = post_upload_route_changed
    api_class.upload_outcome, api_class.save_outcome = upload_outcome, save_outcome
    api_class.upload_file_name = upload_file_name
    api_class.upload_document_number = upload_document_number
    api_class.on_upload = staticmethod(on_upload) if on_upload is not None else None

    def reply(packet):
        if on_request is not None:
            return on_request(packet)
        return {'confirm': True} if confirm else {'confirm': False}

    def no_cancel():
        pass

    def fake_playwright():
        return object()

    monkeypatch.setattr(load, 'temporary_profile', fake_profile)
    monkeypatch.setattr(load, 'system_ca_manager', fake_ca)
    monkeypatch.setattr(load, 'authenticate_owned', fake_auth)
    monkeypatch.setattr(load, 'AuditProgramPage', _FakePage)
    monkeypatch.setattr(load, 'AuditProgramApi', api_class)
    monkeypatch.setattr(load.diagnostics, 'record', lambda *args, **kwargs: None)
    upload_payload = {'url': CASE_URL, 'account': '', 'mode': 'upload',
                      'digest': overlay_digest(baseline),
                      'overlay': overlay_snapshot(baseline),
                      'file': str(source), 'document_number': label}
    if upload_fields is not None:
        upload_payload['upload_fields'] = upload_fields
    code = load.run_audit_program_load(
        upload_payload,
        tmp_path, 'synthetic-upload', 'msedge', True, events.append,
        check_cancel or no_cancel, _FakeRequests(folder, requests_seen, reply),
        playwright_factory=fake_playwright)
    return (code, events, requests_seen, api_class.uploads, api_class.saved,
            api_class.views, closed, source)


def test_worker_upload_confirms_uploads_saves_and_reads_back(tmp_path, monkeypatch):
    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path)
    assert code == 0 and closed == [True]
    assert requests_seen[0][0] == 'audit_program_upload'
    assert requests_seen[0][1] == {
        'step': 'confirm_upload', 'case_url': CASE_URL,
        'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
        'filename': 'Lampiran Uji.pdf', 'size': 14,
        'sha256': __import__('hashlib').sha256(b'%PDF synthetic').hexdigest(),
        'document_number': 'Nomor Uji'}
    assert requests_seen[0][2] == 40 and requests_seen[0][3] == 60
    assert uploads == [(b'%PDF synthetic', 'Lampiran Uji.pdf', 'Nomor Uji')]
    assert len(saved) == 1
    assert saved[0]['Data']['Lampirans'][0] == {
        'DocumentNumber': 'SYNTHETIC-1',
        'SupportingDocumentName': 'Loaded attachment',
    }
    assert saved[0]['Data']['Lampirans'][-1] == {
        'DocumentNumber': 'Nomor Uji',
        'SupportingDocument': 'Lampiran Uji.pdf',
        'SupportingDocumentName': 'Lampiran Uji.pdf',
        'SupportingDocumentAggregateIdentifier':
            '00000000-0000-4000-8000-000000000099',
    }
    assert len(views) == 4
    assert events[-1]['type'] == 'terminal' and events[-1]['status'] == 'COMPLETE'
    assert events[-1]['percent'] == 100
    assert events[-1]['message'] == 'Lampiran berhasil diunggah dan dicatat di Coretax.'
    assert not (tmp_path / 'requests').exists()


def test_worker_upload_forwards_dialog_fields_to_api(tmp_path, monkeypatch):
    fields = {
        'document_no': 'Nomor Dokumen Uji', 'document_date': '2026-12-29',
        'receipt_date': '2026-12-30', 'subject': 'Perihal Uji',
        'sender': 'Pengirim Uji', 'originality': 'Original',
        'description': 'Deskripsi Uji', 'notes': 'Catatan Uji',
        'tag': 'Tag Uji', 'language': 'id-ID', 'tax_year': '2025',
        'tax_month': 'TD.00706',
    }

    def bound_reply(packet):
        assert packet['upload_fields'] == fields
        return {'confirm': True, 'upload_fields': dict(fields)}

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path, upload_fields=fields, on_request=bound_reply)
    assert code == 0 and events[-1]['status'] == 'COMPLETE'
    assert requests_seen[0][1]['upload_fields'] == fields
    assert _UploadConfiguredApi.upload_field_calls == [fields]
    assert uploads == [(b'%PDF synthetic', 'Lampiran Uji.pdf', 'Nomor Uji')]


def test_worker_upload_refuses_changed_confirmation_metadata(tmp_path, monkeypatch):
    fields = {
        'document_no': 'Nomor Dokumen Uji', 'document_date': '2026-12-29',
        'receipt_date': '2026-12-30', 'subject': 'Perihal Uji',
        'sender': 'Pengirim Uji', 'originality': 'Original',
        'description': 'Deskripsi Uji', 'notes': 'Catatan Uji',
        'tag': 'Tag Uji', 'language': 'id-ID', 'tax_year': '2025',
        'tax_month': 'TD.00706',
    }

    def changed_reply(packet):
        changed = dict(packet['upload_fields'])
        changed['document_no'] = 'Nomor Berubah'
        return {'confirm': True, 'upload_fields': changed}

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path, upload_fields=fields, on_request=changed_reply)
    assert code == 3 and uploads == [] and saved == [] and closed == [True]
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == 'Unggah Lampiran belum berhasil. Tidak ada perubahan terkonfirmasi di Coretax.'


def test_worker_upload_declines_without_upload_or_save(tmp_path, monkeypatch):
    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path, confirm=False)
    assert code == 4 and closed == [True]
    assert len(requests_seen) == 1 and uploads == [] and saved == [] and len(views) == 1
    assert events[-1]['status'] == 'CANCELLED'
    assert events[-1]['message'] == 'Unggah Lampiran dihentikan.'


def test_worker_upload_refuses_bad_type_size_and_changed_file(tmp_path, monkeypatch):
    import spt_desktop.audit_program_load as load

    code, events, requests_seen, uploads, saved, _, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'type', filename='wrong.txt', file_bytes=b'x')
    assert code == 3 and requests_seen == [] and uploads == [] and saved == []
    assert events[-1]['status'] == 'BLOCKED'

    with monkeypatch.context() as patch:
        patch.setattr(load, 'UPLOAD_MAX_BYTES', 2)
        code, events, requests_seen, uploads, saved, _, closed, _ = _run_worker_upload(
            monkeypatch, tmp_path / 'size', file_bytes=b'%PDF synthetic')
    assert code == 3 and requests_seen == [] and uploads == [] and saved == []
    assert events[-1]['status'] == 'BLOCKED'

    def change_file(packet):
        source = tmp_path / 'changed' / 'Lampiran Uji.pdf'
        source.write_bytes(b'%PDF changed')
        return {'confirm': True}

    code, events, requests_seen, uploads, saved, _, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'changed', on_request=change_file)
    assert code == 3 and uploads == [] and saved == [] and len(requests_seen) == 1
    assert events[-1]['status'] == 'BLOCKED'


def test_worker_upload_refuses_stale_view_before_confirmation(tmp_path, monkeypatch):
    def view_drift(payload):
        payload['Data']['StartTaxablePeriod'] = '01012024'

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'view-drift', view_drift=view_drift)
    assert code == 3 and closed == [True]
    assert requests_seen == [] and uploads == [] and saved == [] and len(views) == 1
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum mengunggah Lampiran.')


def test_worker_upload_refuses_stale_or_changed_consent_view(tmp_path, monkeypatch):
    def consent_drift(payload):
        payload['Data']['StartTaxablePeriod'] = '01012024'

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path, consent_drift=consent_drift)
    assert code == 3 and requests_seen and uploads == [] and saved == [] and len(views) == 2
    assert events[-1]['status'] == 'BLOCKED'
    assert events[-1]['message'] == (
        'Formulir berubah di Coretax setelah data dimuat. Muat ulang data sebelum mengunggah Lampiran.')


@pytest.mark.parametrize('upload_outcome,expected', [
    ('rejected', 'BLOCKED'), ('malformed', 'PARTIAL'), ('uncertain', 'PARTIAL'),
    ('timeout', 'PARTIAL'), ('transport', 'PARTIAL'),
])
def test_worker_upload_outcome_classification(tmp_path, monkeypatch, upload_outcome, expected):
    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / upload_outcome, upload_outcome=upload_outcome)
    assert len(uploads) == 1 and saved == []
    assert events[-1]['status'] == expected
    if expected == 'PARTIAL':
        assert 'jangan unggah ulang' in events[-1]['message']
        assert events[-1]['percent'] < 100


def test_worker_upload_save_failure_after_ack_is_partial_without_retry(tmp_path, monkeypatch):
    for index, save_outcome in enumerate(('rejected', 'uncertain')):
        code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
            monkeypatch, tmp_path / f'save-{index}', save_outcome=save_outcome)
        assert code == 2 and len(uploads) == 1 and len(saved) == 1
        assert events[-1]['status'] == 'PARTIAL'
        assert 'jangan unggah ulang' in events[-1]['message']


@pytest.mark.parametrize('kind', [
    'new_missing', 'duplicate_id', 'replace_pre', 'identity', 'workflow',
    'wrong_name', 'wrong_number',
])
def test_worker_upload_readback_requires_unique_correlated_preserved_row(
        tmp_path, monkeypatch, kind):
    def drift(readback):
        data = readback['Data']
        if kind == 'new_missing':
            data['Lampirans'] = data['Lampirans'][:-1]
        elif kind == 'duplicate_id':
            data['Lampirans'].append({**data['Lampirans'][-1], 'DocumentNumber': 'Other'})
        elif kind == 'replace_pre':
            data['Lampirans'][0] = {'DocumentNumber': 'CHANGED',
                                    'SupportingDocumentName': 'Synthetic attachment'}
        elif kind == 'identity':
            data['Taxpayer'] = 'Synthetic changed taxpayer'
        elif kind == 'wrong_name':
            data['Lampirans'][-1]['SupportingDocumentName'] = 'Other.pdf'
        elif kind == 'wrong_number':
            data['Lampirans'][-1]['DocumentNumber'] = 'Other'

    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / kind, readback_drift=drift,
        routing_changed=(kind == 'workflow'))
    assert code == 2 and len(uploads) == 1 and len(saved) == 1
    assert events[-1]['status'] == 'PARTIAL'
    assert 'jangan unggah ulang' in events[-1]['message']


def test_worker_upload_refuses_same_name_before_consent_and_dispatch(
        tmp_path, monkeypatch):
    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'before', pre_same_name=True)
    assert code == 3 and closed == [True]
    assert requests_seen == [] and uploads == [] and saved == []
    assert len(views) == 1 and events[-1]['status'] == 'BLOCKED'

    def add_same_name(data):
        data['Data']['Lampirans'].append({
            'DocumentNumber': 'SYNTHETIC-DUPLICATE',
            'SupportingDocumentName': 'Lampiran Uji.pdf',
        })

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'dispatch', consent_drift=add_same_name)
    assert code == 3 and closed == [True]
    assert len(requests_seen) == 1 and uploads == [] and saved == []
    assert len(views) == 2 and events[-1]['status'] == 'BLOCKED'


def test_worker_upload_unrelated_same_suffix_ack_is_partial_without_save(
        tmp_path, monkeypatch):
    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path, upload_file_name='Other.pdf')
    assert code == 2 and len(uploads) == 1 and saved == []
    assert events[-1]['status'] == 'PARTIAL'
    assert 'jangan unggah ulang' in events[-1]['message']


def test_worker_upload_nonnumeric_rename_ack_is_partial_without_save(
        tmp_path, monkeypatch):
    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path, upload_file_name='Lampiran Uji_DN-SYNTHETIC-1.pdf')
    assert code == 2 and len(uploads) == 1 and saved == []
    assert events[-1]['status'] == 'PARTIAL'
    assert 'jangan unggah ulang' in events[-1]['message']


def test_worker_upload_valid_rename_then_duplicate_refusal_without_uploads(
        tmp_path, monkeypatch):
    numeric = 'DN20261798526918574448'
    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'first',
        upload_document_number=numeric,
        upload_file_name=f'Lampiran Uji_{numeric}.pdf')
    assert code == 0 and len(uploads) == 1 and len(saved) == 1
    assert saved[0]['Data']['Lampirans'][-1]['SupportingDocumentName'] == (
        f'Lampiran Uji_{numeric}.pdf')
    assert events[-1]['status'] == 'COMPLETE'

    def existing_rename(view):
        view['Data']['Lampirans'][0]['SupportingDocumentName'] = (
            f'Lampiran Uji_{numeric}.pdf')

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'duplicate', pre_drift=existing_rename)
    assert code == 3 and closed == [True]
    assert requests_seen == [] and uploads == [] and saved == []
    assert len(views) == 1 and events[-1]['status'] == 'BLOCKED'


def _existing_renamed_duplicate(view):
    view['Data']['Lampirans'][0]['SupportingDocumentName'] = (
        'Lampiran Uji_DN20261798526918574448.pdf')


def test_worker_upload_refuses_previously_renamed_duplicate_before_writes(
        tmp_path, monkeypatch):
    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'before', pre_drift=_existing_renamed_duplicate)
    assert code == 3 and closed == [True]
    assert requests_seen == [] and uploads == [] and saved == []
    assert len(views) == 1 and events[-1]['status'] == 'BLOCKED'

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'dispatch', consent_drift=_existing_renamed_duplicate)
    assert code == 3 and closed == [True]
    assert len(requests_seen) == 1 and uploads == [] and saved == []
    assert len(views) == 2 and events[-1]['status'] == 'BLOCKED'


def _existing_null_aggregate(view):
    view['Data']['Lampirans'][0]['SupportingDocumentAggregateIdentifier'] = None


def _existing_empty_aggregate(view):
    view['Data']['Lampirans'][0]['SupportingDocumentAggregateIdentifier'] = ''


def _existing_duplicate_aggregate(view):
    rows = view['Data']['Lampirans']
    rows[0]['SupportingDocumentAggregateIdentifier'] = (
        '00000000-0000-4000-8000-0000000000AA')
    rows.append({
        'DocumentNumber': 'SYNTHETIC-2',
        'SupportingDocumentName': 'Other loaded attachment',
        'SupportingDocumentAggregateIdentifier':
            '00000000-0000-4000-8000-0000000000aa',
    })


@pytest.mark.parametrize('mutation', [
    _existing_null_aggregate, _existing_empty_aggregate, _existing_duplicate_aggregate,
], ids=lambda mutation: mutation.__name__)
def test_worker_upload_refuses_unverifiable_existing_aggregates_before_writes(
        tmp_path, monkeypatch, mutation):
    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / mutation.__name__ / 'before', pre_drift=mutation)
    assert code == 3 and closed == [True]
    assert requests_seen == [] and uploads == [] and saved == []
    assert len(views) == 1 and events[-1]['status'] == 'BLOCKED'

    code, events, requests_seen, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / mutation.__name__ / 'dispatch', consent_drift=mutation)
    assert code == 3 and closed == [True]
    assert len(requests_seen) == 1 and uploads == [] and saved == []
    assert len(views) == 2 and events[-1]['status'] == 'BLOCKED'


def _post_upload_lampiran_drift(data):
    data['Data']['Lampirans'][0]['DocumentNumber'] = 'SYNTHETIC-CHANGED'


def _post_upload_detail_drift(data):
    data['Data']['DetailTujuanTeknikDanProsedurPemeriksaans'][0]['AuditProcedures1'] = 'Changed'


def _post_upload_period_drift(data):
    data['Data']['StartTaxablePeriod'] = '01012024'


@pytest.mark.parametrize('mutation', [
    _post_upload_lampiran_drift, _post_upload_detail_drift, _post_upload_period_drift,
], ids=lambda mutation: mutation.__name__)
def test_worker_upload_refuses_post_upload_drift_before_save(
        tmp_path, monkeypatch, mutation):
    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / mutation.__name__, post_upload_drift=mutation)
    assert code == 2 and closed == [True]
    assert len(uploads) == 1 and saved == [] and len(views) == 3
    assert events[-1]['status'] == 'PARTIAL'
    assert 'jangan unggah ulang' in events[-1]['message']


def test_worker_upload_refuses_post_upload_route_change_before_save(
        tmp_path, monkeypatch):
    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'route', post_upload_route_changed=True)
    assert code == 2 and closed == [True]
    assert len(uploads) == 1 and saved == [] and len(views) == 3
    assert events[-1]['status'] == 'PARTIAL'
    assert 'jangan unggah ulang' in events[-1]['message']


def test_worker_upload_refuses_returned_aggregate_collision_after_ack(
        tmp_path, monkeypatch):
    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path / 'aggregate',
        pre_aggregate_id='00000000-0000-4000-8000-000000000099')
    assert code == 2 and closed == [True]
    assert len(uploads) == 1 and saved == [] and len(views) == 2
    assert events[-1]['status'] == 'PARTIAL'
    assert 'jangan unggah ulang' in events[-1]['message']


def test_worker_upload_stop_after_upload_ack_is_partial_without_save(tmp_path, monkeypatch):
    from coretax_browser import CaptureCancelled

    state = {'stop': False}

    def stop():
        if state['stop']:
            raise CaptureCancelled('synthetic stop')

    def on_upload():
        state['stop'] = True

    code, events, _, uploads, saved, views, closed, _ = _run_worker_upload(
        monkeypatch, tmp_path, on_upload=on_upload, check_cancel=stop)
    assert code == 2 and len(uploads) == 1 and saved == []
    assert events[-1]['status'] == 'PARTIAL'
    assert 'jangan unggah ulang' in events[-1]['message']


def test_controller_upload_confirmation_and_uncertain_preservation(tmp_path, monkeypatch):
    import io
    from types import SimpleNamespace
    from spt_desktop.controller import JobController
    from spt_desktop.interaction import _write_message

    calls = []
    controller = JobController(tmp_path, calls.append)
    started = []
    monkeypatch.setattr(
        controller, '_start_worker',
        lambda args, browser, headless, operation, *, start_payload:
        started.append((args, browser, headless, operation, start_payload)) or 'synthetic-upload')
    digest = 'a' * 64
    source = tmp_path / 'Lampiran Uji.pdf'
    source.write_bytes(b'%PDF')
    assert controller.start_audit_program(
        CASE_URL, 'msedge', True, account='SYNTHETIC', upload=True,
        file=str(source), document_number='Nomor Uji',
        digest=digest, overlay={}) == 'synthetic-upload'
    assert started == [(
        ['--audit-program'], 'msedge', True, 'audit_program',
        {'url': CASE_URL, 'account': 'SYNTHETIC', 'mode': 'upload',
         'digest': digest, 'overlay': {}, 'file': str(source),
         'document_number': 'Nomor Uji'})]
    for kwargs in (
            {'upload': True, 'file': str(tmp_path / 'x.txt'), 'document_number': 'x',
             'digest': digest, 'overlay': {}},
            {'upload': True, 'file': 'relative.pdf', 'document_number': 'x',
             'digest': digest, 'overlay': {}},
            {'upload': True, 'file': str(source), 'document_number': ' ',
             'digest': digest, 'overlay': {}},
            {'upload': True, 'save': True, 'file': str(source), 'document_number': 'x',
             'digest': digest, 'overlay': {}}):
        with pytest.raises(ValueError):
            controller.start_audit_program(CASE_URL, 'msedge', True, **kwargs)

    job_id = 'b' * 32
    request_id = 'c' * 32
    events = []
    controller = JobController(tmp_path, events.append)
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = job_id
    controller.process = SimpleNamespace(
        returncode=1, poll=lambda: None, stdin=io.StringIO(), stdout=None, stderr=None)
    # Use the normal launch state, then deliver the private upload confirmation.
    controller._prepare_operation_state('audit_program', {
        'url': CASE_URL, 'account': '', 'mode': 'upload', 'digest': digest,
        'overlay': {}, 'file': str(source), 'document_number': 'Nomor Uji'})
    controller._audit_program_case = (CASE_URL, CASE_URL.rsplit('/', 1)[-1].lower())
    packet = {'step': 'confirm_upload', 'case_url': CASE_URL,
              'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
              'filename': 'Lampiran Uji.pdf', 'size': 4, 'sha256': 'a' * 64,
              'document_number': 'Nomor Uji'}
    _write_message(tmp_path / 'jobs' / job_id, job_id, request_id, packet)
    controller._pending_request = (job_id, 'audit_program_upload', request_id)
    assert controller.respond('audit_program_upload', request_id, {'confirm': True}) is True
    assert controller._audit_program_upload_consent is True
    assert 'audit_program_upload' in controller.process.stdin.getvalue()
    controller._cancel.set()
    controller._finish(1)
    assert events[-1]['status'] == 'PARTIAL'
    assert events[-1]['message_code'] == 'audit_program.upload_controller.partial'


def test_controller_upload_start_payload_with_dialog_fields(tmp_path, monkeypatch):
    from spt_desktop.controller import JobController

    started = []
    controller = JobController(tmp_path, lambda _event: None)
    monkeypatch.setattr(
        controller, '_start_worker',
        lambda args, browser, headless, operation, *, start_payload:
        started.append(start_payload) or 'synthetic-upload')
    source = tmp_path / 'Lampiran Uji.pdf'
    source.write_bytes(b'%PDF')
    fields = {
        'document_no': 'Nomor Dokumen Uji', 'document_date': '2026-12-29',
        'receipt_date': '2026-12-30', 'subject': 'Perihal Uji',
        'sender': 'Pengirim Uji', 'originality': 'Original',
        'description': 'Deskripsi Uji', 'notes': 'Catatan Uji',
        'tag': 'Tag Uji', 'language': 'id-ID', 'tax_year': '2025',
        'tax_month': 'TD.00706',
    }
    assert controller.start_audit_program(
        CASE_URL, 'msedge', True, upload=True, file=str(source),
        document_number='Nomor Uji', digest='a' * 64, overlay={},
        upload_fields=fields) == 'synthetic-upload'
    assert started[-1]['upload_fields'] == fields
    with pytest.raises(ValueError):
        controller.start_audit_program(
            CASE_URL, 'msedge', True, upload=True, file=str(source),
            document_number='Nomor Uji', digest='a' * 64, overlay={},
            upload_fields={**fields, 'document_date': '29-12-2026'})


def test_controller_upload_confirmation_binds_upload_fields(tmp_path):
    import io
    from types import SimpleNamespace
    from spt_desktop.controller import JobController
    from spt_desktop.interaction import _write_message

    fields = {
        'document_no': 'Nomor Dokumen Uji', 'document_date': '2026-12-29',
        'receipt_date': '2026-12-30', 'subject': 'Perihal Uji',
        'sender': 'Pengirim Uji', 'originality': 'Original',
        'description': 'Deskripsi Uji', 'notes': 'Catatan Uji',
        'tag': 'Tag Uji', 'language': 'id-ID', 'tax_year': '2025',
        'tax_month': 'TD.00706',
    }
    job_id, request_id = 'd' * 32, 'e' * 32
    controller = JobController(tmp_path, lambda _event: None)
    controller.active = True
    controller.operation = 'audit_program'
    controller.job_id = job_id
    controller.process = SimpleNamespace(
        returncode=None, poll=lambda: None, stdin=io.StringIO(),
        stdout=None, stderr=None)
    controller._prepare_operation_state('audit_program', {
        'url': CASE_URL, 'account': '', 'mode': 'upload', 'digest': 'a' * 64,
        'overlay': {}, 'file': str(tmp_path / 'Lampiran Uji.pdf'),
        'document_number': 'Nomor Uji', 'upload_fields': fields})
    controller._audit_program_case = (CASE_URL, CASE_URL.rsplit('/', 1)[-1].lower())
    packet = {'step': 'confirm_upload', 'case_url': CASE_URL,
              'taxpayer': 'Synthetic taxpayer', 'tin': '0000000000000000',
              'filename': 'Lampiran Uji.pdf', 'size': 4, 'sha256': 'a' * 64,
              'document_number': 'Nomor Uji', 'upload_fields': dict(fields)}
    changed = dict(fields)
    changed['document_no'] = 'Nomor Berubah'
    bad_request = 'f' * 32
    _write_message(tmp_path / 'jobs' / job_id, job_id, bad_request,
                   {**packet, 'upload_fields': changed})
    controller._pending_request = (job_id, 'audit_program_upload', bad_request)
    with pytest.raises(ValueError):
        controller.read_request({'job_id': job_id,
                                 'type': 'audit_program_upload_required',
                                 'request_id': bad_request})
    for index, malformed in enumerate((
            {**fields, 'language': []},
            {**fields, 'tax_month': {'bulan': 'Juni'}}), 1):
        bad_field_request = str(index) * 32
        _write_message(tmp_path / 'jobs' / job_id, job_id, bad_field_request,
                       {**packet, 'upload_fields': malformed})
        controller._pending_request = (
            job_id, 'audit_program_upload', bad_field_request)
        with pytest.raises(ValueError):
            controller.read_request({
                'job_id': job_id, 'type': 'audit_program_upload_required',
                'request_id': bad_field_request})
    _write_message(tmp_path / 'jobs' / job_id, job_id, request_id, packet)
    controller._pending_request = (job_id, 'audit_program_upload', request_id)
    with pytest.raises(ValueError):
        controller.respond('audit_program_upload', request_id,
                           {'confirm': True, 'upload_fields': changed})
    assert controller._audit_program_upload_consent is False
    for malformed in ({**fields, 'language': ['id-ID']},
                      {**fields, 'tax_month': []}):
        with pytest.raises(ValueError):
            controller.respond('audit_program_upload', request_id,
                               {'confirm': True, 'upload_fields': malformed})
        assert controller._audit_program_upload_consent is False
    assert controller.process.stdin.getvalue() == ''
    assert controller.respond('audit_program_upload', request_id,
                              {'confirm': True, 'upload_fields': dict(fields)}) is True
    assert controller._audit_program_upload_consent is True
