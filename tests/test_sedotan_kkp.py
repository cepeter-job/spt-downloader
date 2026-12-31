import hashlib
import json
import os
import sys
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Font
from openpyxl.worksheet.table import Table
import pytest

from support_runs import fixture_run, model_run


@pytest.mark.parametrize('open_file', [False, True])
@pytest.mark.parametrize('mpn_present', [False, True])
def test_merge_success_only_opens_workbook_on_yes(tmp_path, monkeypatch, open_file, mpn_present):
    from spt_desktop import MergeSedotanStatus
    from spt_desktop import app_sedotan_kkp

    result = tmp_path / 'merged.xlsx'
    result.touch()
    root = object()
    opened = []

    def prompt(title, message, *, parent, default, detail=None):
        assert title == 'Merge Sedotan SPT'
        if mpn_present:
            assert message == 'berhasil merge, buka?'
            assert detail is None
        else:
            assert message == ('Merge Berhasil, MPN belum di download, apabila ingin integrasi MPN, '
                               'download MPN dan remerge ulang')
            assert detail == 'Buka hasil merge?'
        assert parent is root and default == 'no'
        return open_file

    monkeypatch.setattr(app_sedotan_kkp.messagebox, 'askyesno', prompt)
    monkeypatch.setattr(app_sedotan_kkp.os, 'startfile', opened.append, raising=False)

    status = MergeSedotanStatus.WITH_MPN if mpn_present else MergeSedotanStatus.WITHOUT_MPN
    app_sedotan_kkp.show_merge_result(root, result, status)

    assert opened == ([str(result)] if open_file else [])


@pytest.mark.parametrize('custom_storage', [False, True])
def test_merge_button_uses_bundled_template(tmp_path, monkeypatch, custom_storage):
    from spt_desktop import app_sedotan_kkp
    from spt_desktop.app import save_preferences

    class App(app_sedotan_kkp._SedotanMergeMixin):
        root = object()
        workspace = tmp_path / 'private'

        def _prepare_tool_scope(self):
            return True

        def _start_merge_sedotan(self, scope, template, output, **kwargs):
            self.selection = scope, template, output, kwargs

    downloads = tmp_path / 'Downloads'
    downloads.mkdir()
    monkeypatch.setattr(app_sedotan_kkp, 'downloads_folder', lambda: downloads)
    initial = downloads
    if custom_storage:
        initial = tmp_path / 'Custom storage'
        initial.mkdir()
        save_preferences(App.workspace, {'storage_folder': str(initial)})

    def choose_scope(*, initialdir, **_):
        assert initialdir == initial
        return str(tmp_path)

    output = tmp_path / 'result.xlsx'
    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'askdirectory', choose_scope)
    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'asksaveasfilename', lambda **_: str(output))
    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'askopenfilename',
                        lambda **_: pytest.fail('The bundled template should not need a file picker'))
    app = App()

    app.show_merge_sedotan()

    scope, template, destination, options = app.selection
    assert (scope, destination) == (tmp_path, output)
    assert options == {
        'overwrite': False,
        'expected_output_digest': None,
        'expected_output_state': None,
    }
    assert template == Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    assert template.is_file()


def test_existing_output_requires_confirmation_and_passes_digest(tmp_path, monkeypatch):
    from spt_desktop import app_sedotan_kkp

    output = tmp_path / 'Sedotan SPT Gabungan.xlsx'
    output.write_bytes(b'old workbook')

    class App(app_sedotan_kkp._SedotanMergeMixin):
        root = object()
        workspace = tmp_path / 'private'

        def _prepare_tool_scope(self):
            return True

        def _start_merge_sedotan(self, scope, template, output, **kwargs):
            self.selection = scope, template, output, kwargs

    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'askdirectory', lambda **_: str(tmp_path))
    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'asksaveasfilename', lambda **_: str(output))
    captured = {}

    def askyesno(title, message, **kwargs):
        captured.update(title=title, message=message, kwargs=kwargs)
        return True

    monkeypatch.setattr(app_sedotan_kkp.messagebox, 'askyesno', askyesno)
    app = App()

    app.show_merge_sedotan()

    _, _, destination, options = app.selection
    assert destination == output
    digest = hashlib.sha256(b'old workbook').hexdigest()
    info = output.stat()
    assert options == {
        'overwrite': True,
        'expected_output_digest': digest,
        'expected_output_state': [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest],
    }
    assert captured['title'] == 'Ganti hasil sebelumnya?'
    assert output.name in captured['message']
    assert captured['kwargs']['default'] == 'no'


def test_dialog_time_same_bytes_swap_keeps_pinned_gui_fingerprint(tmp_path, monkeypatch):
    from spt_desktop import app_sedotan_kkp
    from spt_desktop.output import _fingerprint

    output = tmp_path / 'Sedotan SPT Gabungan.xlsx'
    output.write_bytes(b'old workbook')
    digest = hashlib.sha256(b'old workbook').hexdigest()

    class App(app_sedotan_kkp._SedotanMergeMixin):
        root = object()
        workspace = tmp_path / 'private'

        def _prepare_tool_scope(self):
            return True

        def _start_merge_sedotan(self, scope, template, output, **kwargs):
            self.selection = scope, template, output, kwargs

    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'askdirectory', lambda **_: str(tmp_path))
    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'asksaveasfilename', lambda **_: str(output))
    monkeypatch.setattr(app_sedotan_kkp.filedialog, 'askopenfilename',
                        lambda **_: pytest.fail('The bundled template should not need a file picker'))

    def askyesno(title, message, **kwargs):
        replacement = tmp_path / 'dialog-same-bytes-swap.xlsx'
        replacement.write_bytes(b'old workbook')
        os.replace(replacement, output)
        return True

    monkeypatch.setattr(app_sedotan_kkp.messagebox, 'askyesno', askyesno)
    app = App()

    app.show_merge_sedotan()

    _, _, destination, options = app.selection
    assert destination == output
    pinned = options['expected_output_state']
    current = list(_fingerprint(output))
    assert pinned[-1] == digest == current[-1]
    assert pinned[:2] != current[:2]
    assert options['expected_output_digest'] == digest


def test_bundled_merge_fills_wp_inputs_and_preserves_examiner_calculations(tmp_path):
    from spt_desktop import MergeSedotanStatus
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    template = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    output = tmp_path / 'result.xlsx'

    assert merge_sedotan(scope, template, output) == MergeSedotanStatus.WITHOUT_MPN

    with_output = load_workbook(output)
    try:
        assert with_output['Induk']['C4'].value == 'Synthetic Badan'
        assert with_output['Sumber']['B4'].value == 'PPh 21/26'
        assert with_output['Sumber']['B5'].value is None
        assert with_output['PPh 21']['D42'].value == 300
        assert with_output['PPh 21']['D16'].value == '=D42+(D15-D41)-(D17-D43)'
        assert with_output['PPh 21']['E16'].value.startswith('=IF(ISNUMBER(Sumber!C5),')
        assert with_output['PPh 21']['D4'].value == with_output['PPh 21']['D30'].value
        assert with_output['Badan']['D61'].value == 240
        assert with_output['Badan']['D17'].data_type == 'f'
        assert with_output['Akun']['D44'].value == 250
        assert with_output['Akun']['D6'].data_type == 'f'
        assert with_output['Kredit Pajak']['G5'].data_type == 'f'
        assert with_output['Kredit Pajak']['G5'].value == '=IF(ISNUMBER(F5),F5,"")'
        assert with_output['Kredit Pajak']['F5'].value is None
        assert with_output['Induk'].protection.sheet
        assert 'MPN' not in with_output.sheetnames
    finally:
        with_output.close()


def _merge_scope(tmp_path):
    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    return scope


def _sedotan_template():
    return Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'


def _consent_state(output, digest):
    info = output.stat()
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest]


def test_existing_output_is_refused_without_overwrite_consent(tmp_path):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')

    with pytest.raises(ValueError, match='new destination'):
        merge_sedotan(scope, _sedotan_template(), output)

    assert output.read_bytes() == b'old'


