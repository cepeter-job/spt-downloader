import json
import os
from pathlib import Path

import pytest


def test_launcher_self_test_opens_qt_layout_without_account_or_portal(qt, tmp_path, monkeypatch):
    import spt_qt
    from spt_desktop import qt_app, qt_update_notice

    def unexpected(*args, **kwargs):
        pytest.fail('Self-test must not check for updates or prune jobs')

    monkeypatch.setattr(qt_update_notice.QtUpdateNotice, '_check', unexpected)
    monkeypatch.setattr(qt_app.QtWorkspaceApp, '_startup_prune', unexpected)
    report = tmp_path / 'selftest.json'
    assert spt_qt.main(['--self-test', '--report', str(report)]) == 0
    evidence = json.loads(report.read_text(encoding='utf-8'))
    assert evidence['frontend'] == 'qt-widgets'
    assert evidence['frozen'] is False
    assert evidence['checks'] == {
        'layout_b_wide': True, 'layout_b_compact': True, 'stop_visible': True,
        'material_theme': True,
    }
    assert evidence['credentials_accessed'] is False
    assert evidence['live_scrape'] is False


@pytest.mark.parametrize('channel', ['upstream', 'fork', 'mismatched'])
def test_frozen_launcher_schedules_updates_only_for_its_upstream_build(
        qt, tmp_path, monkeypatch, channel):
    from types import SimpleNamespace
    import spt_qt
    from spt_desktop import build_info, update_notice
    from spt_desktop.desktop_preferences import save_preferences

    identity = {'schema': 1, 'commit': 'a' * 40, 'run_id': '419', 'run_attempt': 1}
    (tmp_path / 'build-info.json').write_text(json.dumps(identity), encoding='utf-8')
    if channel != 'fork':
        (tmp_path / build_info.UPSTREAM_UPDATE_MARKER).write_bytes(
            (identity['commit'] if channel == 'upstream' else 'b' * 40).encode('ascii'))
    save_preferences(tmp_path, {'keep_jobs': 0})
    monkeypatch.setattr(build_info, 'resource_root', lambda: tmp_path)
    monkeypatch.setattr(spt_qt, 'sys', SimpleNamespace(frozen=True))
    monkeypatch.setattr(spt_qt, 'normalize_cache_ownership', lambda *_: 0)
    monkeypatch.setattr(spt_qt, 'apply_theme', lambda *_: None)
    requests = []
    monkeypatch.setattr(update_notice, 'fetch_notice', lambda *args: requests.append(args))
    windows = []
    factory = spt_qt.QtWorkspaceApp

    def capture(*args, **kwargs):
        assert kwargs['startup_pruning'] is True
        window = factory(*args, **kwargs)
        windows.append(window)
        return window

    def exec_gui():
        timer = windows[0]._updates._schedule
        if channel == 'upstream':
            assert _wait_for_qt(lambda: timer.isActive() and timer.interval() == 86_400_000)
            assert requests == [(update_notice.MANIFEST_URL, identity)]
        else:
            qt.processEvents()
            assert not timer.isActive()
            assert requests == []
        return 0

    monkeypatch.setattr(spt_qt, 'QtWorkspaceApp', capture)
    assert spt_qt._run_gui(SimpleNamespace(exec=exec_gui), tmp_path) == 0


@pytest.mark.parametrize('outcome', ['eligible', 'active', 'disabled', 'injected', 'closed'])
def test_qt_startup_prunes_sealed_jobs_once_off_the_ui_thread(qt, tmp_path, monkeypatch, outcome):
    import threading
    from spt_desktop import qt_app
    from spt_desktop.desktop_preferences import save_preferences

    workspace = tmp_path / 'workspace'
    downloads = tmp_path / 'Downloads'
    keep = 0 if outcome == 'disabled' else 30
    save_preferences(workspace, {'keep_jobs': keep})
    job_id = 'a' * 32 if outcome == 'active' else None
    release = threading.Event()
    entered = threading.Event()
    finished = threading.Event()
    calls = []

    def prune(root, folder, limit, *, exclude):
        calls.append((root, folder, limit, exclude, threading.current_thread()))
        entered.set()
        release.wait(15)
        finished.set()

    monkeypatch.setattr(qt_app, 'downloads_folder', lambda: downloads)
    monkeypatch.setattr(qt_app, 'prune_published_jobs', prune)
    options = {}
    if outcome == 'injected':
        options['controller_factory'] = lambda *args: qt_app.JobController(*args)
    window = qt_app.QtWorkspaceApp(workspace, automatic_updates=False, startup_pruning=True, **options)
    window._timer.stop()
    window.controller.active = job_id is not None
    window.controller.job_id = job_id
    try:
        if outcome == 'closed':
            window.close()
        qt.processEvents()
        window.controller.active = False
        if outcome in ('eligible', 'active'):
            assert entered.wait(5)
            assert len(calls) == 1
            assert calls[0][:4] == (workspace, downloads, 30, job_id)
            assert calls[0][4] is not threading.current_thread()
            assert window.close()
            assert not finished.is_set()
        else:
            assert calls == []
    finally:
        release.set()
        window.controller.active = False
        window.close()
        if entered.is_set():
            assert finished.wait(5)


@pytest.mark.parametrize('failure', ['layout', 'report'])
def test_launcher_self_test_exits_without_dialog_or_private_paths(qt, tmp_path, monkeypatch, capsys, failure):
    import spt_qt
    from spt_desktop import qt_self_test

    def unexpected_dialog(*args):
        pytest.fail('An offline self-test must never open a startup error dialog')

    monkeypatch.setattr(spt_qt.QMessageBox, 'critical', unexpected_dialog)
    report = tmp_path / 'selftest.json'
    if failure == 'layout':
        monkeypatch.setattr(qt_self_test, '_check_layout', lambda *_: {'layout_b_wide': False})
    else:
        report.mkdir()

    assert spt_qt.main(['--self-test', '--report', str(report)]) != 0
    assert not report.is_file()
    assert capsys.readouterr().err == 'Qt GUI self-test failed.\n'


def test_inventory_filter_clears_consent_and_keeps_source_order(qt):
    from PySide6.QtCore import QItemSelectionModel

    from spt_desktop.qt_interactions import SelectionDialog

    records = [
        {'record_id': '2', 'meta': {'Jenis Pajak': 'PPN', 'Masa Pajak': '02022025'}},
        {'record_id': '1', 'meta': {'Jenis Pajak': 'PPh Badan', 'Masa Pajak': '2025'}},
    ]
    dialog = SelectionDialog(None, records, '0000000000000000', '2025')
    try:
        selection = dialog.table.selectionModel()
        flags = QItemSelectionModel.SelectionFlag.Select | QItemSelectionModel.SelectionFlag.Rows
        selection.select(dialog.table.model().index(0, 0), flags)
        selection.select(dialog.table.model().index(1, 0), flags)
        assert dialog.selected_ids() == ['2', '1']
        assert dialog.confirm.isEnabled()
        dialog.search.setText('02022025')
        assert dialog.table.model().rowCount() == 1
        assert dialog.selected_ids() == []
        assert not dialog.confirm.isEnabled()
    finally:
        dialog.close()


def test_overwrite_escape_keeps_files_and_timer_running(qt):
    from PySide6.QtCore import QTimer, Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    from spt_desktop.qt_interactions import OverwriteDialog

    dialog = OverwriteDialog(None, r'C:\Synthetic', [r'C:\Synthetic\SPT_PPN.xlsx'])
    try:
        ticks = []
        dialog.open()
        QTimer.singleShot(0, lambda: ticks.append(dialog.isVisible()))
        qt.processEvents()
        assert ticks == [True]
        assert dialog.decline.isDefault()
        QTest.keyClick(dialog, Qt.Key.Key_Escape)
        assert dialog.result() == QDialog.DialogCode.Rejected
        assert not dialog.isVisible()
    finally:
        dialog.close()


def test_upload_consent_requires_affirmative_action(qt):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    from spt_desktop.qt_interactions import UploadDialog

    for decision in (False, True):
        dialog = UploadDialog(None, {'folder': r'C:\Synthetic\KKP EWS', 'scope': 'Synthetic · 2025',
                                     'field': 'finalFile', 'files': [r'PPN\synthetic.xlsm']})
        try:
            dialog.open()
            assert dialog.decline.isDefault()
            if decision:
                dialog.confirm.click()
                assert dialog.result() == QDialog.DialogCode.Accepted
            else:
                QTest.keyClick(dialog, Qt.Key.Key_Escape)
                assert dialog.result() == QDialog.DialogCode.Rejected
        finally:
            dialog.close()


