"""Resolve Windows user folders without assuming where Downloads lives."""
from contextlib import contextmanager
import ctypes
import ctypes.wintypes as wintypes
import json
from pathlib import Path
import re
import stat
import sys
import uuid

from . import diagnostics
from .output_windows import DirectoryGuard

DOWNLOADS = '374DE290-123F-4565-9164-39C4925E467B'
LOCAL_APP_DATA = 'F1B32785-6FBA-4FCF-9D55-7B8E7F157091'
FAKTUR_OUTPUT_FOLDER = 'Detail Faktur'
FAKTUR_AUDIT_NAME = 'Audit_Faktur.csv'
FAKTUR_WORKBOOK_NAME = 'Faktur Gabungan.xlsx'
FAKTUR_CSV_FILENAME = re.compile(r'([0-9]{4})-(0[1-9]|1[0-2])-(Penjual|Pembeli)-(Faktur|Detail)\.csv')
EWS_ORIGIN = 'https://ews.intranet.pajak.go.id'
KKP_EWS_OUTPUT_FOLDER = 'KKP EWS'
KKP_EWS_MONITOR = 'monitor.xlsx'
KKP_EWS_FOLDERS = ('SPT Badan', 'SPT PPh 21', 'SPT PPh 15', 'SPT PPh 19', 'SPT PPh 22',
                   'SPT PPh 23', 'SPT PPh 26', 'SPT PPh 4 ayat 2', 'SPT PPh Unifikasi', 'SPT PPN')
_EWS_CASE = re.compile(
    re.escape(EWS_ORIGIN) + r'/mytask/([0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12})'
    r'\?caseId=([0-9a-fA-F]{24})'
)
UNVERIFIED_TAXPAYER_FOLDER_NAME = 'Nama WP Belum Terverifikasi'
_EXPORT_STAMP = r'[0-9]{8}-[0-9]{6}-[0-9]{6}'
SPT_EXPORT_FOLDER = re.compile(_EXPORT_STAMP + r'-[A-Za-z0-9_-]{1,12}')
FAKTUR_EXPORT_FOLDER = re.compile(_EXPORT_STAMP + r'-([0-9a-f]{12})-faktur')
KKP_EWS_EXPORT_FOLDER = re.compile(_EXPORT_STAMP + r'-([0-9a-f]{12})-kkp-ews')


def unified_year_folder(path: Path) -> bool:
    """Recognize the stable desktop taxpayer/year root, not a legacy job."""
    return (bool(re.fullmatch(r'[0-9]{16} - .+', path.parent.name))
            and bool(re.fullmatch(r'[0-9]{4}', path.name))
            and 1900 <= int(path.name) <= 2100)


def separate_output_child(name: str) -> bool:
    """Independent tool results and legacy runs are not SPT form workbooks."""
    return (name in (FAKTUR_OUTPUT_FOLDER, KKP_EWS_OUTPUT_FOLDER)
            or any(pattern.fullmatch(name) for pattern in
                   (SPT_EXPORT_FOLDER, FAKTUR_EXPORT_FOLDER, KKP_EWS_EXPORT_FOLDER)))


# Match the Win32 device namespace even with extensions (NUL.txt).
# The superscript digits are explicitly reserved for COM/LPT on Windows.
_DEVICE_STEMS = frozenset({'CON', 'PRN', 'AUX', 'NUL', 'CONIN$', 'CONOUT$'})
_DEVICE_PORT = re.compile(r'(?:COM|LPT)[1-9¹²³]', re.IGNORECASE)


def kkp_ews_case_parts(url: str) -> tuple[str, str]:
    match = _EWS_CASE.fullmatch(url) if isinstance(url, str) else None
    if match is None:
        raise ValueError('Invalid EWS case link')
    return match[1], match[2]


def _ews_directory(path):
    info = path.lstat()
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise ValueError('Invalid EWS output directory')
    return info


def kkp_ews_taxpayer(downloads: Path, selected: str | Path, *, allow_missing=False) -> Path:
    """Validate the exact taxpayer directory derived from the bound case."""
    downloads = Path(downloads).absolute()
    path = Path(selected)
    if (not path.is_absolute() or path.parent != downloads
            or not re.fullmatch(r'[0-9]{16} - .+', path.name)
            or path.name.rstrip(' .') != path.name):
        raise ValueError('Invalid EWS taxpayer directory')
    reject_windows_device_component(path.name)
    for component in path.parents:
        _ews_directory(component)
    try:
        _ews_directory(path)
    except FileNotFoundError:
        if not allow_missing:
            raise
    return path