def test_overwrite_requires_consent_digest(tmp_path):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')

    with pytest.raises(ValueError, match='consent digest'):
        merge_sedotan(scope, _sedotan_template(), output, overwrite=True)

    assert output.read_bytes() == b'old'


@pytest.mark.parametrize('name', [
    'resume.xlsx', 'MPN_2025.xlsx', 'MPN_2024.xlsx',
    'SPT_21_Januari_2025_Normal.xlsx', 'sedotan_spt_mpn.xlsx',
])
def test_protected_source_names_cannot_be_replaced_even_with_consent(tmp_path, name):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    output = scope / name
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()

    with pytest.raises(ValueError, match='Protected source'):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest=digest)

    assert output.read_bytes() == b'old'


def test_overwrite_digest_mismatch_refuses_before_publication(tmp_path):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')

    with pytest.raises(ValueError, match='changed after overwrite consent'):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest='0' * 64,
                      expected_output_state=[1, 2, 3, 4, '0' * 64])

    assert output.read_bytes() == b'old'


def test_overwrite_consent_target_disappeared_refuses_new_publication(tmp_path):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    output = tmp_path / 'result.xlsx'

    with pytest.raises(ValueError, match='changed after overwrite consent'):
        merge_sedotan(scope, _sedotan_template(), output, overwrite=True,
                      expected_output_digest='0' * 64)

    assert not output.exists()


def test_consented_output_swap_after_admission_refuses_before_publication(tmp_path, monkeypatch):
    from spt_desktop.sedotan_kkp import merge_sedotan, read_sources

    scope = _merge_scope(tmp_path)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()
    consent_state = _consent_state(output, digest)
    real_read_sources = read_sources

    def swap_after_admission(*args, **kwargs):
        sources = real_read_sources(*args, **kwargs)
        replacement = tmp_path / 'same-bytes-swap.xlsx'
        replacement.write_bytes(b'old')
        os.replace(replacement, output)
        return sources

    monkeypatch.setattr('spt_desktop.sedotan_kkp.read_sources', swap_after_admission)

    with pytest.raises(ValueError, match='changed after overwrite consent'):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest=digest,
                      expected_output_state=consent_state)

    assert output.read_bytes() == b'old'
    assert not list(tmp_path.glob('.spt-merge-*/previous.xlsx'))


def test_consented_output_disappears_after_admission_refuses_publication(tmp_path, monkeypatch):
    from spt_desktop.sedotan_kkp import merge_sedotan, read_sources

    scope = _merge_scope(tmp_path)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()
    consent_state = _consent_state(output, digest)
    real_read_sources = read_sources

    def remove_after_admission(*args, **kwargs):
        sources = real_read_sources(*args, **kwargs)
        output.unlink()
        return sources

    monkeypatch.setattr('spt_desktop.sedotan_kkp.read_sources', remove_after_admission)

    with pytest.raises(ValueError, match='changed after overwrite consent'):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest=digest,
                      expected_output_state=consent_state)

    assert not output.exists()
    assert not list(tmp_path.glob('.spt-merge-*/previous.xlsx'))


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='Sedotan verified replacement deletion requires native Windows custody')
def test_authorized_overwrite_replaces_output_and_removes_rollback_backup(tmp_path):
    from spt_desktop import MergeSedotanStatus
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()
    consent_state = _consent_state(output, digest)

    status = merge_sedotan(scope, _sedotan_template(), output,
                           overwrite=True, expected_output_digest=digest,
                           expected_output_state=consent_state)

    assert status == MergeSedotanStatus.WITHOUT_MPN
    workbook = load_workbook(output, read_only=True)
    try:
        assert workbook['Sumber']['B4'].value == 'PPh 21/26'
    finally:
        workbook.close()
    assert output.read_bytes() != b'old'
    assert not list(tmp_path.glob('.spt-merge-*'))


def test_failed_second_move_retains_unknown_output_and_backup(tmp_path, monkeypatch):
    from spt_desktop.sedotan_kkp import merge_sedotan, move_no_replace

    scope = _merge_scope(tmp_path)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()
    consent_state = _consent_state(output, digest)
    real_move = move_no_replace
    calls = []
    published = []

    def move(src, dst):
        calls.append((Path(src), Path(dst)))
        if len(calls) == 1:
            return real_move(src, dst)
        published.append(Path(src).read_bytes())
        output.write_bytes(published[0])
        return real_move(src, dst)

    monkeypatch.setattr('spt_desktop.sedotan_kkp.move_no_replace', move)

    with pytest.raises(OSError):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest=digest,
                      expected_output_state=consent_state)

    assert published and output.read_bytes() == published[0]
    backups = list(tmp_path.glob('.spt-merge-*/previous.xlsx'))
    assert len(backups) == 1 and backups[0].read_bytes() == b'old'
    assert list(tmp_path.glob('.spt-merge-*/replace-journal.json'))


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='Native committed deletion and post-close custody boundary')
def test_post_commit_lock_failure_keeps_installed_output(tmp_path, monkeypatch):
    from spt_desktop.output_windows import locked_file as real_locked_file
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()
    consent_state = _consent_state(output, digest)

    @contextmanager
    def failing_committed_locked_file(path):
        if Path(path) != output:
            with real_locked_file(path) as stream:
                yield stream
            return
        with real_locked_file(path) as stream:
            yield stream
            raise OSError('Synthetic post-commit lock close failure')

    monkeypatch.setattr('spt_desktop.sedotan_kkp.locked_file', failing_committed_locked_file)

    with pytest.raises(OSError, match='post-commit lock close'):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest=digest,
                      expected_output_state=consent_state)

    assert output.exists()
    assert output.read_bytes() != b'old'
    assert not list(tmp_path.glob('.spt-merge-*/previous.xlsx'))
    assert not list(tmp_path.glob('.spt-merge-*/replace-journal.json'))


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='Native rollback deletion and TOCTOU custody boundary')
@pytest.mark.parametrize('mutation', ['remove', 'change'])
def test_rollback_backup_custody_race_retains_installed_replacement(
        tmp_path, monkeypatch, mutation):
    from spt_desktop import sedotan_kkp
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()
    consent_state = _consent_state(output, digest)

    real_verify = sedotan_kkp._verify_staged
    verify_calls = []
    installed_bytes = []

    def fail_after_installed_verify(stream, workbook):
        real_verify(stream, workbook)
        verify_calls.append(True)
        if len(verify_calls) == 2:
            installed_bytes.append(output.read_bytes())
            raise ValueError('Synthetic installed verification failure')

    monkeypatch.setattr(sedotan_kkp, '_verify_staged', fail_after_installed_verify)

    real_assert = sedotan_kkp._assert_backup_custody

    def mutate_backup_after_precheck(backup, old_state):
        real_assert(backup, old_state)
        backup_path = Path(backup)
        if mutation == 'remove':
            backup_path.unlink()
        else:
            backup_path.write_bytes(b'changed backup')

    monkeypatch.setattr(sedotan_kkp, '_assert_backup_custody', mutate_backup_after_precheck)

    with pytest.raises(ValueError, match='Verified Sedotan backup is unavailable'):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest=digest,
                      expected_output_state=consent_state)

    assert installed_bytes and installed_bytes[0] != b'old'
    replacement = installed_bytes[0]
    recoverable = []
    if output.exists() and output.read_bytes() == replacement:
        recoverable.append(output)
    for slot in tmp_path.glob('.spt-merge-*/result.xlsx'):
        if slot.read_bytes() == replacement:
            recoverable.append(slot)
    assert recoverable, 'installed replacement was deleted after backup custody race'
    assert list(tmp_path.glob('.spt-merge-*/replace-journal.json'))