def test_case_picker_lists_only_detected_years_as_selectable_scopes(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow

    selected = []
    window = WorkspaceWindow({'cases': lambda: None, 'spt': lambda: None},
                             lambda *scope: selected.append(scope))
    try:
        download = window.tool_buttons['spt']
        window.set_cases([
            ('SYN-A', 'SYN-A', ('2025', '2024')),
            ('SYN-B', 'SYN-B', ()),
        ])
        assert not download.isEnabled()
        picker = window.case_picker
        assert picker.count() == 3
        assert picker.itemText(0) == '2025 · SYN-A'
        assert picker.itemText(1) == '2024 · SYN-A'
        assert picker.itemText(2) == 'Tahun pajak belum tersedia · SYN-B'
        assert not picker.model().item(2).isEnabled()
        picker.setCurrentIndex(1)
        assert selected == [('SYN-A', '2024')]
        window.set_job_state(active=False, scoped=True, stopping=False)
        assert download.isEnabled()
        window.set_job_state(active=True, scoped=True, stopping=False)
        assert not download.isEnabled()
        assert not window.case_picker.isEnabled()
        assert window.stop_button.isEnabled() is False  # No Stop action supplied.
        window.set_cases([])
        window.set_job_state(active=False, scoped=False, stopping=False)
        assert not download.isEnabled()
    finally:
        window.close()


def test_workspace_scope_summary_and_change_controls(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow

    window = WorkspaceWindow({'cases': lambda: None, 'spt': lambda: None}, lambda *_: None)
    try:
        window.show()
        qt.processEvents()
        assert window.case_picker.isVisible()
        window.set_cases([('SYN-A', 'PT Contoh Fiktif', ('2024', '2025'))],
                         selected_case='SYN-A', year='2025')
        qt.processEvents()
        assert window.scope_summary.text() == '2025 · PT Contoh Fiktif'
        assert window.case_picker.currentIndex() == 1
        assert not window.case_picker.isVisible()
        window.change_scope.click()
        assert window.case_picker.isVisible()
        window.set_job_state(active=True, scoped=True, stopping=False)
        assert not window.change_scope.isEnabled()
        assert not window.case_picker.isEnabled()
    finally:
        window.close()


@pytest.mark.parametrize('step', [
    'Other Step',
    'Create Audit Program ',
    'create audit program',
])
def test_audit_program_button_stays_red_for_non_exact_workflow_step(qt, step):
    from spt_desktop.qt_workspace import WorkspaceWindow
    from spt_desktop.ui_copy import copy_text
    from spt_desktop.workspace_scope import WorkspaceCase

    opens = []
    window = WorkspaceWindow(
        {'cases': lambda: None, 'audit_program': lambda: opens.append(True)},
        lambda *_: None,
    )
    button = window.editor_buttons['audit_program']
    try:
        assert not button.isEnabled()
        assert button.property('auditState') == 'blocked'
        assert button.toolTip() == copy_text('audit_program.error.workspace_scope')
        button.click()
        assert opens == []

        window.set_cases(
            [('SYN-A', 'Synthetic WP', ('2025',))],
            selected_case='SYN-A',
            year='2025',
            context={'SYN-A': WorkspaceCase(
                '0000000000000000', 'Synthetic WP', 'SYN-A', step)},
        )

        assert not button.isEnabled()
        assert button.property('auditState') == 'blocked'
        button.click()
        assert opens == []
    finally:
        window.close()


def test_audit_program_button_turns_green_for_exact_workflow_step(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow
    from spt_desktop.ui_copy import copy_text
    from spt_desktop.workspace_scope import WorkspaceCase

    opens = []
    window = WorkspaceWindow(
        {'cases': lambda: None, 'audit_program': lambda: opens.append(True)},
        lambda *_: None,
    )
    button = window.editor_buttons['audit_program']
    try:
        window.set_cases([
            ('SYN-OTHER', 'Other WP', ('2025',)),
            ('SYN-AUDIT', 'Audit WP', ('2025',)),
        ], selected_case='SYN-OTHER', year='2025', context={
            'SYN-OTHER': WorkspaceCase(
                '0000000000000001', 'Other WP', 'SYN-OTHER', 'Other Step'),
            'SYN-AUDIT': WorkspaceCase(
                '0000000000000002', 'Audit WP', 'SYN-AUDIT', 'Create Audit Program'),
        })
        assert not button.isEnabled()
        assert button.property('auditState') == 'blocked'

        window.case_picker.setCurrentIndex(1)
        assert button.isEnabled()
        assert button.property('auditState') == 'eligible'
        assert button.toolTip() == copy_text('tools.audit_program.help')
        button.click()
        assert opens == [True]

        window.set_job_state(active=True, scoped=True, stopping=False)
        assert not button.isEnabled()
        assert button.property('auditState') == 'eligible'

        window.set_job_state(active=False, scoped=True, stopping=False)
        assert button.isEnabled()

        window.case_picker.setCurrentIndex(0)
        assert not button.isEnabled()
        assert button.property('auditState') == 'blocked'
    finally:
        window.close()


def test_resume_button_is_red_until_verified_checkpoint_exists(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow
    from spt_desktop.ui_copy import copy_text

    opens = []
    window = WorkspaceWindow(
        {'cases': lambda: None, 'resume': lambda: opens.append(True)},
        lambda *_: None,
    )
    button = window.editor_buttons['resume']
    try:
        assert not button.isEnabled()
        assert button.property('resumeState') == 'blocked'
        assert button.toolTip() == copy_text('tools.resume.empty')
        button.click()
        assert opens == []

        window.set_resume_available(True)
        assert button.isEnabled()
        assert button.property('resumeState') == 'eligible'
        assert button.toolTip() == copy_text('tools.resume.choose')
        button.click()
        assert opens == [True]

        window.set_job_state(active=True, scoped=True, stopping=False)
        assert not button.isEnabled()
        assert button.property('resumeState') == 'eligible'

        window.set_job_state(active=False, scoped=True, stopping=False)
        assert button.isEnabled()

        window.set_resume_available(False)
        assert not button.isEnabled()
        assert button.property('resumeState') == 'blocked'
    finally:
        window.close()


@pytest.mark.parametrize('jobs,expected', [
    ([], 'blocked'),
    ([{'job_id': 'a' * 32}], 'eligible'),
])
def test_qt_resume_button_availability_comes_from_resume_scanner(
        qt, tmp_path, monkeypatch, jobs, expected):
    from spt_desktop import qt_app

    def scan(_workspace, *, check_cancel):
        check_cancel()
        return jobs

    monkeypatch.setattr(qt_app, 'resumable_jobs', scan)

    class Controller:
        active = False
        job_id = None
        operation = 'export'

        def __init__(self, _workspace, _callback):
            pass

        def close(self):
            pass

    window = qt_app.QtWorkspaceApp(
        tmp_path, controller_factory=Controller, automatic_updates=False)
    window._timer.stop()
    button = window.editor_buttons['resume']
    try:
        assert not button.isEnabled()
        assert button.property('resumeState') == 'blocked'
        assert window._resume_status_scan is not None
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()
        assert button.property('resumeState') == expected
        assert button.isEnabled() is (expected == 'eligible')
    finally:
        window.close()


def test_partial_resume_availability_survives_cancelled_prompt_scan(
        qt, tmp_path, monkeypatch):
    import threading

    from spt_desktop import qt_app

    identity = {
        'folder': [1, 2], 'npwp': '0000000000000001', 'year': 2025,
        'year_basis': 'period', 'inventory_sha256': 'a' * 64,
        'selection_sha256': 'b' * 64, 'selected_ids_sha256': 'c' * 64,
        'detail_source': 'json-first',
    }
    candidate = {
        'job_id': 'synthetic-export', 'npwp': identity['npwp'], 'year': '2025',
        'selected_count': 2, 'source_identity': identity,
    }
    gates = [threading.Event(), threading.Event()]
    answers = [[], [candidate]]
    calls = {'index': 0}

    def scan(_workspace, *, check_cancel):
        index = calls['index']
        calls['index'] += 1
        gates[index].wait(5)
        check_cancel()
        return answers[index]

    monkeypatch.setattr(qt_app, 'resumable_jobs', scan)

    class Controller:
        operation = 'export'
        active = False
        job_id = None

        def __init__(self, _workspace, callback):
            self.callback = callback
            self.starts = []
            self.case_refreshes = 0

        def start_my_cases(self, *_args, **_kwargs):
            self.case_refreshes += 1
            self.active = True
            self.job_id = 'synthetic-cases'
            return self.job_id

        def start_resume(self, source_job, _browser, _headless, *, account, source_identity):
            self.starts.append((source_job, account, source_identity))
            self.active = True
            self.job_id = 'synthetic-resume'
            return self.job_id

        def close(self):
            self.active = False

    window = qt_app.QtWorkspaceApp(
        tmp_path, controller_factory=Controller, automatic_updates=False)
    window._timer.stop()
    controller = window.controller
    button = window.editor_buttons['resume']
    try:
        gates[0].set()
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()
        assert not button.isEnabled()
        assert button.property('resumeState') == 'blocked'

        controller.active = True
        controller.job_id = 'synthetic-export'
        window._begin_job(controller.job_id, 'main.status.menyiapkan.aplikasi.untuk.mengunduh.spt',
                          identity['npwp'], '2025')
        controller.callback({'type': 'resume_attest', 'job_id': controller.job_id,
                             'stage': 'selection', 'percent': 30,
                             'resume_identity': identity})
        terminal = {'type': 'terminal', 'job_id': controller.job_id,
                    'status': 'PARTIAL', 'percent': 90}
        controller.active = False
        controller.callback(terminal)
        assert window._resume_status_scan is not None

        window.refresh_cases()
        assert controller.case_refreshes == 1
        controller.active = False
        window._finish_cases({'partial': False, 'rows': [
            ['0000000000000001', 'Refreshed WP', '2025', 'SYN-C', 'Audit'],
        ]}, 'complete')

        gates[1].set()
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()

        assert button.isEnabled()
        assert button.property('resumeState') == 'eligible'
        assert window._tool_dialog is None
        assert controller.starts == []
    finally:
        gates[0].set()
        gates[1].set()
        controller.active = False
        window.close()


def test_failed_resume_picker_scan_blocks_until_successful_refresh(
        qt, tmp_path, monkeypatch):
    from spt_desktop import qt_app
    from spt_desktop.ui_copy import copy_text

    candidate = {'job_id': 'synthetic-resume', 'npwp': '0000000000000001',
                 'year': '2025', 'selected_count': 1,
                 'source_identity': {'npwp': '0000000000000001', 'year': 2025}}
    answers = [[candidate], OSError('scan failed'), [candidate]]

    def scan(*_args, **_kwargs):
        result = answers.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(qt_app, 'resumable_jobs', scan)

    class Controller:
        active = False
        job_id = None
        operation = 'export'

        def __init__(self, _workspace, _callback):
            pass

        def close(self):
            pass

    window = qt_app.QtWorkspaceApp(
        tmp_path, controller_factory=Controller, automatic_updates=False)
    window._timer.stop()
    button = window.editor_buttons['resume']
    try:
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()
        assert button.isEnabled()

        button.click()
        dialog = window._tool_dialog
        picker_future = window._resume_scan[2]
        with pytest.raises(OSError):
            picker_future.result(timeout=5)
        window._poll_resume()

        assert not button.isEnabled()
        assert button.property('resumeState') == 'blocked'
        assert dialog.help_label.text() == copy_text('resume.error')

        dialog.reject()
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()
        assert button.isEnabled()
        assert button.property('resumeState') == 'eligible'
    finally:
        window.close()


def test_export_complete_refreshes_resume_availability_to_blocked(
        qt, tmp_path, monkeypatch):
    from spt_desktop import qt_app

    candidate = {
        'job_id': 'synthetic-export', 'npwp': '0000000000000001',
        'year': '2025', 'selected_count': 1,
        'source_identity': {'npwp': '0000000000000001', 'year': 2025},
    }
    answers = [[candidate], []]

    def scan(*_args, **_kwargs):
        return answers.pop(0)

    monkeypatch.setattr(qt_app, 'resumable_jobs', scan)

    class Controller:
        active = False
        job_id = None
        operation = 'export'

        def __init__(self, _workspace, callback):
            self.callback = callback

        def close(self):
            pass

    window = qt_app.QtWorkspaceApp(
        tmp_path, controller_factory=Controller, automatic_updates=False)
    window._timer.stop()
    controller = window.controller
    button = window.editor_buttons['resume']
    try:
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()
        assert button.isEnabled()
        assert button.property('resumeState') == 'eligible'

        controller.job_id = 'synthetic-export'
        controller.active = True
        window._begin_job(controller.job_id, 'main.status.menyiapkan.aplikasi.untuk.mengunduh.spt',
                          candidate['npwp'], candidate['year'])
        controller.active = False
        controller.callback({'type': 'terminal', 'job_id': controller.job_id,
                             'status': 'COMPLETE', 'percent': 100,
                             'output': str(tmp_path / candidate['npwp'] / '2025')})

        assert window.state.terminal_status == 'COMPLETE'
        assert window._resume_status_scan is not None
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()

        assert not button.isEnabled()
        assert button.property('resumeState') == 'blocked'
        assert window._tool_dialog is None
    finally:
        window.close()


def test_workspace_scope_identity_uses_catalog_template(qt, monkeypatch):
    from types import SimpleNamespace

    from spt_desktop import qt_workspace
    from spt_desktop.qt_workspace import WorkspaceWindow

    real_format_text = qt_workspace.format_text
    expected_identity = 'SYNTHETIC CATALOG 0000000000000001::SYN-A'

    def synthetic_format_text(key, **values):
        if key == 'workspace.case_identity':
            return f"SYNTHETIC CATALOG {values['npwp']}::{values['case_number']}"
        return real_format_text(key, **values)

    monkeypatch.setattr(qt_workspace, 'format_text', synthetic_format_text)
    window = WorkspaceWindow({'cases': lambda: None, 'spt': lambda: None}, lambda *_: None)
    case = SimpleNamespace(
        name='PT Contoh Fiktif', npwp='0000000000000001', case_number='SYN-A',
        workflow_step='Create Audit Program', due_date=None)
    try:
        window.set_cases(
            [('SYN-A', 'PT Contoh Fiktif', ('2025',))],
            selected_case='SYN-A', year='2025', context={'SYN-A': case})
        assert window.scope_identity.text() == expected_identity
    finally:
        window.close()


@pytest.mark.parametrize('copy', [False, True], ids=['open-folder', 'copy-path'])
def test_use_folder_blocks_shell_and_clipboard_when_faktur_evidence_changes(
        qt, tmp_path, monkeypatch, copy):
    from contextlib import contextmanager
    from types import SimpleNamespace

    from spt_desktop import qt_app
    from spt_desktop.workspace_evidence import hold_workspace_evidence

    npwp = '0000000000000001'
    year = '2025'
    folder = tmp_path / f'{npwp} - Synthetic WP' / year
    detail = folder / 'Detail Faktur'
    detail.mkdir(parents=True)
    audit = detail / 'Audit_Faktur.csv'
    audit.write_text('NPWP,Tahun\n', encoding='utf-8')
    with hold_workspace_evidence(folder) as proof:
        pass

    opened = []
    monkeypatch.setattr(qt_app.os, 'startfile', lambda path: opened.append(path), raising=False)
    monkeypatch.setattr(qt_app, 'copy_text', lambda _key: 'unverified')
    monkeypatch.setattr(qt_app, 'snapshot_storage_folder', lambda *_args: 'snapshot')

    @contextmanager
    def held_storage(_workspace, _snapshot, _downloads):
        yield tmp_path

    monkeypatch.setattr(qt_app, 'held_storage_folder', held_storage)
    monkeypatch.setattr(qt_app, 'kkp_ews_scope', lambda _storage, path: Path(path))

    refreshed = []

    class Status:
        def setText(self, text):
            self.text = text

    fake = SimpleNamespace(
        selection=SimpleNamespace(scope=SimpleNamespace(npwp=npwp, year=year)),
        controller=SimpleNamespace(active=False),
        _closing=False,
        _evidence=(str(folder), proof, 'snapshot'),
        workspace=tmp_path,
        status=Status(),
        _refresh_results=lambda: refreshed.append(True),
    )
    audit.unlink()
    qt.clipboard().clear()

    qt_app.QtWorkspaceApp._use_folder(fake, copy=copy)

    assert refreshed == [True]
    assert opened == []
    assert qt.clipboard().text() == ''


def test_workspace_invalidates_folder_actions_on_scope_change(qt, tmp_path):
    from spt_desktop.qt_workspace import WorkspaceWindow

    window = WorkspaceWindow({'open': lambda: None, 'spt': lambda: None}, lambda *_: None)
    try:
        window.set_cases([('SYN-A', 'PT Contoh Fiktif', ('2025', '2024'))],
                         selected_case='SYN-A', year='2025')
        generation = window.results_generation
        window.set_results(tmp_path, {'spt': 'receipt', 'receipts': ['resume.xlsx']}, generation=generation)
        assert window.open_button.isEnabled()
        assert window.copy_path.isEnabled()
        assert window.result_receipts.item(0).text() == 'resume.xlsx'
        window.copy_path.click()
        assert qt.clipboard().text() == str(tmp_path)
        window.change_scope.click()
        window.case_picker.setCurrentIndex(1)
        window.set_results(tmp_path, {'spt': 'receipt', 'receipts': ['resume.xlsx']}, generation=generation)
        assert not window.open_button.isEnabled()
        assert not window.copy_path.isEnabled()
        assert window.output_path.text() == 'Folder hasil belum terverifikasi'
        assert window.result_receipts.count() == 0
    finally:
        qt.clipboard().clear()
        window.close()


def _visible_case_text(window):
    from PySide6.QtWidgets import QLabel

    return {label.text() for label in window.scope_panel.findChildren(QLabel) if label.isVisibleTo(window)}


def test_qt_workspace_dispatches_scoped_job_and_private_selection(qt, tmp_path, monkeypatch):
    from spt_desktop import qt_app

    class Controller:
        active = False
        job_id = None

        def __init__(self, root, callback):
            self.callback = callback
            self.case_result = None
            self.replies = []

        def start_my_cases(self, browser, headless, *, account):
            self.job_id, self.operation, self.active = 'synthetic-cases', 'my_cases', True
            return self.job_id

        def take_my_cases_result(self):
            return self.case_result

        def start(self, npwp, year, browser, headless, **options):
            self.start_scope = npwp, year, options
            self.job_id, self.operation, self.active = 'synthetic-spt', 'export', True
            return self.job_id

        def read_request(self, event):
            return {'records': [{'record_id': 'synthetic-id', 'meta': {'Jenis Pajak': 'PPN'}}]}

        def respond(self, kind, request_id, payload):
            self.replies.append((kind, request_id, payload))
            return True

        def stop(self):
            self.stopped = True
            return True

        def poll(self):
            return self.active

        def close(self):
            self.active = False

    monkeypatch.setattr(qt_app, 'read_workspace_results', lambda *_: None)
    monkeypatch.setattr(qt_app, 'scan_case_folders', lambda *_: frozenset())
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=Controller)
    controller = window.controller
    try:
        window.refresh_button.click()
        assert controller.active
        controller.active = False
        controller.callback({'type': 'terminal', 'job_id': 'synthetic-cases', 'stage': 'finished',
                             'status': 'BLOCKED', 'message_code': 'my_cases.auth_http_500'})
        assert window.refresh_button.isEnabled()
        assert window.status.text() == 'Login Coretax gagal (HTTP 500). Coba lagi nanti.'
        assert not window.tool_buttons['spt'].isEnabled()

        window.refresh_button.click()
        assert controller.active
        controller.active = False
        controller.case_result = {
            'rows': [
                ['0000000000000000', 'PT Contoh Fiktif', '2024, 2025', 'SYN-A',
                 'Create Notification of Audit Result (SPHP)', '2027-03-12T00:00:00+07:00'],
                ['0000000000000000', 'PT Contoh Fiktif', '2025', 'SYN-B', 'Create Audit Program'],
            ],
            'partial': True,
        }
        controller.callback({'type': 'terminal', 'job_id': 'synthetic-cases', 'status': 'PARTIAL'})
        assert _visible_case_text(window) == {'Detail Kasus', 'Kasus dan tahun pajak'}
        assert window.status.text() == 'Hasil parsial: 2 kasus terverifikasi.'
        assert not window.tool_buttons['spt'].isEnabled()
        window.case_picker.setCurrentIndex(2)
        assert 'Progess Kasus : Create Audit Program' in _visible_case_text(window)
        assert 'Jatuh Tempo Kasus : tidak tersedia' in _visible_case_text(window)
        window.change_scope.click()
        window.case_picker.setCurrentIndex(1)
        assert 'Progess Kasus : Create Audit Program' not in _visible_case_text(window)
        assert 'Progess Kasus : Create Notification of Audit Result (SPHP)' in _visible_case_text(window)
        assert 'Jatuh Tempo Kasus : 12 Maret 2027' in _visible_case_text(window)
        window.tool_buttons['spt'].click()
        assert controller.start_scope == (
            '0000000000000000', '2025', {'detail_source': 'json-first', 'account': '', 'case_bound': True})

        event = {'type': 'selection_required', 'job_id': 'synthetic-spt', 'request_id': 'a' * 32, 'percent': 20}
        controller.callback(event)
        dialog = window.interaction
        assert dialog.isVisible()
        dialog.table.selectRow(0)
        dialog.confirm.click()
        assert controller.replies == [('selection', 'a' * 32, {'selected_ids': ['synthetic-id']})]
        assert window.interaction is None
        controller.callback(event)
        assert window.interaction is None
        window.stop_button.click()
        assert controller.stopped
        assert not window.stop_button.isEnabled()
        assert not window.tool_buttons['spt'].isEnabled()
    finally:
        controller.active = False
        window.close()


class _CaseRefreshController:
    active = False
    job_id = None
    operation = 'my_cases'
    result = None

    def __init__(self, root, callback):
        self.callback = callback

    def start_my_cases(self, *args, **kwargs):
        self.active = True
        self.job_id = 'synthetic-refresh'
        return self.job_id

    def take_my_cases_result(self):
        return self.result

    def poll(self):
        return self.active

    def close(self):
        self.active = False


@pytest.mark.parametrize('partial', [False, True])
def test_case_refresh_restores_local_rows_and_matches_folders_on_restart(qt, tmp_path, partial):
    from spt_desktop import qt_app
    from spt_desktop.desktop_preferences import save_preferences
    from spt_desktop.ui_copy import copy_text

    workspace = tmp_path / 'workspace'
    storage = tmp_path / 'Downloads'
    storage.mkdir()
    (storage / '0000000000000001 - Previous Name').mkdir()
    (storage / '0000000000000002 - Ambiguous A').mkdir()
    (storage / '0000000000000002 - Ambiguous B').mkdir()
    preferences = {'identifier': 'synthetic-operator', 'storage_folder': str(storage)}
    save_preferences(workspace, preferences)

    def open_workspace():
        return qt_app.QtWorkspaceApp(workspace, controller_factory=_CaseRefreshController,
                                     automatic_updates=False)

    first = open_workspace()
    try:
        first.refresh_button.click()
        first.controller.result = {'partial': partial, 'rows': [
            ['0000000000000001', 'PT Synthetic', '2024, 2025', 'SYN-A',
             'Create Notification of Audit Result (SPHP)', '2027-03-12T00:00:00+07:00'],
            ['0000000000000002', 'PT Second', '', 'SYN-B', 'Audit'],
        ]}
        first.controller.active = False
        first.controller.callback({'type': 'terminal', 'job_id': first.controller.job_id,
                                   'status': 'PARTIAL' if partial else 'COMPLETE', 'case_account_bound': True})
    finally:
        first.close()

    second = open_workspace()
    try:
        assert second.controller.job_id is None
        assert second.case_picker.count() == 3
        assert second.case_picker.currentIndex() == -1
        expected_status = (copy_text('my_cases.qt_cached_partial', count=2) if partial
                           else copy_text('my_cases.cached'))
        assert second.status.text() == expected_status
        second._folder_scan[1].result(timeout=5)
        second._poll_case_folders()
        label = copy_text('workspace.case_folder_found')
        assert second.case_picker.itemText(0).startswith('2024 · ')
        assert second.case_picker.itemText(1).startswith('2025 · ')
        assert all(label in second.case_picker.itemText(index) for index in (0, 1))
        assert label not in second.case_picker.itemText(2)
        assert not second.case_picker.model().item(2).isEnabled()
        assert not second.open_button.isEnabled()
        second.case_picker.setCurrentIndex(1)
        assert second.selection.scope.year == '2025'
        assert second.case_progress.text() == 'Progess Kasus : Create Notification of Audit Result (SPHP)'
        assert second.case_due.text() == 'Jatuh Tempo Kasus : 12 Maret 2027'

        second.refresh_button.click()
        second.controller.active = False
        second.controller.callback({'type': 'terminal', 'job_id': second.controller.job_id, 'stage': 'finished',
                                    'status': 'BLOCKED', 'message_code': 'my_cases.auth_http_500'})
        assert second.status.text() == 'Login Coretax gagal (HTTP 500). Coba lagi nanti.'
        assert second.case_picker.count() == 3
        assert second.case_picker.currentIndex() == 1
        assert second.case_due.text() == 'Jatuh Tempo Kasus : 12 Maret 2027'
    finally:
        second.close()

    save_preferences(workspace, {**preferences, 'identifier': 'different-synthetic-operator'})
    other = open_workspace()
    try:
        assert other.case_picker.count() == 0
    finally:
        other.close()


@pytest.mark.parametrize('login_prompt', [True, False])
def test_unbound_case_refresh_keeps_rows_session_only(qt, tmp_path, login_prompt):
    from spt_desktop import qt_app
    from spt_desktop.desktop_preferences import save_preferences

    storage, workspace = tmp_path / 'Downloads', tmp_path / 'workspace'
    storage.mkdir()
    save_preferences(workspace, {'identifier': 'synthetic-operator', 'storage_folder': str(storage),
                                 'headless': False})
    window = qt_app.QtWorkspaceApp(workspace, controller_factory=_CaseRefreshController,
                                   automatic_updates=False)
    try:
        window.refresh_button.click()
        controller = window.controller
        if login_prompt:
            controller.callback({'type': 'login_required', 'job_id': controller.job_id})
        controller.result = {'partial': False, 'rows': [
            ['0000000000000000', 'PT Synthetic', '2025', 'SYN-A', 'Audit'],
        ]}
        controller.active = False
        controller.callback({'type': 'terminal', 'job_id': controller.job_id, 'status': 'COMPLETE'})
        assert window.case_picker.count() == 1
        assert not (workspace / 'my-cases.json').exists()
    finally:
        window.close()

    reopened = qt_app.QtWorkspaceApp(workspace, controller_factory=_CaseRefreshController,
                                     automatic_updates=False)
    try:
        assert reopened.case_picker.count() == 0
    finally:
        reopened.close()


def test_legacy_unbound_case_cache_is_ignored(qt, tmp_path):
    from spt_desktop import qt_app
    from spt_desktop.desktop_preferences import save_preferences

    save_preferences(tmp_path, {'identifier': 'synthetic-operator'})
    (tmp_path / 'my-cases.json').write_text(json.dumps({
        'schema': 1, 'account': 'synthetic-operator',
        'result': {'partial': False, 'rows': [
            ['0000000000000000', 'PT Synthetic', '2025', 'SYN-A', 'Audit'],
        ]},
    }), encoding='utf-8')
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=_CaseRefreshController,
                                   automatic_updates=False)
    try:
        assert window.case_picker.count() == 0
    finally:
        window.close()


class _DownloadMonitorController:
    active = False
    job_id = None
    operation = 'export'

    def __init__(self, root, callback):
        self.callback = callback

    def start(self, *args, **kwargs):
        self.job_id = 'a' * 32
        self.active = True
        return self.job_id

    def close(self):
        self.active = False

    def stop(self):
        return True

    def poll(self):
        return self.active


@pytest.mark.parametrize('status,percent,retry', [
    ('COMPLETE', 100, False), ('PARTIAL', 40, False), ('ERROR', 40, False),
    ('BLOCKED', 40, False), ('CANCELLED', 40, False), ('COMPLETE', 100, True), ('CANCELLED', 40, True),
])
def test_download_monitor_uses_reconciled_terminal_status(qt, tmp_path, monkeypatch, status, percent, retry):
    from PySide6.QtTest import QTest

    from spt_desktop import qt_app, qt_workspace_storage

    monkeypatch.setattr(qt_app, 'read_workspace_results', lambda *_: None)
    monkeypatch.setattr(qt_app, 'scan_case_folders', lambda *_: frozenset())
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=_DownloadMonitorController, automatic_updates=False)

    try:
        window._finish_cases({'partial': False, 'rows': [
            ['0000000000000000', 'PT Synthetic', '2025', 'SYN-A', 'Audit'],
        ]}, 'error')
        window.case_picker.setCurrentIndex(0)
        assert window.selection.scope.year == '2025'
        window.tool_buttons['spt'].click()
        job_id = window.controller.job_id
        monitor_path = tmp_path / 'task-progress' / f'{job_id}.json'

        def read_monitor():
            return json.loads(monitor_path.read_text(encoding='utf-8'))

        assert read_monitor()['status'] == 'RUNNING'
        event = {'type': 'progress', 'job_id': job_id, 'stage': 'details', 'percent': 40,
                 'message': 'private synthetic message'}
        window.controller.callback(event)
        assert read_monitor()['percent'] == 40
        terminal = {'type': 'terminal', 'job_id': job_id, 'status': status, 'percent': percent,
                    'output': str(tmp_path) if status in ('COMPLETE', 'PARTIAL') else None}
        window.controller.callback(terminal)
        assert read_monitor()['status'] == 'RUNNING'
        if status == 'CANCELLED':
            window.stop_button.click()
            assert read_monitor()['status'] == 'STOPPING'
        failures = []
        if retry:
            replace_json = qt_workspace_storage._replace_json

            def briefly_busy(path, snapshot):
                if path == monitor_path and snapshot['status'] == status and not failures:
                    failures.append(path)
                    raise PermissionError('Synthetic sharing violation')
                return replace_json(path, snapshot)

            monkeypatch.setattr(qt_workspace_storage, '_replace_json', briefly_busy)
        window.controller.active = False
        window.controller.callback(terminal)
        if retry:
            assert failures == [monitor_path]
            assert read_monitor()['status'] == ('STOPPING' if status == 'CANCELLED' else 'RUNNING')
            assert window.close() is False
            for _ in range(20):
                QTest.qWait(50)
                if read_monitor()['status'] == status:
                    break
        latest = read_monitor()
        assert (latest['status'], latest['percent'], latest['tool']) == (status, percent, 'spt')
        assert set(latest) == {'schema', 'job_id', 'tool', 'status', 'percent', 'started_at', 'updated_at'}
        window.controller.callback(event)
        assert read_monitor() == latest
    finally:
        window.controller.active = False
        window.close()


@pytest.mark.parametrize('open_update', [False, True])
def test_automatic_update_waits_for_settings_to_close(qt, tmp_path, monkeypatch, open_update):
    import json
    import threading
    import webbrowser

    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel, QPushButton

    from spt_desktop import build_info, diagnostics, update_notice
    from spt_desktop.qt_app import QtWorkspaceApp

    installed = {'schema': 1, 'commit': 'a' * 40, 'run_id': '419', 'run_attempt': 1}
    (tmp_path / 'build-info.json').write_text(json.dumps(installed), encoding='utf-8')
    monkeypatch.setattr(build_info, 'resource_root', lambda: tmp_path)
    requests, outcomes, opened = [], [], []

    def fetch(url, build):
        requests.append((url, build, threading.current_thread() is threading.main_thread()))
        return update_notice.UpdateNotice('b' * 40, '420', 1)

    def record(event, **fields):
        if event == 'update.check':
            outcomes.append(fields['update_check_result'])

    def open_folder(url, *, new):
        opened.append((url, new))
        return True

    monkeypatch.setattr(update_notice, 'fetch_notice', fetch)
    monkeypatch.setattr(diagnostics, 'record', record)
    monkeypatch.setattr(webbrowser, 'open', open_folder)
    window = QtWorkspaceApp(tmp_path)
    try:
        window.show()
        window.settings_button.click()
        settings = qt.activeModalWidget()
        assert settings is not None
        assert _wait_for_qt(lambda: 'notice_deferred' in outcomes)
        assert qt.activeModalWidget() is settings
        assert requests == [(update_notice.MANIFEST_URL, installed, False)]
        assert opened == []

        QTest.keyClick(settings, Qt.Key.Key_Escape)
        assert _wait_for_qt(lambda: qt.activeModalWidget() is not None
                            and qt.activeModalWidget().windowTitle() == 'Pembaruan')
        notice = qt.activeModalWidget()
        assert [label.text() for label in notice.findChildren(QLabel)] == ['update tersedia']
        assert opened == []
        if open_update:
            next(button for button in notice.findChildren(QPushButton) if button.text() == 'Update').click()
            assert opened == [(update_notice.UPDATE_FOLDER_URL, 2)]
        else:
            QTest.keyClick(notice, Qt.Key.Key_Escape)
            assert opened == []
        assert not notice.isVisible()
    finally:
        window.close()


def _wait_for_qt(condition):
    from time import monotonic

    from PySide6.QtTest import QTest

    deadline = monotonic() + 5
    while not condition() and monotonic() < deadline:
        QTest.qWait(20)
    return condition()


def test_qt_update_lookup_failure_is_silent_and_retries_the_next_day(qt, tmp_path, monkeypatch):
    import threading
    import webbrowser

    from spt_desktop import qt_update_notice, update_notice
    from spt_desktop.qt_app import QtWorkspaceApp

    installed = {'schema': 1, 'commit': 'a' * 40, 'run_id': '419', 'run_attempt': 1}
    monkeypatch.setattr(qt_update_notice, 'read_build_info', lambda: installed)
    requests = []
    opened = []

    def fetch(url, build):
        requests.append((url, build, threading.current_thread() is threading.main_thread()))
        raise update_notice.UpdateLookupError('synthetic lookup failure')

    monkeypatch.setattr(update_notice, 'fetch_notice', fetch)
    monkeypatch.setattr(webbrowser, 'open', lambda *args, **kwargs: opened.append(args))
    window = QtWorkspaceApp(tmp_path)
    try:
        window.show()
        timer = window._updates._schedule
        day_ms = 86_400_000
        assert _wait_for_qt(lambda: timer.isActive() and timer.interval() == day_ms)
        assert requests == [(update_notice.MANIFEST_URL, installed, False)]
        assert qt.activeModalWidget() is None
        assert opened == []

        timer.start(0)
        assert _wait_for_qt(lambda: timer.isActive() and timer.interval() == day_ms)
        assert requests == [(update_notice.MANIFEST_URL, installed, False)] * 2
        assert qt.activeModalWidget() is None
        assert opened == []
    finally:
        window.close()


def test_layout_b_reflows_and_keeps_stop_visible(qt):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QLabel

    from spt_desktop.qt_workspace import WorkspaceWindow
    from spt_desktop.ui_copy import copy_text
    from spt_desktop.workspace_scope import WorkspaceCase

    ui = Path(__file__).resolve().parents[1] / 'resources' / 'ui'
    wide_style = (ui / 'workspace.qss').read_text(encoding='utf-8')
    compact_style = (ui / 'workspace-compact.qss').read_text(encoding='utf-8')
    stopped = []

    def noop():
        pass

    actions = dict.fromkeys(
        ('cases', 'settings', 'spt', 'mpn', 'faktur', 'kkp_ews', 'kkp', 'audit_program',
         'upload', 'resume', 'consolidation', 'stop', 'open', 'logs'), noop)
    actions['stop'] = lambda: stopped.append(True)
    window = WorkspaceWindow(actions, noop)
    try:
        def layout_evidence():
            area = window.screen().availableGeometry()
            frame = window.frameGeometry()
            viewport = window.scroll.viewport()
            return (
                f'delivered={(window.width(), window.height())} '
                f'work_area={(area.x(), area.y(), area.width(), area.height())} '
                f'frame={(frame.x(), frame.y(), frame.width(), frame.height())} '
                f'viewport={(viewport.width(), viewport.height())} '
                f'compact={window._compact_layout}')

        def resize_workspace(width, height, *, compact, style):
            target = (width, height)
            window.resize(width, height)
            assert _wait_for_qt(
                lambda: (window.width(), window.height()) == target), (
                    f'window manager did not deliver requested={target} {layout_evidence()}')
            assert _wait_for_qt(
                lambda: window._compact_layout is compact
                and window.centralWidget().styleSheet() == style), (
                    f'reflow mismatch requested={target} expected_compact={compact} '
                    f'{layout_evidence()}')

        window.set_cases([('SYN-B', 'PT Contoh Fiktif', ('2025',))],
                         selected_case='SYN-B', year='2025',
                         context={'SYN-B': WorkspaceCase('0000000000000000', 'PT Contoh Fiktif', 'SYN-B',
                                                        'Create Notification of Audit Result (SPHP)',
                                                        due_date='2027-03-12T00:00:00+07:00')})
        window.set_results(r'C:\Synthetic\PT Contoh Fiktif\2025',
                           {'spt': 'receipt', 'mpn': 'partial', 'faktur': 'missing', 'kkp_ews': 'missing',
                            'receipts': ['resume.xlsx', 'MPN_2025.xlsx']},
                           generation=window.results_generation)
        window.show()
        qt.processEvents()
        resize_workspace(960, 700, compact=False, style=wide_style)
        cards = window.columns.itemAt(0).widget()
        assert window.folder_panel.x() > cards.x(), (
            window.size(), window.screen().availableGeometry(), window.devicePixelRatioF())
        assert window.centralWidget().styleSheet() == wide_style
        assert window.badges['spt'].property('resultStatus') == 'receipt'
        assert window.badges['mpn'].property('resultStatus') == 'partial'
        assert window.tool_buttons['spt'].property('role') == 'download'
        consolidate = window.download_cards['consolidation']
        assert consolidate.x() == window.download_cards['spt'].x()
        assert consolidate.y() > window.download_cards['kkp_ews'].y()
        assert window.download_cards['kkp_ews'].y() > window.download_cards['spt'].y()
        assert window.download_cards['kkp_ews'].y() == window.download_cards['faktur'].y()
        assert window.download_cards['faktur'].x() > window.download_cards['kkp_ews'].x()
        placeholder = window.placeholder_cards['mapping']
        assert placeholder.x() > consolidate.x()
        assert placeholder.y() == consolidate.y()
        assert copy_text('workspace.tool.mapping_kkp_ews') in [
            label.text() for label in placeholder.findChildren(QLabel)]
        assert copy_text('workspace.tool.mapping_kkp_ews.coming_soon') in [
            label.text() for label in placeholder.findChildren(QLabel)]
        assert list(window.flow_arrows) == [
            ('spt', 'mpn'), ('mpn', 'faktur'), ('faktur', 'kkp_ews'),
            ('kkp_ews', 'consolidation'), ('consolidation', 'mapping'),
        ]
        assert [arrow.text() for arrow in window.flow_arrows.values()] == [
            '→', '↓', '←', '↓', '→']
        assert window.flow_arrows[('spt', 'mpn')].property('flowState') == 'done'
        assert window.flow_arrows[('mpn', 'faktur')].property('flowState') == ''
        assert not window.tool_buttons['consolidation'].isEnabled()
        assert not window.stop_button.isVisible()
        badge = window.badges['spt']
        assert badge.mapTo(window.download_cards['spt'], badge.rect().topLeft()).x() > 14
        QTest.keyClick(window.change_scope, Qt.Key.Key_Space)
        assert window.case_picker.isVisible()
        QTest.keyClick(window.change_scope, Qt.Key.Key_Space)
        assert not window.case_picker.isVisible()
        qt.processEvents()
        artifact = os.environ.get('SPT_QT_LAYOUT_ARTIFACT')
        if artifact:
            path = Path(artifact)
            path.parent.mkdir(parents=True, exist_ok=True)
            assert window.grab().save(str(path), 'PNG')

        resize_workspace(690, 580, compact=True, style=wide_style + compact_style)
        window.set_job_state(active=True, scoped=True, stopping=False)
        qt.processEvents()
        assert window.folder_panel.y() > cards.y()
        assert window.centralWidget().styleSheet() == wide_style + compact_style
        assert window.scroll.widget().width() <= window.scroll.viewport().width()
        assert window.stop_button.isVisible()
        assert window.stop_button.isEnabled()
        stop_position = window.stop_button.mapTo(window, window.stop_button.rect().topLeft())
        assert window.rect().contains(window.stop_button.rect().translated(stop_position))
        assert not window.copy_path.isEnabled()
        QTest.keyClick(window.stop_button, Qt.Key.Key_Space)
        assert stopped == [True]
        if artifact:
            compact = path.with_stem(path.stem + '-compact')
            assert window.grab().save(str(compact), 'PNG')

        resize_workspace(960, 700, compact=False, style=wide_style)

        resize_workspace(420, 460, compact=True, style=wide_style + compact_style)
        overflow = window.scroll.horizontalScrollBar()
        assert overflow.isVisible() and overflow.maximum() > 0
        viewport = window.scroll.viewport()
        for key in ('kkp', 'audit_program', 'resume'):
            button = window.editor_buttons[key]
            window.scroll.ensureWidgetVisible(button, 0, 0)
            bounds = button.rect().translated(button.mapTo(viewport, button.rect().topLeft()))
            assert viewport.rect().contains(bounds), (key, bounds, viewport.size())
            assert window.stop_button.isVisible()
            stop_position = window.stop_button.mapTo(window, window.stop_button.rect().topLeft())
            assert window.rect().contains(window.stop_button.rect().translated(stop_position))

        resize_workspace(960, 700, compact=False, style=wide_style)
        assert window.centralWidget().styleSheet() == wide_style, layout_evidence()
    finally:
        window.close()


def test_qt_workspace_flow_arrows_turn_green_when_step_done(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow
    from spt_desktop.workspace_scope import WorkspaceCase

    def noop():
        pass

    actions = dict.fromkeys(
        ('cases', 'settings', 'spt', 'mpn', 'faktur', 'kkp_ews', 'kkp', 'audit_program',
         'upload', 'resume', 'consolidation', 'stop', 'open', 'logs'), noop)
    window = WorkspaceWindow(actions, noop)
    try:
        window.set_cases(
            [('SYN-B', 'PT Contoh Fiktif', ('2025',))],
            selected_case='SYN-B', year='2025',
            context={'SYN-B': WorkspaceCase(
                '0000000000000000', 'PT Contoh Fiktif', 'SYN-B',
                'Create Notification of Audit Result (SPHP)')})
        folder = r'C:\Synthetic\PT Contoh Fiktif\2025'
        statuses = {'spt': 'receipt', 'mpn': 'partial', 'faktur': 'missing',
                    'kkp_ews': 'missing'}
        window.set_results(folder, statuses, generation=window.results_generation)
        button = window.tool_buttons['consolidation']
        assert button.accessibleDescription() == button.toolTip() == 'Belum siap'
        assert [arrow.property('flowState') for arrow in window.flow_arrows.values()] == [
            'done', '', '', '', '']
        statuses = {**statuses, 'mpn': 'complete'}
        window.set_results(folder, statuses, generation=window.results_generation)
        assert [arrow.property('flowState') for arrow in window.flow_arrows.values()] == [
            'done', 'done', '', '', '']
        statuses = {**statuses, 'faktur': 'complete'}
        window.set_results(folder, statuses, generation=window.results_generation)
        assert [arrow.property('flowState') for arrow in window.flow_arrows.values()] == [
            'done', 'done', 'done', '', '']
        statuses = {**statuses, 'kkp_ews': 'unverified',
                    'consolidation': 'a' * 64, 'blockers': []}
        window.set_results(folder, statuses, generation=window.results_generation)
        assert window.tool_buttons['consolidation'].isEnabled()
        assert button.accessibleDescription() == button.toolTip() == 'Siap dibuat'
        assert [arrow.property('flowState') for arrow in window.flow_arrows.values()] == [
            'done', 'done', 'done', '', '']
        window.invalidate_results()
        assert all(arrow.property('flowState') == ''
                   for arrow in window.flow_arrows.values())
        window.set_results(folder, statuses, generation=window.results_generation)
        assert [arrow.property('flowState') for arrow in window.flow_arrows.values()] == [
            'done', 'done', 'done', '', '']
        window.invalidate_results()
        window.set_results(folder, {'spt': 'receipt', 'mpn': 'complete',
                                    'faktur': 'complete', 'kkp_ews': 'missing',
                                    'consolidation': 'b' * 64, 'blockers': []},
                           generation=window.results_generation)
        assert [arrow.property('flowState') for arrow in window.flow_arrows.values()] == [
            'done', 'done', 'done', '', '']
    finally:
        window.close()


def test_qt_workspace_flow_arrows_skip_absent_tools(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow

    def noop():
        pass

    actions = {key: noop for key in (
        'cases', 'settings', 'spt', 'mpn', 'faktur', 'kkp',
        'audit_program', 'upload', 'resume', 'consolidation', 'stop', 'open', 'logs')}
    window = WorkspaceWindow(actions, noop)
    try:
        assert ('faktur', 'kkp_ews') not in window.flow_arrows
        assert ('kkp_ews', 'consolidation') not in window.flow_arrows
        assert all(
            source in window.tool_buttons and (
                target == 'mapping' or target in window.tool_buttons)
            for source, target in window.flow_arrows)
        assert [arrow.text() for arrow in window.flow_arrows.values()] == ['→', '↓', '→']
    finally:
        window.close()


def _assert_startup_card_content(window, viewport, full_cards):
    from PySide6.QtWidgets import QLabel

    for card in window.download_cards.values():
        labels = {label.property('role'): label for label in card.findChildren(QLabel)}
        title = labels['heading']
        assert title.isVisibleTo(viewport), title.text()
        bounds = title.rect().translated(title.mapTo(viewport, title.rect().topLeft()))
        assert viewport.rect().contains(bounds), (title.text(), bounds, viewport.size())
        assert labels['caption'].isVisibleTo(viewport) is full_cards


@pytest.mark.parametrize('width,height,full_cards', [
    pytest.param(960, 510, False, id='short-work-area'),
    pytest.param(1280, 900, True, id='roomy-work-area'),
])
@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_layout_b_reflows_at_startup_without_scrolling(qt, tmp_path, monkeypatch, width, height,
                                                       full_cards, theme):
    from PySide6.QtCore import QRect, Qt
    from PySide6.QtGui import QScreen
    from PySide6.QtWidgets import QStyleFactory

    import spt_qt
    from spt_desktop.desktop_preferences import save_preferences
    from spt_desktop.qt_app import QtWorkspaceApp

    work_area = QRect(0, 0, width, height)
    save_preferences(tmp_path, {'theme': theme})
    monkeypatch.setattr(QScreen, 'availableGeometry', lambda screen: work_area)
    monkeypatch.setattr(spt_qt, 'normalize_cache_ownership', lambda *_: 0)
    monkeypatch.setattr(spt_qt, 'QtWorkspaceApp',
                        lambda root, **kwargs: QtWorkspaceApp(
                            root, automatic_updates=False, preferences=kwargs['preferences']))
    previous_style_key = _current_style_key()
    previous_stylesheet, previous_palette = qt.styleSheet(), qt.palette()

    def inspect_window():
        qt.processEvents()
        expected = '#83b9ff' if theme == 'dark' else '#0b66b4'
        assert expected in qt.styleSheet(), theme
        window = next(widget for widget in qt.topLevelWidgets()
                      if isinstance(widget, QtWorkspaceApp) and widget.isVisible())
        assert window.centralWidget().property('workspaceTheme') == theme
        assert not window.isMaximized()
        assert work_area.contains(window.frameGeometry())
        assert window.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
        viewport = window.scroll.viewport()
        editor_row = [window.editor_buttons[key] for key in ('kkp', 'audit_program', 'resume')]
        widths = [button.width() for button in editor_row]
        assert max(widths) - min(widths) <= 1
        assert len({button.height() for button in editor_row}) == 1
        assert all(button.width() >= button.minimumSizeHint().width() for button in editor_row)
        actions = (*window.tool_buttons.values(), *window.editor_buttons.values(),
                   window.open_button, window.copy_path)
        for button in actions:
            assert button.isVisibleTo(viewport)
            bounds = button.rect().translated(button.mapTo(viewport, button.rect().topLeft()))
            assert viewport.rect().contains(bounds), (
                button.text(), bounds, viewport.size(), window.frameGeometry(),
                window.scope_panel.size(), window.dock_panel.size(),
            )
        assert window.scroll.verticalScrollBar().maximum() == 0, (
            window.frameGeometry(), window.size(), viewport.size(),
            window.scope_panel.size(), window.dock_panel.size(),
        )
        _assert_startup_card_content(window, viewport, full_cards)
        assert window.refresh_button.isVisible() and window.settings_button.isVisible()
        artifact = os.environ.get('SPT_QT_LAYOUT_ARTIFACT')
        if artifact:
            path = Path(artifact)
            path.parent.mkdir(parents=True, exist_ok=True)
            suffix = '-startup-full' if full_cards else '-startup'
            assert window.grab().save(str(path.with_stem(path.stem + suffix)), 'PNG')
        size = window.size()
        window.resize(size.width() + 40, size.height() + 30)
        qt.processEvents()
        assert window.width() > size.width() and window.height() > size.height()
        window.showMaximized()
        assert window.isMaximized()
        window.showNormal()
        assert not window.isMaximized()
        return 0

    try:
        monkeypatch.setattr(qt, 'exec', inspect_window)
        assert spt_qt._run_gui(qt, tmp_path) == 0
    finally:
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style_key))
        qt.setPalette(previous_palette)


def test_selection_dialog_keyboard_and_opening_sample(qt):
    import json
    from statistics import median
    from time import perf_counter_ns

    from PySide6.QtCore import QCoreApplication, QEvent, Qt, qVersion
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QDialog

    from spt_desktop.qt_interactions import SelectionDialog

    records = [
        {'record_id': f'synthetic-{index}', 'meta': {'Jenis Pajak': 'PPN',
                                                    'Masa Pajak': 'Januari 2025', 'Model SPT': 'Normal'}}
        for index in range(1000)
    ]
    artifact = os.environ.get('SPT_QT_LAYOUT_ARTIFACT')
    samples = []
    for _ in range(10 if artifact else 1):
        start = perf_counter_ns()
        dialog = SelectionDialog(None, records, '0000000000000000', '2025')
        try:
            dialog.open()
            qt.processEvents()
            samples.append(round((perf_counter_ns() - start) / 1_000_000, 2))
            scale = dialog.devicePixelRatioF()
            if os.environ.get('QT_SCALE_FACTOR') == '2':
                assert scale >= 2
            assert dialog.table.model().rowCount() == len(records)
            assert not dialog.confirm.isEnabled()
            QTest.keyClick(dialog.search, Qt.Key.Key_Escape)
            assert dialog.result() == QDialog.DialogCode.Rejected
        finally:
            dialog.close()
            dialog.deleteLater()
            QCoreApplication.sendPostedEvents(None, QEvent.Type.DeferredDelete)
    if artifact:
        path = Path(artifact)
        path.parent.mkdir(parents=True, exist_ok=True)
        report = {'qt': qVersion(), 'device_pixel_ratio': scale, 'rows': len(records),
                  'samples_ms': samples, 'median_ms': median(samples), 'max_ms': max(samples)}
        path.with_suffix('.json').write_text(json.dumps(report, indent=2), encoding='utf-8')


def test_qt_settings_saves_preferences_without_storing_password(qt, tmp_path, monkeypatch):
    from spt_desktop import qt_settings
    from spt_desktop.desktop_preferences import load_preferences
    from spt_desktop.qt_app import QtWorkspaceApp
    from spt_desktop.ui_copy import copy_text

    vault = []
    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'save_login', lambda *entry: vault.append(entry))
    window = QtWorkspaceApp(tmp_path)
    try:
        window.settings_button.click()
        dialog = window._tool_dialog
        dialog.identifier.setText('synthetic-user')
        dialog.password.setText('synthetic-password')
        assert dialog.browser.itemText(0) == copy_text('settings.browser.edge')
        assert dialog.browser.itemText(1) == copy_text('settings.browser.chrome')
        dialog.browser.setCurrentIndex(dialog.browser.findData('chrome'))
        dialog.save_button.click()
        assert load_preferences(tmp_path)['browser'] == 'chrome'
        assert window.preferences['identifier'] == 'synthetic-user'
        assert vault == [(qt_settings.LOGIN_ORIGIN, 'synthetic-user', 'synthetic-password')]
        assert 'synthetic-password' not in (tmp_path / 'preferences.json').read_text(encoding='utf-8')
        assert dialog.password.text() == ''
    finally:
        window.close()


