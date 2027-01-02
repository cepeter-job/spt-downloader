"""The frozen GUI payload is explicit; no outputs or browser profiles are globbed."""
import importlib
import importlib.util
import json

import pytest
from spt_desktop.runtime import WORKER_FILES
from support_build_reports import qt_report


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
    assert {'playwright','openpyxl','pytest','uv','tkinter'}.issubset(exclusions)
    assert command[command.index('--name') + 1] == 'SPTDownloader'
    assert command[-1] == str(tmp_path/'source'/'spt_qt.py')


def test_packaging_embeds_discovered_qss(tmp_path):
    from runpy import run_path

    ui = tmp_path / 'resources' / 'ui'
    themes = ui / 'themes'
    themes.mkdir(parents=True)
    (tmp_path / 'spt_desktop').mkdir()
    (ui / 'workspace.qss').write_text('QLabel { color: #111111; }', encoding='utf-8')
    (ui / 'workspace-compact.qss').write_text('QLabel { padding: 2px; }', encoding='utf-8')
    (themes / 'light.qss').write_text('/* base: light */', encoding='utf-8')
    (themes / 'dark.qss').write_text('/* base: dark */', encoding='utf-8')
    overlay = 'QPushButton { color: #abc123; }'
    (themes / 'forest-green.qss').write_text(f'/* base: dark */\n{overlay}', encoding='utf-8')
    (themes / 'ocean-blue.qss').write_text(overlay, encoding='utf-8')
    (themes / 'notes.txt').write_text('not a theme', encoding='utf-8')

    builder().compile_ui_styles(tmp_path)
    (themes / 'forest-green.qss').write_text('changed after build', encoding='utf-8')

    bundled = run_path(str(tmp_path / 'spt_desktop' / '_ui_style_generated.py'))
    assert bundled['THEMES'] == {
        'dark': ('dark', ''),
        'forest-green': ('dark', overlay),
        'light': ('light', ''),
        'ocean-blue': ('light', overlay),
    }


@pytest.mark.parametrize('filename,qss,problem', [
    ('Forest Green.qss', 'QLabel {}', 'theme filename'),
    ('forest-green.qss', '/* base: red */\nQLabel {}', 'base must be light or dark'),
    ('empty-base.qss', '/* base: */\nQLabel {}', 'base must be light or dark'),
])
def test_invalid_qss_metadata_fails_theme_discovery(tmp_path, filename, qss, problem):
    from spt_desktop.ui_style import discover_themes

    (tmp_path / 'light.qss').write_text('/* base: light */', encoding='utf-8')
    (tmp_path / 'dark.qss').write_text('/* base: dark */', encoding='utf-8')
    (tmp_path / filename).write_text(qss, encoding='utf-8')
    with pytest.raises(ValueError, match=problem):
        discover_themes(tmp_path)


@pytest.mark.parametrize(('header', 'base'), [
    ('/* base: dark */', 'dark'),
    (' \n\t/* BASE: DARK */', 'dark'),
    ('/*base:dark*/', 'dark'),
    ('/* base :\n\t dark   */', 'dark'),
    ('/* baſe: dark */', 'dark'),  # U+017F case-folds to ASCII "s"
])
def test_theme_discovery_reads_supported_base_headers(tmp_path, header, base):
    from spt_desktop.ui_style import discover_themes

    body = 'QPushButton { color: #abc123; }'
    (tmp_path / 'light.qss').write_text('/* base: light */', encoding='utf-8')
    (tmp_path / 'dark.qss').write_text('/* base: dark */', encoding='utf-8')
    (tmp_path / 'custom.qss').write_text(f'{header}\n{body}\n', encoding='utf-8')

    themes = discover_themes(tmp_path)

    assert themes['custom'] == (base, body)


@pytest.mark.parametrize('stylesheet', [
    'base: dark */\nQLabel {}',
    '/* theme: dark */\nQLabel {}',
    '/* base dark */\nQLabel {}',
    '/* base: dark\nQLabel {}',
    '/* base: dark * extra */\nQLabel {}',
])
def test_theme_discovery_keeps_malformed_headers_as_light_literal_qss(tmp_path, stylesheet):
    from spt_desktop.ui_style import discover_themes

    (tmp_path / 'light.qss').write_text('/* base: light */', encoding='utf-8')
    (tmp_path / 'dark.qss').write_text('/* base: dark */', encoding='utf-8')
    (tmp_path / 'custom.qss').write_text(stylesheet, encoding='utf-8')

    themes = discover_themes(tmp_path)

    assert themes['custom'] == ('light', stylesheet.strip())


def test_theme_discovery_preserves_inline_stylesheet_after_header(tmp_path):
    from spt_desktop.ui_style import discover_themes

    (tmp_path / 'light.qss').write_text('/* base: light */', encoding='utf-8')
    (tmp_path / 'dark.qss').write_text('/* base: dark */', encoding='utf-8')
    (tmp_path / 'custom.qss').write_text('/* base: dark */QLabel {}', encoding='utf-8')

    themes = discover_themes(tmp_path)

    assert themes['custom'] == ('dark', 'QLabel {}')


def test_theme_discovery_handles_backtracking_shaped_malformed_header(tmp_path):
    from spt_desktop.ui_style import discover_themes

    stylesheet = '/* base:' + ' ' * 1000 + 'a' * 1000 + '*not-slash'
    (tmp_path / 'light.qss').write_text('/* base: light */', encoding='utf-8')
    (tmp_path / 'dark.qss').write_text('/* base: dark */', encoding='utf-8')
    (tmp_path / 'custom.qss').write_text(stylesheet, encoding='utf-8')

    themes = discover_themes(tmp_path)

    assert themes['custom'] == ('light', stylesheet)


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
        ('frontend', 'other'), ('platform', 'offscreen'), ('selection_sorting', 1),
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


@pytest.mark.parametrize('version', [(3, 11, 17), (3, 14, 7), (3, 14, 9)])
def test_production_build_rejects_unsupported_interpreter_before_writing(monkeypatch, tmp_path, version):
    build = builder()
    monkeypatch.setattr(build.sys, 'platform', 'win32')
    monkeypatch.setattr(build.sys, 'version_info', version)
    output = tmp_path / 'artifact'
    with pytest.raises(RuntimeError, match='3.14.8'):
        build.build(output)
    assert not output.exists()
