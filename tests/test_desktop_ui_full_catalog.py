"""Guard broad desktop text extraction without running the live GUI or worker."""

import ast
from pathlib import Path
import re
from string import Formatter

import pytest

from scripts.compile_ui_copy import referenced_ui_keys, validate_referenced_ui_keys, generate
from spt_desktop.ui_copy import COPY, copy_text, format_text
from spt_desktop.ui_text_schema import COUNT_PARAMETERS, DISPLAY_PARAMETERS
from spt_desktop.ui_text_xml import CATALOG_FILE, load_strings

ROOT = Path(__file__).resolve().parent.parent
GUI_SOURCES = ('spt_desktop/app.py', 'spt_desktop/ui_views.py', 'spt_gui.py')
QT_GUI_SOURCES = (ROOT / 'spt_qt.py', *sorted((ROOT / 'spt_desktop').glob('qt_*.py')))


def test_desktop_ui_strings_cover_settings_and_cleanup():
    assert len(COPY) >= 200
    keys = {'settings.widget.simpan', 'settings.widget.bersihkan.cache.job',
            'settings.widget.hapus.job.partial.gagal',
            'settings.widget.perbarui.penggunaan.storage', 'settings.widget.buka.folder.log',
            'settings.widget.select.all', 'settings.storage.label.protected.auto.clean',
            'settings.storage.checking', 'settings.storage.unavailable'}
    assert keys <= COPY.keys()
    source = load_strings()
    assert all(copy_text(key) == source[key] for key in keys)


def test_cleanup_confirmation_uses_validated_templates_without_frozen_prose():
    source = load_strings()
    prune = format_text('settings.dialog.body.total.job.lama.memenuhi.syarat',
                        total=2, value2='1.5')
    assert prune == source['settings.dialog.body.total.job.lama.memenuhi.syarat'].format(
        total=2, value2='1.5')
    deleted = format_text('settings.dialog.body.value1.job.partial.gagal.dipilih',
                          value1=3, value2='2.1')
    assert deleted == source['settings.dialog.body.value1.job.partial.gagal.dipilih'].format(
        value1=3, value2='2.1')


def test_cli_only_detail_source_has_specific_settings_message(tmp_path):
    from spt_desktop.app import (UnsupportedDesktopDetailSourceError,
                                 _settings_validation_message, save_preferences)
    destination = tmp_path / 'no-write'
    with pytest.raises(UnsupportedDesktopDetailSourceError, match='CLI SPT Badan') as rejected:
        save_preferences(destination, {'detail_source': 'json-only'})
    strings = load_strings()
    assert _settings_validation_message(rejected.value) == strings['settings.dialog.body.sumber.detail.hanya.cli']
    assert _settings_validation_message(rejected.value) != strings['settings.dialog.body.periksa.akun.password.dan.jumlah']
    assert not destination.exists()


def test_other_settings_validation_errors_keep_existing_generic_message():
    from spt_desktop.app import _settings_validation_message
    assert _settings_validation_message(ValueError('invalid keep_jobs')) == (
        load_strings()['settings.dialog.body.periksa.akun.password.dan.jumlah']
    )


def test_language_warning_uses_xml_value_not_worker_prose(monkeypatch, tmp_path):
    import json
    from spt_desktop import ui_copy
    from spt_desktop.app import _event_display_message
    from spt_desktop.controller import parse_event

    key = 'download.blocked.coretax_language'
    event = {'job_id': 'synthetic-language', 'type': 'terminal', 'stage': 'finished',
             'status': 'BLOCKED', 'output': None, 'percent': 5,
             'message': 'Fixed worker fallback', 'message_code': 'coretax_language_mismatch'}
    parsed = parse_event(json.dumps(event), 'synthetic-language')
    assert parsed == event
    assert _event_display_message(parsed, 'export') == load_strings()[key]
    edited = tmp_path / 'edited.xml'
    import re
    revised, count = re.subn(r'(<string id="download\.blocked\.coretax_language">).*?(</string>)',
                             r'\g<1>SYNTHETIC REVISED LANGUAGE WARNING\g<2>',
                             CATALOG_FILE.read_text(encoding='utf-8'), flags=re.DOTALL)
    assert count == 1
    edited.write_text(revised, encoding='utf-8')
    monkeypatch.setattr(ui_copy, 'COPY', load_strings(edited))
    assert _event_display_message(parsed, 'export') == load_strings(edited)[key]
    assert parsed['status'] == 'BLOCKED' and parsed['message'] == 'Fixed worker fallback'
    legacy = {k: v for k, v in event.items() if k != 'message_code'}
    assert _event_display_message(legacy, 'export') == legacy['message']
    assert parse_event(json.dumps(legacy), 'synthetic-language') == legacy
    for invalid in ({'message_code': 'unknown'}, {'message_code': []}, {'status': 'ERROR'},
                    {'type': 'progress'}, {'stage': 'details'}, {'output': 'synthetic-output'}):
        assert parse_event(json.dumps({**event, **invalid}), 'synthetic-language') is None
    assert parse_event(json.dumps(event), 'synthetic-language', operation='faktur') is None