@pytest.mark.parametrize('theme', ['light', 'dark'])
def test_qt_settings_theme_field_and_popup_stay_compact(qt, tmp_path, monkeypatch, theme):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QStyleFactory

    from spt_desktop import qt_settings
    from spt_desktop.desktop_preferences import save_preferences
    from spt_desktop.qt_app import QtWorkspaceApp
    from spt_desktop.ui_style import apply_theme

    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'load_themes', lambda: [f'theme-{i:02}' for i in range(10)])
    previous_style = _current_style_key()
    previous_stylesheet, previous_palette = qt.styleSheet(), qt.palette()
    save_preferences(tmp_path, {'theme': theme})
    apply_theme(qt, theme)
    window = QtWorkspaceApp(tmp_path, automatic_updates=False)
    try:
        window.show()
        window.settings_button.click()
        dialog = window._tool_dialog
        selector = dialog.theme
        qt.processEvents()
        assert selector.width() == dialog.browser.width() == dialog.detail_source.width()
        view = selector.view()
        assert selector.isVisible()
        QTest.keyClick(selector, Qt.Key.Key_F4)
        for _ in range(100):
            if view.isVisible():
                break
            QTest.qWait(20)
        assert view.isVisible()
        row_height = view.visualRect(view.currentIndex()).height()
        assert 0 < row_height <= view.fontMetrics().height() + 12, (
            view.sizeHintForRow(view.currentIndex().row()), view.viewport().size())
        assert view.verticalScrollBar().maximum() > 0
        QTest.keyClick(view, Qt.Key.Key_Escape)
        assert not view.isVisible()
        assert selector.currentData() == theme
    finally:
        if window._tool_dialog is not None:
            window._tool_dialog.reject()
        window.close()
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style))
        qt.setPalette(previous_palette)