@pytest.mark.skipif(sys.platform != 'win32', reason='Requires native Windows file sharing')
@pytest.mark.parametrize('phase', ['rollback', 'displaced', 'restored', 'prepared'])
@pytest.mark.parametrize('mutation', ['remove', 'change'])
def test_restored_output_is_held_through_replacement_cleanup(tmp_path, monkeypatch, phase, mutation):
    from spt_desktop import sedotan_kkp
    from spt_desktop.output import _directories, _fingerprint

    output = tmp_path / 'result.xlsx'
    staging = tmp_path / '.spt-merge-recovery'
    staging.mkdir()
    backup, staged = staging / 'previous.xlsx', staging / 'result.xlsx'
    journal = staging / 'replace-journal.json'
    old_file = backup if phase in ('rollback', 'displaced') else output
    new_file = output if phase == 'rollback' else staged
    old_file.write_bytes(b'old')
    new_file.write_bytes(b'new')
    old_state, new_state = _fingerprint(old_file), _fingerprint(new_file)
    sedotan_kkp._write_replace_journal(journal, {
        'schema': 1, 'npwp': '0000000000000001', 'year': 2025, 'output': str(output),
        'backup': str(backup), 'staged': str(staged),
        'old_digest': old_state[-1], 'new_digest': new_state[-1],
        'old_state': old_state, 'new_state': new_state,
        'state': 'installed' if phase in ('rollback', 'restored') else phase,
    })

    delete_owned = sedotan_kkp._delete_owned
    cleaned = []

    def delete_with_concurrent_writer(path, expected):
        # Cleanup starts after the old workbook passes identity verification.
        with pytest.raises(PermissionError):
            if mutation == 'remove':
                output.unlink()
            else:
                output.write_bytes(b'changed')
        delete_owned(path, expected)
        cleaned.append(path)

    monkeypatch.setattr(sedotan_kkp, '_delete_owned', delete_with_concurrent_writer)
    with sedotan_kkp._transaction_fence(tmp_path) as (held, directories):
        if phase == 'rollback':
            held.include(_directories(staging))
            sedotan_kkp._rollback_failed_install(output, backup, staged, journal, old_state, new_state)
        elif phase == 'prepared':
            sedotan_kkp._recover_replacements(tmp_path, output, '0000000000000001', 2025, held, directories)
        else:
            with pytest.raises(InterruptedError, match='rolled back'):
                sedotan_kkp._recover_replacements(tmp_path, output, '0000000000000001', 2025, held, directories)

    assert cleaned == [staged, journal]
    assert _fingerprint(output) == old_state
    assert not staged.exists() and not journal.exists()


@pytest.mark.skipif(sys.platform != 'win32', reason='Requires native Windows file sharing')
def test_rollback_retains_replacement_if_restored_output_changes_before_lock(tmp_path, monkeypatch):
    from spt_desktop import sedotan_kkp
    from spt_desktop.output import _directories, _fingerprint

    output = tmp_path / 'result.xlsx'
    staging = tmp_path / '.spt-merge-recovery'
    staging.mkdir()
    backup, staged = staging / 'previous.xlsx', staging / 'result.xlsx'
    journal = staging / 'replace-journal.json'
    backup.write_bytes(b'old')
    output.write_bytes(b'new')
    journal.write_bytes(b'journal')
    old_state, new_state = _fingerprint(backup), _fingerprint(output)
    move_no_replace = sedotan_kkp.move_no_replace

    def replace_after_restore(source, destination):
        move_no_replace(source, destination)
        if source == backup:
            output.write_bytes(b'other writer')

    monkeypatch.setattr(sedotan_kkp, 'move_no_replace', replace_after_restore)
    with sedotan_kkp._transaction_fence(tmp_path) as (held, _):
        held.include(_directories(staging))
        with pytest.raises(ValueError, match='differs from its backup'):
            sedotan_kkp._rollback_failed_install(output, backup, staged, journal, old_state, new_state)

    assert output.read_bytes() == b'other writer'
    assert _fingerprint(staged) == new_state
    assert journal.read_bytes() == b'journal'


def test_partial_first_move_retains_duplicate_and_journal(tmp_path, monkeypatch):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = _merge_scope(tmp_path)
    _write_masa21(scope, 'Normal', 300, details=1)
    _write_badan(scope, account_rows=[('4021', 'Synthetic', 250)])
    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'old')
    digest = hashlib.sha256(b'old').hexdigest()
    consent_state = _consent_state(output, digest)

    def partial_portable_move(src, dst):
        os.link(src, dst)
        raise OSError('Synthetic source unlink failure after backup link')

    monkeypatch.setattr('spt_desktop.sedotan_kkp.move_no_replace', partial_portable_move)

    with pytest.raises(OSError, match='source unlink failure'):
        merge_sedotan(scope, _sedotan_template(), output,
                      overwrite=True, expected_output_digest=digest,
                      expected_output_state=consent_state)

    assert output.read_bytes() == b'old'
    backups = list(tmp_path.glob('.spt-merge-*/previous.xlsx'))
    journals = list(tmp_path.glob('.spt-merge-*/replace-journal.json'))
    assert len(backups) == 1 and backups[0].read_bytes() == b'old'
    assert len(journals) == 1

    from spt_desktop.sedotan_kkp import _recover_replacements, _transaction_fence

    with _transaction_fence(tmp_path) as (held, directories):
        with pytest.raises(ValueError, match='conflict|retained'):
            _recover_replacements(tmp_path, output, '0000000000000001', 2025,
                                  held, directories)

    assert output.read_bytes() == b'old'
    assert backups[0].read_bytes() == b'old'
    assert journals[0].exists()


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='Sedotan verified journal deletion requires native Windows custody')
def test_journal_recovery_restores_displaced_backup(tmp_path):
    from spt_desktop.output import _fingerprint
    from spt_desktop.sedotan_kkp import _recover_replacements, _transaction_fence

    output = tmp_path / 'result.xlsx'
    staging = tmp_path / '.spt-merge-recovery'
    staging.mkdir()
    backup = staging / 'previous.xlsx'
    backup.write_bytes(b'old')
    old_state = list(_fingerprint(backup))
    journal = staging / 'replace-journal.json'
    journal.write_text(json.dumps({
        'schema': 1,
        'npwp': '0000000000000001',
        'year': 2025,
        'output': str(output),
        'backup': str(backup),
        'staged': str(staging / 'result.xlsx'),
        'old_digest': hashlib.sha256(b'old').hexdigest(),
        'new_digest': '1' * 64,
        'old_state': old_state,
        'new_state': [1, 2, 3, 4, '1' * 64],
        'state': 'displaced',
    }), encoding='utf-8')

    with _transaction_fence(tmp_path) as (held, directories):
        with pytest.raises(InterruptedError):
            _recover_replacements(tmp_path, output, '0000000000000001', 2025,
                                  held, directories)

    assert output.read_bytes() == b'old'
    assert not staging.exists()


@pytest.mark.skipif(sys.platform != 'win32',
                    reason='Sedotan verified journal deletion requires native Windows custody')
def test_journal_recovery_committed_without_backup_cleans_journal(tmp_path):
    from spt_desktop.output import _fingerprint
    from spt_desktop.sedotan_kkp import _recover_replacements, _transaction_fence

    output = tmp_path / 'result.xlsx'
    output.write_bytes(b'new')
    new_state = list(_fingerprint(output))
    staging = tmp_path / '.spt-merge-committed'
    staging.mkdir()
    journal = staging / 'replace-journal.json'
    journal.write_text(json.dumps({
        'schema': 1,
        'npwp': '0000000000000001',
        'year': 2025,
        'output': str(output),
        'backup': str(staging / 'previous.xlsx'),
        'staged': str(staging / 'result.xlsx'),
        'old_digest': '0' * 64,
        'new_digest': hashlib.sha256(b'new').hexdigest(),
        'old_state': [1, 2, 3, 4, '0' * 64],
        'new_state': new_state,
        'state': 'committed',
    }), encoding='utf-8')

    with _transaction_fence(tmp_path) as (held, directories):
        _recover_replacements(tmp_path, output, '0000000000000001', 2025,
                              held, directories)

    assert output.read_bytes() == b'new'
    assert not staging.exists()


