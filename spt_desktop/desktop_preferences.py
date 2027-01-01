"""Shared on-disk desktop preferences. Passwords belong to Credential Manager."""

import json
from pathlib import Path

from .controller import validate_detail_source
from .credentials import ALLOWED_ORIGINS, LOGIN_ORIGIN
from .job_pruning import DEFAULT_KEEP_JOBS, validate_keep_jobs
from .paths import StorageFolderError
from .ui_copy import copy_text
from .ui_style import DEFAULT_THEME, is_available_theme


DEFAULTS = {
    'browser': 'msedge', 'headless': True, 'login_origin': LOGIN_ORIGIN, 'identifier': '',
    'detail_source': 'json-first', 'keep_jobs': DEFAULT_KEEP_JOBS, 'storage_folder': '',
    'theme': DEFAULT_THEME,
}
DETAIL_SOURCE_LABELS = {
    'dom': copy_text('main.source.label.dom'),
    'json-first': copy_text('main.source.label.json.hybrid.pilot'),
}


class UnsupportedDesktopDetailSourceError(ValueError):
    """A CLI-only detail source cannot be saved as a desktop preference."""


def _settings_validation_message(error):
    """Keep CLI-only mode errors distinct from unrelated settings errors."""
    if isinstance(error, StorageFolderError):
        return copy_text('settings.storage_folder.invalid')
    key = ('settings.dialog.body.sumber.detail.hanya.cli'
           if isinstance(error, UnsupportedDesktopDetailSourceError)
           else 'settings.dialog.body.periksa.akun.password.dan.jumlah')
    return copy_text(key)


def load_preferences(root):
    try:
        data = json.loads((Path(root) / 'preferences.json').read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return dict(DEFAULTS)
    if not isinstance(data, dict):
        return dict(DEFAULTS)
    result = dict(DEFAULTS)
    if data.get('browser') in ('msedge', 'chrome'):
        result['browser'] = data['browser']
    if type(data.get('headless')) is bool:
        result['headless'] = data['headless']
    # Legacy origin preferences never migrate or read credentials; Satu owns login.
    if isinstance(data.get('identifier'), str) and len(data['identifier']) <= 256:
        result['identifier'] = data['identifier']
    if type(data.get('detail_source')) is str and data['detail_source'] in DETAIL_SOURCE_LABELS:
        result['detail_source'] = data['detail_source']
    if type(data.get('keep_jobs')) is int and 0 <= data['keep_jobs'] <= 100:
        result['keep_jobs'] = data['keep_jobs']
    if isinstance(data.get('storage_folder'), str):
        result['storage_folder'] = data['storage_folder']
    if is_available_theme(data.get('theme')):
        result['theme'] = data['theme']
    return result


def save_preferences(root, data):
    allowed = {key: data.get(key, default) for key, default in DEFAULTS.items()}
    allowed['login_origin'] = LOGIN_ORIGIN
    validate_detail_source(allowed['detail_source'])
    if allowed['detail_source'] not in DETAIL_SOURCE_LABELS:
        raise UnsupportedDesktopDetailSourceError('Mode sumber detail hanya didukung melalui CLI SPT Badan.')
    validate_keep_jobs(allowed['keep_jobs'])
    if allowed['browser'] not in ('msedge', 'chrome') or allowed['login_origin'] not in ALLOWED_ORIGINS:
        raise ValueError('Preferensi browser/origin tidak valid.')
    if type(allowed['headless']) is not bool or not isinstance(allowed['identifier'], str):
        raise ValueError('Preferensi tidak valid.')
    if not isinstance(allowed['storage_folder'], str):
        raise ValueError('Preferensi tidak valid.')
    if not is_available_theme(allowed['theme']):
        raise ValueError('Preferensi tidak valid.')
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    temporary = root / 'preferences.tmp'
    temporary.write_text(json.dumps(allowed, ensure_ascii=False, indent=2), encoding='utf-8')
    temporary.replace(root / 'preferences.json')