def test_case_picker_popup_stays_compact(qt):
    from spt_desktop.qt_workspace import WorkspaceWindow

    window = WorkspaceWindow({'cases': lambda: None, 'spt': lambda: None}, lambda *_: None)
    try:
        window.show()
        window.set_cases([
            (f'SYN-{index:02}', f'PT Contoh Fiktif Dengan Nama Panjang {index:02}', ('2025', '2024'))
            for index in range(8)
        ])
        qt.processEvents()
        assert_popup_stays_compact(qt, window.case_picker)
    finally:
        window.close()


def test_kkp_and_audit_program_popups_stay_compact(qt):
    from spt_desktop.qt_audit_forms import combo
    from spt_desktop.qt_kkp import KkpDialog

    catalog = {'rupiah': {f'Worksheet {index}': ['Object A', 'Object B'] for index in range(12)}}
    kkp = KkpDialog(None, 2026, catalog, lambda: None,
                    lambda *_: None, lambda *_: None, lambda: None)
    try:
        kkp.show()
        assert_popup_stays_compact(qt, kkp.dates['start'][0])
        kkp.taxes['rupiah'].setChecked(True)
        kkp.tabs.setCurrentWidget(kkp.choices['rupiah'])
        worksheet = kkp.choices['rupiah'].worksheet
        worksheet.setCurrentIndex(0)
        assert_popup_stays_compact(qt, worksheet)
    finally:
        kkp.close()
    field = combo([f'Choice {index}' for index in range(12)], 'Choice 0', editable=True)
    try:
        field.show()
        assert_popup_stays_compact(qt, field)
    finally:
        field.close()


def assert_popup_stays_compact(qt, picker):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    view = picker.view()
    QTest.keyClick(picker, Qt.Key.Key_F4)
    for _ in range(100):
        if view.isVisible():
            break
        QTest.qWait(20)
    assert view.isVisible()
    row_height = view.visualRect(view.currentIndex()).height()
    assert 0 < row_height <= view.fontMetrics().height() + 12, (
        view.sizeHintForRow(view.currentIndex().row()), view.viewport().size())
    assert view.verticalScrollBar().maximum() > 0
    QTest.keyClick(view, Qt.Key.Key_Escape)
    assert not view.isVisible()


@pytest.mark.parametrize('custom', [False, True], ids=['built-in', 'drop-in-qss'])
def test_qt_settings_theme_applies_on_selection_and_save_persists(qt, tmp_path, monkeypatch, custom):
    from shutil import copytree

    from PySide6.QtGui import QColor
    from PySide6.QtWidgets import QStyleFactory

    import spt_qt
    from spt_desktop import qt_settings, ui_style
    from spt_desktop.desktop_preferences import load_preferences
    from spt_desktop.qt_app import QtWorkspaceApp
    from spt_desktop.ui_style import apply_theme

    def cannot_save(*args):
        raise OSError('synthetic preference write failure')

    def make_window(root, *, preferences, **_):
        return QtWorkspaceApp(root, preferences=preferences, automatic_updates=False)

    theme = 'dark'
    background = '#19212a'
    if custom:
        theme = 'forest-green'
        background = '#213a2b'
        source = Path(__file__).resolve().parents[1] / 'resources' / 'ui' / 'themes'
        directory = copytree(source, tmp_path / 'themes')
        (directory / 'forest-green.qss').write_text(
            '/* base: dark */\nQWidget#workspaceShell[workspaceTheme="dark"] {'
            ' background: #213a2b; }\nQDialog { background: #244a3a; }\n', encoding='utf-8')
        monkeypatch.setattr(ui_style, '_THEME_DIRECTORY', directory)
        ui_style.load_themes.cache_clear()

    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    previous_style = _current_style_key()
    previous_stylesheet, previous_palette = qt.styleSheet(), qt.palette()
    apply_theme(qt)
    window = QtWorkspaceApp(tmp_path, automatic_updates=False)
    try:
        window.settings_button.click()
        dialog = window._tool_dialog
        assert dialog.theme.accessibleName() == 'Tema'
        assert dialog.theme.currentData() == 'light'
        index = dialog.theme.findData(theme)
        assert dialog.theme.itemText(index) == ('Forest Green' if custom else 'Gelap')
        dialog.theme.setCurrentIndex(index)
        assert '#83b9ff' in qt.styleSheet()
        assert window.centralWidget().property('workspaceTheme') == 'dark'
        assert dialog.status.text() == 'Tema diterapkan. Simpan untuk menyimpan pilihan tema.'
        assert load_preferences(tmp_path)['theme'] == 'light'
        if custom:
            assert 'QDialog { background: #244a3a; }' in qt.styleSheet()
        dialog.reject()
        assert window._tool_dialog is None
        assert '#83b9ff' in qt.styleSheet()
        assert load_preferences(tmp_path)['theme'] == 'light'

        window.settings_button.click()
        dialog = window._tool_dialog
        assert dialog.theme.currentData() == theme
        dialog.theme.setCurrentIndex(dialog.theme.findData('light'))
        assert '#0b66b4' in qt.styleSheet()
        dialog.theme.setCurrentIndex(index)
        assert '#83b9ff' in qt.styleSheet()
        with monkeypatch.context() as unavailable:
            unavailable.setattr(qt_settings, 'save_preferences', cannot_save)
            dialog.save_button.click()
        assert '#83b9ff' in qt.styleSheet()
        assert load_preferences(tmp_path)['theme'] == 'light'
        dialog.save_button.click()
        assert '#83b9ff' in qt.styleSheet()
        assert window.centralWidget().property('workspaceTheme') == 'dark'
        assert load_preferences(tmp_path)['theme'] == theme
        if custom:
            assert 'QDialog { background: #244a3a; }' in qt.styleSheet()
        assert not dialog._dirty()
        dialog.reject()
        window.close()

        apply_theme(qt)
        monkeypatch.setattr(spt_qt, 'normalize_cache_ownership', lambda *_: 0)
        monkeypatch.setattr(spt_qt, 'QtWorkspaceApp', make_window)

        def inspect_restart():
            restarted = next(widget for widget in qt.topLevelWidgets()
                             if isinstance(widget, QtWorkspaceApp) and widget.isVisible())
            assert '#83b9ff' in qt.styleSheet()
            assert restarted.centralWidget().grab().toImage().pixelColor(2, 2) == QColor(background)
            restarted.resize(690, 580)
            qt.processEvents()
            assert restarted.centralWidget().grab().toImage().pixelColor(2, 2) == QColor(background)
            restarted.settings_button.click()
            assert restarted._tool_dialog.theme.currentData() == theme
            restarted._tool_dialog.reject()
            return 0

        monkeypatch.setattr(qt, 'exec', inspect_restart)
        assert spt_qt._run_gui(qt, tmp_path) == 0
    finally:
        if custom:
            ui_style.load_themes.cache_clear()
        window.close()
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style))
        qt.setPalette(previous_palette)


def test_qt_settings_theme_failure_keeps_applied_selection(qt, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QStyleFactory

    from spt_desktop import qt_settings
    from spt_desktop.desktop_preferences import load_preferences
    from spt_desktop.qt_app import QtWorkspaceApp
    from spt_desktop.ui_style import apply_theme

    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    previous_style = _current_style_key()
    previous_stylesheet, previous_palette = qt.styleSheet(), qt.palette()
    apply_theme(qt)
    window = QtWorkspaceApp(tmp_path, automatic_updates=False)
    try:
        window.settings_button.click()
        dialog = window._tool_dialog
        index = dialog.theme.findData('dark')
        with monkeypatch.context() as failure:
            failure.setattr(qt_settings, 'build_theme_stylesheet',
                            lambda *_: (_ for _ in ()).throw(OSError('synthetic theme failure')))
            dialog.theme.setCurrentIndex(index)
        assert dialog.theme.currentData() == 'light'
        assert '#0b66b4' in qt.styleSheet()
        assert window.centralWidget().property('workspaceTheme') == 'light'
        dialog.save_button.click()
        assert load_preferences(tmp_path)['theme'] == 'light'
        assert window.centralWidget().property('workspaceTheme') == 'light'
    finally:
        if window._tool_dialog is not None:
            window._tool_dialog.reject()
        window.close()
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style))
        qt.setPalette(previous_palette)


@pytest.mark.parametrize('reopen', [False, True])
def test_qt_settings_delete_login_preserves_active_theme(qt, tmp_path, monkeypatch, reopen):
    from PySide6.QtWidgets import QStyleFactory

    from spt_desktop import qt_settings
    from spt_desktop.desktop_preferences import load_preferences
    from spt_desktop.qt_app import QtWorkspaceApp
    from spt_desktop.ui_style import apply_theme

    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'delete_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'delete_login', lambda *_: None)
    previous_style = _current_style_key()
    previous_stylesheet, previous_palette = qt.styleSheet(), qt.palette()
    apply_theme(qt)
    window = QtWorkspaceApp(tmp_path, automatic_updates=False)
    try:
        window.settings_button.click()
        dialog = window._tool_dialog
        dialog.theme.setCurrentIndex(dialog.theme.findData('dark'))
        if reopen:
            dialog.reject()
            window.settings_button.click()
            dialog = window._tool_dialog
        dialog._remove_login()
        assert load_preferences(tmp_path)['theme'] == 'light'
        assert '#83b9ff' in qt.styleSheet()
        assert window.centralWidget().property('workspaceTheme') == 'dark'
        dialog.save_button.click()
        assert load_preferences(tmp_path)['theme'] == 'dark'
    finally:
        if window._tool_dialog is not None:
            window._tool_dialog.reject()
        window.close()
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style))
        qt.setPalette(previous_palette)


def test_qt_kkp_delete_count_uses_bound_copy(qt):
    from PySide6.QtWidgets import QLabel

    from spt_desktop.qt_kkp import _DeleteConfirmation
    from spt_desktop.ui_copy import copy_text

    dialog = _DeleteConfirmation(None, [('PPh Badan', '2025', 'Worksheet', 'Object')])
    try:
        labels = [label.text() for label in dialog.findChildren(QLabel)]
        assert copy_text('kkp.delete.selected_count', count=1) in labels
    finally:
        dialog.close()
        dialog.deleteLater()


@pytest.mark.parametrize('choice', ['incomplete_scan', 'decline', 'approve'])
def test_qt_incomplete_cleanup_requires_complete_scan_and_exact_consent(qt, tmp_path, monkeypatch, choice):
    from PySide6.QtWidgets import QMessageBox

    from spt_desktop import qt_settings
    from spt_desktop.qt_app import QtWorkspaceApp

    item = {'id': 'private-synthetic-id', 'digest': 'a' * 64, 'bytes': 0, 'status': 'PARTIAL', 'modified_ns': 0}
    snapshot = dict.fromkeys(('total', 'complete', 'partial', 'failed', 'protected', 'retained', 'oversized'), 0)
    snapshot.update(estimated_bytes=0, scan_complete=choice != 'incomplete_scan', removable=[item])
    deleted = []

    def delete(root, approvals, **kwargs):
        deleted.append((root, approvals, kwargs))
        return {'removed': 1, 'incomplete': False}

    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'inspect_job_storage', lambda *args, **kwargs: snapshot)
    monkeypatch.setattr(qt_settings, 'delete_incomplete_jobs', delete)
    window = QtWorkspaceApp(tmp_path)
    dialog = None
    try:
        window.settings_button.click()
        dialog = window._tool_dialog
        dialog.tabs.setCurrentWidget(dialog.maintenance_page)
        dialog.remove_incomplete.click()
        dialog._maintenance_task[0].result(timeout=5)
        dialog._poll_maintenance()
        if choice == 'incomplete_scan':
            assert dialog.maintenance_picker is None
            assert not deleted
            return
        picker = dialog.maintenance_picker
        assert not dialog.save_button.isEnabled()
        assert 'private-synthetic-id' not in str(picker.model.rows)
        picker.table.selectRow(0)
        picker.confirm.click()
        assert not deleted
        prompt = dialog.maintenance_prompt
        assert prompt.defaultButton() is prompt.button(QMessageBox.StandardButton.No)
        response = QMessageBox.StandardButton.Yes if choice == 'approve' else QMessageBox.StandardButton.No
        prompt.button(response).click()
        if choice == 'approve':
            dialog._maintenance_task[0].result(timeout=5)
            dialog._poll_maintenance()
            assert not dialog.maintenance_busy
            assert deleted == [(tmp_path, ((item['id'], item['digest']),),
                                {'active_id': None, 'report_reasons': True})]
        else:
            assert not deleted
            picker.reject()
    finally:
        if dialog is not None and getattr(dialog, 'maintenance_picker', None) is not None:
            dialog.maintenance_picker.reject()
        window.close()


def test_qt_sealed_prune_uses_only_previewed_candidates(qt, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QMessageBox

    from spt_desktop import qt_settings
    from spt_desktop.qt_app import QtWorkspaceApp

    downloads = tmp_path / 'synthetic-downloads'
    candidate = 'private-sealed-id'
    calls = []
    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'downloads_folder', lambda: downloads)
    monkeypatch.setattr(qt_settings, 'preview_published_jobs', lambda *args, **kwargs: {
        'eligible_jobs': 1, 'estimated_bytes': 1024, 'candidate_ids': (candidate,), 'scan_complete': True,
    })

    def prune(*args, **kwargs):
        calls.append((args, kwargs))
        return {'removed': 1, 'incomplete': False}

    monkeypatch.setattr(qt_settings, 'prune_published_jobs', prune)
    window = QtWorkspaceApp(tmp_path)
    try:
        window.settings_button.click()
        dialog = window._tool_dialog
        dialog.tabs.setCurrentWidget(dialog.maintenance_page)
        for response in (QMessageBox.StandardButton.No, QMessageBox.StandardButton.Yes):
            dialog.prune_complete.click()
            dialog._maintenance_task[0].result(timeout=5)
            dialog._poll_maintenance()
            assert not calls
            prompt = dialog.maintenance_prompt
            assert candidate not in prompt.text()
            assert prompt.defaultButton() is prompt.button(QMessageBox.StandardButton.No)
            prompt.button(response).click()
        dialog._maintenance_task[0].result(timeout=5)
        dialog._poll_maintenance()
        assert calls == [((tmp_path, downloads, window.preferences['keep_jobs']), {
            'exclude': None, 'allowed_ids': (candidate,), 'report': True,
        })]
    finally:
        window.close()


def test_consolidation_tooltip_uses_fixed_faktur_blocker_copy(qt, tmp_path):
    from spt_desktop.qt_workspace import WorkspaceWindow
    from spt_desktop.ui_copy import copy_text

    actions = dict.fromkeys(
        ('cases', 'settings', 'spt', 'mpn', 'faktur', 'kkp_ews', 'kkp',
         'audit_program', 'upload', 'resume', 'consolidation', 'stop', 'open', 'logs'),
        lambda: None)
    window = WorkspaceWindow(actions, lambda *_: None)
    try:
        window._scoped = True
        statuses = {
            'spt': 'receipt', 'mpn': 'complete', 'faktur': 'partial',
            'consolidation': None, 'blockers': ['faktur_audit_incomplete'],
        }
        window.set_results(tmp_path, statuses, generation=window.results_generation)
        expected = copy_text('workspace.consolidation.reason.faktur_audit_incomplete')
        assert window.tool_buttons['consolidation'].toolTip() == expected
        assert window.badges['consolidation'].toolTip() == expected
    finally:
        window.close()


@pytest.mark.parametrize(('blockers', 'reason_id'), [
    (['faktur_missing'], 'workspace.consolidation.reason.faktur_missing'),
    (['unknown_code'], 'workspace.consolidation.blocked'),
    ([], 'workspace.consolidation.blocked'),
])
def test_consolidation_tooltip_falls_back_for_missing_or_unknown_code(
        qt, tmp_path, blockers, reason_id):
    from spt_desktop.qt_workspace import WorkspaceWindow
    from spt_desktop.ui_copy import copy_text

    actions = dict.fromkeys(
        ('cases', 'settings', 'spt', 'mpn', 'faktur', 'kkp_ews', 'kkp',
         'audit_program', 'upload', 'resume', 'consolidation', 'stop', 'open', 'logs'),
        lambda: None)
    window = WorkspaceWindow(actions, lambda *_: None)
    try:
        window._scoped = True
        statuses = {
            'spt': 'receipt', 'mpn': 'complete', 'faktur': 'missing',
            'consolidation': None, 'blockers': blockers,
        }
        window.set_results(tmp_path, statuses, generation=window.results_generation)
        expected = copy_text(reason_id)
        assert window.tool_buttons['consolidation'].toolTip() == expected
        assert not window.tool_buttons['consolidation'].isEnabled()
    finally:
        window.close()