def test_recovery_rejects_journal_backup_outside_private_staging(tmp_path):
    from spt_desktop.sedotan_kkp import _recover_replacements, _transaction_fence

    output = tmp_path / 'result.xlsx'
    outside = tmp_path / 'outside.xlsx'
    outside.write_bytes(b'outside')
    digest = hashlib.sha256(b'outside').hexdigest()
    staging = tmp_path / '.spt-merge-crafted'
    staging.mkdir()
    journal = staging / 'replace-journal.json'
    journal.write_text(json.dumps({
        'schema': 1,
        'npwp': '0000000000000001',
        'year': 2025,
        'output': str(output),
        'backup': str(outside),
        'staged': str(staging / 'result.xlsx'),
        'old_digest': digest,
        'new_digest': '1' * 64,
        'old_state': [1, 2, 3, 4, digest],
        'new_state': [1, 2, 3, 4, '1' * 64],
        'state': 'displaced',
    }), encoding='utf-8')

    with _transaction_fence(tmp_path) as (held, directories):
        with pytest.raises(ValueError, match='private staging'):
            _recover_replacements(tmp_path, output, '0000000000000001', 2025,
                                  held, directories)

    assert outside.read_bytes() == b'outside'
    assert journal.exists() and staging.exists()


@pytest.mark.parametrize(('december_present', 'december_balance'), [
    (False, None), (True, None), (True, 0), (True, 75),
], ids=('january-only', 'december-without-balance', 'december-zero', 'december-nonzero'))
def test_bundled_ppn_year_end_requires_december_balance(tmp_path, december_present, december_balance):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    _write_ppn(scope, 'Januari', 100)
    if december_present:
        _write_ppn(scope, 'Desember', december_balance)
    template = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    output = tmp_path / 'result.xlsx'

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output, read_only=True)
    try:
        ppn, induk = workbook['PPN'], workbook['Induk']
        assert workbook['Sumber']['B39'].value == ('PPN' if december_present else None)
        assert (ppn['D77'].value, ppn['O77'].value) == (100, december_balance)
        assert ppn['P62'].value == '=SUM(D62:O62)'
        assert ppn['P77'].value == '=IF(ISNUMBER(O77),O77,"")'
        assert ppn['P21'].value == '=IF(ISNUMBER(O77),O21,"")'
        assert induk['E40'].value == '=IF(ISNUMBER(PPN!P77),PPN!P77,"")'
        assert induk['F40'].value == '=IF(ISNUMBER(PPN!P21),PPN!P21,"")'
        assert induk['G40'].value == '=IF(COUNT(E40:F40)=2,F40-E40,"")'
    finally:
        workbook.close()


@pytest.mark.parametrize('account_inputs', ['absent', 'missing-total', 'missing-leaf', 'zero'])
def test_bundled_badan_examiner_requires_numeric_account_basis(tmp_path, account_inputs):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    leaves = (
        '4021', '4013', '5020', '4199', '5311', '5312', '5313', '5314', '5315', '5316',
        '5317', '5318', '5319', '5320', '5321', '5399', '4501', '4503', '4511', '4599',
        '5405', '5409', '5421', '5499',
    )
    rows = [(code, 'Synthetic', 0, 0, 0, 0, 0, 0, None, 0) for code in leaves
            if code != '5020' or account_inputs != 'missing-leaf']
    final_income = None if account_inputs == 'missing-total' else 0
    rows.append(('4800', 'Synthetic', 0, 0, final_income, 0, 0, 0, None, 0))
    _write_badan(scope, account_rows=None if account_inputs == 'absent' else rows, fiscal_amount=0)
    template = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    output = tmp_path / 'result.xlsx'

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output, read_only=True)
    try:
        akun, badan, induk = (workbook[name] for name in ('Akun', 'Badan', 'Induk'))
        assert workbook['Sumber']['B40'].value == 'Badan'
        assert (badan['D61'].value, badan['D62'].value, badan['D63'].value) == (0, 0, 0)
        assert akun['D44'].value == (None if account_inputs == 'absent' else 0)
        assert akun['F77'].value == (None if account_inputs in ('absent', 'missing-total') else 0)
        assert akun['D46'].value == (None if account_inputs in ('absent', 'missing-leaf') else 0)
        assert akun['D6'].value == '=IF(ISNUMBER(D44),D44,"")'
        assert akun['D9'].value == '=IF(COUNT(D6:D8)=3,SUM(D6:D7)-D8,"")'
        assert akun['D39'].value == '=IF(COUNT(D25,D38)=2,SUM(D25,D38),"")'
        # The detail fallback still requires the account's commercial basis;
        # absent L1-D therefore leaves the detail total and leaf unavailable.
        assert akun['D148'].value == (
            '=IF(ISNUMBER(H53),H53,IF(AND(ISBLANK(H53),ISNUMBER(D53)),0,""))')
        assert akun['H148'].value == '=IF(COUNT(D148,F148)=2,SUM(D148,F148),"")'
        assert akun['H15'].value == '=IF(ISNUMBER(H148),H148,"")'
        assert badan['D17'].value == (
            '=IF(AND(COUNT(D12:D16)=5,COUNT(Akun!D77:F77,Akun!H77:I77)=5),D12-D13-D14+D15-D16,"")')
        assert badan['D18'].value == '=IF(COUNT(D17,D61:D62)=3,D17+(D62-D61),"")'
        assert badan['D98'].value.startswith('=IF(ISNUMBER(D18),')
        assert induk['E11'].value == '=IF(ISNUMBER(Badan!D61),Badan!D61,"")'
        assert induk['F11'].value == '=IF(ISNUMBER(Badan!D17),Badan!D17,"")'
        assert induk['F12'].value == '=IF(ISNUMBER(Badan!D19),Badan!D19,"")'
        assert induk['G11'].value == '=IF(COUNT(E11:F11)=2,F11-E11,"")'
        assert induk['G12'].value.startswith('=IF(COUNT(E12:F12)=2,')
    finally:
        workbook.close()


@pytest.mark.parametrize('missing_column', [None, 'E', 'F', 'H', 'I'], ids=[
    'reported-zero', 'no-non-taxable-income', 'no-final-income', 'no-positive-adjustment', 'no-negative-adjustment',
])
def test_bundled_badan_does_not_infer_zero_fiscal_amount_from_commercial_amount(tmp_path, missing_column):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    # 5314 uses a separate examiner adjustment schedule. Every other leaf is present.
    expense = [0, 0, 0, 0, 0, 0, None, 0]
    if missing_column:
        expense['DEFGHIJK'.index(missing_column)] = None
    other_leaves = (
        '4013', '5020', '4199', '5311', '5312', '5313', '5315', '5316', '5317', '5318',
        '5319', '5320', '5321', '5399', '4501', '4503', '4511', '4599', '5405', '5409', '5421', '5499',
    )
    rows = [(code, 'Synthetic', 0, 0, 0, 0, 0, 0, None, 0) for code in other_leaves]
    rows.extend((
        ('4021', 'Synthetic', 10_000, 0, 0, 10_000, 1_000, 0, None, 11_000),
        ('4800', 'Synthetic', 10_000, 0, 0, 10_000, 1_000, 0, None, 11_000),
        ('5314', 'Synthetic', *expense),
    ))
    _write_badan(scope, account_rows=rows, fiscal_amount=10_000, tax_amount=2_200)
    template = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    output = tmp_path / 'result.xlsx'

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output, read_only=True)
    try:
        akun, badan, induk = (workbook[name] for name in ('Akun', 'Badan', 'Induk'))
        assert (badan['D61'].value, badan['D62'].value, badan['D63'].value) == (10_000, 10_000, 2_200)
        assert akun['D53'].value == 0 and akun['H77'].value == 1_000
        for column in ('E', 'F'):
            assert akun[f'{column}53'].value == (None if column == missing_column else 0)
            assert akun[f'{column}15'].value == (
                f'=IF(ISNUMBER({column}53),{column}53,'
                f'IF(AND(ISBLANK({column}53),ISNUMBER(D53)),0,""))')
        for column in ('H', 'I'):
            assert akun[f'{column}53'].value == (None if column == missing_column else 0)
            assert akun[f'{column}15'].value == f'=IF(ISNUMBER({column}148),{column}148,"")'
        for column in 'EFGHI':
            assert akun[f'{column}24'].value == f'=IF(COUNT({column}12:{column}23)=12,SUM({column}12:{column}23),"")'
            assert akun[f'{column}39'].value == f'=IF(COUNT({column}25,{column}38)=2,SUM({column}25,{column}38),"")'
        assert akun['D148'].value == (
            '=IF(ISNUMBER(H53),H53,IF(AND(ISBLANK(H53),ISNUMBER(D53)),0,""))')
        assert akun['E148'].value == (
            '=IF(ISNUMBER(I53),I53,IF(AND(ISBLANK(I53),ISNUMBER(D53)),0,""))')
        assert akun['H148'].value == '=IF(COUNT(D148,F148)=2,SUM(D148,F148),"")'
        assert akun['I148'].value == '=IF(COUNT(E148,G148)=2,SUM(E148,G148),"")'
        assert akun['G15'].value == '=IF(COUNT(D15:F15)=3,D15-SUM(E15:F15),"")'
        assert akun['K15'].value == '=IF(COUNT(G15:I15)=3,G15-H15+I15,"")'
        assert badan['D17'].value.startswith('=IF(AND(COUNT(D12:D16)=5,')
        assert induk['G12'].value.startswith('=IF(COUNT(E12:F12)=2,')
    finally:
        workbook.close()