def kkp_ews_scope(downloads: Path, scope: str | Path, *, allow_missing=False) -> Path:
    """Validate the derived taxpayer/year path, including new directories."""
    path = Path(scope)
    kkp_ews_taxpayer(downloads, path.parent, allow_missing=allow_missing)
    if not re.fullmatch(r'[0-9]{4}', path.name) or not 1900 <= int(path.name) <= 2100:
        raise ValueError('Invalid EWS output year')
    try:
        _ews_directory(path)
    except FileNotFoundError:
        if not allow_missing:
            raise
    return path


def kkp_ews_output(scope: Path, job_id: str) -> Path:
    if not isinstance(job_id, str) or not re.fullmatch(r'[0-9a-f]{32}', job_id):
        raise ValueError('Invalid EWS download job ID')
    return scope / KKP_EWS_OUTPUT_FOLDER


def valid_kkp_ews_output(path: Path, downloads: Path, job_id: str, taxpayer: Path | None = None) -> bool:
    if not re.fullmatch(r'[0-9a-f]{32}', job_id):
        return False
    files = (path / KKP_EWS_MONITOR,)
    if path.name == KKP_EWS_OUTPUT_FOLDER and unified_year_folder(path.parent):
        scope = kkp_ews_scope(downloads, path.parent)
        directories = (path,)
    else:
        if path.name != job_id or path.parent.name != KKP_EWS_OUTPUT_FOLDER:
            return False
        home = path.parent.parent
        scope = kkp_ews_scope(downloads, home.parent)
        run = KKP_EWS_EXPORT_FOLDER.fullmatch(home.name)
        if run is not None:
            if run[1] != job_id[:12]:
                return False
        elif SPT_EXPORT_FOLDER.fullmatch(home.name):
            files += (home / 'resume.xlsx',)
        else:
            return False
        directories = (home, path.parent, path)
    if taxpayer is not None and scope.parent != kkp_ews_taxpayer(downloads, taxpayer):
        return False
    try:
        for entry in directories:
            _ews_directory(entry)
    except (OSError, ValueError):
        return False
    for entry in files:
        info = entry.lstat()
        if not stat.S_ISREG(info.st_mode) or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            return False
    for child in path.iterdir():
        if child.name == KKP_EWS_MONITOR:
            continue
        if child.name not in KKP_EWS_FOLDERS:
            return False
        info = child.lstat()
        if (not stat.S_ISDIR(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            return False
        has_workbook = False
        for item in child.iterdir():
            item_info = item.lstat()
            if (not stat.S_ISREG(item_info.st_mode)
                    or getattr(item_info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or not item.name.lower().endswith('.xlsm')):
                return False
            has_workbook = True
        if not has_workbook:
            return False
    return True


def reject_windows_device_component(component: str) -> None:
    """Refuse a complete Windows path component that aliases a device.

    Taxpayer source text is not a complete component until the NPWP prefix
    has been added. Never change literal source values or workbook labels.
    """
    if not isinstance(component, str):
        raise ValueError('Invalid Windows path component')
    stem = component.rstrip(' .').split('.', 1)[0].rstrip(' ')
    if stem.upper() in _DEVICE_STEMS or _DEVICE_PORT.fullmatch(stem):
        raise ValueError('Windows reserved device filename component')


class _GUID(ctypes.Structure):
    _fields_ = [('Data1', ctypes.c_uint32), ('Data2', ctypes.c_uint16),
                ('Data3', ctypes.c_uint16), ('Data4', ctypes.c_ubyte * 8)]


def _known_folder(identifier: str) -> Path:
    if sys.platform != 'win32':
        raise OSError('Windows Known Folder API is required')
    shell = ctypes.WinDLL('shell32', use_last_error=True)
    ole = ctypes.WinDLL('ole32', use_last_error=True)
    shell.SHGetKnownFolderPath.argtypes = [ctypes.POINTER(_GUID), wintypes.DWORD,
                                          wintypes.HANDLE, ctypes.POINTER(ctypes.c_void_p)]
    shell.SHGetKnownFolderPath.restype = ctypes.c_long
    ole.CoTaskMemFree.argtypes = [ctypes.c_void_p]
    ole.CoTaskMemFree.restype = None
    guid = _GUID.from_buffer_copy(uuid.UUID(identifier).bytes_le)
    allocated = ctypes.c_void_p()
    try:
        result = shell.SHGetKnownFolderPath(ctypes.byref(guid), 0, None, ctypes.byref(allocated))
        if result < 0 or not allocated.value:
            raise OSError(f'Windows Known Folder resolution failed: {result & 0xffffffff:#x}')
        path = Path(ctypes.wstring_at(allocated))
        if not path.is_absolute():
            raise OSError('Windows Known Folder returned a non-absolute path')
        return path
    finally:
        if allocated.value:
            ole.CoTaskMemFree(allocated)


def workspace_root() -> Path:
    return _known_folder(LOCAL_APP_DATA) / 'SPTDownloader'


def downloads_folder() -> Path:
    return _known_folder(DOWNLOADS)


class StorageFolderError(ValueError):
    """A saved or selected desktop output folder cannot be used."""


def _storage_error(message, error):
    if not isinstance(error, StorageFolderError):
        diagnostics.record('operation.failed', level='WARNING', error=error,
                           reason='storage_folder_unavailable')
    return StorageFolderError(message)


def validate_storage_folder(value: str, workspace: Path | None = None) -> Path:
    """Require an existing directory outside the private workspace."""
    message = 'Folder penyimpanan harus berupa folder yang tersedia dan bukan folder data privat.'
    if (not isinstance(value, str) or not value or len(value) > 1024
            or any(ord(char) < 32 for char in value)):
        raise StorageFolderError(message)
    path = Path(value)
    if not path.is_absolute() or '..' in path.parts:
        raise StorageFolderError(message)
    try:
        for component in (path, *path.parents):
            _ews_directory(component)
        if workspace is not None:
            private = Path(workspace).resolve()
            resolved = path.resolve(strict=True)
            if resolved.is_relative_to(private) or private.is_relative_to(resolved):
                raise StorageFolderError(message)
    except (OSError, ValueError) as error:
        raise _storage_error(message, error) from None
    return path


def configured_storage_folder(workspace: Path) -> Path | None:
    """Read the local override. A missing setting uses Windows Downloads."""
    try:
        with (Path(workspace) / 'preferences.json').open(encoding='utf-8') as file:
            preferences = json.load(file)
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as error:
        raise _storage_error('Pengaturan folder penyimpanan tidak dapat dibaca.', error) from None
    if not isinstance(preferences, dict):
        raise StorageFolderError('Pengaturan folder penyimpanan tidak dapat dibaca.')
    value = preferences.get('storage_folder', '')
    return None if value == '' else validate_storage_folder(value, workspace)


def _storage_identities(path: Path) -> list[list[int]]:
    identities = []
    for component in (path, *path.parents):
        info = _ews_directory(component)
        if not info.st_ino:
            raise StorageFolderError('Folder penyimpanan tidak dapat diverifikasi.')
        identities.append([info.st_dev, info.st_ino])
    return identities


def snapshot_storage_folder(workspace, default):
    """Pin the selected root and its ancestors before the worker starts."""
    try:
        path = configured_storage_folder(workspace)
        if path is None:
            path = validate_storage_folder(str(default()), workspace)
        return {'path': str(path), 'identities': _storage_identities(path)}
    except (OSError, ValueError) as error:
        raise _storage_error('Folder penyimpanan tidak tersedia. Periksa Pengaturan.', error) from None


def publication_folder(workspace, override, default):
    """Recheck a captured output root at the publication boundary."""
    if isinstance(override, dict):
        message = 'Folder penyimpanan berubah sejak pekerjaan dimulai.'
        try:
            if set(override) != {'path', 'identities'}:
                raise ValueError('Invalid storage snapshot')
            path = validate_storage_folder(override['path'], workspace)
            if _storage_identities(path) == override['identities']:
                return path
        except (OSError, ValueError) as error:
            raise _storage_error(message, error) from None
        raise StorageFolderError(message)
    return default() if override is None else validate_storage_folder(
        str(override) if isinstance(override, Path) else override, workspace)


@contextmanager
def held_storage_folder(workspace, snapshot, default):
    """Keep the authorized directory chain open across the caller's I/O."""
    path = publication_folder(workspace, snapshot, default)
    if not isinstance(snapshot, dict):
        yield path
        return
    identities = dict(zip((path, *path.parents), map(tuple, snapshot['identities']), strict=True))
    with DirectoryGuard() as guard:
        try:
            guard.include(identities)
        except (OSError, ValueError) as error:
            raise _storage_error('Folder penyimpanan berubah sejak pekerjaan dimulai.', error) from None
        yield path


def safe_taxpayer_name(name: str, max_length: int = 100) -> str:
    if not isinstance(name, str) or not name.strip() or not name.rstrip(' .'):
        raise ValueError('Nama WP is missing; retain the local job instead of inventing a folder name')
    if all(ord(char) < 32 for char in name) or max_length < 1:
        raise ValueError('Nama WP or maximum folder length is invalid')
    result = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', '_', name)
    result = result[:max_length].rstrip(' .')
    if not result:
        raise ValueError('Nama WP cannot be used as a Windows folder component')
    return result