def test_consolidation_waits_for_scoped_evidence_and_pinned_overwrite_consent(qt, tmp_path, monkeypatch):
    from concurrent.futures import Future
    from hashlib import sha256

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop import MergeSedotanStatus, qt_app
    from spt_desktop.qt_merge_sedotan import MergeSedotanDialog

    calls = []

    class Controller:
        active = False

        def __init__(self, _workspace, _callback):
            pass

        def merge_sedotan(self, scope, template, output, **options):
            calls.append((scope, template, output, options))
            return MergeSedotanStatus.WITH_MPN

        def close(self):
            pass

    storage = {'path': str(tmp_path)}
    monkeypatch.setattr(qt_app, 'snapshot_storage_folder', lambda *_: storage)
    monkeypatch.setattr(qt_app, 'read_workspace_results', lambda *_: None)
    source = tmp_path / '0000000000000000 - Synthetic' / '2025'
    source.mkdir(parents=True)
    destination = tmp_path / 'synthetic.xlsx'
    destination.write_bytes(b'synthetic destination')
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=Controller, automatic_updates=False)
    try:
        button = window.tool_buttons['consolidation']
        button.click()
        assert window._tool_dialog is None
        window._finish_cases({'partial': False, 'rows': [
            ['0000000000000000', 'Synthetic', '2025', 'SYN-A', 'Audit'],
        ]}, 'complete')
        window.case_picker.setCurrentIndex(0)
        assert not button.isEnabled()
        proof = 'a' * 64
        future = Future()
        future.set_result(({'folder': str(source), 'proof': 'b' * 64, 'spt': 'receipt',
                            'mpn': 'complete', 'faktur': 'complete', 'kkp_ews': 'missing',
                            'receipts': ['resume.xlsx', 'MPN_2025.xlsx',
                                         'Detail Faktur/Audit_Faktur.csv',
                                         'Detail Faktur/Faktur Gabungan.xlsx'],
                            'consolidation': proof, 'blockers': []}, storage))
        window._results_future = window.results_generation, future
        window._poll_results()
        assert button.isEnabled()
        button.click()
        dialog = window._tool_dialog
        assert isinstance(dialog, MergeSedotanDialog)
        assert dialog.initial_folder == source
        assert dialog.source.isReadOnly()
        dialog.source.setText(str(tmp_path))
        dialog.destination.setText(str(destination))
        dialog.start_button.click()
        assert not calls
        dialog.prompt.button(QMessageBox.StandardButton.No).click()
        assert not calls
        dialog.start_button.click()
        dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
        dialog.future.result(timeout=5)
        assert len(calls) == 1
        scope, _, output, options = calls[0]
        assert scope == source
        assert output == destination
        assert options['overwrite'] is True
        assert options['coverage_proof'] == proof
        digest = sha256(b'synthetic destination').hexdigest()
        assert options['expected_output_digest'] == options['expected_output_state'][-1] == digest
        dialog._poll()
        dialog.prompt.button(QMessageBox.StandardButton.No).click()
        dialog.close_button.click()
        assert window._tool_dialog is None
    finally:
        window.close()


@pytest.mark.parametrize('outcome', ['download', 'upload', 'changed_scope', 'refused'])
def test_qt_ews_preparation_preserves_selected_scope(qt, tmp_path, monkeypatch, outcome):
    from PySide6.QtWidgets import QCheckBox, QFileDialog, QLabel, QLineEdit, QPushButton

    from spt_desktop.qt_app import QtWorkspaceApp
    from spt_desktop.ui_copy import copy_text
    from spt_desktop.workspace_scope import WorkspaceCase, WorkspaceSelection

    monkeypatch.setattr(QFileDialog, 'open', lambda chooser: None)
    class Controller:
        active = False

        def __init__(self, _workspace, _callback):
            self.calls = []

        def start_kkp_ews(self, browser, headless, **options):
            self.calls.append(('download', (browser, headless), options))
            self.active, self.job_id = True, 'synthetic-ews-download'
            return self.job_id

        def start_kkp_ews_upload(self, folder, browser, headless, **options):
            self.calls.append(('upload', (folder, browser, headless), options))
            if outcome == 'refused':
                raise RuntimeError('Synthetic start refusal')
            self.active, self.job_id = True, 'synthetic-ews-upload'
            return self.job_id

        def close(self):
            self.active = False

    window = QtWorkspaceApp(tmp_path, controller_factory=Controller, automatic_updates=False)
    window._timer.stop()
    case = WorkspaceCase('0000000000000001', 'Synthetic WP', 'SYN-A', 'Synthetic step')
    selection = WorkspaceSelection(cases=(case,))
    window.selection = selection.select(case.case_number, '2025')
    window.set_job_state(active=False, scoped=True, stopping=False)
    upload = outcome != 'download'
    prefix, launcher = {
        True: ('tools.kkp_ews_upload', window.editor_buttons['upload']),
        False: ('tools.kkp_ews', window.tool_buttons['kkp_ews']),
    }[upload]
    folder = tmp_path / 'synthetic-ews'
    folder.mkdir()
    controller = window.controller
    options = {'account': window.preferences['identifier'], 'workspace_scope': (case.npwp, '2025')}
    browser_args = (window.preferences['browser'], window.preferences['headless'])
    try:
        launcher.click()
        dialog = window._tool_dialog
        confirm = next(button for button in dialog.findChildren(QPushButton) if button.text() == copy_text(prefix))
        if upload:
            field = dialog.findChild(QLineEdit)
            field.setText('relative')
            confirm.click()
            assert window._tool_dialog is dialog
            invalid = next(label for label in dialog.findChildren(QLabel)
                           if label.text() == copy_text('tools.kkp_ews_upload.invalid_folder'))
            assert not invalid.isHidden()
            browse = next(button for button in dialog.findChildren(QPushButton)
                          if button.text() == copy_text('tools.kkp_ews_upload.browse'))
            browse.click()
            chooser = dialog.findChild(QFileDialog)
            assert not chooser.testOption(QFileDialog.Option.DontUseNativeDialog)
            assert chooser.fileMode() == QFileDialog.FileMode.Directory
            chooser.fileSelected.emit(str(folder))
            chooser.reject()
            assert field.text() == str(folder)
        else:
            dialog.findChild(QCheckBox).setChecked(True)
        assert not controller.calls
        if outcome == 'changed_scope':
            window.selection = selection.select(case.case_number, '2026')
        confirm.click()
        assert window._tool_dialog is None
        upload_call = ('upload', (str(folder), *browser_args), options)
        assert controller.calls == {
            'changed_scope': [],
            'upload': [upload_call],
            'refused': [upload_call],
            'download': [('download', browser_args, dict(options, unblock=True))],
        }[outcome]
        if outcome == 'refused':
            assert not controller.active
            assert window.status.text() == copy_text('tools.kkp_ews_upload.start_failed')
    finally:
        controller.active = False
        window.close()


@pytest.mark.parametrize('outcome', ['decline', 'different_scope', 'no_scope'])
def test_qt_manual_resume_uses_the_selected_checkpoint(qt, tmp_path, monkeypatch, outcome):
    from spt_desktop import qt_app
    from spt_desktop.ui_copy import copy_text

    class Controller:
        active = False
        operation = 'export'

        def __init__(self, _workspace, _callback):
            self.starts = []

        def start_resume(self, source_job, _browser, _headless, *, account, source_identity):
            self.starts.append((source_job, account, source_identity))
            self.active = True
            self.job_id = 'synthetic-resumed'
            return self.job_id

        def close(self):
            self.active = False

    npwp = '0000000000000001'
    first = {'job_id': 'synthetic-first', 'npwp': npwp, 'year': '2024', 'detail_source': 'dom',
             'selected_count': 1, 'source_identity': {'selection_sha256': 'a' * 64}}
    resumed_npwp = '0000000000000002'
    second = {'job_id': 'synthetic-second', 'npwp': resumed_npwp, 'year': '2025', 'detail_source': 'json-first',
              'selected_count': 2, 'source_identity': {'selection_sha256': 'b' * 64}}
    scans = []

    def read_results(_workspace, taxpayer, year, _cancelled):
        scans.append((taxpayer, year))
        return {'folder': str(tmp_path / taxpayer / year), 'proof': 'synthetic',
                'spt': 'receipt', 'receipts': ['resume.xlsx']}, 'storage'

    monkeypatch.setattr(qt_app, 'resumable_jobs', lambda _workspace, *, check_cancel: [first, second])
    monkeypatch.setattr(qt_app, 'read_workspace_results', read_results)
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=Controller, automatic_updates=False)
    window._timer.stop()
    try:
        window._resume_status_scan[1].result(timeout=5)
        window._poll_resume_status()
        window._finish_cases({'partial': False, 'rows': [
            [npwp, 'First case', '2024', 'SYN-A', 'Audit'],
            [resumed_npwp, 'Second case', '2025', 'SYN-B', 'Audit'],
        ]}, 'complete')
        if outcome == 'different_scope':
            window.case_picker.setCurrentIndex(0)
            window._results_future[1].result(timeout=5)
            window._poll_results()
            assert window.open_button.isEnabled()
        expected_scope = window.selection.scope
        window.editor_buttons['resume'].click()
        dialog = window._tool_dialog
        assert not dialog.confirm.isEnabled()
        window._resume_scan[2].result(timeout=5)
        window._poll_resume()
        assert dialog.help_label.text() == copy_text('tools.resume.choose')
        assert dialog.model.rowCount() == 2
        assert not dialog.confirm.isEnabled()
        dialog.table.selectRow(1)
        assert dialog.confirm.isEnabled()
        assert not window.controller.starts
        if outcome != 'decline':
            dialog.confirm.click()
            assert window.controller.starts == [
                ('synthetic-second', window.preferences['identifier'], second['source_identity']),
            ]
            assert window.stop_button.isEnabled()
            assert resumed_npwp in window.resume_scope.text() and '2025' in window.resume_scope.text()
            window.controller.active = False
            window.on_event({'type': 'terminal', 'job_id': window.controller.job_id, 'status': 'COMPLETE',
                             'percent': 100, 'output': str(tmp_path / resumed_npwp / '2025')})
            assert 'COMPLETE' in window.status.text()
            assert resumed_npwp in window.resume_scope.text()
            assert window.selection.scope == expected_scope
            assert not window.open_button.isEnabled()
            assert not window.copy_path.isEnabled()
            assert window.result_receipts.count() == 0
            assert window._results_future is None
            assert scans == ([(npwp, '2024')] if expected_scope else [])
            window.case_picker.setCurrentIndex(1)
            window._results_future[1].result(timeout=5)
            window._poll_results()
            assert scans[-1] == (resumed_npwp, '2025')
            assert window.open_button.isEnabled() and window.copy_path.isEnabled()
        else:
            dialog.reject()
            assert not window.controller.starts
        assert window._tool_dialog is None
    finally:
        window.controller.active = False
        window.close()


@pytest.mark.parametrize('remove_login', [False, True])
def test_qt_completed_resume_clears_when_saved_login_changes(qt, tmp_path, monkeypatch, remove_login):
    from PySide6.QtWidgets import QMessageBox

    from spt_desktop import qt_app, qt_settings
    from spt_desktop.desktop_preferences import save_preferences

    class Controller:
        active = False
        operation = 'export'
        job_id = None

        def __init__(self, _workspace, _callback):
            pass

        def start_resume(self, *_args, **_kwargs):
            self.job_id = 'synthetic-resumed'
            self.active = True
            return self.job_id

        def close(self):
            self.active = False

    npwp = '0000000000000002'
    folder = tmp_path / npwp / '2025'
    save_preferences(tmp_path, {'identifier': 'synthetic-original'})
    monkeypatch.setattr(qt_settings, 'read_appportal_username', lambda: None)
    monkeypatch.setattr(qt_settings, 'save_login', lambda *_: None)
    monkeypatch.setattr(qt_settings, 'delete_login', lambda *_: None)
    monkeypatch.setattr(qt_settings, 'delete_appportal_username', lambda: None)
    monkeypatch.setattr(qt_app, 'read_workspace_results', lambda *_: (
        {'folder': str(folder), 'proof': 'synthetic', 'spt': 'receipt', 'receipts': ['resume.xlsx']}, 'storage',
    ))
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=Controller, automatic_updates=False)
    window._timer.stop()
    try:
        window._finish_cases({'partial': False, 'rows': [[npwp, 'Synthetic case', '2025', 'SYN-A', 'Audit']]},
                             'complete')
        window.case_picker.setCurrentIndex(0)
        window._start_resume({'job_id': 'synthetic-checkpoint', 'npwp': npwp, 'year': '2025',
                              'source_identity': {'selection_sha256': 'a' * 64}})
        window.controller.active = False
        window.on_event({'type': 'terminal', 'job_id': window.controller.job_id, 'status': 'COMPLETE',
                         'percent': 100, 'output': str(folder)})
        window._results_future[1].result(timeout=5)
        window._poll_results()
        assert not window.resume_scope.isHidden()
        assert npwp in window.resume_scope.text()
        assert window.open_button.isEnabled() and window.copy_path.isEnabled()

        window.settings_button.click()
        dialog = window._tool_dialog
        if remove_login:
            dialog.delete_login_button.click()
            dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
        else:
            dialog.identifier.setText('synthetic-replacement')
            dialog.password.setText('synthetic-password')
            dialog.save_button.click()

        assert window.preferences['identifier'] == ('' if remove_login else 'synthetic-replacement')
        assert window.selection.scope is None
        assert window.resume_scope.isHidden() and window.resume_scope.text() == ''
        assert not window.open_button.isEnabled() and not window.copy_path.isEnabled()
        assert window.result_receipts.count() == 0
        assert window.state.job_id is None
        assert window.state.terminal_status is None
    finally:
        window.close()


@pytest.mark.parametrize('outcome', ['accept', 'decline', 'drift', 'unattested', 'cancelled'])
def test_partial_resume_requires_matching_origin_and_explicit_confirmation(qt, tmp_path, monkeypatch, outcome):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest
    from PySide6.QtWidgets import QMessageBox

    from spt_desktop import qt_app

    class Controller:
        operation = 'export'
        active = True
        job_id = 'synthetic-export'

        def __init__(self, root, callback):
            self.callback = callback
            self.starts = []

        def start_resume(self, source_job_id, browser, headless, *, account, source_identity):
            self.starts.append((source_job_id, source_identity))
            self.active, self.job_id = True, 'synthetic-resume'
            return self.job_id

        def close(self):
            self.active = False

    identity = {'folder': [1, 2], 'npwp': '0000000000000001', 'year': 2025, 'year_basis': 'period',
                'inventory_sha256': 'a' * 64, 'selection_sha256': 'b' * 64,
                'selected_ids_sha256': 'c' * 64, 'detail_source': 'json-first'}
    scanned_identity = dict(identity, selection_sha256='d' * 64) if outcome == 'drift' else dict(identity)
    candidate = {'job_id': 'synthetic-export', 'npwp': identity['npwp'], 'year': '2025',
                 'selected_count': 2, 'source_identity': scanned_identity}
    monkeypatch.setattr(qt_app, 'resumable_jobs', lambda *_args, **_kwargs: [candidate])
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=Controller)
    window._timer.stop()
    controller = window.controller

    def deliver_terminal(status):
        terminal = {'type': 'terminal', 'job_id': controller.job_id, 'status': status, 'percent': 90}
        controller.active = False
        controller.callback(terminal)
        if window._resume_status_scan is not None:
            window._resume_status_scan[1].result(timeout=5)
            window._poll_resume_status()
        return terminal

    try:
        window._begin_job(controller.job_id, 'main.status.menyiapkan.aplikasi.untuk.mengunduh.spt',
                          identity['npwp'], '2025')
        if outcome != 'unattested':
            controller.callback({'type': 'resume_attest', 'job_id': controller.job_id, 'stage': 'selection',
                                 'percent': 30, 'resume_identity': identity})
        terminal = deliver_terminal('CANCELLED' if outcome == 'cancelled' else 'PARTIAL')
        assert not controller.starts
        if outcome not in ('accept', 'decline'):
            assert window._tool_dialog is None
            return
        prompt = window._tool_dialog
        assert isinstance(prompt, QMessageBox)
        assert prompt.defaultButton() == prompt.button(QMessageBox.StandardButton.No)
        if outcome == 'decline':
            QTest.keyClick(prompt, Qt.Key.Key_Escape)
            assert window._tool_dialog is None
            controller.callback(terminal)
            assert window._tool_dialog is None
            assert not controller.starts
            return
        prompt.button(QMessageBox.StandardButton.Yes).click()
        assert controller.starts == [('synthetic-export', identity)]
        deliver_terminal('PARTIAL')
        assert isinstance(window._tool_dialog, QMessageBox)
        assert 'synthetic-export' in window._tool_dialog.text()
        window._tool_dialog.button(QMessageBox.StandardButton.No).click()
        assert len(controller.starts) == 1
    finally:
        controller.active = False
        window.close()


@pytest.mark.parametrize('mode', ['create', 'delete', 'inventory'])
def test_kkp_qt_uses_verified_case_and_private_consent(qt, tmp_path, monkeypatch, mode):
    from spt_desktop import qt_app
    from spt_desktop.kkp_plan import preview_digest

    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-pinned-components/'
           '00000000-0000-4000-8000-000000000001')
    row = {'tax': 'SPT Masa PPN', 'period': 'Januari 2025', 'worksheet': 'Synthetic worksheet',
           'tax_object': 'Synthetic object'}
    packets = {
        'create': {'step': 'confirm', 'rows': [dict(row, exists=False)],
                   'tin_suffix': '0001', 'process': 'Pemeriksaan', 'plan_digest': 'a' * 64},
        'delete': {'step': 'delete', 'rows': [dict(row, owner_suffix='00000002')],
                   'tin_suffix': '0001'},
        'inventory': {'step': 'inventory', 'rows': [row]},
    }

    class Controller:
        active = False
        job_id = None

        def __init__(self, root, callback):
            self.callback = callback
            self.starts = []
            self.replies = []

        def start_my_cases(self, *args, account, selection):
            assert selection == 'kkp'
            self.active, self.job_id, self.operation = True, 'synthetic-picker', 'my_cases'
            return self.job_id

        def take_my_cases_result(self):
            return {'rows': [{'url': url, 'taxpayer_name': 'Synthetic WP', 'tax_year': '2025',
                              'case_number': 'SYN-A'}], 'partial': False}

        def start_kkp(self, config, *args, account):
            self.starts.append(config)
            self.active, self.job_id, self.operation = True, 'synthetic-kkp', 'kkp'
            return self.job_id

        def read_request(self, event):
            return packets[mode]

        def respond(self, kind, request_id, payload):
            self.replies.append((kind, request_id, payload))
            return True

        def close(self):
            self.active = False

    monkeypatch.setattr(qt_app, 'load_kkp_catalog', lambda _: {})
    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=Controller)
    window._timer.stop()
    controller = window.controller
    try:
        assert 'kkp' in window.editor_buttons
        window.editor_buttons['kkp'].click()
        dialog = window._tool_dialog
        dialog.case_picker_button.click()
        controller.active = False
        controller.callback({'type': 'terminal', 'job_id': 'synthetic-picker', 'status': 'COMPLETE', 'percent': 100})
        picker = window.interaction
        picker.table.selectRow(0)
        picker.confirm.click()
        assert not controller.starts
        assert dialog.url.text() == url
        if mode == 'create':
            dialog.taxes['ppn'].setChecked(True)
        dialog.actions[mode].click()
        assert len(controller.starts) == 1
        assert controller.starts[0]['url'] == url
        packet = packets[mode]
        controller.callback({'type': 'kkp_required', 'job_id': 'synthetic-kkp', 'request_id': 'a' * 32})
        digest = preview_digest(packet)
        _check_kkp_preview(dialog, controller, mode, digest)
    finally:
        controller.active = False
        window.close()