def _full_blank_split_account_rows():
    # All 31 coded WP Akun rows, in template order. Only revenue is nonzero;
    # optional split/adjustment cells are blank except explicit reported-zero
    # rows and the final 4800 totals required by the Badan guard. Synthetic.
    codes = (
        '4021', '4013', '5020', '4300', '4199',
        '5311', '5312', '5313', '5314', '5315', '5316', '5317', '5318',
        '5319', '5320', '5321', '5399', '5400', '4500',
        '4501', '4503', '4511', '4599', '4600',
        '5405', '5409', '5421', '5499', '5500', '4700', '4800',
    )
    commercial = {'4021': 1000, '4300': 1000, '4500': 1000, '4800': 1000}
    reported_zero = {'4013', '4800'}
    rows = []
    for code in codes:
        amount = commercial.get(code, 0)
        if code in reported_zero:
            rows.append((code, 'Synthetic', amount, 0, 0, amount, 0, 0, None, amount))
        else:
            rows.append((code, 'Synthetic', amount, None, None, amount, None, None, None, amount))
    return rows


def test_bundled_badan_blank_optional_splits_reconcile_full_leaf_chain(tmp_path):
    # Coretax L1-D exports leave non-applicable Nonobjek/Final and some
    # adjustment cells blank while the Nonfinal/Fiskal totals are numeric.
    # Those blanks are arithmetic zero on a reported account; treating them as
    # missing evidence collapses the examiner Akun/Badan/Induk chain. The full
    # leaf set is required so the COUNT subtotal guards have every account.
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    _write_badan(scope, account_rows=_full_blank_split_account_rows(),
                 fiscal_amount=1000, tax_amount=0)
    template = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    output = tmp_path / 'result.xlsx'

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output, read_only=True)
    try:
        akun, badan, induk = workbook['Akun'], workbook['Badan'], workbook['Induk']
        subtotal_rows = {9, 24, 25, 31, 37, 38, 39}
        label_rows = {11, 26, 32}
        detail_rows = {15: 148, 21: 149, 22: 150}
        leaf_rows = [row for row in range(6, 40)
                     if row not in subtotal_rows and row not in label_rows]
        assert len(leaf_rows) == 24

        # WP projection keeps literal blank split cells.
        assert akun['D44'].value == 1000
        assert akun['E44'].value is None and akun['F44'].value is None
        assert akun['H44'].value is None and akun['I44'].value is None
        # A reported numeric zero stays a literal zero rather than becoming blank.
        assert (akun['D45'].value, akun['E45'].value, akun['F45'].value,
                akun['H45'].value, akun['I45'].value) == (0, 0, 0, 0, 0)
        assert (akun['D77'].value, akun['E77'].value, akun['F77'].value,
                akun['H77'].value, akun['I77'].value) == (1000, 0, 0, 0, 0)

        for row in leaf_rows:
            wp = row + 38
            assert akun[f'D{row}'].value == f'=IF(ISNUMBER(D{wp}),D{wp},"")'
            for column in 'EF':
                assert akun[f'{column}{row}'].value == (
                    f'=IF(ISNUMBER({column}{wp}),{column}{wp},'
                    f'IF(AND(ISBLANK({column}{wp}),ISNUMBER(D{wp})),0,""))')
            if row in detail_rows:
                detail = detail_rows[row]
                assert akun[f'H{row}'].value == f'=IF(ISNUMBER(H{detail}),H{detail},"")'
                assert akun[f'I{row}'].value == f'=IF(ISNUMBER(I{detail}),I{detail},"")'
            else:
                for column in 'HI':
                    assert akun[f'{column}{row}'].value == (
                        f'=IF(ISNUMBER({column}{wp}),{column}{wp},'
                        f'IF(AND(ISBLANK({column}{wp}),ISNUMBER(D{wp})),0,""))')
            assert akun[f'G{row}'].value == (
                f'=IF(COUNT(D{row}:F{row})=3,D{row}-SUM(E{row}:F{row}),"")')
            assert akun[f'K{row}'].value.startswith(f'=IF(COUNT(G{row}:I{row})=3,')

        for row, detail in detail_rows.items():
            wp = row + 38
            assert akun[f'D{detail}'].value == (
                f'=IF(ISNUMBER(H{wp}),H{wp},'
                f'IF(AND(ISBLANK(H{wp}),ISNUMBER(D{wp})),0,""))')
            assert akun[f'E{detail}'].value == (
                f'=IF(ISNUMBER(I{wp}),I{wp},'
                f'IF(AND(ISBLANK(I{wp}),ISNUMBER(D{wp})),0,""))')
            assert akun[f'H{detail}'].value == (
                f'=IF(COUNT(D{detail},F{detail})=2,SUM(D{detail},F{detail}),"")')
            assert akun[f'I{detail}'].value == (
                f'=IF(COUNT(E{detail},G{detail})=2,SUM(E{detail},G{detail}),"")')

        # Aset and Jamuan corrections feed both positive and negative detail
        # columns; the default-off switches and allocation formulas stay intact.
        assert akun['G142'].value == 0 and akun['G143'].value == 0
        assert akun['H142'].value == '=IF(G142=1,MAX(0,F142),0)'
        assert akun['I142'].value == '=IF(G142=1,MAX(0,-F142),0)'
        assert akun['H143'].value == '=IF(G143=1,MAX(0,F143),0)'
        assert akun['I143'].value == '=IF(G143=1,MAX(0,-F143),0)'
        assert akun['F148'].value == (
            '=IF($C$142&""=B148&"",$H$142,0)+IF($C$143&""=B148&"",$H$143,0)')
        assert akun['G148'].value == (
            '=IF($C$142&""=B148&"",$I$142,0)+IF($C$143&""=B148&"",$I$143,0)')
        assert akun['F149'].value == (
            '=IF($C$142&""=B149&"",$H$142,0)+IF($C$143&""=B149&"",$H$143,0)')
        assert akun['G149'].value == (
            '=IF($C$142&""=B149&"",$I$142,0)+IF($C$143&""=B149&"",$I$143,0)')

        # Downstream subtotal and Badan/Induk guards stay in place; Excel
        # evaluates them to the WP values once the leaf blanks are zero.
        assert akun['E39'].value == '=IF(COUNT(E25,E38)=2,SUM(E25,E38),"")'
        assert badan['D13'].value == '=IF(ISNUMBER(Akun!E39),Akun!E39,"")'
        assert badan['D14'].value == '=IF(ISNUMBER(Akun!F39),Akun!F39,"")'
        assert badan['D17'].value.startswith('=IF(AND(COUNT(D12:D16)=5,')
        assert induk['F11'].value == '=IF(ISNUMBER(Badan!D17),Badan!D17,"")'
        assert induk['F14'].value == '=IF(ISNUMBER(Badan!D24),Badan!D24,"")'
    finally:
        workbook.close()