def test_dynamic_copy_does_not_weakly_format_unknown_fields():
    key = 'settings.dialog.body.value1.job.partial.gagal.dipilih'
    with pytest.raises(ValueError):
        format_text(key, value1=2)
    with pytest.raises(ValueError):
        format_text(key, value1=2, value2='1.2', stray='extra')
    with pytest.raises(TypeError):
        format_text(key, value1=True, value2='1.2')
    with pytest.raises(TypeError):
        format_text(key, value1=1.0, value2='1.2')
    with pytest.raises(KeyError):
        format_text('action.start')
    with pytest.raises(ValueError):
        copy_text('selection.summary', selected=2, visible=2)
    assert format_text('settings.storage.size_display', prefix='≥ ', size='2.5') == load_strings()['settings.storage.size_display'].format(prefix='≥ ', size='2.5')
    assert format_text('settings.storage.size_display',
                       prefix='{not_a_field}', size='1.0') == load_strings()['settings.storage.size_display'].format(prefix='{not_a_field}', size='1.0')


def test_every_catalog_placeholder_is_declared_and_unformatted():
    for key, text in COPY.items():
        tokens = list(Formatter().parse(text))
        names = {field for _, field, _, _ in tokens if field is not None}
        assert names == COUNT_PARAMETERS.get(key, DISPLAY_PARAMETERS.get(key, frozenset()))
        assert all(not spec and not conversion for _, _, spec, conversion in tokens)
    assert not COUNT_PARAMETERS.keys() & DISPLAY_PARAMETERS.keys()


def test_all_static_ui_references_exist_and_removal_is_blocked(tmp_path):
    current = load_strings()
    keys = referenced_ui_keys(ROOT)
    assert len(keys) >= 170
    assert keys <= current.keys()
    validate_referenced_ui_keys(current, ROOT)

    deleted = dict(current)
    del deleted['settings.widget.simpan']
    with pytest.raises(ValueError, match='missing referenced IDs'):
        validate_referenced_ui_keys(deleted, ROOT)

    deleted_dynamic = dict(current)
    del deleted_dynamic['selection.table.type']
    with pytest.raises(ValueError, match='missing referenced IDs'):
        validate_referenced_ui_keys(deleted_dynamic, ROOT)

    source = tmp_path / 'edited.xml'
    xml = CATALOG_FILE.read_text(encoding='utf-8')
    import re
    xml, count = re.subn(r'<string id="settings\.widget\.simpan">[^<]*</string>', '', xml)
    assert count == 1
    source.write_text(xml, encoding='utf-8')
    output = tmp_path / 'compiled.py'
    with pytest.raises(ValueError, match='missing referenced IDs'):
        generate(source=source, target=output)
    assert not output.exists()


def test_tk_widgets_dialog_titles_and_prompts_have_no_static_literal_text():
    """Prevent subsequent UI features bypassing the developer-owned catalog."""
    visible_widgets = {
        'ttk.Label', 'ttk.Button', 'ttk.Checkbutton', 'ttk.LabelFrame',
        'ttk.Radiobutton', 'tk.Label', 'tk.Button', 'tk.Checkbutton',
    }
    for relative in GUI_SOURCES:
        source = (ROOT / relative).read_text(encoding='utf-8')
        tree = ast.parse(source, filename=relative)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            if name.startswith('messagebox.'):
                for argument in node.args[:2]:
                    assert not isinstance(argument, (ast.Constant, ast.JoinedStr)), (
                        relative, node.lineno, name
                    )
            if name in visible_widgets:
                for argument in node.keywords:
                    if argument.arg == 'text':
                        assert not isinstance(argument.value, (ast.Constant, ast.JoinedStr)), (
                            relative, node.lineno, name
                        )
            if name.endswith('.title') and node.args:
                assert not isinstance(node.args[0], (ast.Constant, ast.JoinedStr)), (
                    relative, node.lineno, name
                )
            if name.endswith('.heading'):
                for argument in node.keywords:
                    if argument.arg == 'text':
                        assert not isinstance(argument.value, (ast.Constant, ast.JoinedStr)), (
                            relative, node.lineno, name
                        )