def _check_kkp_preview(dialog, controller, mode, digest):
    if mode == 'inventory':
        assert controller.replies == [('kkp', 'a' * 32, {'received': True, 'digest': digest})]
        controller.active = False
        controller.callback({'type': 'terminal', 'job_id': 'synthetic-kkp', 'status': 'COMPLETE',
                             'percent': 100, 'total': 1, 'processed': 1})
        assert dialog.preview.model().rowCount() == 1
        return
    assert not controller.replies
    if mode == 'delete':
        assert not dialog.advance.isEnabled()
        dialog.preview.selectRow(0)
        dialog.advance.click()
        assert not controller.replies
        confirm = dialog.delete_prompt
        assert 'Synthetic worksheet' in confirm.details.toPlainText()
        assert confirm.no.isDefault()
        confirm.no.click()
        assert controller.replies == [('kkp', 'a' * 32, {
            'delete_indices': [0], 'digest': digest, 'confirm': False})]
    else:
        dialog.advance.click()
        assert controller.replies == [('kkp', 'a' * 32, {'confirm': True, 'digest': digest})]


def test_kkp_retry_restores_reviewed_form_and_requires_new_consent(qt):
    from spt_desktop.kkp_plan import preview_digest
    from spt_desktop.qt_kkp import KkpDialog

    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-pinned-components/'
           '00000000-0000-4000-8000-000000000001')
    row = {'tax': 'SPT Masa PPN', 'period': 'Januari 2025', 'worksheet': 'Reviewed worksheet',
           'tax_object': 'Reviewed object', 'exists': False}
    packet = {'step': 'confirm', 'rows': [row], 'tin_suffix': '0001', 'process': 'Pemeriksaan',
              'plan_digest': 'a' * 64}
    catalog = {'ppn': {'Reviewed worksheet': ['Other object', 'Reviewed object'],
                       'Other worksheet': ['Other object']}}
    starts, replies = [], []

    def start(config):
        starts.append(config)
        return True

    def respond(request_id, payload):
        replies.append((request_id, payload))
        return True

    dialog = KkpDialog(None, 2025, catalog, lambda: None, start, respond, lambda: None)
    try:
        dialog.apply_case_selection({'url': url})
        dialog.dates['end'][0].setCurrentText('01')
        dialog.taxes['ppn'].setChecked(True)
        choice = dialog.choices['ppn']
        choice.worksheet.setCurrentText('Reviewed worksheet')
        choice.objects.item(1).setSelected(True)
        dialog.actions['create'].click()
        dialog.present('original', packet)
        dialog.advance.click()
        dialog.update_job({'type': 'terminal', 'status': 'PARTIAL', 'processed': 0, 'total': 1,
                           'kkp_create_row': 1}, 'Partial')
        assert not dialog.retry.isHidden()

        dialog.dates['start'][1].setText('2026')
        dialog.dates['end'][0].setCurrentText('02')
        dialog.taxes['ppn'].setChecked(False)
        dialog.taxes['rupiah'].setChecked(True)
        choice.worksheet.setCurrentText('Other worksheet')
        dialog.retry.click()

        original = {'url': url, 'start': '2025-01', 'end': '2025-01', 'taxes': ['ppn'],
                    'choices': {'ppn': {'worksheet': 'Reviewed worksheet', 'tax_objects': ['Reviewed object']}}}
        assert starts == [original, dict(original, retry={'plan_digest': 'a' * 64, 'required_existing': 1})]
        assert dialog.dates['start'][1].text() == '2025'
        assert dialog.dates['end'][0].currentText() == '01'
        assert dialog.taxes['ppn'].isChecked()
        assert not dialog.taxes['rupiah'].isChecked()
        assert choice.worksheet.currentText() == 'Reviewed worksheet'
        assert [item.text() for item in choice.objects.selectedItems()] == ['Reviewed object']

        refreshed = dict(packet, rows=[dict(row, exists=True)])
        dialog.present('retry', refreshed)
        assert replies == [('original', {'confirm': True, 'digest': preview_digest(packet)})]
        dialog.advance.click()
        assert replies[-1] == ('retry', {'confirm': True, 'digest': preview_digest(refreshed)})
    finally:
        dialog.set_busy(False, '')
        dialog.close()


def test_kkp_delete_toggles_non_adjacent_rows_without_modifiers(qt):
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    from spt_desktop.kkp_plan import preview_digest
    from spt_desktop.qt_kkp import KkpDialog

    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-pinned-components/'
           '00000000-0000-4000-8000-000000000001')
    row = {'tax': 'SPT Masa PPN', 'period': 'Januari 2025', 'tax_object': 'Synthetic object'}
    packet = {'step': 'delete', 'tin_suffix': '0001',
              'rows': [dict(row, worksheet=f'Synthetic worksheet {index}', owner_suffix=f'{index:08}')
                       for index in range(3)]}
    replies = []

    def respond(request_id, payload):
        replies.append((request_id, payload))
        return True

    dialog = KkpDialog(None, 2025, {}, lambda: None, lambda _: True, respond, lambda: None)
    try:
        dialog.apply_case_selection({'url': url})
        dialog.actions['delete'].click()
        dialog.present('delete', packet)
        dialog.show()
        qt.processEvents()
        for row_index, selected in ((0, [0]), (2, [0, 2]), (0, [2]), (0, [0, 2])):
            index = dialog.model.index(row_index, 0)
            position = dialog.preview.visualRect(index).center()
            QTest.mouseClick(dialog.preview.viewport(), Qt.MouseButton.LeftButton, pos=position)
            assert dialog._row_indices() == selected
        dialog.advance.click()
        prompt = dialog.delete_prompt
        assert prompt.no.isDefault()
        assert [line.split(' | ')[2] for line in prompt.details.toPlainText().splitlines()] == [
            'Synthetic worksheet 0', 'Synthetic worksheet 2']
        assert not replies
        prompt.yes.click()
        assert replies == [('delete', {'delete_indices': [0, 2], 'digest': preview_digest(packet), 'confirm': True})]
    finally:
        dialog.set_busy(False, '')
        dialog.close()


class _AuditController:
    active = False
    job_id = None
    stop_accepted = False

    def __init__(self, callback, catalog, packets):
        self.callback = callback
        self.starts = []
        self.replies = []
        self.case_reads = []
        self.case_result = None
        self.catalog = catalog
        self.packets = packets

    def start_my_cases(self, browser, headless, *, account, selection):
        self.case_reads.append(selection)
        self.active, self.operation = True, 'my_cases'
        self.job_id = 'synthetic-audit-lookup'
        return self.job_id

    def take_my_cases_result(self):
        result, self.case_result = self.case_result, None
        return result

    def start_audit_program(self, case, *args, account, **options):
        self.starts.append((case, options))
        self.active, self.operation = True, 'audit_program'
        self.job_id = f'synthetic-audit-{len(self.starts)}'
        return self.job_id

    def read_request(self, event):
        return self.packets[event['type'].removesuffix('_required')]

    def request(self, kind, request_id):
        self.callback({'type': f'{kind}_required', 'job_id': self.job_id, 'request_id': request_id})

    def finish(self, status, **fields):
        self.active = False
        self.callback({'type': 'terminal', 'job_id': self.job_id, 'status': status, 'percent': 100, **fields})

    def respond(self, kind, request_id, payload):
        self.replies.append((kind, request_id, payload))
        return True

    def stop(self):
        return self.stop_accepted

    def close(self):
        self.active = False


@pytest.fixture
def qt_audit(qt, tmp_path, monkeypatch):
    from spt_desktop import qt_app
    from spt_desktop.audit_program import AuditDraft, AuditPosition, WORKING_PAPERS, catalog_digest, draft_to_record
    from spt_desktop.audit_program_catalog import load_bundled_catalog

    catalog = load_bundled_catalog()
    paper = WORKING_PAPERS[0]
    url = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
           '00000000-0000-4000-8000-000000000001')
    draft = AuditDraft(case_url=url, document_version=catalog['document_versions']['Normal'],
                       purpose=catalog['audit_purposes']['COMPLIANCE'], period_start='2025-01',
                       period_end='2025-12', working_papers=(paper,),
                       positions=(AuditPosition(paper, 'SPT PPh Badan Rupiah', 'EWS_SDT_SD_TOT01_ACC01'),))
    attachment = {'document_number': 'SYNTHETIC-1', 'filename': 'synthetic.pdf',
                  'aggregate_id': '00000000-0000-4000-8000-0000000000a1', 'fingerprint': 'd' * 64}
    load_packet = {'step': 'loaded', 'draft': draft_to_record(draft, catalog=catalog),
                   'digest': 'b' * 64, 'overlay': {}, 'catalog_digest': catalog_digest(catalog),
                   'lampirans': [attachment]}
    post_packet = {'step': 'confirm_save', 'case_url': url, 'tin': '0000000000000000', 'taxpayer': 'Synthetic WP',
                   'diff': {'added': 0, 'removed': 0, 'changed': 0}}

    packets = {'audit_program': load_packet, 'audit_program_save': post_packet}

    def factory(_root, callback):
        return _AuditController(callback, catalog, packets)

    window = qt_app.QtWorkspaceApp(tmp_path, controller_factory=factory, automatic_updates=False)
    window._timer.stop()
    controller = window.controller
    monkeypatch.setattr(qt_app, 'load_audit_program_catalog', lambda _: controller.catalog)
    try:
        window._finish_cases({'partial': False, 'rows': [
            ['0000000000000000', 'Synthetic WP', '2024, 2025', 'SYN-A', 'Create Audit Program'],
        ]}, 'complete')
        window.case_picker.setCurrentIndex(1)
        window.editor_buttons['audit_program'].click()
        dialog = window._tool_dialog
        yield dialog, controller
    finally:
        controller.active = False
        if window._tool_dialog is not None:
            window._tool_dialog.hide()
            window._tool_dialog.deleteLater()
            window._tool_dialog = None
        window.close()


def _audit_case_row(controller):
    return {'url': controller.packets['audit_program_save']['case_url'],
            'npwp': '0000000000000000', 'taxpayer_name': 'Synthetic WP',
            'tax_year': '2024, 2025', 'case_number': 'SYN-A'}


def _finish_audit_lookup(controller, rows):
    controller.case_result = {'partial': False, 'rows': rows}
    controller.finish('COMPLETE', stage='finished')


@pytest.mark.parametrize('changes,status,code,starts_load', [
    ({}, 'COMPLETE', None, True),
    ({'npwp': '0000000000000001'}, 'COMPLETE', None, False),
    ({'tax_year': '2024'}, 'COMPLETE', None, False),
    ({'taxpayer_name': 'Another synthetic taxpayer'}, 'COMPLETE', None, False),
    ({}, 'PARTIAL', None, False),
    ({}, 'BLOCKED', 'my_cases.auth_http_500', False),
    ({}, 'CANCELLED', None, False),
])
def test_qt_audit_resolves_only_the_main_case_year(qt_audit, changes, status, code, starts_load):
    dialog, controller = qt_audit
    url = controller.packets['audit_program_save']['case_url']
    from spt_desktop.ui_copy import format_text

    assert dialog.scope_summary.text() == 'Synthetic WP · 2025'
    assert dialog.scope_identity.text() == format_text(
        'workspace.case_identity', npwp='0000000000000000', case_number='SYN-A')
    assert 'case_url' not in dialog.case_fields
    assert controller.case_reads == []
    dialog.buttons['load'].click()
    assert controller.case_reads == ['audit_program']
    assert controller.starts == []
    case = _audit_case_row(controller)
    controller.case_result = {'partial': status == 'PARTIAL', 'rows': [
        dict(case, case_number='SYN-B', url=url[:-1] + '2'), {**case, **changes},
    ]}
    controller.finish(status, stage='finished', message_code=code)
    assert controller.starts == ([(url, {})] if starts_load else [])
    assert dialog.parentWidget().interaction is None
    if code:
        assert dialog.status.text() == 'Login Coretax gagal (HTTP 500). Coba lagi nanti.'
        assert dialog.parentWidget().status.text() == dialog.status.text()


@pytest.mark.parametrize('prior,start,end,accepted', [
    (False, '2024-01', '2024-12', False),
    (True, '2024-01', '2024-12', False),
    (False, '2024-12', '2025-02', True),
])
def test_qt_audit_binds_the_loaded_period_to_the_selected_year(qt_audit, prior, start, end, accepted):
    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    case = _audit_case_row(controller)
    load = controller.packets['audit_program']
    dialog.buttons['load'].click()
    _finish_audit_lookup(controller, [case])
    if prior:
        controller.request('audit_program', 'a' * 32)
        controller.finish('COMPLETE')
        dialog.prompt.accept()
        assert dialog.buttons['post'].isEnabled()
        dialog.buttons['load'].click()

    controller.packets['audit_program'] = dict(load, draft=dict(load['draft'], period_start=start, period_end=end))
    assert controller.starts[-1] == (case['url'], {})
    controller.request('audit_program', 'b' * 32)
    assert controller.replies[-1][2]['received'] is accepted
    controller.finish('COMPLETE' if accepted else 'CANCELLED', message='Worker terminal')
    assert dialog.buttons['post'].isEnabled() is accepted
    assert dialog.buttons['upload_attachment'].isEnabled() is accepted
    if accepted:
        assert dialog._draft.period_start == start
        assert dialog._draft.period_end == end
        dialog.prompt.accept()
    else:
        assert dialog.status.text() == copy_text('audit_program.error.workspace_period')
        assert dialog.parentWidget().status.text() == dialog.status.text()
        assert dialog.prompt is None
        assert dialog._provenance is None


@pytest.mark.parametrize('terminal', ['ERROR', 'CANCELLED'])
def test_qt_audit_retries_uncommitted_load_through_fresh_lookup(qt_audit, terminal):
    dialog, controller = qt_audit
    case = _audit_case_row(controller)
    dialog.buttons['load'].click()
    _finish_audit_lookup(controller, [case])
    controller.finish(terminal)

    dialog.buttons['load'].click()
    assert controller.case_reads == ['audit_program', 'audit_program']
    _finish_audit_lookup(controller, [])
    assert controller.starts == [(case['url'], {})]
    assert not dialog.buttons['post'].isEnabled()
    assert not dialog.buttons['upload_attachment'].isEnabled()


def test_qt_audit_requires_an_eligible_workspace_scope(qt_audit):
    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    window = dialog.parentWidget()
    dialog.reject()
    window._finish_cases({'partial': False, 'rows': [
        ['0000000000000000', 'Synthetic WP', '2025', 'SYN-B', 'Another step'],
    ]}, 'complete')
    audit_button = window.editor_buttons['audit_program']
    for index in (-1, 0):
        window.case_picker.setCurrentIndex(index)
        assert not audit_button.isEnabled()
        assert audit_button.property('auditState') == 'blocked'
        window._show_audit_program()
        assert window._tool_dialog is None
        assert window.status.text() == copy_text('audit_program.error.workspace_scope')
    assert controller.case_reads == []