def test_bundled_badan_invalid_optional_amount_is_not_zeroed(tmp_path):
    from spt_desktop.sedotan_kkp import merge_sedotan

    rows = _full_blank_split_account_rows()
    mutated = set()
    for index, row in enumerate(rows):
        if row[0] == '5020':
            # Tuple field 3 is L1-D Nonobjek, projected to Akun!E46.
            rows[index] = row[:3] + ('INVALID',) + row[4:]
            mutated.add(row[0])
        elif row[0] == '5314':
            # Tuple field 6 is Koreksi+, projected to Akun!H53/detail D148.
            rows[index] = row[:6] + ('INVALID',) + row[7:]
            mutated.add(row[0])
    assert mutated == {'5020', '5314'}

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    _write_badan(scope, account_rows=rows, fiscal_amount=1000, tax_amount=0)
    template = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    output = tmp_path / 'result.xlsx'

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output, read_only=True)
    try:
        akun = workbook['Akun']
        assert akun['E46'].value == 'INVALID'
        assert akun['E8'].value == (
            '=IF(ISNUMBER(E46),E46,'
            'IF(AND(ISBLANK(E46),ISNUMBER(D46)),0,""))')
        assert akun['G8'].value == '=IF(COUNT(D8:F8)=3,D8-SUM(E8:F8),"")'
        assert akun['H53'].value == 'INVALID'
        assert akun['D148'].value == (
            '=IF(ISNUMBER(H53),H53,'
            'IF(AND(ISBLANK(H53),ISNUMBER(D53)),0,""))')
        assert akun['H148'].value == '=IF(COUNT(D148,F148)=2,SUM(D148,F148),"")'
        assert akun['H15'].value == '=IF(ISNUMBER(H148),H148,"")'
    finally:
        workbook.close()


@pytest.mark.parametrize('cell_kind', ['formula', 'error'])
def test_bundled_badan_rejects_formula_or_error_l1d_amount(tmp_path, cell_kind):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    _write_badan(scope, account_rows=_full_blank_split_account_rows(),
                 fiscal_amount=1000, tax_amount=0)
    source = scope / 'SPT_Badan_Januari - Desember 2025_Normal.xlsx'
    workbook = load_workbook(source)
    try:
        sheet = workbook['L1-D']
        for row in range(2, sheet.max_row + 1):
            if sheet[f'A{row}'].value == '5020':
                if cell_kind == 'formula':
                    sheet[f'D{row}'] = '=1/0'
                else:
                    sheet[f'D{row}'] = '#DIV/0!'
                    sheet[f'D{row}'].data_type = 'e'
                break
        else:
            raise AssertionError('5020 source row missing')
        workbook.save(source)
    finally:
        workbook.close()

    template = Path(__file__).resolve().parents[1] / 'resources/sedotan_spt.xlsx'
    output = tmp_path / 'result.xlsx'
    with pytest.raises(ValueError, match='literal values'):
        merge_sedotan(scope, template, output)
    assert not output.exists()


def test_merge_table_replaces_sample_rows_without_changing_format_or_formulas():
    from spt_desktop.sedotan_kkp_projection import write_table

    sheet = Workbook().active
    sheet.append(('Nomor', 'Nilai'))
    sheet.append(('sample', 100))
    sheet.append(('sample', 200))
    sheet['A2'].font = Font(bold=True)
    sheet['B2'].number_format = '#,##0'
    sheet['B4'] = '=SUM(B2:B3)'
    sheet.add_table(Table(displayName='DataSintetis', ref='A1:B3'))

    write_table(sheet, ('Nomor', 'Nilai'), [('00123', 0)])

    assert sheet['A2'].value == '00123'
    assert sheet['A2'].data_type == 's'
    assert sheet['B2'].value == 0
    assert sheet['A3'].value is None and sheet['B3'].value is None
    assert sheet['A2'].font.bold
    assert sheet['B2'].number_format == '#,##0'
    assert sheet['B4'].value == '=SUM(B2:B3)'
    assert sheet.tables['DataSintetis'].ref == 'A1:B3'


def test_merge_table_refuses_overflow_without_clearing_first():
    from spt_desktop.sedotan_kkp_projection import write_table

    sheet = Workbook().active
    sheet.append(('Nomor', 'Nilai'))
    sheet.append(('keep', 100))
    sheet.add_table(Table(displayName='DataSintetis', ref='A1:B2'))

    with pytest.raises(ValueError):
        write_table(sheet, ('Nomor', 'Nilai'), [('first', 1), ('second', 2)])

    assert sheet['A2'].value == 'keep'


@pytest.mark.parametrize('rank', [(0, ''), (1, '2')])
def test_ppn_projection_writes_only_available_induk_values(rank):
    from datetime import date
    from types import SimpleNamespace

    from spt_desktop.sedotan_kkp_projection import _project_ppn

    source = Workbook()
    induk = source.active
    induk.title = 'INDUK'
    induk['B22'] = 'Jumlah seluruh penyerahan barang dan jasa (I.A + I.B)'
    induk['B43'] = 'PPN kurang atau (lebih) bayar (III.A - III.B - III.C - III.D)'
    induk['E22'] = 100
    induk['E44'] = 25
    induk['E45'] = 0
    induk['G17'] = 90
    target = Workbook().active
    target['D27'] = 123

    rows = list(_project_ppn(SimpleNamespace(workbook=source, rank=rank), target, date(2025, 1, 1), 4))

    assert rows == []
    assert target['D6'].value == 100
    assert target['D22'].value == (25 if rank[0] else None)
    assert target['D23'].value == (0 if rank[0] else None)
    assert target['D27'].value is None


def test_missing_or_corrupt_sedotan_is_not_loaded(tmp_path: Path):
    from spt_desktop.sedotan_kkp import read_sources

    month = tmp_path / 'SPT Masa 21'
    month.mkdir()
    (month / 'SPT_21_Januari 2025_Normal.xlsx').write_bytes(b'broken')
    assert read_sources(tmp_path, '0000000000000001', 2025) == {}


def _write_masa21(scope, model, amount, *, details=0):
    from coretax_exporter import workbook_proof

    run = fixture_run()
    run['records'] = [run['records'][2]]
    record = run['records'][0]
    record['meta']['Model SPT'] = model
    run['complete'] = True
    workbook = Workbook()
    workbook.active.title = 'Induk'
    workbook.active['B12'] = 'PPH PASAL 21 YANG DIPOTONG'
    workbook.active['B26'] = 'PAJAK PENGHASILAN PASAL 26 YANG DIPOTONG'
    workbook.active['D12'] = amount
    if details:
        record['sections'].append({'name': 'L-IA'})
        sheet = workbook.create_sheet('L-IA')
        sheet['D1'] = 'NOMOR BUKTI POTONG'
        for number in range(1, details + 1):
            sheet.append((number, '0000000000000002', 'Synthetic recipient', f'000{number}',
                          '05-01-2025', '21-100-01', 500, 0.05, 25))
    workbook.properties.identifier = json.dumps(workbook_proof(run))
    folder = scope / 'SPT Masa 21'
    folder.mkdir(exist_ok=True)
    path = folder / f'SPT_21_Januari 2025_{model}.xlsx'
    workbook.save(path)
    workbook.close()
    return path


