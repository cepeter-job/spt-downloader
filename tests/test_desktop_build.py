"""The frozen GUI payload is explicit; no outputs or browser profiles are globbed."""
import importlib
import importlib.util
import json

import pytest
from spt_desktop.runtime import WORKER_FILES
from support_build_reports import qt_report, report


def builder():
    assert importlib.util.find_spec('build_desktop'), 'Windows packaging script is missing'
    return importlib.import_module('build_desktop')


def test_packaging_command_is_thin_windowed_and_explicit(tmp_path):
    command=builder().build_command(tmp_path/'source',tmp_path/'output',tmp_path/'uv.exe')
    assert '--onefile' in command and '--windowed' in command and '--noupx' in command
    data=[command[i+1].rsplit(';',1)[0] for i,v in enumerate(command) if v=='--add-data']
    expected={str(tmp_path/'source'/n) for n in WORKER_FILES}|{
        str(tmp_path/'source'/'LICENSE'), str(tmp_path/'source'/'build-info.json')}
    assert set(data)==expected
    assert not any('*' in arg for arg in command)
    collect = command[command.index('--collect-data') + 1:command.index('--collect-data') + 2]
    assert collect == ['qt_material']
    exclusions=[command[i+1] for i,v in enumerate(command) if v=='--exclude-module']
    assert {'playwright','openpyxl','pytest','tkinter'}.issubset(exclusions)
    assert command[command.index('--name') + 1] == 'SPTDownloader'
    assert command[-1] == str(tmp_path/'source'/'spt_qt.py')


@pytest.mark.parametrize('repository,event,ref,enabled', [
    ('cepeter-job/spt-downloader', 'push', 'refs/heads/main', True),
    ('cepeter/spt-downloader-pyside6', 'push', 'refs/heads/main', False),
    ('cepeter-job/spt-downloader', 'pull_request', 'refs/pull/698/merge', False),
    ('cepeter-job/spt-downloader', 'workflow_dispatch', 'refs/heads/main', False),
])
def test_pyinstaller_embeds_update_channel_only_for_upstream_main(
        tmp_path, monkeypatch, repository, event, ref, enabled):
    from pathlib import Path
    from spt_desktop.build_info import UPSTREAM_UPDATE_MARKER

    module = builder()
    identity = qt_report()['build_info']
    monkeypatch.setenv('GITHUB_ACTIONS', 'true')
    monkeypatch.setenv('GITHUB_REPOSITORY', repository)
    monkeypatch.setenv('GITHUB_EVENT_NAME', event)
    monkeypatch.setenv('GITHUB_REF', ref)
    monkeypatch.setattr(module, 'prepare_build', lambda _profile: tmp_path / 'uv.exe')
    monkeypatch.setattr(module, 'read_build_info', lambda _root: identity)
    invocations = []

    class PackagingStopped(Exception):
        pass

    def run(command, **_kwargs):
        invocations.append(command)
        markers = [Path(command[i + 1].rsplit(';', 1)[0]) for i, arg in enumerate(command)
                   if arg == '--add-data' and UPSTREAM_UPDATE_MARKER in command[i + 1]]
        assert len(markers) == int(enabled)
        if markers:
            assert markers[0].read_bytes() == identity['commit'].encode('ascii')
        raise PackagingStopped

    monkeypatch.setattr(module.subprocess, 'run', run)
    with pytest.raises(PackagingStopped):
        module.build(tmp_path / 'dist')
    assert len(invocations) == 1


def test_frozen_layout_b_report_requires_native_qt_evidence():
    data = qt_report()
    builder().validate_qt_report(data)
    for field, wrong in (
        ('frontend', 'tk'), ('platform', 'offscreen'), ('selection_sorting', 1),
        ('checks', {'layout_b_wide': True, 'layout_b_compact': True, 'stop_visible': False,
                    'material_theme': True}),
        ('free_threaded', True), ('build_info', None), ('shiboken6', '6.12.0'),
        ('upstream_update_channel', 0),
        ('diagnostics', {'schema': 1, 'safe_logging': False}),
    ):
        with pytest.raises(RuntimeError, match='Qt self-test'):
            builder().validate_qt_report({**data, field: wrong})


@pytest.mark.parametrize('repository,expected', [
    ('cepeter/spt-downloader-pyside6', 'cepeter/spt-downloader-pyside6'),
    ('cepeter-job/spt-downloader', 'cepeter-job/spt-downloader'),
    (None, 'cepeter-job/spt-downloader'),
    ('owner/repo\nFake notice', 'cepeter-job/spt-downloader'),
])
def test_application_source_url_names_the_build_repository(monkeypatch, repository, expected):
    if repository is None:
        monkeypatch.delenv('GITHUB_REPOSITORY', raising=False)
    else:
        monkeypatch.setenv('GITHUB_REPOSITORY', repository)
    commit = qt_report()['build_info']['commit']
    assert builder().application_source_url(commit) == f'https://github.com/{expected}/tree/{commit}'