@pytest.mark.parametrize('stop_accepted', [None, False, True])
def test_qt_audit_load_requires_receipt_and_post_requires_explicit_consent(qt_audit, stop_accepted):
    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.kkp_plan import preview_digest

    dialog, controller = qt_audit
    load_packet = controller.packets['audit_program']
    url = controller.packets['audit_program_save']['case_url']
    controller.stop_accepted = stop_accepted
    assert not dialog.buttons['post'].isEnabled()
    dialog.apply_case_selection({'url': url})
    controller.request('audit_program', 'a' * 32)
    assert controller.replies == [('audit_program', 'a' * 32, {
        'received': True, 'digest': preview_digest(load_packet),
    })]
    assert not dialog.buttons['post'].isEnabled()
    if stop_accepted is not None:
        dialog.buttons['stop'].click()
    controller.finish('CANCELLED' if stop_accepted else 'COMPLETE')
    if stop_accepted:
        assert not dialog.buttons['post'].isEnabled()
        assert dialog.prompt is None
        return
    assert dialog.buttons['post'].isEnabled()
    dialog.prompt.accept()
    if stop_accepted is False:
        return

    dialog.sections.setCurrentRow(6)
    table = dialog._tables['attachment']
    table.selectRow(0)
    dialog.buttons['delete_attachment'].click()
    assert table.model().rowCount() == 0
    assert len(controller.starts) == 1
    dialog.buttons['post'].click()
    assert controller.starts[-1] == (url, {'save': True, 'digest': 'b' * 64, 'overlay': {}})
    controller.request('audit_program_save', 'c' * 32)
    assert len(controller.replies) == 1
    prompt = dialog.prompt
    assert prompt.defaultButton() is prompt.button(QMessageBox.StandardButton.No)
    assert 'Synthetic WP' in prompt.text()
    prompt.button(QMessageBox.StandardButton.No).click()
    assert controller.replies[-1] == ('audit_program_save', 'c' * 32, {'confirm': False})
    controller.finish('CANCELLED')
    dialog.buttons['post'].click()
    controller.request('audit_program_save', 'e' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
    assert controller.replies[-1] == ('audit_program_save', 'e' * 32, {
        'confirm': True, 'draft': load_packet['draft'], 'catalog_digest': load_packet['catalog_digest'],
        'lampiran_deletions': load_packet['lampirans'],
    })
    controller.finish('PARTIAL')
    assert not dialog.buttons['post'].isEnabled()


def test_qt_audit_catalog_recovery_keeps_previous_draft(qt_audit):
    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    url = controller.packets['audit_program_save']['case_url']
    dialog.apply_case_selection({'url': url})
    controller.finish('BLOCKED', stage='audit_program', message_code='audit_program.mapping_blocked')
    assert dialog.buttons['sync'].isEnabled()
    for key in ('save', 'post', 'upload_attachment'):
        assert not dialog.buttons[key].isEnabled()
    dialog.buttons['sync'].click()
    assert controller.starts[-1] == (url, {'sync_catalog': True})
    controller.finish('COMPLETE')
    assert controller.starts[-1] == (url, {})
    assert not dialog.buttons['sync'].isEnabled()
    controller.request('audit_program', 'a' * 32)
    controller.finish('COMPLETE')
    assert dialog.prompt is None
    assert dialog.status.text() == copy_text('audit_program.sync_reloaded')
    assert dialog._live_loaded
    prior = dialog._snapshot()
    return_types = dict(controller.catalog['return_sheet_types'])
    del return_types['ICT_RCITR']
    dialog.buttons['sync'].click()
    controller.catalog = {**controller.catalog, 'return_sheet_types': return_types}
    controller.finish('COMPLETE')
    assert dialog.status.text() == copy_text('audit_program.catalog_recovery')
    assert dialog._snapshot() == prior
    for key in ('sync', 'save', 'post', 'upload_attachment'):
        assert not dialog.buttons[key].isEnabled()
    dialog.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    prompt = dialog.prompt
    assert prompt.defaultButton() is prompt.button(QMessageBox.StandardButton.No)
    prompt.button(QMessageBox.StandardButton.No).click()
    assert len(controller.starts) == 4
    assert dialog._snapshot() == prior


def test_qt_audit_layout_removes_close_and_supports_maximize(qt_audit):
    from PySide6.QtCore import Qt
    from PySide6.QtWidgets import QPushButton

    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    assert dialog.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint
    assert not hasattr(dialog, 'close_button')
    texts = [button.text() for button in dialog.findChildren(QPushButton)]
    assert copy_text('tools.close') not in texts
    assert copy_text('audit_program.post_coretax') in texts
    assert not dialog.buttons['post'].isEnabled()
    actions = dialog.layout().itemAt(0).layout()
    positions = {}
    for index in range(actions.count()):
        widget = actions.itemAt(index).widget()
        name = next(key for key, button in dialog.buttons.items() if button is widget)
        positions[name] = actions.getItemPosition(index)
    assert positions == {
        'load': (0, 0, 2, 1),
        'sync': (0, 1, 1, 1),
        'save': (1, 1, 1, 1),
        'template': (0, 2, 1, 1),
        'load_template': (1, 2, 1, 1),
    }
    assert '#166044' in dialog.buttons['load'].styleSheet()
    dialog.buttons['load'].click()
    assert dialog.buttons['load'].styleSheet() == ''
    _finish_audit_lookup(controller, [])
    dialog.showMaximized()
    assert dialog.isMaximized()
    dialog.showNormal()


def test_qt_audit_sync_preserves_progress_and_reloads_live(loaded_qt_audit):
    import copy
    from dataclasses import replace

    from spt_desktop.audit_program import catalog_digest
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    url = controller.packets['audit_program_save']['case_url']
    prior = dialog._snapshot()
    progress = replace(
        prior,
        positions=(replace(prior.positions[0], procedure='Local progress'),))
    dialog._draft = progress
    dialog._show_rows()

    changed = copy.deepcopy(controller.catalog)
    changed['methods']['AUDIT_METHODS_01'] = 'Secara langsung'
    controller.catalog = changed
    load = controller.packets['audit_program']
    live_position = dict(
        load['draft']['positions'][0], procedure='Fresh live',
        method='Secara langsung')
    controller.packets['audit_program'] = dict(
        load, draft=dict(load['draft'], positions=[live_position]),
        catalog_digest=catalog_digest(changed))

    dialog.buttons['sync'].click()
    assert controller.starts[-1] == (url, {'sync_catalog': True})
    controller.finish('COMPLETE')
    assert controller.starts[-1] == (url, {})
    assert dialog.status.text() == copy_text('audit_program.sync_reload_loading')
    controller.request('audit_program', 'b' * 32)
    controller.finish('COMPLETE')
    assert dialog.prompt is None
    assert dialog.status.text() == copy_text('audit_program.sync_reloaded')
    assert dialog._snapshot().positions[0].procedure == 'Local progress'
    assert dialog._baseline.positions[0].procedure == 'Fresh live'
    assert dialog._provenance is not None
    assert dialog.buttons['post'].isEnabled()


@pytest.mark.parametrize('approve', [False, True])
def test_qt_audit_lampiran_requires_private_consent(qt_audit, tmp_path, monkeypatch, approve):
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    url = controller.packets['audit_program_save']['case_url']
    dialog.apply_case_selection({'url': url})
    controller.request('audit_program', 'a' * 32)
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    dialog.sections.setCurrentRow(6)
    dialog.buttons['upload_attachment'].click()
    form = dialog.form_dialog
    path = tmp_path / 'synthetic-upload.pdf'
    path.write_bytes(b'%PDF-1.7\n%%EOF\n')
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(path), ''))
    choose = copy_text('audit_program.upload.choose_file')
    next(button for button in form.findChildren(QPushButton) if button.text() == choose).click()
    form.fields['label'].setText('SYNTHETIC-2')
    form.apply.click()
    case, upload = controller.starts[-1]
    assert case == url
    assert upload['upload'] is True
    assert upload['file'] == str(path)
    assert upload['document_number'] == 'SYNTHETIC-2'
    fields = upload['upload_fields']
    assert fields['document_no'] == 'SYNTHETIC-2'
    assert fields['tax_year'] == '2025'
    controller.packets['audit_program_upload'] = {
        'case_url': url, 'taxpayer': 'Synthetic WP', 'tin': '0000000000000000',
        'filename': path.name, 'size': path.stat().st_size, 'sha256': 'd' * 64,
        'document_number': 'SYNTHETIC-2', 'upload_fields': fields,
    }
    controller.request('audit_program_upload', 'c' * 32)
    assert len(controller.replies) == 1
    buttons = QMessageBox.StandardButton
    assert dialog.prompt.defaultButton() is dialog.prompt.button(buttons.No)
    assert path.name in dialog.prompt.text()
    dialog.prompt.button(buttons.Yes if approve else buttons.No).click()
    reply = {'confirm': True, 'upload_fields': fields} if approve else {'confirm': False}
    assert controller.replies[-1] == ('audit_program_upload', 'c' * 32, reply)
    if approve:
        controller.finish('PARTIAL', stage='audit_program', message_code='audit_program.upload_partial')
        assert dialog.status.text() == copy_text('worker.audit_program.upload_partial')
    else:
        controller.finish('CANCELLED')
    assert dialog.buttons['upload_attachment'].isEnabled() is (not approve)


def test_qt_audit_lampiran_does_not_reuse_declined_label_in_another_case(qt_audit, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    case_a = controller.packets['audit_program_save']['case_url']
    case_b = ('https://coretax.intranet.pajak.go.id/case-management/id-ID/case-routing/'
              '00000000-0000-4000-8000-000000000002')
    path_a, path_b = tmp_path / 'synthetic-a.pdf', tmp_path / 'synthetic-b.pdf'
    for path in (path_a, path_b):
        path.write_bytes(b'%PDF-1.7\n%%EOF\n')
    paths = iter((path_a, path_b))
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(next(paths)), ''))
    choose = copy_text('audit_program.upload.choose_file')

    dialog.apply_case_selection({'url': case_a})
    controller.request('audit_program', 'a' * 32)
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    dialog.sections.setCurrentRow(6)
    dialog.buttons['upload_attachment'].click()
    form = dialog.form_dialog
    form.fields['label'].setText('SYNTHETIC-CASE-A-LABEL')
    next(button for button in form.findChildren(QPushButton) if button.text() == choose).click()
    form.apply.click()
    case, upload = controller.starts[-1]
    assert case == case_a
    assert upload['document_number'] == 'SYNTHETIC-CASE-A-LABEL'
    controller.packets['audit_program_upload'] = {
        'case_url': case_a, 'taxpayer': 'Synthetic WP A', 'tin': '0000000000000000',
        'filename': path_a.name, 'size': path_a.stat().st_size, 'sha256': 'd' * 64,
        'document_number': upload['document_number'], 'upload_fields': upload['upload_fields'],
    }
    controller.request('audit_program_upload', 'b' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.No).click()
    assert controller.replies[-1] == ('audit_program_upload', 'b' * 32, {'confirm': False})
    controller.finish('CANCELLED')

    load = controller.packets['audit_program']
    controller.packets['audit_program'] = dict(load, draft=dict(load['draft'], case_url=case_b), lampirans=[])
    dialog.apply_case_selection({'url': case_b})
    assert controller.starts[-1] == (case_b, {})
    controller.request('audit_program', 'c' * 32)
    assert controller.replies[-1][2]['received'] is True
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    dialog.sections.setCurrentRow(6)
    assert dialog.buttons['upload_attachment'].isEnabled()
    dialog.buttons['upload_attachment'].click()
    form = dialog.form_dialog
    for field in ('label', 'document_no', 'sender', 'description', 'notes', 'tag'):
        assert form.fields[field].text() == '', field
    next(button for button in form.findChildren(QPushButton) if button.text() == choose).click()
    assert form.file_name.text() == path_b.name
    form.apply.click()
    assert len(controller.starts) == 3
    assert dialog.form_dialog is form
    assert form.error.text() == copy_text('audit_program.error.upload_label')
    form.reject()


@pytest.fixture
def loaded_qt_audit(qt_audit):
    dialog, controller = qt_audit
    dialog.apply_case_selection({'url': controller.packets['audit_program_save']['case_url']})
    controller.request('audit_program', 'a' * 32)
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    return dialog, controller


def test_qt_audit_position_picker_rejects_duplicate_and_uraian_stays_linked(loaded_qt_audit):
    from PySide6.QtWidgets import QPushButton

    from spt_desktop.qt_interactions import RowPickerDialog
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    original, = dialog._snapshot().positions
    dialog.sections.setCurrentRow(2)
    positions = dialog._tables['position']
    positions.selectRow(0)
    dialog.buttons['duplicate_position'].click()
    dialog.form_dialog.apply.click()
    first, second = dialog._snapshot().positions
    assert first == original
    assert second.position != first.position
    assert second.working_paper == first.working_paper
    assert second.return_type == 'ICT_RCITR'

    positions.selectRow(1)
    dialog.buttons['edit_position'].click()
    form = dialog.form_dialog
    pick = copy_text('audit_program.pick_position')
    next(button for button in form.findChildren(QPushButton) if button.text() == pick).click()
    picker = form.findChild(RowPickerDialog)
    second_caption = form.fields['position'].currentText()
    first_caption = positions.model().rows[0][2]
    picker.table.selectRow(picker.model.rows.index((first_caption,)))
    picker.confirm.click()
    assert form.fields['position'].currentText() == first_caption
    form.apply.click()
    assert form.error.text() == copy_text('audit_program.error.duplicate')
    assert dialog._snapshot().positions == (first, second)
    form.fields['position'].setEditText(second_caption)
    form.apply.click()
    assert dialog.form_dialog is None

    dialog.sections.setCurrentRow(4)
    dialog._tables['uraian'].selectRow(1)
    dialog.buttons['edit_uraian'].click()
    form = dialog.form_dialog
    assert not form.fields['method'].isEditable()
    form.fields['objective'].setText('Synthetic objective')
    form.fields['procedure'].setPlainText('Synthetic procedure')
    form.apply.click()
    first, revised = dialog._snapshot().positions
    assert first == original
    assert revised.position == second.position
    assert revised.objective == 'Synthetic objective'
    assert revised.procedure == 'Synthetic procedure'
    assert len(controller.starts) == 1


def test_qt_audit_detail_and_borrow_rows_round_trip_in_local_files(loaded_qt_audit, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox, QPushButton

    from spt_desktop.audit_program import (
        AuditDetail, AuditDocument, load_local_draft, load_template, local_draft_path,
    )
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    dialog.sections.setCurrentRow(1)
    dialog.buttons['add_detail'].click()
    form = dialog.form_dialog
    form.apply.click()
    assert form.error.text() == copy_text('audit_program.error.detail')
    form.fields['purpose'].setText('Discard this purpose')
    reset = copy_text('audit_program.detail.reset')
    next(button for button in form.findChildren(QPushButton) if button.text() == reset).click()
    assert form.fields['purpose'].text() == ''
    assert form.error.text() == ''
    form.fields['purpose'].setText('Synthetic purpose')
    assert form.fields['procedure'].minimumHeight() >= 120
    form.fields['procedure'].setPlainText('Original procedure')
    form.apply.click()
    dialog._tables['detail'].selectRow(0)
    dialog.buttons['edit_detail'].click()
    form = dialog.form_dialog
    form.fields['procedure'].setPlainText('Revised procedure')
    form.apply.click()
    detail = AuditDetail('Synthetic purpose', '', 'Revised procedure')
    assert dialog._snapshot().detail_rows == (detail,)

    dialog.sections.setCurrentRow(5)
    dialog.buttons['add_document'].click()
    form = dialog.form_dialog
    form.apply.click()
    assert form.error.text() == copy_text('audit_program.error.document')
    form.fields['document'].setEditText('Synthetic document')
    form.fields['remark'].setText('Synthetic note')
    form.apply.click()
    document = AuditDocument('Synthetic document', 'Synthetic note')
    draft = dialog._snapshot()
    assert draft.documents_to_borrow == (document,)

    draft_path = local_draft_path(
        tmp_path, npwp=dialog.scope.npwp, year=dialog.scope.year,
        case_number=dialog.scope.case_number)
    template_path = tmp_path / 'template.json'
    save_calls = []

    def save_dialog(*args):
        save_calls.append(args)
        return str(template_path), ''

    monkeypatch.setattr(QFileDialog, 'getSaveFileName', save_dialog)
    dialog.buttons['save'].click()
    assert save_calls == []
    assert dialog.prompt is not None
    assert dialog.prompt.text() == 'Simpan Draft Berhasil'
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    saved, baseline = load_local_draft(
        draft_path, npwp=dialog.scope.npwp, year=dialog.scope.year,
        case_number=dialog.scope.case_number, catalog=controller.catalog)
    assert baseline is not None
    assert saved.case_url == draft.case_url
    assert saved.detail_rows == (detail,)
    assert saved.documents_to_borrow == (document,)
    dialog.buttons['template'].click()
    assert len(save_calls) == 1
    assert load_template(template_path, catalog=controller.catalog) == saved

    dialog._tables['document'].selectRow(0)
    dialog.buttons['remove_document'].click()
    assert not dialog._snapshot().documents_to_borrow
    monkeypatch.setattr(QFileDialog, 'getOpenFileName', lambda *args: (str(template_path), ''))
    dialog.buttons['load_template'].click()
    assert dialog.prompt.defaultButton() is dialog.prompt.button(QMessageBox.StandardButton.No)
    dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
    assert dialog._snapshot().detail_rows == (detail,)
    assert dialog._snapshot().documents_to_borrow == (document,)
    assert not dialog.buttons['post'].isEnabled()
    assert not dialog.buttons['upload_attachment'].isEnabled()
    assert len(controller.starts) == 1


def _current_style_key():
    from PySide6.QtWidgets import QApplication, QStyleFactory

    current = QApplication.style().metaObject().className()
    for key in QStyleFactory.keys():
        if QStyleFactory.create(key).metaObject().className() == current:
            return key
    return 'Fusion'


def _generic_control_declarations(qss):
    """Generic workspace control blocks with their declared CSS property names.

    Domain selectors (role, panel, audit/resume state, result status), focus
    rings and list item rules are excluded; those own their declarations.
    """
    blocks = []
    for raw in qss.split('}'):
        if '{' not in raw:
            continue
        selector, _, body = raw.partition('{')
        selector = selector.strip()
        if not any(token in selector
                   for token in ('QPushButton', 'QComboBox', 'QLineEdit', 'QListWidget')):
            continue
        if any(marker in selector for marker in (
                '[role=', '[panel=', '[auditState=', '[resumeState=', '[resultStatus=',
                ':focus', '::')):
            continue
        properties = [declaration.split(':', 1)[0].strip()
                      for declaration in body.split(';') if ':' in declaration]
        blocks.append((selector, properties))
    return blocks


def test_workspace_qss_generic_controls_keep_only_geometry_overrides():
    qss = (Path(__file__).resolve().parents[1] / 'resources' / 'ui'
           / 'workspace.qss').read_text(encoding='utf-8')
    allowed = {'padding', 'border-width'}
    generic = _generic_control_declarations(qss)
    assert generic, 'generic workspace geometry rules are missing'
    for selector, properties in generic:
        assert set(properties) <= allowed, (selector, properties)
    assert any('padding' in properties for _, properties in generic)
    for kept in (
            'QPushButton[role="download"]',
            'QPushButton[role="consolidation"]',
            'QPushButton[role="editorAction"]',
            'auditState="eligible"',
            'auditState="blocked"',
            'resumeState="eligible"',
            'resumeState="blocked"',
            'resultStatus="partial"',
            'resultStatus="receipt"',
            'panel="upload"',
            'panel="dock"',
            'QPushButton:focus, QWidget#workspaceShell QComboBox:focus',
            'QListWidget::item',
    ):
        assert kept in qss
    reintroduced = _generic_control_declarations(
        qss + '\nQWidget#workspaceShell QPushButton { background: #ffffff; }\n')
    assert len(reintroduced) == len(generic) + 1
    assert [properties for _, properties in reintroduced
            if not set(properties) <= allowed] == [['background']]


def test_apply_theme_ignores_launch_directory_theme_file(qt, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QStyleFactory
    from spt_desktop.ui_style import apply_theme

    (tmp_path / 'light_blue.xml').write_text(
        '<resources><color name="primaryColor">broken', encoding='utf-8')
    monkeypatch.chdir(tmp_path)
    previous_style_key = _current_style_key()
    previous_stylesheet = qt.styleSheet()
    try:
        apply_theme(qt)
        assert '#0b66b4' in qt.styleSheet()
    finally:
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style_key))


def test_apply_theme_icons_stay_process_owned_and_leave_shared_default(qt, tmp_path, monkeypatch):
    from PySide6.QtCore import QDir
    from PySide6.QtGui import QPixmap
    from PySide6.QtWidgets import QStyleFactory
    import qt_material.resources.generate as generate
    from spt_desktop import ui_style

    shared = tmp_path / 'shared_resources'
    monkeypatch.setattr(generate, 'RESOURCES_PATH', str(shared))
    sentinel = shared / 'theme' / 'primary' / 'sentinel.svg'
    sentinel.parent.mkdir(parents=True)
    sentinel.write_text('sentinel', encoding='utf-8')
    previous_style_key = _current_style_key()
    previous_stylesheet = qt.styleSheet()
    try:
        shared_paths = QDir.searchPaths('icon')
        ui_style.apply_theme(qt)
        first_dir, = map(Path, QDir.searchPaths('sptmateriallight'))
        assert first_dir.is_dir() and (first_dir / 'primary').is_dir()
        assert 'spt-qt-material-icons-' in first_dir.parent.name
        assert not QPixmap('sptmateriallight:/primary/downarrow.svg').isNull()
        ui_style.apply_theme(qt, 'dark')
        dark_dir, = map(Path, QDir.searchPaths('sptmaterialdark'))
        assert dark_dir.parent == first_dir.parent and dark_dir != first_dir
        assert 'sptmaterialdark:/primary/downarrow.svg' in qt.styleSheet()
        assert not QPixmap('sptmaterialdark:/primary/downarrow.svg').isNull()
        # A second launch gets its own parent and does not touch the first.
        monkeypatch.setattr(ui_style, '_ICON_PARENT', None)
        ui_style.apply_theme(qt)
        second_dir, = map(Path, QDir.searchPaths('sptmateriallight'))
        assert second_dir != first_dir and first_dir.is_dir()
        assert QDir.searchPaths('icon') == shared_paths
        assert sorted(path.name for path in sentinel.parent.iterdir()) == ['sentinel.svg']
        assert sentinel.read_text(encoding='utf-8') == 'sentinel'
        assert not (shared / 'theme' / 'disabled').exists()
        assert not (shared / 'theme' / 'active').exists()
    finally:
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style_key))


def test_apply_theme_installs_material_light_blue_brand_style(qt):
    from PySide6.QtWidgets import QStyleFactory
    from spt_desktop.ui_style import apply_theme

    previous_style_key = _current_style_key()
    previous_stylesheet = qt.styleSheet()
    try:
        apply_theme(qt)
        stylesheet = qt.styleSheet()
        assert '#0b66b4' in stylesheet
        assert 'QPushButton' in stylesheet
        assert f'font-family: "{qt.font().family()}"' in stylesheet
        star = stylesheet[stylesheet.index('* {'):stylesheet.index('}', stylesheet.index('* {'))]
        assert 'font-size' not in star
        assert 'Roboto' not in star
        assert 'text-transform' not in stylesheet
        # Qt wraps the Fusion base requested by apply_theme in a stylesheet
        # style once the application stylesheet exists.
        assert qt.style().metaObject().className() == 'QStyleSheetStyle'
    finally:
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style_key))


def test_apply_theme_keeps_widget_point_sizes_visible(qt):
    from PySide6.QtGui import QFontInfo
    from PySide6.QtWidgets import QLabel, QStyleFactory
    from spt_desktop.ui_style import apply_theme

    previous_style_key = _current_style_key()
    previous_stylesheet = qt.styleSheet()
    try:
        apply_theme(qt)
        label = QLabel('contact')
        font = label.font()
        font.setPointSize(12)
        label.setFont(font)
        label.show()
        qt.processEvents()
        assert QFontInfo(label.font()).pointSize() == 12
    finally:
        qt.setStyleSheet(previous_stylesheet)
        qt.setStyle(QStyleFactory.create(previous_style_key))