def _write_ppn(scope, month, balance):
    from coretax_exporter import workbook_proof

    run = model_run('PPN', f'{month} 2025', models=('Normal',))
    run['records'][0]['sections'] = [{'name': 'INDUK'}]
    workbook = Workbook()
    induk = workbook.active
    induk.title = 'INDUK'
    induk['B22'] = 'Jumlah seluruh penyerahan barang dan jasa (I.A + I.B)'
    induk['B43'] = 'PPN kurang atau (lebih) bayar (III.A - III.B - III.C - III.D)'
    induk['E22'] = 100
    induk['E39'] = induk['E40'] = induk['E42'] = 0
    induk['E43'] = balance
    workbook.properties.identifier = json.dumps(workbook_proof(run))
    folder = scope / 'SPT Masa PPN'
    folder.mkdir(exist_ok=True)
    workbook.save(folder / f'SPT_PPN_{month} 2025_Normal.xlsx')
    workbook.close()


def _write_badan(scope, *, account_rows=(), loss_rows=(), fiscal_amount=None, tax_amount=None):
    from coretax_exporter import workbook_proof

    run = fixture_run()
    run['records'] = [run['records'][0]]
    run['records'][0]['sections'].append({'name': 'L7'})
    run['complete'] = True
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = 'Induk'
    sheet['A6'], sheet['B6'] = '1. NPWP', '0000000000000001'
    sheet['A7'], sheet['B7'] = '2. Nama', 'Synthetic Badan'
    sheet['A17'] = 'Penghasilan Neto Fiskal sebelum Fasilitas Pajak'
    sheet['B17'] = 240 if fiscal_amount is None else fiscal_amount
    sheet['B18'] = fiscal_amount
    sheet['B19'] = fiscal_amount if tax_amount is None else tax_amount
    sheet['A26'], sheet['B26'] = 'PPh yang Kurang/Lebih Bayar', -15
    if account_rows is not None:
        run['records'][0]['sections'].insert(1, {'name': 'L1-D'})
        accounts = workbook.create_sheet('L1-D')
        accounts.append(('KODE AKUN', 'NAMA AKUN', 'NILAI KOMERSIAL'))
        for row in account_rows:
            accounts.append(row)
    losses = workbook.create_sheet('L7')
    losses['A2'] = 'NO.'
    for number, (year, amount, used, remaining) in enumerate(loss_rows, 1):
        losses.append((number, str(year), amount, None, None, None, None, used, remaining))
    workbook.properties.identifier = json.dumps(workbook_proof(run))
    workbook.save(scope / 'SPT_Badan_Januari - Desember 2025_Normal.xlsx')
    workbook.close()


def test_newest_corrupt_spt_does_not_fall_back_to_normal(tmp_path):
    from spt_desktop.sedotan_kkp import read_sources

    _write_masa21(tmp_path, 'Normal', 600)
    key = ('PPh Pasal 21/26', 1)
    sources = read_sources(tmp_path, '0000000000000001', 2025)
    assert sources[key].workbook['Induk']['D12'].value == 600
    sources[key].workbook.close()
    (tmp_path / 'SPT Masa 21' / 'SPT_21_Januari 2025_Amendment 002.xlsx').write_bytes(b'corrupt')
    assert read_sources(tmp_path, '0000000000000001', 2025) == {}


def test_equally_ranked_amendments_leave_period_blank(tmp_path):
    from spt_desktop.sedotan_kkp import read_sources

    _write_masa21(tmp_path, 'Normal', 600)
    _write_masa21(tmp_path, 'Amendment 002', 200)
    _write_masa21(tmp_path, 'Pembetulan 2', 100)

    assert read_sources(tmp_path, '0000000000000001', 2025) == {}


@pytest.mark.parametrize('newer_on_disk', [False, True])
def test_resume_blocks_missing_or_conflicting_latest_return(tmp_path, newer_on_disk):
    from coretax_resume_layout import AUDIT_HEADERS, INDEX_HEADERS, LABELS
    from spt_desktop.sedotan_kkp import read_sources

    _write_masa21(tmp_path, 'Normal', 600)
    if newer_on_disk:
        _write_masa21(tmp_path, 'Amendment 002', 0)
    workbook = Workbook()
    summary = workbook.active
    summary.title = 'Ringkasan'
    summary.append(('Ringkasan',))
    for label, value in zip(LABELS, ('0000000000000001', 2025, 'Synthetic',
                                     'Masa/Tahun Pajak', 'COMPLETE', 1, 1, ''), strict=True):
        summary.append((label, value))
    index = workbook.create_sheet('Daftar SPT')
    for column, label in enumerate(INDEX_HEADERS, 1):
        index.cell(4, column, label)
    index.append((1, 'PPh Pasal 21/26', None, 'Januari 2025', 'Amendment 002',
                  None, 'Different receipt number', None, 'OK', 1))
    audit = workbook.create_sheet('Audit')
    for column, label in enumerate(AUDIT_HEADERS, 1):
        audit.cell(3, column, label)
    workbook.save(tmp_path / 'resume.xlsx')
    workbook.close()

    assert read_sources(tmp_path, '0000000000000001', 2025) == {}


def _template(path):
    from spt_desktop import sedotan_kkp_badan as badan
    from spt_desktop import sedotan_kkp_projection as projection
    from openpyxl.utils.cell import get_column_letter

    headers = {
        'Kredit': badan._CREDIT, 'Aset': badan._ASSETS, 'Afiliasi': badan._AFFILIATES,
        'Jamuan': badan._ENTERTAINMENT, 'BP 21': projection.BP21_HEADERS,
        'Faktur': projection.INVOICE_HEADERS, 'Sumber': projection.SOURCE_HEADERS,
    }
    for name in ('BP 23', 'BP 4(2)', 'BP 26'):
        headers[name] = projection.UNIFICATION_HEADERS
    workbook = Workbook()
    workbook.remove(workbook.active)
    for number, name in enumerate(projection.SHEETS, 1):
        sheet = workbook.create_sheet(name)
        if name in headers:
            for col, caption in enumerate(headers[name], 2):
                sheet.cell(3, col, caption)
                sheet.cell(4, col, 'sample')
            end = get_column_letter(len(headers[name]) + 1)
            sheet.add_table(Table(displayName=f'Data{number}', ref=f'B3:{end}{40 if name == "Sumber" else 4}'))
    workbook['Induk']['B4'] = 'Nama'
    workbook['Induk']['D4'] = 'NPWP'
    workbook['Induk']['C4'] = 'Sample Name'
    workbook['Induk']['E9'] = '=Badan!D17'
    workbook['Akun']['B6'] = '4101'
    workbook['Akun']['D6'] = 900
    workbook['Akun']['B50'] = '1101'
    workbook['Badan']['C39'] = 800
    workbook['PPh 21']['D15'] = 800
    workbook['PPh 21']['D17'] = '=D14-D15-D16'
    workbook['PPh 21']['E15'] = 900
    workbook['PPh 21']['E17'] = '=E14-E15-E16'
    workbook['PPh 21']['P15'] = '=SUM(D15:O15)'
    workbook['PPh 21']['D15'].number_format = '#,##0'
    workbook['PPh 21'].freeze_panes = 'D5'
    workbook['BP 21']['E4'].number_format = 'dd-mm-yyyy'
    workbook.save(path)
    workbook.close()