def _qt_literal_fragments(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        yield node.value
    elif isinstance(node, ast.JoinedStr):
        for part in node.values:
            if isinstance(part, ast.Constant) and isinstance(part.value, str):
                yield part.value
    elif isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for element in node.elts:
            yield from _qt_literal_fragments(element)
    elif isinstance(node, ast.BinOp):
        yield from _qt_literal_fragments(node.left)
        yield from _qt_literal_fragments(node.right)


def test_qt_widgets_have_no_static_literal_words():
    """Qt presentation text must come from the reviewed XML catalog."""
    text_constructors = {
        'QLabel', 'QPushButton', 'QCheckBox', 'QRadioButton', 'QGroupBox',
        'QAction', 'QMenu', 'QToolButton',
    }
    text_positional = {
        'setText': (0,), 'setWindowTitle': (0,), 'setPlaceholderText': (0,),
        'setToolTip': (0,), 'setStatusTip': (0,), 'setWhatsThis': (0,),
        'setAccessibleName': (0,), 'setAccessibleDescription': (0,),
        'setTitle': (0,), 'setInformativeText': (0,), 'setDetailedText': (0,),
        'addAction': (0,), 'addButton': (0,), 'addItem': (0,), 'addItems': (0,),
        'addTab': (1,), 'setTabText': (1,), 'setTabToolTip': (2,),
        'setItemText': (1,), 'setHeaderLabels': (0,),
        'setHorizontalHeaderLabels': (0,), 'setVerticalHeaderLabels': (0,),
    }
    text_keywords = {
        'text', 'title', 'windowTitle', 'placeholderText', 'toolTip',
        'statusTip', 'whatsThis', 'accessibleName', 'accessibleDescription',
        'informativeText', 'detailedText',
    }

    for path in QT_GUI_SOURCES:
        relative = path.relative_to(ROOT).as_posix()
        tree = ast.parse(path.read_text(encoding='utf-8'), filename=relative)
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            name = ast.unparse(node.func)
            leaf = name.split('.')[-1]
            positions = ()
            if leaf in text_constructors or leaf == 'plain_label':
                positions = (0,)
            elif leaf == 'QMessageBox' or (
                    leaf in {'critical', 'information', 'warning', 'question', 'about'}
                    and name.startswith('QMessageBox.')):
                positions = (1, 2)
            elif leaf in text_positional:
                positions = text_positional[leaf]

            arguments = []
            for index in positions:
                if index < len(node.args):
                    arguments.append(node.args[index])
            if positions:
                for keyword in node.keywords:
                    if keyword.arg in text_keywords:
                        arguments.append(keyword.value)

            for argument in arguments:
                for literal in _qt_literal_fragments(argument):
                    assert not re.search(r'[A-Za-zÀ-ÿ]{2,}', literal), (
                        relative, node.lineno, name, literal
                    )


@pytest.mark.parametrize('key', [
    'action.start', 'action.stop', 'app.subtitle', 'form.help', 'overwrite.keep_hint',
    'selection.filter_reset', 'selection.focused_id', 'selection.help', 'selection.mpn',
    'selection.shortcuts.help', 'selection.shortcuts.manual', 'selection.title',
    'setup.hint',
])
def test_pr313_catalog_keys_are_preserved_without_frozen_values(key):
    """PR #313 IDs remain stable while wording can be revised by developers."""
    assert key in COPY
    assert copy_text(key) == load_strings()[key]


def test_audit_program_checklist_and_local_note_copy_keys_exist():
    keys = {'audit_program.post_confirm_checklist', 'audit_program.post_confirm_detail',
            'audit_program.post_confirm_detail_clear',
            'audit_program.post_confirm_local'}
    assert keys <= COPY.keys()
    assert 'audit_program.section.local_note' not in COPY
    assert 'audit_program.field.business_process' not in COPY
    assert 'audit_program.field.attachments' not in COPY
    source = load_strings()
    assert all(COPY[key] == source[key] for key in keys)
    assert copy_text('audit_program.post_confirm_checklist', incomplete_positions=1,
                     empty_papers=0, empty_borrow=1) == source[
        'audit_program.post_confirm_checklist'].format(
        incomplete_positions=1, empty_papers=0, empty_borrow=1)
    assert copy_text('audit_program.post_confirm_detail', count=2, added=1,
                     removed=1, changed=0) == source[
        'audit_program.post_confirm_detail'].format(
        count=2, added=1, removed=1, changed=0)