def test_qt_audit_local_draft_saves_to_workspace_without_file_dialog(
        loaded_qt_audit, tmp_path, monkeypatch):
    from PySide6.QtWidgets import QFileDialog, QMessageBox

    from spt_desktop.audit_program import load_local_draft, local_draft_path
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit

    def unexpected(*args, **kwargs):
        pytest.fail('Simpan Draft Lokal opened a file dialog')

    monkeypatch.setattr(QFileDialog, 'getSaveFileName', unexpected)
    draft = dialog._snapshot()
    dialog.buttons['save'].click()

    saved_path = dialog.local_draft_path
    assert saved_path == local_draft_path(
        tmp_path, npwp=dialog.scope.npwp, year=dialog.scope.year,
        case_number=dialog.scope.case_number)
    assert saved_path.parent == tmp_path / 'audit-program-drafts'
    saved, baseline = load_local_draft(
        saved_path, npwp=dialog.scope.npwp, year=dialog.scope.year,
        case_number=dialog.scope.case_number, catalog=controller.catalog)
    assert saved == draft
    assert baseline == dialog._live_baseline
    assert dialog.status.text() == copy_text('audit_program.saved')
    assert dialog.prompt is not None
    assert dialog.prompt.windowTitle() == copy_text('audit_program.save_local')
    assert dialog.prompt.text() == 'Simpan Draft Berhasil'
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()


def test_qt_audit_reopen_restores_local_draft_and_merges_live(loaded_qt_audit):
    from dataclasses import replace

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    window = dialog.parentWidget()
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Saved local progress'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    saved_path = dialog.local_draft_path
    assert saved_path.exists()

    dialog.reject()
    assert window._tool_dialog is None
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened is not dialog
    assert reopened.local_draft_path == saved_path
    assert reopened.status.text() == copy_text('audit_program.local_recovered')
    assert reopened._snapshot().positions[0].procedure == 'Saved local progress'
    assert reopened._recovery_progress is not None
    assert reopened._live_baseline == baseline

    load = controller.packets['audit_program']
    live_position = dict(load['draft']['positions'][0], procedure='Fresh live')
    controller.packets['audit_program'] = dict(
        load, draft=dict(load['draft'], positions=[live_position]))
    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'f' * 32)
    controller.finish('COMPLETE')
    assert reopened.prompt is None
    assert reopened.status.text() == copy_text('audit_program.recovered_loaded')
    assert reopened._snapshot().positions[0].procedure == 'Saved local progress'
    assert reopened._baseline.positions[0].procedure == 'Fresh live'
    assert reopened._live_baseline.positions[0].procedure == 'Fresh live'
    assert reopened._recovery_progress is None
    assert reopened.buttons['post'].isEnabled()


def test_qt_audit_local_draft_scope_mismatch_refuses_restore(qt_audit):
    from spt_desktop.audit_program import load_packet_draft, save_local_draft
    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    window = dialog.parentWidget()
    live = load_packet_draft(controller.packets['audit_program'], catalog=controller.catalog)
    save_local_draft(
        dialog.local_draft_path, live, npwp=dialog.scope.npwp,
        year=dialog.scope.year, case_number='SYN-B', baseline=live,
        catalog=controller.catalog)
    dialog.reject()
    assert window._tool_dialog is None
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened.status.text() == copy_text('audit_program.error.recovery')
    assert reopened._recovery_progress is None
    assert not reopened._snapshot().positions


def test_qt_audit_post_complete_removes_local_recovery_file(loaded_qt_audit):
    from PySide6.QtWidgets import QMessageBox

    dialog, controller = loaded_qt_audit
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    assert path.exists()
    dialog.buttons['post'].click()
    controller.request('audit_program_save', 'a' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
    controller.finish('COMPLETE')
    assert dialog.prompt is not None
    assert dialog.prompt.text() == (
        'Audit Program Berhasil Disimpan di Coretax, Silahkan Lanjutkan di Coretax')
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    assert dialog.prompt is None
    assert not path.exists()
    assert dialog._recovery_progress is None


@pytest.mark.parametrize('mismatch', ['draft', 'baseline'])
def test_qt_audit_recovery_rejects_embedded_case_url_mismatch(loaded_qt_audit, mismatch):
    from dataclasses import replace

    from spt_desktop.audit_program import save_local_draft
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    window = dialog.parentWidget()
    baseline = dialog._snapshot()
    other_url = baseline.case_url[:-1] + '2'
    saved_draft = replace(baseline, case_url=other_url) if mismatch == 'draft' else baseline
    saved_baseline = (
        replace(baseline, case_url=other_url) if mismatch == 'baseline' else baseline)
    save_local_draft(
        dialog.local_draft_path, saved_draft, baseline=saved_baseline,
        npwp=dialog.scope.npwp, year=dialog.scope.year,
        case_number=dialog.scope.case_number, catalog=controller.catalog)
    path = dialog.local_draft_path
    dialog.reject()
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened.status.text() == copy_text('audit_program.local_recovered')
    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'f' * 32)
    controller.finish('COMPLETE')
    assert reopened.status.text() == copy_text('audit_program.error.case')
    assert reopened._recovery_progress is not None
    assert path.exists()
    assert not reopened.buttons['post'].isEnabled()
    assert not reopened._state.live_loaded


def test_qt_audit_recovery_rejects_changed_lookup_case_url(loaded_qt_audit):
    from spt_desktop.audit_program import catalog_digest, save_local_draft
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    save_local_draft(
        dialog.local_draft_path, baseline, baseline=baseline,
        npwp=dialog.scope.npwp, year=dialog.scope.year,
        case_number=dialog.scope.case_number, catalog=controller.catalog)
    path = dialog.local_draft_path
    window = dialog.parentWidget()
    dialog.reject()

    other_url = baseline.case_url[:-1] + '2'
    controller.packets['audit_program_save'] = dict(
        controller.packets['audit_program_save'], case_url=other_url)
    load = controller.packets['audit_program']
    controller.packets['audit_program'] = dict(
        load, draft=dict(load['draft'], case_url=other_url),
        catalog_digest=catalog_digest(controller.catalog))
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened.status.text() == copy_text('audit_program.local_recovered')
    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'f' * 32)
    controller.finish('COMPLETE')
    assert reopened.status.text() == copy_text('audit_program.error.case')
    assert reopened._recovery_progress is not None
    assert path.exists()
    assert not reopened._state.live_loaded


def test_qt_audit_post_complete_locked_recovery_is_not_replayed(loaded_qt_audit, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Stale local B'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    original_unlink = Path.unlink

    def locked_unlink(self, *args, **kwargs):
        if self == path:
            raise PermissionError('locked')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_unlink)
    dialog.buttons['post'].click()
    controller.request('audit_program_save', 'a' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    assert path.exists()
    assert path.with_name(path.name + '.obsolete').exists()

    window = dialog.parentWidget()
    dialog.reject()
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened._recovery_progress is None
    assert reopened.status.text() != copy_text('audit_program.local_recovered')
    assert not reopened._snapshot().positions

    load = controller.packets['audit_program']
    live_position = dict(load['draft']['positions'][0], procedure='Fresh live C')
    controller.packets['audit_program'] = dict(
        load, draft=dict(load['draft'], positions=[live_position]))
    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'f' * 32)
    controller.finish('COMPLETE')
    reopened.prompt.accept()
    assert reopened._snapshot().positions[0].procedure == 'Fresh live C'


def test_qt_audit_sync_conflict_disables_writes_and_keeps_attachments(qt_audit):
    from dataclasses import replace

    from spt_desktop.audit_program import AuditDocument
    from spt_desktop.ui_copy import copy_text

    dialog, controller = qt_audit
    load = controller.packets['audit_program']
    base_packet = dict(
        load, draft=dict(load['draft'], documents_to_borrow=[
            {'document': 'Base document', 'remark': ''},
        ]))
    controller.packets['audit_program'] = base_packet
    dialog.apply_case_selection({'url': base_packet['draft']['case_url']})
    controller.request('audit_program', 'a' * 32)
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    old_attachments = dialog._live_attachments
    assert old_attachments

    dialog._draft = replace(
        dialog._draft,
        documents_to_borrow=(AuditDocument('Base document', 'Local remark'),))
    dialog._show_rows()
    fresh_attachment = {
        'document_number': 'SYNTHETIC-2', 'filename': 'fresh.pdf',
        'aggregate_id': '00000000-0000-4000-8000-0000000000a2',
        'fingerprint': 'e' * 64,
    }
    controller.packets['audit_program'] = dict(
        base_packet,
        draft=dict(base_packet['draft'], documents_to_borrow=[
            {'document': 'Base document', 'remark': 'Live remark'},
        ]),
        lampirans=[fresh_attachment],
    )
    dialog.buttons['sync'].click()
    controller.finish('COMPLETE')
    controller.request('audit_program', 'b' * 32)
    controller.finish('COMPLETE')

    assert dialog.status.text() == copy_text('audit_program.error.conflict')
    assert not dialog.buttons['post'].isEnabled()
    assert not dialog.buttons['upload_attachment'].isEnabled()
    assert dialog._live_attachments == old_attachments
    assert dialog._snapshot().documents_to_borrow == (
        AuditDocument('Base document', 'Local remark'),)
    starts_before = len(controller.starts)
    dialog.buttons['post'].click()
    dialog.buttons['upload_attachment'].click()
    assert len(controller.starts) == starts_before


def test_qt_audit_pending_post_marker_retains_draft_without_replay(loaded_qt_audit):
    from dataclasses import replace

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.audit_program import (
        AuditDraftError, _local_obsolete_markers, load_local_draft,
        mark_local_draft_posting,
    )
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Pending post draft'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    assert mark_local_draft_posting(path)
    markers = _local_obsolete_markers(path)
    original_bytes = path.read_bytes()

    window = dialog.parentWidget()
    dialog.reject()
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened.status.text() == copy_text('audit_program.error.recovery')
    assert reopened._recovery_progress is None
    assert not reopened._snapshot().positions
    assert path.exists()
    assert path.read_bytes() == original_bytes

    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'f' * 32)
    controller.finish('COMPLETE')
    reopened.prompt.accept()
    assert reopened._snapshot().positions[0].procedure == baseline.positions[0].procedure
    reopened.buttons['save'].click()
    assert reopened.status.text() == copy_text('audit_program.error.recovery')
    assert reopened.prompt is None
    assert path.read_bytes() == original_bytes
    assert all(marker.exists() for marker in markers)
    scope = {
        'npwp': reopened.scope.npwp, 'year': reopened.scope.year,
        'case_number': reopened.scope.case_number, 'catalog': controller.catalog,
    }
    with pytest.raises(AuditDraftError, match='recovery'):
        load_local_draft(path, **scope)
    for marker in markers:
        marker.unlink()
    saved, _saved_baseline = load_local_draft(path, **scope)
    assert saved.positions[0].procedure == 'Pending post draft'


def test_qt_audit_partial_post_retains_pending_draft_without_replay(loaded_qt_audit):
    from dataclasses import replace

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.audit_program import _local_obsolete_markers
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Saved local B'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    original_bytes = path.read_bytes()
    markers = _local_obsolete_markers(path)
    assert not any(marker.exists() for marker in markers)

    load = controller.packets['audit_program']
    live_position = dict(load['draft']['positions'][0], procedure='Fresh live C')
    controller.packets['audit_program'] = dict(
        load, draft=dict(load['draft'], positions=[live_position]))
    dialog.buttons['load'].click()
    controller.request('audit_program', 'e' * 32)
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    assert dialog._snapshot().positions[0].procedure == 'Fresh live C'

    dialog.buttons['post'].click()
    assert all(marker.exists() for marker in markers)
    controller.request('audit_program_save', 'a' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
    controller.finish('PARTIAL', message='readback failed')
    assert path.exists()
    assert path.read_bytes() == original_bytes
    assert all(marker.exists() for marker in markers)
    assert len([options for _case, options in controller.starts if options.get('save')]) == 1

    window = dialog.parentWidget()
    dialog.reject()
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened.status.text() == copy_text('audit_program.error.recovery')
    assert reopened._recovery_progress is None
    assert not reopened._snapshot().positions

    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'f' * 32)
    controller.finish('COMPLETE')
    reopened.prompt.accept()
    assert reopened._snapshot().positions[0].procedure == 'Fresh live C'
    assert len([options for _case, options in controller.starts if options.get('save')]) == 1
    assert path.exists()
    assert path.read_bytes() == original_bytes
    assert all(marker.exists() for marker in markers)

    reopened.buttons['post'].click()
    assert reopened.status.text() == copy_text('audit_program.error.post_start')
    assert len([options for _case, options in controller.starts if options.get('save')]) == 1
    assert reopened.prompt is None
    assert path.read_bytes() == original_bytes
    assert all(marker.exists() for marker in markers)

    reopened.reject()
    window._show_audit_program()
    second = window._tool_dialog
    assert second is not None
    assert second.status.text() == copy_text('audit_program.error.recovery')
    assert second._recovery_progress is None
    assert not second._snapshot().positions
    assert path.read_bytes() == original_bytes
    assert all(marker.exists() for marker in markers)


def test_qt_audit_failed_post_start_clears_own_pending_marker(
        loaded_qt_audit, monkeypatch):
    from dataclasses import replace

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.audit_program import (
        _local_obsolete_markers, load_local_draft,
    )
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Failed start draft'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    markers = _local_obsolete_markers(path)
    monkeypatch.setattr(dialog, '_start', lambda *args, **kwargs: False)
    dialog.buttons['post'].click()
    assert dialog.status.text() == copy_text('audit_program.error.post_start')
    assert not any(marker.exists() for marker in markers)
    saved, _saved_baseline = load_local_draft(
        path, npwp=dialog.scope.npwp, year=dialog.scope.year,
        case_number=dialog.scope.case_number, catalog=controller.catalog)
    assert saved.positions[0].procedure == 'Failed start draft'


def test_qt_audit_pending_fallback_protects_after_locked_obsolete_marker(
        loaded_qt_audit, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.audit_program import _local_obsolete_markers
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Old obsolete draft'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    primary, fallback = _local_obsolete_markers(path)
    original_unlink = Path.unlink
    locked = {'path': True, 'marker': False}

    def controlled_unlink(self, *args, **kwargs):
        if self == path and locked['path']:
            raise PermissionError('locked draft')
        if self == primary and locked['marker']:
            raise PermissionError('locked marker')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', controlled_unlink)
    dialog.buttons['post'].click()
    controller.request('audit_program_save', 'a' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    assert path.exists() and primary.exists() and fallback.exists()
    locked['path'], locked['marker'] = False, True
    fallback.unlink()
    assert not fallback.exists()

    window = dialog.parentWidget()
    dialog.reject()
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert not path.exists()
    assert primary.exists()

    load = controller.packets['audit_program']
    live_position = dict(load['draft']['positions'][0], procedure='Fresh live C')
    controller.packets['audit_program'] = dict(
        load, draft=dict(load['draft'], positions=[live_position]))
    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'e' * 32)
    controller.finish('COMPLETE')
    reopened.prompt.accept()
    assert reopened._snapshot().positions[0].procedure == 'Fresh live C'

    reopened.buttons['save'].click()
    reopened.prompt.button(QMessageBox.StandardButton.Ok).click()
    assert path.exists() and primary.exists() and not fallback.exists()
    original_bytes = path.read_bytes()
    reopened.buttons['post'].click()
    assert fallback.exists()
    assert primary.read_text(encoding='utf-8').strip().startswith('obsolete:')
    assert fallback.read_text(encoding='utf-8').strip().startswith('pending:')
    controller.request('audit_program_save', 'b' * 32)
    reopened.prompt.button(QMessageBox.StandardButton.Yes).click()
    controller.finish('PARTIAL', message='readback failed')
    assert path.read_bytes() == original_bytes
    assert primary.exists() and fallback.exists()

    reopened.reject()
    window._show_audit_program()
    second = window._tool_dialog
    assert second is not None
    assert second.status.text() == copy_text('audit_program.error.recovery')
    assert second._recovery_progress is None
    assert not second._snapshot().positions
    assert path.read_bytes() == original_bytes
    assert primary.exists() and fallback.exists()


def test_qt_audit_post_refuses_when_no_pending_marker_slot_available(
        loaded_qt_audit, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.audit_program import _local_obsolete_markers
    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Old locked draft'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    markers = _local_obsolete_markers(path)
    original_unlink = Path.unlink
    locked = {'path': True, 'markers': False}

    def controlled_unlink(self, *args, **kwargs):
        if self == path and locked['path']:
            raise PermissionError('locked draft')
        if self in markers and locked['markers']:
            raise PermissionError('locked marker')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', controlled_unlink)
    dialog.buttons['post'].click()
    controller.request('audit_program_save', 'a' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.Yes).click()
    controller.finish('COMPLETE')
    dialog.prompt.accept()
    assert all(marker.exists() for marker in markers)
    locked['path'], locked['markers'] = False, True

    window = dialog.parentWidget()
    dialog.reject()
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert not path.exists()
    assert all(marker.exists() for marker in markers)

    load = controller.packets['audit_program']
    live_position = dict(load['draft']['positions'][0], procedure='Fresh live C')
    controller.packets['audit_program'] = dict(
        load, draft=dict(load['draft'], positions=[live_position]))
    reopened.buttons['load'].click()
    _finish_audit_lookup(controller, [_audit_case_row(controller)])
    controller.request('audit_program', 'e' * 32)
    controller.finish('COMPLETE')
    reopened.prompt.accept()
    reopened.buttons['save'].click()
    reopened.prompt.button(QMessageBox.StandardButton.Ok).click()
    assert path.exists()
    original_bytes = path.read_bytes()
    starts_before = len(controller.starts)
    reopened.buttons['post'].click()
    assert reopened.status.text() == copy_text('audit_program.error.post_start')
    assert len(controller.starts) == starts_before
    assert reopened.prompt is None
    assert path.read_bytes() == original_bytes
    assert all(marker.read_text(encoding='utf-8').strip().startswith('obsolete:')
               for marker in markers)


def test_qt_audit_declined_post_with_locked_marker_retains_draft(
        loaded_qt_audit, monkeypatch):
    from dataclasses import replace
    from pathlib import Path

    from PySide6.QtWidgets import QMessageBox

    from spt_desktop.ui_copy import copy_text

    dialog, controller = loaded_qt_audit
    baseline = dialog._snapshot()
    progress = replace(
        baseline,
        positions=(replace(baseline.positions[0], procedure='Declined post draft'),))
    dialog._draft = progress
    dialog._show_rows()
    dialog.buttons['save'].click()
    dialog.prompt.button(QMessageBox.StandardButton.Ok).click()
    path = dialog.local_draft_path
    marker = path.with_name(path.name + '.obsolete')
    original_unlink = Path.unlink

    def locked_marker_unlink(self, *args, **kwargs):
        if self.name.endswith('.obsolete'):
            raise PermissionError('locked marker')
        return original_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, 'unlink', locked_marker_unlink)
    dialog.buttons['post'].click()
    controller.request('audit_program_save', 'a' * 32)
    dialog.prompt.button(QMessageBox.StandardButton.No).click()
    controller.finish('CANCELLED')
    assert marker.exists()

    window = dialog.parentWidget()
    dialog.reject()
    window._show_audit_program()
    reopened = window._tool_dialog
    assert reopened is not None
    assert reopened.status.text() == copy_text('audit_program.error.recovery')
    assert reopened._recovery_progress is None
    assert path.exists()


@pytest.fixture
def qt():
    if os.environ.get('SPT_QT_TEST_REQUIRED') != '1':
        pytest.importorskip('PySide6')
    from PySide6.QtWidgets import QApplication

    return QApplication.instance() or QApplication([])