def test_merge_worker_publishes_latest_intact_spt_without_replacing_results(tmp_path):
    from spt_desktop.sedotan_kkp import main

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    _write_masa21(scope, 'Normal', 600)
    _write_masa21(scope, 'Amendment 002', 0, details=1)
    template, output = tmp_path / 'template.xlsx', tmp_path / 'merge.xlsx'
    _template(template)
    original = template.read_bytes()
    arguments = ['--', str(scope), str(template), str(output)]

    assert main(arguments) == 0

    assert template.read_bytes() == original
    workbook = load_workbook(output)
    try:
        sheet = workbook['PPh 21']
        assert sheet['D15'].value == 0
        assert sheet['E15'].value is None
        assert sheet['E17'].value == '=IF(ISNUMBER(Sumber!C5),E14-E15-E16,"")'
        assert sheet['P15'].value == '=SUM(D15:O15)'
        assert sheet['D15'].number_format == '#,##0'
        assert sheet.freeze_panes == 'D5'
        assert workbook['Induk']['C4'].value is None
        assert workbook['Sumber']['E4'].value == 'Pembetulan'
        assert workbook['Sumber']['F4'].value == 2
        detail = workbook['BP 21']
        assert [detail[f'{column}4'].value for column in 'CDEFGHIJK'] == [
            'L-IA', '0001', datetime(2025, 1, 5), '21-100-01', 500, 0.05, 25,
            'Synthetic recipient', '0000000000000002',
        ]
    finally:
        workbook.close()
    published = output.read_bytes()
    assert main(arguments) == 1
    assert output.read_bytes() == published


def test_merge_clears_template_when_no_return_is_available(tmp_path):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    template, output = tmp_path / 'template.xlsx', tmp_path / 'merge.xlsx'
    _template(template)

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output)
    try:
        assert workbook['Induk']['C4'].value is None
        assert workbook['Induk']['E4'].value is None
        assert workbook['PPh 21']['D15'].value is None
        assert workbook['PPh 21']['P15'].value == '=IF(COUNT(Sumber!C4:C15),SUM(D15:O15),"")'
        assert workbook['Sumber']['B4'].value is None
    finally:
        workbook.close()


@pytest.fixture
def merge_paths(tmp_path):
    scope = tmp_path / '0000000000000001 - Synthetic' / '2025'
    scope.mkdir(parents=True)
    template, output = tmp_path / 'template.xlsx', tmp_path / 'merge.xlsx'
    _template(template)
    return scope, template, output


def test_merge_preserves_badan_values_and_blank_slots(merge_paths):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths
    _write_badan(scope, account_rows=[('4101', 'Income', 250, 0, 10, None, None, None, None, 240),
                                      ('1101', 'Cash', 70)],
                 loss_rows=[(2020, 0, 0, 0), (2022, 15, 4, 11), (2025, 0, 0, 0)])

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output)
    try:
        assert workbook['Induk']['C4'].value == 'Synthetic Badan'
        assert workbook['Akun']['D50'].value == 70
        assert [workbook['Akun'][f'{column}6'].value for column in 'DEFGHIJK'] == [
            250, 0, 10, None, None, None, None, 240,
        ]
        sheet = workbook['Badan']
        assert (sheet['D17'].value, sheet['D24'].value) == (240, -15)
        assert [sheet[f'{column}38'].value for column in 'BCDEF'] == [2022, 15, 4, 11, 'L7']
        assert sheet['C39'].value is None
        assert [sheet[f'{column}41'].value for column in 'BCDEF'] == [2025, 0, 0, 0, 'L7']
    finally:
        workbook.close()


@pytest.mark.parametrize(('accounts', 'losses', 'reason'), [
    ([('9999', 'Unknown', 0)], [], 'account has no KKP slot'),
    ([('4101', 'First', 0), ('4101', 'Second', 5)], [], 'Duplicate populated account'),
    ([('1101', 'Cash', 8, 1)], [], 'account has no KKP slot'),
    ([], [(2022, 0, 0, 0), (2022, 10, 7, 3)], 'Duplicate fiscal loss year'),
    ([], [(2021, 10, 7, 3)], 'Fiscal loss has no KKP slot'),
])
def test_merge_refuses_badan_data_without_a_unique_slot(merge_paths, accounts, losses, reason):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths
    _write_badan(scope, account_rows=accounts, loss_rows=losses)
    original = template.read_bytes()

    with pytest.raises(ValueError, match=reason):
        merge_sedotan(scope, template, output)

    assert not output.exists()
    assert template.read_bytes() == original


def test_merge_refuses_monthly_detail_overflow(merge_paths):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths
    _write_masa21(scope, 'Normal', 50, details=2)

    with pytest.raises(ValueError, match='row capacity exceeded'):
        merge_sedotan(scope, template, output)

    assert not output.exists()


@pytest.mark.parametrize('layout', ['merge', 'table', 'cell'])
def test_merge_rejects_template_above_layout_budget(merge_paths, monkeypatch, layout):
    from spt_desktop import sedotan_kkp_package
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths
    monkeypatch.setattr(sedotan_kkp_package, '_MAX_ROWS', 60)
    if layout == 'merge':
        monkeypatch.setattr(sedotan_kkp_package, '_MAX_MERGED_CELLS', 500)
    elif layout == 'table':
        monkeypatch.setattr(sedotan_kkp_package, '_MAX_RANGE_CELLS', 500)
    workbook = load_workbook(template)
    try:
        if layout == 'merge':
            workbook['Induk'].merge_cells('A12:Z31')
        elif layout == 'table':
            next(iter(workbook['Faktur'].tables.values())).ref = 'B3:N42'
        else:
            workbook['Induk']['A61'] = 'Outside the supported rows'
        workbook.save(template)
    finally:
        workbook.close()

    with pytest.raises(ValueError, match='XLSX layout exceeds'):
        merge_sedotan(scope, template, output)

    assert not output.exists()


def test_merge_leaves_latest_source_blank_above_layout_budget(merge_paths):
    from spt_desktop import sedotan_kkp_package
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths
    _write_masa21(scope, 'Normal', 300)
    latest = _write_masa21(scope, 'Amendment 002', 150)
    workbook = load_workbook(latest)
    try:
        workbook['Induk'].cell(sedotan_kkp_package._MAX_ROWS + 1, 1, 'Outside the supported rows')
        workbook.save(latest)
    finally:
        workbook.close()

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output)
    try:
        assert workbook['PPh 21']['D15'].value is None
        assert workbook['Sumber']['B4'].value is None
    finally:
        workbook.close()


def test_merge_leaves_month_blank_when_latest_induk_layout_is_unsupported(merge_paths):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths
    _write_masa21(scope, 'Normal', 300)
    latest = _write_masa21(scope, 'Amendment 002', 150)
    workbook = load_workbook(latest)
    try:
        workbook['Induk']['B12'] = 'Unrecognized heading'
        workbook.save(latest)
    finally:
        workbook.close()

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output)
    try:
        assert workbook['Sumber']['B4'].value is None
        assert workbook['PPh 21']['D15'].value is None
        assert workbook['PPh 21']['D17'].value == '=IF(ISNUMBER(Sumber!C4),D14-D15-D16,"")'
    finally:
        workbook.close()


@pytest.mark.parametrize(('form', 'anchor'), [('Induk', 'A17'), ('L1-D', 'C1')])
def test_merge_leaves_badan_blank_when_required_layout_is_unsupported(merge_paths, form, anchor):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths
    _write_badan(scope, account_rows=[('4101', 'Income', 250)])
    source = scope / 'SPT_Badan_Januari - Desember 2025_Normal.xlsx'
    workbook = load_workbook(source)
    try:
        workbook[form][anchor] = 'Unrecognized heading'
        workbook.save(source)
    finally:
        workbook.close()

    merge_sedotan(scope, template, output)

    workbook = load_workbook(output)
    try:
        assert workbook['Sumber']['B40'].value is None
        assert workbook['Badan']['D17'].value is None
        assert workbook['Akun']['D6'].value is None
        assert workbook['Induk']['E9'].value == '=IF(COUNT(Sumber!$C$40),Badan!D17,"")'
    finally:
        workbook.close()


def test_stop_after_staging_cleans_up_without_publishing(merge_paths):
    from spt_desktop.sedotan_kkp import merge_sedotan

    scope, template, output = merge_paths

    def stopped():
        return any(output.parent.glob('.spt-merge-*/result.xlsx'))

    with pytest.raises(InterruptedError):
        merge_sedotan(scope, template, output, cancelled=stopped)

    assert not output.exists()
    assert not list(output.parent.glob('.spt-merge-*'))