def test_readback_reopens_the_downloaded_exe_and_rejects_different_build(tmp_path, monkeypatch):
    build = builder()
    packaged = qt_report()
    (tmp_path / 'build-selftest.json').write_text(
        json.dumps({**packaged, 'build_profile': 'production'}), encoding='utf-8')
    report_path = tmp_path / 'replayed.json'

    def exercise(executable, destination):
        assert executable == tmp_path / 'SPTDownloader.exe' and destination == report_path
        return packaged

    monkeypatch.setattr(build, 'exercise_executable', exercise)
    build.replay_executable(tmp_path, report_path, 'production')
    packaged['build_info']['run_attempt'] += 1
    with pytest.raises(RuntimeError, match='reproduce'):
        build.replay_executable(tmp_path, report_path, 'production')


def test_source_and_frozen_reports_must_match(tmp_path):
    frozen = {**qt_report(), 'upstream_update_channel': True}
    source = {**frozen, 'frozen': False, 'uv_bundled': False, 'upstream_update_channel': False}
    path = tmp_path / 'source.json'
    path.write_text(json.dumps(source), encoding='utf-8')
    build = builder()
    build.compare_source_report(path, frozen)
    path.write_text(json.dumps(dict(source, upstream_update_channel=True)), encoding='utf-8')
    with pytest.raises(RuntimeError, match='source and frozen'):
        build.compare_source_report(path, frozen)
    source['shiboken6'] = '6.12.0'
    path.write_text(json.dumps(source), encoding='utf-8')
    with pytest.raises(RuntimeError, match='source and frozen'):
        build.compare_source_report(path, frozen)


def test_frozen_gate_accepts_complete_observed_chronological_sorting():
    builder().validate_report(report())


def test_frozen_gate_rejects_the_removed_login_check_controls():
    data = report()
    data['credential_check_controls'] = True
    data['gui_controls'] = ['Cek login', 'Batalkan cek', 'Simpan', 'Tutup']
    with pytest.raises(RuntimeError, match='self-test'):
        builder().validate_report(data)


@pytest.mark.parametrize('mutation', ['missing', 'empty', 'hierarchy', 'ascending',
    'descending', 'missing_row', 'selection', 'reply', 'directions'])
def test_frozen_gate_rejects_missing_or_wrong_chronological_evidence(mutation):
    data = report()
    builder().validate_report(data)
    if mutation == 'missing':
        del data['selection_sorting_control']
    elif mutation == 'empty':
        data['selection_sorting_control'] = {}
    else:
        sorting = data['selection_sorting_control']
        if mutation == 'hierarchy':
            sorting['hierarchy'] = ['type']
        elif mutation in ('ascending', 'descending'):
            index = 0 if mutation == 'ascending' else 1
            sorting['ordered_ids'][index] = list(reversed(sorting['ordered_ids'][index]))
        elif mutation == 'missing_row':
            sorting['ordered_ids'][0].pop()
        elif mutation == 'selection':
            sorting['selection_preserved'] = False
        elif mutation == 'reply':
            sorting['confirmed_ids'].reverse()
        elif mutation == 'directions':
            sorting['directions'] = ['Jenis pajak ▲']
    with pytest.raises(RuntimeError, match='self-test'):
        builder().validate_report(data)


@pytest.mark.parametrize('value', [None, [], ['synthetic-ppn-feb']])
def test_frozen_gate_rejects_missing_or_wrong_default_sort(value):
    data = report()
    builder().validate_report(data)
    data['selection_sorting_control']['default_ordered_ids'] = value
    with pytest.raises(RuntimeError, match='self-test'):
        builder().validate_report(data)


def test_frozen_report_requires_python_314_for_gui_and_worker():
    builder().validate_report(report(), 'production')
    for key in ('python', 'worker_python'):
        wrong = report()
        wrong[key] = '3.11.17'
        with pytest.raises(RuntimeError, match='self-test'):
            builder().validate_report(wrong, 'production')


@pytest.mark.parametrize('key,value', [('python_implementation', 'PyPy'), ('free_threaded', True),
                                      ('tcl', ''), ('tk', None), ('bits', 32),
                                      ('worker_python', '3.11.9'), ('worker_resources', []),
                                      ('credentials_accessed', True), ('live_scrape', True)])
def test_frozen_report_rejects_missing_runtime_evidence(key, value):
    data = report()
    data[key] = value
    with pytest.raises(RuntimeError, match='self-test'):
        builder().validate_report(data)


@pytest.mark.parametrize('version', [(3, 11, 17), (3, 14, 7), (3, 14, 9)])
def test_production_build_rejects_unsupported_interpreter_before_writing(monkeypatch, tmp_path, version):
    build = builder()
    monkeypatch.setattr(build.sys, 'platform', 'win32')
    monkeypatch.setattr(build.sys, 'version_info', version)
    output = tmp_path / 'artifact'
    with pytest.raises(RuntimeError, match='3.14.8'):
        build.build(output)
    assert not output.exists()


def test_frozen_gate_rejects_the_obsolete_visible_punto_footer():
    data = report()
    data['personal_use_labels'] = ['for personal use only', 'for personal use : punto ap']
    with pytest.raises(RuntimeError, match='self-test'):
        builder().validate_report(data)
