"""Download the supported original tax workbooks from one bound EWS case."""
from collections import Counter
import contextlib
from dataclasses import dataclass, field
import hashlib
import io
import os
from pathlib import Path
import re
import stat
import tempfile
import time
import uuid
from urllib.parse import urlsplit
# The package reader bounds the UTF-8 XML and rejects declarations before parsing.
import xml.etree.ElementTree as ElementTree  # nosec B405
from zipfile import BadZipFile, ZIP_DEFLATED, ZIP_STORED, ZipFile
from zlib import error as ZlibError

from coretax_browser import CaptureCancelled
from coretax_transport import system_ca_manager

from . import diagnostics
from .events import Progress
from .interaction import replacement_consent
from .profile_lifecycle import temporary_profile
from .auth import AuthBlocked, try_saved_login
from .credentials import LOGIN_ORIGIN
from .kkp_catalog import load_catalog, load_bundled_catalog
from .kkp_monitor import _MAX_CASE_ROWS, read_monitor, write_monitor as _write_monitor
from .kkp_plan import TAXES, format_period_label
from .paths import (EWS_ORIGIN, KKP_EWS_MONITOR, KKP_EWS_OUTPUT_FOLDER, kkp_ews_case_parts,
                    downloads_folder, kkp_ews_output, kkp_ews_scope, safe_taxpayer_name,
                     publication_folder, reject_windows_device_component)


_MAX_MYTASK_PAGES = 20
_MAX_MYTASK_CASES = 500
_MAX_MYTASK_PAGE_SIZE = 100
_MYTASK_BYTE_LIMIT = 4 * 1024 * 1024
_SUMMARY_BYTE_LIMIT = 8 * 1024 * 1024
_MYTASK_URL = f'{EWS_ORIGIN}/mytask'
_MAX_WORKBOOK_BYTES = 128 * 1024 * 1024
_REQUEST_TIMEOUT_MS = 60_000
_WORKBOOK_READ_TIMEOUT_MS = 300_000
_TRANSIENT_WINDOWS_ERRORS = (5, 32)
_LOCK_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.3, 0.5, 0.5, 0.5, 0.5, 0.5)
_UNBLOCK_RETRY_DELAYS = (0.05, 0.1, 0.2, 0.3, 0.5)
_MAX_UNBLOCK_RETRY_FAILURES = 3
_MAX_DOWNLOAD_RETRIES = 8
_DOWNLOAD_RETRY_DELAY = 0.5
_XLSM_WORKBOOK_TYPE = 'application/vnd.ms-excel.sheet.macroEnabled.main+xml'
_CONTENT_TYPES_NS = '{http://schemas.openxmlformats.org/package/2006/content-types}'
_PACKAGE_REL_NS = '{http://schemas.openxmlformats.org/package/2006/relationships}'
_OFFICE_DOCUMENT_REL = 'http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument'
_WORKBOOK_NS = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
# The generator catalog owns the eligible SPT types and object labels.
# These aliases translate the EWS vocabulary, not a second independent list
# of eligible taxes. Shared PPh 26 and Badan currencies must not be guessed.
_GROUP_ROUTES = {
    'rupiah': ('SPT Badan', 'PPh Badan'),
    'dolar': ('SPT Badan', 'PPh Badan'),
    'pph21': ('SPT PPh 21', 'PPh Pasal 21'),
    'unifikasi': ('SPT PPh Unifikasi', 'PPh Unifikasi'),
    'ppn': ('SPT PPN', 'PPN'),
}
_ARTICLE_ROUTES = {
    '15': ('SPT PPh 15', 'PPh Pasal 15'),
    '15 final': ('SPT PPh 15', 'PPh Pasal 15 Final'),
    '19 final': ('SPT PPh 19', 'PPh Pasal 19 Final'),
    '21': ('SPT PPh 21', 'PPh Pasal 21'),
    '21 final': ('SPT PPh 21', 'PPh Pasal 21 Final'),
    '22': ('SPT PPh 22', 'PPh Pasal 22'),
    '22 final': ('SPT PPh 22', 'PPh Pasal 22 Final'),
    '23': ('SPT PPh 23', 'PPh Pasal 23'),
    '26': ('SPT PPh 26', 'PPh Pasal 26'),
    '4 ayat (2) final': ('SPT PPh 4 ayat 2', 'PPh Pasal 4 ayat 2 Final'),
}


def _caption(value):
    return ' '.join(value.casefold().split())


def _object_route(kind, label):
    normalized = _caption(label)
    article = re.fullmatch(r'pajak (?:penghasilan )?pasal (.+)', normalized)
    if article and article[1] in _ARTICLE_ROUTES:
        return _ARTICLE_ROUTES[article[1]]
    if kind == 'ppn' and normalized.startswith('pajak penjualan atas barang mewah'):
        return 'SPT PPN', 'PPnBM'
    return _GROUP_ROUTES[kind]


def _catalog_routes(catalog):
    if not catalog or set(_GROUP_ROUTES) != set(TAXES):
        raise EwsRefused('catalog')
    routes = {}
    def add(label, route):
        key = _caption(label)
        # A future ambiguous catalog label is never routed by iteration order.
        if key in routes and routes[key] != route:
            routes[key] = None
        else:
            routes[key] = route

    for kind, worksheets in catalog.items():
        if kind not in TAXES:
            raise EwsRefused('catalog')
        add(TAXES[kind], _GROUP_ROUTES[kind])
        for worksheet, objects in worksheets.items():
            if kind in ('rupiah', 'dolar', 'ppn'):
                add(worksheet, _object_route(kind, worksheet))
            if kind in ('rupiah', 'dolar'):
                label = _caption(worksheet)
                if label.startswith('kertas kerja '):
                    add(label.removeprefix('kertas kerja '), _GROUP_ROUTES[kind])
                if label == 'kertas kerja pph badan sektor umum, perdagangan, dan jasa':
                    add('pph badan sektor general, trading, and service corporate income tax',
                        _GROUP_ROUTES[kind])
            for label in objects:
                route = _object_route(kind, label)
                add(label, route)
                article = re.fullmatch(r'pajak (?:penghasilan )?pasal (.+)', _caption(label))
                if article and article[1] in _ARTICLE_ROUTES:
                    suffix = article[1]
                    for prefix in ('pph ', 'pph pasal ', 'spt pph '):
                        add(prefix + suffix, route)
                    # A final-only catalog object may be captioned without
                    # the redundant word Final by EWS.
                    if suffix == '19 final':
                        add('pph pasal 19', route)
                        add('pph 19', route)
                    if suffix == '4 ayat (2) final':
                        for alias in ('4 ayat 2', '4 ayat (2)', '4(2)', '4 (2)'):
                            for prefix in ('pph ', 'pph pasal ', 'spt pph '):
                                add(prefix + alias, route)
                                add(prefix + alias + ' final', route)
                        add('pph pasal 4 ayat (2) final income tax', route)
                    if suffix == '23':
                        add('pph pasal 23 income tax article 23', route)
    if {'rupiah', 'dolar'} & catalog.keys():
        for alias in ('pph badan', 'spt pph badan', 'spt badan'):
            add(alias, _GROUP_ROUTES['rupiah'])
    if 'pph21' in catalog:
        add('pph pasal 21/26', _GROUP_ROUTES['pph21'])
        add('spt pph 21/26', _GROUP_ROUTES['pph21'])
    if 'unifikasi' in catalog:
        add('pph unifikasi', _GROUP_ROUTES['unifikasi'])
        add('spt pph unifikasi', _GROUP_ROUTES['unifikasi'])
    if 'ppn' in catalog:
        for alias in ('ppn', 'spt ppn', 'pajak pertambahan nilai', 'ppn value added tax'):
            add(alias, _GROUP_ROUTES['ppn'])
        if any(_caption(obj).startswith('pajak penjualan atas barang mewah')
               for objects in catalog['ppn'].values() for obj in objects):
            for alias in ('ppnbm', 'pajak penjualan atas barang mewah', 'ppn bm'):
                add(alias, ('SPT PPN', 'PPnBM'))
    return routes



class EwsRefused(RuntimeError):
    """A fixed failure category that never includes case data."""


@dataclass(frozen=True)
class EwsCase:
    url: str = field(repr=False)
    case_uuid: str = field(repr=False)
    case_id: str = field(repr=False)

    @classmethod
    def parse(cls, url):
        try:
            case_uuid, case_id = kkp_ews_case_parts(url)
        except ValueError:
            raise EwsRefused('case_link') from None
        return cls(url, case_uuid, case_id)

    @property
    def detail_path(self):
        return f'/api/v1/detail-assignment/{self.case_id}'


@dataclass(frozen=True)
class EwsWorkbook:
    filename: str = field(repr=False)
    folder: str
    tax: str
    period: str = field(default='', repr=False)
    saved_name: str = field(default='', repr=False)
    period_parsed: bool = field(default=False, repr=False)
    row_id: str = field(default='', repr=False)
    collision_suffixed: bool = field(default=False, repr=False)


@dataclass(frozen=True)
class EwsUpload:
    row_id: str = field(repr=False)
    folder: str
    saved_name: str = field(repr=False)
    path: Path = field(repr=False)
    fingerprint: tuple = field(repr=False)
    directories: tuple = field(repr=False)


def _filename(value):
    if (not isinstance(value, str) or not value.lower().endswith('.xlsm')
            or len(value) <= len('.xlsm') or re.search(r'[<>:"/\\|?*\x00-\x1f\x7f\ud800-\udfff]', value)
            or len(value.encode('utf-16-le')) > 510):
        raise EwsRefused('original_filename')
    try:
        reject_windows_device_component(value)
    except ValueError:
        raise EwsRefused('original_filename') from None
    return value


def _verified_inventory_rows(case, packet):
    result = packet.get('result') if isinstance(packet, dict) else None
    case_uuid = result.get('caseID') if isinstance(result, dict) else None
    if not isinstance(case_uuid, str) or case_uuid.casefold() != case.case_uuid.casefold():
        raise EwsRefused('case_binding')
    excel = result.get('excelfiles')
    rows = excel.get('ewsfiles') if isinstance(excel, dict) else None
    if not isinstance(rows, list) or len(rows) > _MAX_CASE_ROWS:
        raise EwsRefused('case_inventory')
    return rows


def _assign_saved_names(rows):
    """Derive Windows-safe on-disk filenames from parsed Masa Pajak labels."""
    used = {}
    groups = {}
    for index, row in enumerate(rows):
        if row.period_parsed:
            groups.setdefault((row.folder, row.period.casefold()), []).append(index)
        else:
            used.setdefault(row.folder, set()).add(row.filename.upper())
    assigned = [row.filename for row in rows]
    collision_suffixed = [False] * len(rows)
    for (folder, _), indices in groups.items():
        folder_used = used.setdefault(folder, set())
        distinct_taxes = len({rows[i].tax for i in indices}) > 1
        for index in indices:
            row = rows[index]
            stem = f'{row.period} - {row.tax}' if distinct_taxes else row.period
            candidate = f'{stem}.xlsm'
            suffix = 2
            while candidate.upper() in folder_used:
                candidate = f'{stem} ({suffix}).xlsm'
                suffix += 1
                collision_suffixed[index] = True
            assigned[index] = _filename(candidate)
            folder_used.add(candidate.upper())
    return [EwsWorkbook(row.filename, row.folder, row.tax, row.period, name, row.period_parsed,
                        getattr(row, 'row_id', ''), collision_suffixed[index])
            for index, (row, name) in enumerate(zip(rows, assigned))]


def plan_ews_downloads(case, packet, *, catalog=None):
    rows = _verified_inventory_rows(case, packet)
    # The EWS request identifies a file by filename alone, so rows
    # outside the requested tax groups also count towards ambiguity.
    originals = Counter(row['originFile'].casefold() for row in rows
                        if isinstance(row, dict) and isinstance(row.get('originFile'), str))
    catalog = load_bundled_catalog() if catalog is None else catalog
    routes = _catalog_routes(catalog)
    planned, destinations = [], set()
    pending = 0
    for row in rows:
        caption = row.get('ewsTypeName') if isinstance(row, dict) else None
        if not isinstance(caption, str) or not caption.strip():
            raise EwsRefused('case_inventory')
        caption = _caption(caption)
        if caption not in routes:
            continue
        tax = routes[caption]
        if tax is None:
            raise EwsRefused('catalog')
        original = row.get('originFile')
        if original is None or original == '':
            pending += 1
            continue
        filename = _filename(original)
        folder, tax_label = tax
        key = (folder, filename.upper())
        if originals[filename.casefold()] != 1 or key in destinations:
            raise EwsRefused('filename_collision')
        destinations.add(key)
        period, parsed = _parse_row_period(row.get('taxPeriodCode'))
        row_id = row.get('_id')
        if not isinstance(row_id, str):
            row_id = ''
        planned.append(EwsWorkbook(filename, folder, tax_label, period, filename, parsed, row_id))
    return _assign_saved_names(planned), pending


def _plain_directory(path):
    try:
        info = path.lstat()
    except OSError:
        raise EwsRefused('upload_folder') from None
    if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
        raise EwsRefused('upload_folder')
    return path


def _upload_file(path):
    try:
        info = path.lstat()
    except OSError:
        raise EwsRefused('upload_missing') from None
    if (not stat.S_ISREG(info.st_mode) or stat.S_ISLNK(info.st_mode)
            or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
            or not 0 < info.st_size <= _MAX_WORKBOOK_BYTES):
        raise EwsRefused('upload_missing')
    return path


def plan_ews_uploads(case, packet, folder, *, downloads, scope, catalog=None):
    """Bind local KKP files in the selected folder to the bound EWS upload rows."""
    _result, status_update, field_name, case_type = _upload_case_state(case, packet)
    base = _upload_scope_folder(folder, downloads, scope)
    planned, pending = plan_ews_downloads(case, packet, catalog=catalog)
    if pending:
        raise EwsRefused('upload_pending')
    if not planned:
        raise EwsRefused('upload_empty')
    if any(row.collision_suffixed for row in planned):
        raise EwsRefused('upload_ambiguous')
    required_sheet = '0_0' if case_type == 'TAX_SUPERVISORY' else None
    base_directories = _upload_directories(base)
    uploads, seen = [], set()
    for row in planned:
        uploads.append(_planned_upload(base, row, seen, required_sheet, base_directories))
    return uploads, status_update, field_name


def _upload_case_state(case, packet):
    result = packet.get('result') if isinstance(packet, dict) else None
    if not isinstance(result, dict):
        raise EwsRefused('upload_inventory')
    _verified_inventory_rows(case, packet)
    status_update = result.get('statusUpdate')
    if status_update not in ('FIRST_UPDATE', 'FINAL_UPDATE'):
        raise EwsRefused('upload_state')
    field_name = 'firstFile' if status_update == 'FIRST_UPDATE' else 'finalFile'
    case_type = result.get('caseTypeEws')
    if (not isinstance(case_type, str) or not case_type or len(case_type) > 64
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in case_type)):
        raise EwsRefused('upload_state')
    target_role = result.get('targetRole')
    if type(target_role) is not int or target_role == 0:
        raise EwsRefused('upload_role')
    return result, status_update, field_name, case_type


def _upload_base_folder(folder):
    if isinstance(folder, os.PathLike):
        folder = os.fspath(folder)
    try:
        base = Path(folder)
    except (TypeError, ValueError):
        raise EwsRefused('upload_folder') from None
    if (not isinstance(folder, str) or not folder or len(folder) > 4096
            or '\x00' in folder or not base.is_absolute()):
        raise EwsRefused('upload_folder')
    from .output import _safe_path

    try:
        return _plain_directory(_safe_path(base))
    except (OSError, ValueError):
        raise EwsRefused('upload_folder') from None


def _upload_scope_folder(folder, downloads, scope):
    base = _upload_base_folder(folder)
    try:
        verified = kkp_ews_scope(Path(downloads), scope)
    except (OSError, TypeError, ValueError):
        raise EwsRefused('upload_scope') from None
    expected = Path(os.path.abspath(verified / KKP_EWS_OUTPUT_FOLDER))
    if os.path.normcase(str(base)) != os.path.normcase(str(expected)):
        raise EwsRefused('upload_scope')
    return base


def _upload_directories(path):
    from .output import _include_directories

    directories = {}
    try:
        _include_directories(directories, path)
    except (OSError, ValueError):
        raise EwsRefused('upload_folder') from None
    return directories


def _inspect_upload_file(path, required_sheet):
    from .output_windows import locked_file

    try:
        with locked_file(path) as stream:
            info = os.fstat(stream.fileno())
            if not 0 < info.st_size <= _MAX_WORKBOOK_BYTES:
                raise EwsRefused('upload_missing')
            data = stream.read(_MAX_WORKBOOK_BYTES + 1)
            if len(data) != info.st_size:
                raise EwsRefused('upload_missing')
    except EwsRefused:
        raise
    except (OSError, ValueError):
        raise EwsRefused('upload_workbook') from None
    _verify_macro_workbook_bytes(data, required_sheet=required_sheet)
    digest = hashlib.sha256(data).hexdigest()
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest)


def _planned_upload(base, row, seen, required_sheet, base_directories):
    from .output import _include_directories

    row_id = row.row_id
    if (not isinstance(row_id, str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,128}', row_id)
            or row_id in seen):
        raise EwsRefused('upload_inventory')
    seen.add(row_id)
    directories = dict(base_directories)
    try:
        folder_path = _plain_directory(base / row.folder)
        _include_directories(directories, folder_path)
    except (EwsRefused, OSError, ValueError):
        raise EwsRefused('upload_missing') from None
    target = _upload_file(folder_path / row.saved_name)
    try:
        fingerprint = _inspect_upload_file(target, required_sheet)
    except EwsRefused:
        raise EwsRefused('upload_workbook') from None
    return EwsUpload(row_id, row.folder, row.saved_name, target, fingerprint,
                     tuple(sorted(directories.items())))


class EwsManualLoginRequired(AuthBlocked):
    """The exact EWS page needs a visible login."""


def _ews_url_origin(url):
    parts = urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}', parts.path


def _document_href(page):
    """Return the real main-frame href.

    Playwright's page.url can stay stale across an in-document SPA auth
    redirect (the EWS app replaces /mytask with /auth/login without a
    committed cross-document navigation), so readiness and login detection
    must read location.href directly. A destroyed context means a navigation
    is still settling; callers treat that as "not ready yet".
    """
    try:
        return page.evaluate('() => location.href')
    except Exception as error:
        if 'Execution context was destroyed' in str(error):
            return None
        raise


def _login_route(origin, path):
    """Classify auth routes.

    ``satu`` is the real Satu Kemenkeu login form where the saved credential
    can be filled. ``ews_auth`` is the EWS same-origin shell that bootstraps
    the client-side Satu redirect; no login form exists there, so the one-shot
    saved-login offer must not be consumed while it is showing.
    """
    if origin == LOGIN_ORIGIN:
        return 'satu'
    if origin == EWS_ORIGIN and path.startswith('/auth/'):
        return 'ews_auth'
    return None


def _offer_ews_login(page, account, on_login, check_cancel, allow_manual, state):
    if not state['offered']:
        state['offered'] = True
        # EWS uses the same Satu Kemenkeu credential. An empty account means
        # the compact tool dialog did not collect an identifier; fall back to
        # the sole saved login instead of skipping automatic sign-in.
        if try_saved_login(page, check_cancel, account=account or None):
            return True
        if not allow_manual:
            raise EwsManualLoginRequired('EWS manual login')
    if allow_manual and not state['notified']:
        on_login()
        state['notified'] = True
    return False


def _advance_ews_page(page, url, account, on_login, check_cancel, allow_manual, state):
    href = _document_href(page)
    if href is not None:
        origin, path = _ews_url_origin(href)
    else:
        origin, path = _ews_url_origin(page.url)
    route = _login_route(origin, path)
    if route == 'satu':
        return _offer_ews_login(page, account, on_login, check_cancel, allow_manual, state)
    if route == 'ews_auth':
        # The Satu transition is client-side and delayed; keep polling without
        # burning the single saved-login attempt before the form exists.
        return False
    if origin != EWS_ORIGIN:
        raise AuthBlocked('EWS origin')
    if path.startswith('/errors/'):
        raise AuthBlocked('EWS access')
    # The observed Satu callback returns to the EWS home page.
    if path == '/' and not state['reopened']:
        state['reopened'] = True
        page.goto(url, wait_until='domcontentloaded', timeout=30_000)
        return True
    return False


def _open_ews_page(page, url, ready, account, on_login, check_cancel, *,
                   wait_seconds, allow_manual):
    check_cancel()
    page.goto(url, wait_until='domcontentloaded', timeout=30_000)
    deadline = time.monotonic() + wait_seconds
    state = {'offered': False, 'notified': False, 'reopened': False}
    while time.monotonic() < deadline:
        check_cancel()
        if ready():
            return
        if _advance_ews_page(page, url, account, on_login, check_cancel, allow_manual, state):
            continue
        page.wait_for_timeout(250)
    href = _document_href(page)
    origin, path = _ews_url_origin(href if href is not None else page.url)
    if not allow_manual and _login_route(origin, path) is not None:
        raise EwsManualLoginRequired('EWS manual login')
    raise AuthBlocked('EWS login')


def open_ews_case(page, case, account, on_login, check_cancel, *, wait_seconds=300, allow_manual=True):
    """Follow the ordinary EWS/Satu login and return only on the exact case tab."""
    case_panel = page.get_by_role('tabpanel', name='Kertas Kerja', exact=True)
    _open_ews_page(page, case.url, lambda: page.url == case.url and case_panel.is_visible(),
                   account, on_login, check_cancel,
                   wait_seconds=wait_seconds, allow_manual=allow_manual)


def open_ews_mytask(page, account, on_login, check_cancel, *, wait_seconds=300, allow_manual=True):
    """Follow the ordinary EWS/Satu login and return only on the My Task page."""
    def ready():
        # Exact document href: the in-page JS gates require location.href to
        # equal the bound My Task URL, so trailing slashes, queries or
        # fragments are not a verified ready state.
        return _document_href(page) == _MYTASK_URL

    _open_ews_page(page, f'{EWS_ORIGIN}/mytask', ready, account, on_login, check_cancel,
                   wait_seconds=wait_seconds, allow_manual=allow_manual)


# The EWS client sends this cookie's decoded value in Authorization. The
# token, raw case response and download bytes stay within the owned browser.
_EWS_GET = r"""async ({caseUrl, path, filename, byteLimit, timeout, readTimeout}) => {
    if (location.href !== caseUrl) return {error: 'case_binding'};
    let token;
    try {
        const cookie = document.cookie.split('; ').find(value => value.startsWith('DJP-ACCESS-TOKEN='));
        token = cookie && decodeURIComponent(cookie.slice('DJP-ACCESS-TOKEN='.length).replace(/^"(.*)"$/, '$1'));
    } catch {
        return {error: 'session'};
    }
    if (!token || token.length > 16384 || /[\x00-\x1f\x7f]/.test(token)) return {error: 'session'};
    const url = new URL(path, location.origin);
    if (filename !== null) url.search = new URLSearchParams({filename, typeField: 'ORIGINAL'});
    const controller = new AbortController();
    let timer = setTimeout(() => controller.abort(), timeout);
    try {
        const response = await fetch(url, {method: 'GET', redirect: 'manual', credentials: 'same-origin',
            cache: 'no-store', signal: controller.signal, headers: {Authorization: token,
                Accept: filename === null ? 'application/json' : '*/*'}});
        if (response.status === 401 || response.status === 403) return {error: 'session'};
        if (response.url !== url.href || response.redirected || response.type === 'opaqueredirect') {
            return {error: 'response'};
        }
        if (filename !== null && [408, 429, 500, 502, 503, 504].includes(response.status)) {
            return {error: 'transient_response'};
        }
        if (response.status !== 200 || !response.body) return {error: 'response'};
        clearTimeout(timer);
        timer = setTimeout(() => controller.abort(), readTimeout);
        const reader = response.body.getReader();
        const chunks = [];
        let total = 0;
        while (true) {
            const {done, value} = await reader.read();
            if (done) break;
            total += value.byteLength;
            if (total > byteLimit) {
                await reader.cancel();
                return {error: 'size'};
            }
            chunks.push(value);
        }
        if (controller.signal.aborted) return {error: 'transport'};
        if (location.href !== caseUrl) return {error: 'case_binding'};
        if (!total) return {error: filename === null ? 'response' : 'transient_response'};
        const data = new Blob(chunks);
        if (filename === null) {
            const {result} = JSON.parse(await data.text(), (key, value, context) => {
                if (key !== 'taxYear') return value;
                // Require the original integer token, before binary64 rounding can hide a fraction.
                return /^[0-9]{4}$/.test(context?.source || '') && value >= 1900 && value <= 2100
                    ? value : null;
            });
            const files = result?.excelfiles?.ewsfiles;
            const bounded = (value, limit) => typeof value === 'string' && value.length <= limit ? value : null;
            const boundedInt = (value, low, high) => Number.isInteger(value) && value >= low && value <= high ? value : null;
            return {result: {caseID: result?.caseID,
                caseTypeEws: bounded(result?.caseTypeEws, 64),
                statusUpdate: bounded(result?.statusUpdate, 64),
                processUpload: boundedInt(result?.processUpload, 0, 100),
                targetRole: boundedInt(result?.targetRole, 0, 1000),
                excelfiles: {ewsfiles:
                Array.isArray(files) && files.length <= 2000
                    ? files.map(file => ({_id: bounded(file?._id, 128),
                        ewsTypeName: file?.ewsTypeName, originFile: file?.originFile,
                        taxYear: file?.taxYear ?? null, taxPeriodCode: file?.taxPeriodCode ?? null,
                        firstFile: bounded(file?.firstFile, 512), finalFile: bounded(file?.finalFile, 512)}))
                    : null}}};
        }
        const href = URL.createObjectURL(data);
        const anchor = document.createElement('a');
        try {
            anchor.href = href;
            anchor.download = filename;
            anchor.click();
        } finally {
            URL.revokeObjectURL(href);
        }
        return {download: href};
    } catch {
        return {error: 'transport'};
    } finally {
        clearTimeout(timer);
    }
}"""


# The upload POST stays inside the owned tab with the same session token. Only
# the boolean outcome returns; server messages and file bytes never do.
_EWS_UPLOAD = r"""async ({caseUrl, fileBase64, filename, id, field, statusUpdate, timeout, readTimeout}) => {
    if (location.href !== caseUrl) return {error: 'case_binding'};
    let token;
    try {
        const cookie = document.cookie.split('; ').find(value => value.startsWith('DJP-ACCESS-TOKEN='));
        token = cookie && decodeURIComponent(cookie.slice('DJP-ACCESS-TOKEN='.length).replace(/^"(.*)"$/, '$1'));
    } catch {
        return {error: 'session'};
    }
    if (!token || token.length > 16384 || /[\x00-\x1f\x7f]/.test(token)) return {error: 'session'};
    let bytes;
    try {
        const binary = atob(fileBase64);
        bytes = new Uint8Array(binary.length);
        for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
    } catch {
        return {error: 'file'};
    }
    const file = new File([bytes], filename, {type: 'application/vnd.ms-excel.sheet.macroEnabled.12'});
    const form = new FormData();
    form.append('file', file);
    form.append('id', id);
    form.append('field', field);
    form.append('statusUpdate', statusUpdate);
    const url = new URL('/api/v1/upload-assignment', location.origin);
    const controller = new AbortController();
    let timer = setTimeout(() => controller.abort(), timeout);
    try {
        const response = await fetch(url, {method: 'POST', redirect: 'manual', credentials: 'same-origin',
            cache: 'no-store', signal: controller.signal, body: form,
            headers: {Authorization: token, Accept: 'application/json'}});
        if (response.status === 401 || response.status === 403) return {error: 'session'};
        if (response.url !== url.href || response.redirected || response.type === 'opaqueredirect') {
            return {uncertain: true};
        }
        if (!response.ok) {
            if (response.status >= 400 && response.status < 500 &&
                ![408, 429].includes(response.status)) {
                return {rejected: true};
            }
            return {uncertain: true};
        }
        clearTimeout(timer);
        timer = setTimeout(() => controller.abort(), readTimeout);
        const reader = response.body && response.body.getReader();
        if (!reader) return {uncertain: true};
        const chunks = [];
        let total = 0;
        while (true) {
            const {done, value} = await reader.read();
            if (done) break;
            total += value.byteLength;
            if (total > 65536) {
                await reader.cancel();
                return {uncertain: true};
            }
            chunks.push(value);
        }
        if (controller.signal.aborted) return {uncertain: true};
        if (location.href !== caseUrl) return {uncertain: true};
        const merged = new Uint8Array(total);
        let offset = 0;
        for (const chunk of chunks) {
            merged.set(chunk, offset);
            offset += chunk.byteLength;
        }
        const text = new TextDecoder().decode(merged);
        let body;
        try {
            body = JSON.parse(text);
        } catch {
            return {uncertain: true};
        }
        if (body?.success === true) return {success: true};
        if (body?.success === false) return {rejected: true};
        return {uncertain: true};
    } catch {
        return {uncertain: true};
    } finally {
        clearTimeout(timer);
    }
}"""


_EWS_MYTASK = r"""async ({caseUrl, page, pageSize, byteLimit, timeout}) => {
    if (location.href !== caseUrl) return {error: 'case_binding'};
    let token;
    try {
        const cookie = document.cookie.split('; ').find(value => value.startsWith('DJP-ACCESS-TOKEN='));
        token = cookie && decodeURIComponent(cookie.slice('DJP-ACCESS-TOKEN='.length).replace(/^"(.*)"$/, '$1'));
    } catch {
        return {error: 'session'};
    }
    if (!token || token.length > 16384 || /[\x00-\x1f\x7f]/.test(token)) return {error: 'session'};
    const url = new URL('/api/v1/my-task?page=' + page + '&pageSize=' + pageSize + '&filtered=[]', location.origin);
    const controller = new AbortController();
    let timer = setTimeout(() => controller.abort(), timeout);
    try {
        const response = await fetch(url, {method: 'GET', redirect: 'manual', credentials: 'same-origin',
            cache: 'no-store', signal: controller.signal, headers: {Authorization: token, Accept: 'application/json'}});
        if (response.status === 401 || response.status === 403) return {error: 'session'};
        if (response.url !== url.href || response.redirected || response.type === 'opaqueredirect') {
            return {error: 'response'};
        }
        if (response.status !== 200 || !response.body) return {error: 'response'};
        const reader = response.body.getReader();
        const chunks = [];
        let total = 0;
        while (true) {
            const {done, value} = await reader.read();
            if (done) break;
            total += value.byteLength;
            if (total > byteLimit) {
                await reader.cancel();
                return {error: 'size'};
            }
            chunks.push(value);
        }
        if (controller.signal.aborted) return {error: 'transport'};
        if (location.href !== caseUrl) return {error: 'case_binding'};
        if (!total) return {error: 'response'};
        const data = JSON.parse(await new Blob(chunks).text());
        return {
            result: Array.isArray(data?.result)
                ? data.result.map(item => ({caseID: item?.caseID, caseId: item?._id,
                    caseStatus: item?.caseStatus, assignmentDocNumber: item?.assignmentDocNumber}))
                : null,
            totalPages: data?.totalPages,
            totalRows: data?.totalRows,
        };
    } catch {
        return {error: 'transport'};
    } finally {
        clearTimeout(timer);
    }
}"""

_EWS_CASE_SUMMARY = r"""async ({caseUrl, path, byteLimit, timeout}) => {
    if (location.href !== caseUrl) return {error: 'case_binding'};
    let token;
    try {
        const cookie = document.cookie.split('; ').find(value => value.startsWith('DJP-ACCESS-TOKEN='));
        token = cookie && decodeURIComponent(cookie.slice('DJP-ACCESS-TOKEN='.length).replace(/^"(.*)"$/, '$1'));
    } catch {
        return {error: 'session'};
    }
    if (!token || token.length > 16384 || /[\x00-\x1f\x7f]/.test(token)) return {error: 'session'};
    const url = new URL(path, location.origin);
    const controller = new AbortController();
    let timer = setTimeout(() => controller.abort(), timeout);
    try {
        const response = await fetch(url, {method: 'GET', redirect: 'manual', credentials: 'same-origin',
            cache: 'no-store', signal: controller.signal, headers: {Authorization: token, Accept: 'application/json'}});
        if (response.status === 401 || response.status === 403) return {error: 'session'};
        if (response.url !== url.href || response.redirected || response.type === 'opaqueredirect') {
            return {error: 'response'};
        }
        if (response.status !== 200 || !response.body) return {error: 'response'};
        const reader = response.body.getReader();
        const chunks = [];
        let total = 0;
        while (true) {
            const {done, value} = await reader.read();
            if (done) break;
            total += value.byteLength;
            if (total > byteLimit) {
                await reader.cancel();
                return {error: 'size'};
            }
            chunks.push(value);
        }
        if (controller.signal.aborted) return {error: 'transport'};
        if (location.href !== caseUrl) return {error: 'case_binding'};
        if (!total) return {error: 'response'};
        const data = JSON.parse(await new Blob(chunks).text());
        const result = data?.result;
        const files = result?.excelfiles?.ewsfiles;
        return {
            caseID: result?.caseID ?? null,
            taxpayerName: result?.taxpayer?.taxpayerName ?? null,
            tin: result?.taxpayer?.tin ?? null,
            taxYear: result?.wpfiles?.taxYear ?? null,
            workbookYears: Array.isArray(files) && files.length <= 2000
                ? files.map(file => file?.taxYear ?? null)
                : null,
        };
    } catch {
        return {error: 'transport'};
    } finally {
        clearTimeout(timer);
    }
}"""


def parse_ews_period(value):
    """Interpret MMMMYYYY or MMYYYY-MMYYYY as a bounded tax period."""
    if not isinstance(value, str):
        raise EwsRefused('period')
    text = value.strip()
    compact = re.fullmatch(r'([0-9]{2})([0-9]{2})([0-9]{4})', text)
    split = re.fullmatch(r'([0-9]{2})([0-9]{4})[ \t]*-[ \t]*([0-9]{2})([0-9]{4})', text)
    if compact:
        first_month, last_month, first_year = map(int, compact.groups())
        last_year = first_year
    elif split:
        first_month, first_year, last_month, last_year = map(int, split.groups())
    else:
        raise EwsRefused('period')
    if not (1 <= first_month <= 12 and 1 <= last_month <= 12
            and 1900 <= first_year <= last_year <= 2100):
        raise EwsRefused('period')
    distance = (last_year - first_year) * 12 + last_month - first_month
    if not 0 <= distance < 12:
        raise EwsRefused('period')
    return (first_year, first_month), (last_year, last_month)


def _parse_row_period(value):
    """Parse a bound EWS row taxPeriodCode into (label, parsed_flag)."""
    if not isinstance(value, str):
        return '', False
    text = value.strip()
    if (not text or len(text) > 64
            or any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in text)):
        return '', False
    try:
        (first_year, first_month), (last_year, last_month) = parse_ews_period(text)
    except EwsRefused:
        return text, False
    return format_period_label(first_year, first_month, last_year, last_month), True


# Extract only bounded labelled case metadata inside the owned page. Never
# return whole page text, scan filenames, or guess undocumented API fields.
_EWS_SCOPE = r"""({caseUrl}) => {
    if (location.href !== caseUrl) return {error: 'case_binding'};
    const text = document.body?.innerText || '';
    if (text.length > 262144) return {error: 'metadata'};
    const fields = {periods: [], npwps: [], names: []};
    // Existing labelled rendered text, plus the Informasi Penugasan
    // readonly/disabled input layout. Input values are not in innerText.
    const labels = /^(Periode|NPWP(?:[ \t]+(?:Wajib Pajak|16 Digit))?|Nama[ \t]+(?:WP|Wajib Pajak))(?:(?:[ \t]*:[ \t]*|[ \t]+)(.*))?$/i;
    const exactLabel = /^(Periode|NPWP(?:[ \t]+(?:Wajib Pajak|16 Digit))?|Nama[ \t]+(?:WP|Wajib Pajak))[ \t]*:?$/i;
    const fieldKey = label => label.toLowerCase() === 'periode' ? 'periods'
        : label.toLowerCase().startsWith('npwp') ? 'npwps' : 'names';
    const visible = node => {
        if (!node || !node.getClientRects().length) return false;
        const rect = node.getBoundingClientRect();
        if (rect.width <= 0 || rect.height <= 0) return false;
        return node.checkVisibility
            ? node.checkVisibility({checkOpacity: true, checkVisibilityCSS: true})
            : getComputedStyle(node).visibility === 'visible';
    };
    // Keep working-paper row periods out of the case-period candidates. Other
    // tables can still carry case metadata, and identity parsing keeps its full scope.
    const workbookTables = Array.from(document.querySelectorAll('[role="tabpanel"]'))
        .filter(panel => {
            const label = panel.getAttribute('aria-label') ||
                document.getElementById(panel.getAttribute('aria-labelledby') || '')?.innerText || '';
            return label.trim() === 'Kertas Kerja' && visible(panel);
        }).flatMap(panel => Array.from(panel.querySelectorAll('table')).filter(table =>
            visible(table) && Array.from(table.querySelectorAll('thead th,thead td')).some(cell =>
                visible(cell) && (cell.innerText || '').trim() === 'Informasi Kertas Kerja')));
    const inWorkbookTable = element => workbookTables.some(table => table.contains(element));
    let caseText = text;
    for (const table of workbookTables) {
        const tableText = (table.innerText || '').trim();
        const start = tableText ? caseText.indexOf(tableText) : -1;
        if (start < 0 || caseText.lastIndexOf(tableText) !== start) return {error: 'metadata'};
        // Leave a gap beyond the four-line label lookahead.
        caseText = caseText.slice(0, start) + '\n\n\n\n\n' + caseText.slice(start + tableText.length);
    }
    const exact = node => exactLabel.exec((node?.textContent || '').trim());
    const inputs = node => node.matches('input') ? [node] : Array.from(node.querySelectorAll('input'));
    // Prefer a semantic HTML label association. Otherwise only inspect the
    // immediately adjacent control-only sibling of an exact label wrapper.
    // Never use a row's arbitrary input order or search the rest of the page.
    const associated = node => {
        if (node instanceof HTMLLabelElement && (node.htmlFor || node.control)) {
            return [node.control];
        }
        let owner = node;
        for (let depth = 0; owner && depth < 3 && exact(owner); depth++, owner = owner.parentElement) {
            const inside = inputs(owner);
            if (inside.length) return inside;
            const sibling = owner.nextElementSibling;
            if (sibling && !(sibling.innerText || '').trim()) {
                const nearby = inputs(sibling);
                if (nearby.length) return nearby;
            }
        }
        return [];
    };
    const bindingMatches = (control, key) => {
        const matchesKey = text => {
            const match = exactLabel.exec((text || '').trim());
            return match && fieldKey(match[1]) === key;
        };
        if (control.id && document.querySelectorAll('#' + CSS.escape(control.id)).length !== 1) return false;
        if (Array.from(control.labels || []).some(label => !visible(label) || !matchesKey(label.innerText))) return false;
        const ariaLabel = control.getAttribute('aria-label');
        if (ariaLabel !== null && !matchesKey(ariaLabel)) return false;
        const labelledBy = control.getAttribute('aria-labelledby');
        if (labelledBy !== null) {
            const ids = labelledBy.trim().split(/\s+/);
            if (!labelledBy.trim() || ids.length > 4 || ids.some(id => {
                const label = document.getElementById(id);
                return !label || document.querySelectorAll('#' + CSS.escape(id)).length !== 1 ||
                    !visible(label) || !matchesKey(label.innerText);
            })) return false;
        }
        return true;
    };
    const candidates = document.querySelectorAll('label,div,span,p,dt,th,td,strong,b');
    if (candidates.length > 16384) return {error: 'metadata'};
    const formLabels = new Set();
    const formKeys = new Set();
    const owners = new Map();
    for (const node of candidates) {
        const label = exact(node);
        if (!label || !visible(node) || !exactLabel.test((node.innerText || '').trim())) continue;
        // Process the innermost exact label, except a semantic label that
        // owns its input and happens to wrap a styled text element.
        if (!(node instanceof HTMLLabelElement) &&
            Array.from(node.children).some(child => exact(child) && visible(child))) continue;
        if (Array.from(formLabels).some(parent => parent.contains(node))) continue;
        const key = fieldKey(label[1]);
        if (key === 'periods' && inWorkbookTable(node)) continue;
        const controls = associated(node);
        if (!controls.length) continue;
        formLabels.add(node);
        formKeys.add(key);
        const control = controls.length === 1 ? controls[0] : null;
        let value = '';
        if (control instanceof HTMLInputElement && visible(control) && bindingMatches(control, key) &&
            (control.type === 'text' || (key === 'npwps' && control.type === 'tel')) &&
            (control.readOnly || control.matches(':disabled'))) {
            const previous = owners.get(control);
            if (previous && previous !== key) {
                fields[previous].push('');
            } else {
                owners.set(control, key);
                value = control.value.trim();
            }
        }
        if (fields[key].length >= 64 || value.length > 256) return {error: 'metadata'};
        fields[key].push(value);
    }
    const formIdentity = formKeys.has('npwps') || formKeys.has('names');
    // If either identity is represented by an input, require both to come
    // from independently bound controls. Do not combine unrelated body text
    // with one verified field to create a taxpayer destination.
    if (formIdentity) {
        formKeys.add('npwps');
        formKeys.add('names');
    }
    // A second visible text label outside the bound controls is unresolved.
    // Count unbound period labels too, so inline layout cannot hide a present label.
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    let count = 0;
    let periodTextLabels = 0;
    let node;
    while ((node = walker.nextNode())) {
        if (++count > 32768) return {error: 'metadata'};
        const element = node.parentElement;
        if (!element || !visible(element) ||
            Array.from(formLabels).some(label => label.contains(node))) continue;
        for (const line of node.textContent.split(/\r?\n/)) {
            const match = labels.exec(line.trim());
            if (!match) continue;
            const key = fieldKey(match[1]);
            if (key === 'periods') {
                if (inWorkbookTable(element)) continue;
                if (++periodTextLabels > 64) return {error: 'metadata'};
            }
            if (formKeys.has(key)) {
                if (fields[key].length >= 64) return {error: 'metadata'};
                fields[key].push('');
            }
        }
    }
    for (const [periodOnly, rendered] of [[false, text], [true, caseText]]) {
        const lines = rendered.split(/\r?\n/).map(line => line.trim());
        for (let i = 0; i < lines.length; i++) {
            const match = labels.exec(lines[i]);
            if (!match) continue;
            const key = fieldKey(match[1]);
            if ((key === 'periods') !== periodOnly || formKeys.has(key)) continue;
            const values = fields[key];
            let value = (match[2] || '').trim();
            if (!value) {
                let j = i + 1;
                while (j < lines.length && j <= i + 4 && !lines[j]) j++;
                if (j < lines.length && j <= i + 4 && !labels.test(lines[j])) value = lines[j];
            }
            if (values.length >= 64 || value.length > 256) return {error: 'metadata'};
            values.push(value);
        }
    }
    if (!formKeys.has('periods') && periodTextLabels > fields.periods.length) fields.periods.push('');
    return {...fields, source: formKeys.size ? 'form_controls' : 'labels'};
}"""


def _metadata_field(values, parser):
    """Classify a bounded field without retaining diagnostics containing its value."""
    if values is None or values == []:
        return 'missing', None
    if (not isinstance(values, list) or len(values) > 64
            or any(not isinstance(value, str) or len(value) > 256 for value in values)):
        return 'malformed', None
    if any(not value.strip() for value in values):
        return 'empty', None
    try:
        parsed = {parser(value) for value in values}
    except EwsRefused:
        if parser is _case_npwp:
            if all(re.fullmatch(r'[0-9]{15}', value.strip()) for value in values):
                return 'legacy_15_digits', None
            if all(re.fullmatch(r'[0-9. \-]+', value.strip())
                   and len(re.sub(r'[^0-9]', '', value)) == 16
                   and not re.fullmatch(r'[0-9]{16}', value.strip()) for value in values):
                return 'formatted_16_digits', None
        return 'invalid_format', None
    # Distinct names may sanitize to the same Windows folder component.
    # That collision is not proof of a unique taxpayer identity.
    if len(parsed) != 1 or (parser is _case_name and len({value.strip() for value in values}) != 1):
        return 'ambiguous', None
    return 'verified', next(iter(parsed))


def _case_npwp(value):
    # The SPT output contract uses an explicit 16-digit NPWP. Do not infer
    # a missing digit or convert a legacy 15-digit identifier speculatively.
    if not isinstance(value, str) or not re.fullmatch(r'[0-9]{16}', value.strip()):
        raise EwsRefused('taxpayer')
    return value.strip()


def _case_name(value):
    if (not isinstance(value, str) or not 0 < len(value.strip()) <= 256
            or any(ord(ch) < 32 or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)
            or not any(ch.isalnum() for ch in value)):
        raise EwsRefused('taxpayer')
    try:
        return safe_taxpayer_name(value.strip())
    except ValueError:
        raise EwsRefused('taxpayer') from None


def _metadata_fields(metadata):
    return (_metadata_field(metadata.get('npwps'), _case_npwp),
            _metadata_field(metadata.get('names'), _case_name),
            _metadata_field(metadata.get('periods'), parse_ews_period))


def _workbook_tax_year(rows):
    years = set()
    for row in rows:
        year = row.get('taxYear') if isinstance(row, dict) else None
        if type(year) is not int or not 1900 <= year <= 2100:
            raise EwsRefused('period')
        years.add(year)
    if len(years) != 1:
        raise EwsRefused('period')
    return years.pop()


def _scope_from_fields(downloads, fields, *, workbook_rows=None):
    (npwp_state, npwp), (name_state, name), (period_state, period) = fields
    if npwp_state != 'verified' or name_state != 'verified':
        raise EwsRefused('taxpayer')
    if period_state == 'verified':
        year = period[0][0]
    elif period_state == 'missing' and workbook_rows is not None:
        year = _workbook_tax_year(workbook_rows)
    else:
        raise EwsRefused('period')
    return downloads / f'{npwp} - {name}' / str(year)


class EwsReader:
    """Use only the case inventory GET and original file GET in the EWS tab."""

    def __init__(self, page, case, check_cancel, *, job_id=None):
        self.page = page
        self.case = case
        self.check_cancel = check_cancel
        self.job_id = job_id

    def _get(self, path, filename, byte_limit, *, read_timeout=None):
        self.check_cancel()
        body_timeout = _REQUEST_TIMEOUT_MS if read_timeout is None else read_timeout
        reply = self.page.evaluate(_EWS_GET, {
            'caseUrl': self.case.url, 'path': path, 'filename': filename, 'byteLimit': byte_limit,
            'timeout': _REQUEST_TIMEOUT_MS, 'readTimeout': body_timeout,
        })
        self.check_cancel()
        if not isinstance(reply, dict):
            raise EwsRefused('response')
        reason = reply.get('error')
        if reason == 'session':
            raise AuthBlocked('EWS session')
        if reason == 'case_binding':
            raise AuthBlocked('case_binding')
        if 'error' in reply:
            if reason in ('response', 'transport', 'size') or reason == 'transient_response' and filename is not None:
                raise EwsRefused(reason)
            raise EwsRefused('response')
        return reply

    def _record_metadata(self, shape, fields=None):
        states = tuple(field[0] for field in fields) if fields else ('unavailable',) * 3
        diagnostics.record('kkp_ews.metadata', job_id=self.job_id, operation='kkp_ews',
                           kkp_ews_metadata_shape=shape, kkp_ews_npwp_state=states[0],
                           kkp_ews_name_state=states[1], kkp_ews_period_state=states[2])

    def case_scope(self, downloads, *, inventory=None):
        deadline = time.monotonic() + 10
        while True:
            self.check_cancel()
            reply = self.page.evaluate(_EWS_SCOPE, {'caseUrl': self.case.url})
            self.check_cancel()
            if self.page.url != self.case.url:
                self._record_metadata('case_binding')
                raise EwsRefused('case_binding')
            if not isinstance(reply, dict):
                self._record_metadata('invalid_reply')
                raise EwsRefused('case_binding')
            if reply.get('error') == 'case_binding':
                self._record_metadata('case_binding')
                raise EwsRefused('case_binding')
            if 'error' in reply:
                self._record_metadata('metadata_limit' if reply['error'] == 'metadata' else 'invalid_reply')
                raise EwsRefused('metadata')
            fields = _metadata_fields(reply)
            ready = all(state not in ('missing', 'empty', 'malformed') for state, _ in fields)
            if ready or time.monotonic() >= deadline:
                self._record_metadata('form_controls' if reply.get('source') == 'form_controls' else 'labels', fields)
                workbook_rows = None
                if fields[2][0] == 'missing' and inventory is not None:
                    workbook_rows = _verified_inventory_rows(self.case, inventory)
                return _scope_from_fields(downloads, fields, workbook_rows=workbook_rows)
            self.page.wait_for_timeout(250)

    def inventory(self):
        packet = self._get(self.case.detail_path, None, 8 * 1024 * 1024)
        _verified_inventory_rows(self.case, packet)
        return packet

    def upload(self, row, field_name, status_update, data):
        from base64 import b64encode
        from playwright.sync_api import Error as PlaywrightError

        self.check_cancel()
        try:
            reply = self.page.evaluate(_EWS_UPLOAD, {
                'caseUrl': self.case.url,
                'fileBase64': b64encode(data).decode('ascii'),
                'filename': row.saved_name,
                'id': row.row_id,
                'field': field_name,
                'statusUpdate': status_update,
                'timeout': _REQUEST_TIMEOUT_MS,
                'readTimeout': _WORKBOOK_READ_TIMEOUT_MS,
            })
        except PlaywrightError:
            # The tab or driver can fail after the request was dispatched.
            raise EwsRefused('upload_uncertain') from None
        # Process the acknowledgement before any later Stop so an in-flight
        # confirmed write is never discarded as a pre-dispatch cancellation.
        if not isinstance(reply, dict):
            raise EwsRefused('upload_uncertain')
        reason = reply.get('error')
        if reason == 'session':
            raise AuthBlocked('EWS session')
        if reason == 'case_binding':
            raise AuthBlocked('case_binding')
        if reason == 'file':
            raise EwsRefused('upload_file')
        if reply.get('success') is True:
            return
        if reply.get('rejected') is True:
            raise EwsRefused('upload_rejected')
        if reply.get('uncertain') is True or reason in ('response', 'transport'):
            raise EwsRefused('upload_uncertain')
        raise EwsRefused('upload_uncertain')

    def save(self, filename, destination):
        from playwright.sync_api import Error as PlaywrightError

        try:
            with self.page.expect_download(
                    timeout=_REQUEST_TIMEOUT_MS + _WORKBOOK_READ_TIMEOUT_MS + 10_000) as pending:
                reply = self._get('/api/v1/download-file', filename, _MAX_WORKBOOK_BYTES,
                                  read_timeout=_WORKBOOK_READ_TIMEOUT_MS)
                blob = reply.get('download')
                if not isinstance(blob, str) or not blob.startswith(f'blob:{EWS_ORIGIN}/'):
                    raise EwsRefused('download')
            download = pending.value
            if download.url != blob or download.suggested_filename != filename or download.failure() is not None:
                raise EwsRefused('download')
            self.check_cancel()
            download.save_as(str(destination))
        except PlaywrightError:
            raise EwsRefused('download') from None


def _my_task_case_url(case_uuid, case_id):
    if (not isinstance(case_uuid, str) or not isinstance(case_id, str)
            or not re.fullmatch(r'[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}', case_uuid)
            or not re.fullmatch(r'[0-9a-fA-F]{24}', case_id)):
        raise EwsRefused('my_task')
    url = f'{EWS_ORIGIN}/mytask/{case_uuid}?caseId={case_id}'
    try:
        kkp_ews_case_parts(url)
    except ValueError:
        raise EwsRefused('my_task') from None
    return url


_EVALUATE_RETRIES = 3
_EVALUATE_RETRY_SECONDS = 1.0
_URL_QUIET_SECONDS = 0.5
_URL_SETTLE_LIMIT_SECONDS = 5.0


def _wait_url_quiet(page, check_cancel):
    """Wait for the document to settle on the exact My Task route.

    The My Task single-page app can still be bootstrapping (router replace or
    reload) when the read starts; evaluating during that navigation destroys
    the execution context. page.url is deliberately not trusted: it stays
    stale across the in-document EWS auth redirect, so the real location.href
    drives every decision.

    Returns the settled My Task href. A stable login/auth route is an expired
    session and raises AuthBlocked (recoverable through visible login); a
    document that settles elsewhere or keeps navigating/destroying contexts
    past the settle limit raises EwsRefused. Credential origins are not
    widened: only the real Satu origin and the EWS same-origin /auth shell are
    classified as auth drift; the EWS shell itself never fills a credential.
    """
    deadline = time.monotonic() + _URL_SETTLE_LIMIT_SECONDS
    href = _document_href(page)
    quiet_since = time.monotonic()
    while True:
        check_cancel()
        now = time.monotonic()
        if href is not None and now - quiet_since >= _URL_QUIET_SECONDS:
            if href == _MYTASK_URL:
                return href
            origin, path = _ews_url_origin(href)
            if _login_route(origin, path) is not None:
                raise AuthBlocked('EWS session')
            raise EwsRefused('my_task')
        if now > deadline:
            # The document never settled on a usable route (persistent
            # destruction or endless navigation). Classify the last committed
            # href once more before giving up.
            final_href = href if href is not None else _document_href(page)
            if final_href is not None:
                origin, path = _ews_url_origin(final_href)
                if _login_route(origin, path) is not None:
                    raise AuthBlocked('EWS session')
            raise EwsRefused('my_task')
        time.sleep(0.1)
        current = _document_href(page)
        if current is None:
            # Navigation in flight; wait for a committed document again.
            href = None
            quiet_since = time.monotonic()
            continue
        if current != href:
            href, quiet_since = current, time.monotonic()


def _my_task_evaluate(page, script, arguments, check_cancel):
    last = None
    for _ in range(_EVALUATE_RETRIES):
        try:
            _wait_url_quiet(page, check_cancel)
            # Stop immediately before dispatch: the settle wait can block for
            # seconds, so a cancellation during it must not send the read.
            check_cancel()
            return page.evaluate(script, arguments)
        except (AuthBlocked, EwsRefused):
            # The gate already classified settled auth drift or persistent
            # navigation; never count these as destroyed-context retries.
            raise
        except Exception as error:
            if 'Execution context was destroyed' not in str(error):
                raise
            last = error
            time.sleep(_EVALUATE_RETRY_SECONDS)
    raise EwsRefused('my_task') from last


def _my_task_reply(page, script, arguments, check_cancel):
    check_cancel()
    reply = _my_task_evaluate(page, script, arguments, check_cancel)
    check_cancel()
    if not isinstance(reply, dict):
        raise EwsRefused('my_task')
    reason = reply.get('error')
    if reason == 'session':
        raise AuthBlocked('EWS session')
    if reason == 'case_binding':
        raise AuthBlocked('case_binding')
    if 'error' in reply:
        raise EwsRefused('my_task')
    return reply


def _my_task_year(reply):
    year = reply.get('taxYear')
    if isinstance(year, str) and re.fullmatch(r'[0-9]{4}', year.strip()):
        value = int(year.strip())
        if 1900 <= value <= 2100:
            return str(value)
    years = reply.get('workbookYears')
    if (isinstance(years, list) and years
            and all(value is None or type(value) is int for value in years)):
        distinct = {value for value in years if value is not None}
        if len(distinct) == 1:
            value = next(iter(distinct))
            if 1900 <= value <= 2100:
                return str(value)
    return None


def _my_task_row(row):
    """Validate one My Task row and return its case URL with canonical keys."""
    if (not isinstance(row, dict) or not isinstance(row.get('caseStatus'), str)
            or not row['caseStatus'].strip() or len(row['caseStatus']) > 64
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in row['caseStatus'])
            or not isinstance(row.get('caseID'), str)
            or not isinstance(row.get('caseId'), str)):
        raise EwsRefused('my_task')
    url = _my_task_case_url(row['caseID'], row['caseId'])
    return url, row['caseID'].casefold(), row['caseId'].casefold()


def _my_task_page_reply(reply, page_size, total_pages, total_rows):
    """Validate one my-task page reply and return its consistent totals."""
    pages, rows = reply.get('totalPages'), reply.get('result')
    count = reply.get('totalRows')
    if (type(pages) is not int or not 0 <= pages <= _MAX_MYTASK_PAGES
            or type(count) is not int or not 0 <= count <= _MAX_MYTASK_CASES
            or not isinstance(rows, list) or len(rows) > page_size
            or (total_pages > 1 and pages != total_pages)
            or (total_rows is not None and count != total_rows)):
        raise EwsRefused('my_task')
    # The endpoint declares an empty list as pages == 0; otherwise pages
    # must be exactly ceil(count / page_size), so partial or contradictory
    # listings never verify.
    if (count == 0) != (pages == 0) or (pages and pages != -(-count // page_size)):
        raise EwsRefused('my_task')
    return max(pages, 1), count, rows


def _my_task_case_refs(page, page_size, check_cancel):
    cases, uuids, ids = [], {}, {}
    total_pages, total_rows, number = 1, None, 1
    while number <= total_pages:
        if number > _MAX_MYTASK_PAGES:
            raise EwsRefused('my_task')
        reply = _my_task_reply(page, _EWS_MYTASK, {
            'caseUrl': _MYTASK_URL, 'page': number, 'pageSize': page_size,
            'byteLimit': _MYTASK_BYTE_LIMIT, 'timeout': _REQUEST_TIMEOUT_MS,
        }, check_cancel)
        total_pages, total_rows, rows = _my_task_page_reply(
            reply, page_size, total_pages, total_rows)
        expected = page_size if number < total_pages else max(total_rows - (total_pages - 1) * page_size, 0)
        if len(rows) != expected:
            raise EwsRefused('my_task')
        for row in rows:
            url, uuid_key, id_key = _my_task_row(row)
            # Canonical UUID and Mongo id uniqueness are enforced
            # independently, so hex case variants and contradictory
            # re-pairings of the same identity cannot pass twice.
            if uuid_key in uuids or id_key in ids:
                raise EwsRefused('my_task')
            uuids[uuid_key], ids[id_key] = id_key, uuid_key
            if len(ids) > _MAX_MYTASK_CASES:
                raise EwsRefused('my_task')
            cases.append((url, row.get('assignmentDocNumber')))
        number += 1
    if len(cases) != total_rows:
        raise EwsRefused('my_task')
    if not cases:
        raise EwsRefused('my_task_empty')
    return cases


def _my_task_option(url, doc_number, reply, case_uuid):
    if (not isinstance(reply.get('caseID'), str)
            or reply['caseID'].casefold() != case_uuid.casefold()):
        return None
    tin = reply.get('tin')
    if not isinstance(tin, str) or not re.fullmatch(r'[0-9]{16}', tin.strip()):
        return None
    name, year = reply.get('taxpayerName'), _my_task_year(reply)
    if (not isinstance(name, str) or not name.strip() or len(name.strip()) > 256
            or any(ord(ch) < 32 or ord(ch) == 127 or 0xD800 <= ord(ch) <= 0xDFFF for ch in name)
            or year is None):
        return None
    if (not isinstance(doc_number, str) or len(doc_number) > 64
            or any(ord(ch) < 32 or ord(ch) == 127 for ch in doc_number)):
        doc_number = ''
    return {'url': url, 'tin': tin.strip(), 'taxpayer_name': name.strip(), 'tax_year': year,
            'case_number': doc_number.strip()}


def list_my_task_cases(page, check_cancel, *, page_size=_MAX_MYTASK_PAGE_SIZE):
    """Read the authenticated My Task list and verify each case's WP name and year."""
    options = []
    for url, doc_number in _my_task_case_refs(page, page_size, check_cancel):
        check_cancel()
        case = EwsCase.parse(url)
        reply = _my_task_reply(page, _EWS_CASE_SUMMARY, {
            'caseUrl': _MYTASK_URL, 'path': case.detail_path,
            'byteLimit': _SUMMARY_BYTE_LIMIT, 'timeout': _REQUEST_TIMEOUT_MS,
        }, check_cancel)
        option = _my_task_option(url, doc_number, reply, case.case_uuid)
        if option is not None:
            options.append(option)
    if not options:
        raise EwsRefused('my_task')
    return options


def _select_case(requests, cases, progress):
    reply = requests.request('case', {
        'cases': [{key: item[key] for key in ('url', 'taxpayer_name', 'tax_year', 'case_number')}
                  for item in cases],
    }, progress.percent)
    if (not isinstance(reply, dict) or set(reply) != {'case'}
            or not isinstance(reply['case'], str)):
        raise EwsRefused('selection_response')
    url = reply['case']
    if not url:
        return None
    for item in cases:
        if item['url'] == url:
            return EwsCase.parse(url), item
    raise EwsRefused('selection')


def _verify_selected_scope(scope, option, workspace_scope=None):
    """Bind the verified case scope to the metadata shown in the selection list."""
    npwp, _, name = scope.parent.name.partition(' - ')
    try:
        expected_name = safe_taxpayer_name(option['taxpayer_name'])
    except ValueError:
        raise EwsRefused('selection') from None
    if npwp != option['tin'] or name != expected_name or scope.name != option['tax_year']:
        raise EwsRefused('selection')
    if workspace_scope is not None and workspace_scope != [npwp, scope.name]:
        raise EwsRefused('selection')


def _package_xml(archive, name, maximum):
    parts = [entry for entry in archive.infolist() if entry.filename == name]
    if (len(parts) != 1 or not 0 < parts[0].file_size <= maximum
            or parts[0].compress_type not in (ZIP_STORED, ZIP_DEFLATED)):
        raise EwsRefused('workbook')
    data = archive.read(parts[0])
    upper = data.upper()
    if b'\x00' in data or b'<!DOCTYPE' in upper or b'<!ENTITY' in upper:
        raise EwsRefused('workbook')
    return ElementTree.fromstring(data.decode('utf-8'))  # nosec B314


def _verify_macro_workbook_stream(stream, required_sheet=None):
    try:
        with ZipFile(stream) as archive:
            manifest = _package_xml(archive, '[Content_Types].xml', 256 * 1024)
            relations = _package_xml(archive, '_rels/.rels', 256 * 1024)
            book = _package_xml(archive, 'xl/workbook.xml', 8 * 1024 * 1024)
            overrides = [item.get('ContentType') for item in manifest.findall(_CONTENT_TYPES_NS + 'Override')
                         if item.get('PartName') == '/xl/workbook.xml']
            targets = [(item.get('Target'), item.get('TargetMode', 'Internal'))
                       for item in relations.findall(_PACKAGE_REL_NS + 'Relationship')
                       if item.get('Type') == _OFFICE_DOCUMENT_REL]
            sheets = book.findall(f'{_WORKBOOK_NS}sheets/{_WORKBOOK_NS}sheet')
            if (manifest.tag != _CONTENT_TYPES_NS + 'Types' or overrides != [_XLSM_WORKBOOK_TYPE]
                    or relations.tag != _PACKAGE_REL_NS + 'Relationships'
                    or targets not in ([('xl/workbook.xml', 'Internal')], [('/xl/workbook.xml', 'Internal')])
                    or book.tag != _WORKBOOK_NS + 'workbook'
                    or not sheets
                    or (required_sheet is not None
                        and not any(sheet.get('name') == required_sheet for sheet in sheets))):
                raise EwsRefused('workbook')
    except (BadZipFile, ElementTree.ParseError, RuntimeError, OSError, UnicodeError, ZlibError):
        raise EwsRefused('workbook') from None


def _verify_macro_workbook(path, *, required_sheet=None):
    """Check the workbook package without extracting or executing its data."""
    from .output_windows import locked_file

    try:
        with locked_file(path) as stream:
            _verify_macro_workbook_stream(stream, required_sheet)
    except (BadZipFile, ElementTree.ParseError, RuntimeError, OSError, UnicodeError, ZlibError):
        raise EwsRefused('workbook') from None


def _verify_macro_workbook_bytes(data, *, required_sheet=None):
    if not isinstance(data, (bytes, bytearray)) or not 0 < len(data) <= _MAX_WORKBOOK_BYTES:
        raise EwsRefused('workbook')
    try:
        _verify_macro_workbook_stream(io.BytesIO(data), required_sheet)
    except (BadZipFile, ElementTree.ParseError, RuntimeError, OSError, UnicodeError, ZlibError):
        raise EwsRefused('workbook') from None


def _retry_transient_lock(action, check_cancel, *, winerrors=None, delays=None):
    """Retry local Windows file/directory actions briefly on transient AV/Explorer locks."""
    if winerrors is None:
        winerrors = _TRANSIENT_WINDOWS_ERRORS
    if delays is None:
        delays = _LOCK_RETRY_DELAYS
    for delay in delays:
        check_cancel()
        try:
            return action()
        except OSError as error:
            if getattr(error, 'winerror', None) not in winerrors:
                raise
            time.sleep(delay)
    check_cancel()
    return action()


def _retry_scope_read(action, check_cancel):
    try:
        return _retry_transient_lock(action, check_cancel, winerrors=(32,))
    except OSError as error:
        if getattr(error, 'winerror', None) == 32:
            raise EwsRefused('scope_locked') from error
        raise


def _ews_relative_path(row):
    return Path(row.folder, row.saved_name or row.filename)


def _resume_ews_output(final, rows, total, guard, directories, check_cancel):
    """Bind an existing partial layout to the current plan before reading any original."""
    from .output import _fingerprint, _include_directories, _safe_path

    _include_directories(directories, final)
    guard.include(directories)
    monitor = final / KKP_EWS_MONITOR
    planned = {(row.folder, _ews_relative_path(row).name): row for row in rows}
    existing = {}
    for folder in final.iterdir():
        if folder == monitor:
            continue
        if not any(row.folder == folder.name for row in rows):
            raise EwsRefused('existing_output')
        _include_directories(directories, folder)
        guard.include(directories)
        workbooks = tuple(folder.iterdir())
        if not workbooks:
            raise EwsRefused('existing_output')
        for workbook in workbooks:
            check_cancel()
            key = (folder.name, workbook.name)
            info = workbook.lstat()
            if (key not in planned or not stat.S_ISREG(info.st_mode)
                    or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT
                    or not 0 < info.st_size <= _MAX_WORKBOOK_BYTES):
                raise EwsRefused('existing_output')
            existing[_ews_relative_path(planned[key])] = _fingerprint(workbook)

    if _safe_path(monitor).exists():
        monitor_state, recorded = read_monitor(monitor, check_cancel)
    else:
        if not existing:
            raise EwsRefused('existing_output')
        # An interrupted additive publish can leave verified workbooks without
        # an index. Each must still match the current source bytes.
        return existing, None, []

    known = {(row.filename, row.tax, row.period) for row in rows if _ews_relative_path(row) in existing}
    if len(recorded) != len(set(recorded)) or not set(recorded) <= known:
        raise EwsRefused('existing_output')
    return existing, monitor_state, recorded


def _ews_folder_snapshot(final, guard, directories):
    """Bind every existing EWS output file to the exact bytes approved for replacement."""
    from .output import _fingerprint, _include_directories

    _include_directories(directories, final)
    guard.include(directories)
    snapshot = {}
    for path in sorted(final.rglob('*')):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        if (not stat.S_ISREG(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise EwsRefused('existing_output')
        snapshot[path.relative_to(final)] = _fingerprint(path)
    return snapshot


def _replace_ews_output(staging, final, snapshot, guard, directories, check_cancel, confirm):
    """Replace a consented complete EWS folder and restore it on any failure."""
    from .output import _identity, _include_directories, _move_no_replace, _remove_owned, _release_tree

    check_cancel()
    if not confirm(final, sorted(snapshot)):
        raise CaptureCancelled('Existing KKP EWS output was kept by user choice')
    check_cancel()
    if _ews_folder_snapshot(final, guard, directories) != snapshot:
        raise EwsRefused('existing_output')
    identity = _identity(staging.lstat())
    staged = _ews_folder_snapshot(staging, guard, directories)
    backup = final.parent / f'.spt-previous-ews-{uuid.uuid4().hex}'
    _release_tree(final, guard, directories)
    _move_no_replace(final, backup)
    backup_identity = _identity(backup.lstat())
    _include_directories(directories, backup)
    guard.include(directories)
    _release_tree(staging, guard, directories)
    try:
        _move_no_replace(staging, final)
        _include_directories(directories, final)
        guard.include(directories)
        check_cancel()
        if _ews_folder_snapshot(final, guard, directories) != staged:
            raise EwsRefused('existing_output')
    except BaseException:
        if final.exists():
            _remove_owned(final, identity, guard, directories)
        _release_tree(backup, guard, directories)
        _move_no_replace(backup, final)
        _include_directories(directories, final)
        guard.include(directories)
        raise
    _remove_owned(backup, backup_identity, guard, directories)


def _swap_ews_monitor(staging, monitor, prior, current, monitor_state, check_cancel):
    """Replace the derived monitor last; restore the prior file if the swap fails."""
    from .output import _fingerprint
    from .output_windows import move_no_replace

    if monitor_state is not None:
        _retry_transient_lock(lambda: move_no_replace(current, prior), check_cancel)
    try:
        if monitor_state is not None and _fingerprint(prior) != monitor_state:
            raise EwsRefused('existing_output')
        _retry_transient_lock(lambda: move_no_replace(staging / KKP_EWS_MONITOR, monitor), check_cancel)
    except BaseException:
        if prior.exists() and not monitor.exists():
            _retry_transient_lock(lambda: move_no_replace(prior, current), lambda: None)
        raise
    if prior.exists():
        _retry_transient_lock(prior.unlink, lambda: None)


def _publish_ews_additions(staging, final, existing, new, monitor_state, guard, directories, check_cancel):
    """Install only absent workbooks and refresh the derived monitor last."""
    from .output import _case_component, _fingerprint, _include_directories, _release_tree
    from .output_windows import locked_file, move_no_replace

    monitor = final / KKP_EWS_MONITOR
    prior = staging / f'.previous-{KKP_EWS_MONITOR}'
    with contextlib.ExitStack() as held:
        for relative, state in existing.items():
            check_cancel()
            target = final / relative
            held.enter_context(locked_file(target))
            if _fingerprint(target) != state:
                raise EwsRefused('existing_output')

        current = None
        if monitor_state is not None:
            if not monitor.exists() or _fingerprint(monitor) != monitor_state:
                raise EwsRefused('existing_output')
            current = monitor
        added_folders = set()
        for relative, state in new.items():
            check_cancel()
            target = final / relative
            _case_component(final, relative.parent.name)
            if not target.parent.exists():
                source_folder = staging / relative.parent
                _release_tree(source_folder, guard, directories)
                _retry_transient_lock(lambda: move_no_replace(source_folder, target.parent), check_cancel)
                _include_directories(directories, target.parent)
                guard.include(directories)
                added_folders.add(relative.parent)
            elif relative.parent not in added_folders:
                _include_directories(directories, target.parent)
                guard.include(directories)
                _case_component(target.parent, target.name)
                _retry_transient_lock(lambda: move_no_replace(staging / relative, target), check_cancel)
            held.enter_context(locked_file(target))
            if _fingerprint(target) != state:
                raise EwsRefused('existing_output')

        check_cancel()
        _swap_ews_monitor(staging, monitor, prior, current, monitor_state, check_cancel)


def collect_ews(case, inventory, save_download, downloads, job_id, check_cancel, progress, *,
                scope, before_publish=None, catalog=None, unblock=False, on_unblock_failed=None,
                confirm_replacement=None):
    """Publish verified EWS workbooks into the shared taxpayer-year directory."""
    from .output import (_directories, _fingerprint, _identity, _include_directories, _release_tree,
                         _remove_owned, _safe_path, _prepare_directory, _case_component,
                         _attachment_scope_folder, _open_workbook, _scope_receipt)
    from .output_windows import DirectoryGuard, move_no_replace, remove_zone_identifier

    check_cancel()
    rows, pending = plan_ews_downloads(case, inventory, catalog=catalog)
    total = len(rows) + pending
    inventory_count = len(inventory['result']['excelfiles']['ewsfiles'])
    diagnostics.record('kkp_ews.inventory', job_id=job_id, total=inventory_count,
                       eligible=len(rows), pending=pending,
                       unsupported=inventory_count - total,
                       period_unparsed=sum(not row.period_parsed for row in rows))
    downloads = _safe_path(downloads)
    scope = kkp_ews_scope(downloads, scope, allow_missing=True)
    npwp, taxpayer_name = scope.parent.name.split(' - ', 1)
    expected = {'npwp': npwp, 'year': int(scope.name), 'year_basis': 'period',
                'taxpayer_name': taxpayer_name}
    def read_scope_receipt(path, receipt_npwp, receipt_year):
        # This is a checked read, not a write lock on Excel's open workbook.
        return _scope_receipt(path, receipt_npwp, receipt_year, reader=_open_workbook)

    def resolve_scope():
        return _attachment_scope_folder(expected, downloads, check_cancel,
                                        suffix='kkp-ews', read_receipt=read_scope_receipt)

    home, resume, _ = _retry_scope_read(resolve_scope, check_cancel)
    scope = kkp_ews_scope(downloads, home, allow_missing=True)
    final = _safe_path(kkp_ews_output(scope, job_id))
    saved = []
    directories = _directories(downloads)
    _include_directories(directories, home)
    with DirectoryGuard() as guard:
        guard.include(directories)
        receipt_state = None
        if resume is not None:
            _include_directories(directories, resume.parent)
            guard.include(directories)
            receipt_state = _retry_scope_read(lambda: _fingerprint(resume), check_cancel)
            if _retry_scope_read(resolve_scope, check_cancel)[:2] != (home, resume):
                raise EwsRefused('scope_changed')
        resumed = final.exists()
        existing, monitor_state, recorded = {}, None, []
        replacing, snapshot = False, None
        if resumed:
            existing, monitor_state, recorded = _resume_ews_output(final, rows, total, guard, directories, check_cancel)
            if len(recorded) == total:
                if confirm_replacement is None:
                    raise FileExistsError('Existing KKP EWS output requires explicit replacement consent')
                replacing = True
                snapshot = _ews_folder_snapshot(final, guard, directories)
                existing, monitor_state, recorded = {}, None, []
        check_cancel()
        _case_component(downloads, scope.parent.name)
        _prepare_directory(scope.parent, guard, directories)
        _case_component(scope.parent, scope.name)
        _prepare_directory(scope, guard, directories)
        staging = Path(tempfile.mkdtemp(prefix='.spt-kkp-ews-', dir=scope))
        ident = _identity(staging.lstat())
        try:
            _include_directories(directories, staging)
            guard.include(directories)
            created_folders = set()
            new = {}
            reverified = set()
            unblock_failures = 0
            retries_left = _MAX_DOWNLOAD_RETRIES
            progress(0, total, 0)
            for index, row in enumerate(rows, 1):
                check_cancel()
                relative = _ews_relative_path(row)
                destination = staging / relative
                temporary = staging / 'workbook.tmp'
                try:
                    try:
                        save_download(row.filename, temporary)
                    except EwsRefused as error:
                        if str(error) != 'transient_response' or not retries_left:
                            raise
                        retries_left -= 1
                        temporary.unlink(missing_ok=True)
                        check_cancel()
                        diagnostics.record('kkp_ews.download_retry', job_id=job_id, ordinal=index,
                                           kkp_ews_failure='transient_response')
                        time.sleep(_DOWNLOAD_RETRY_DELAY)
                        check_cancel()
                        save_download(row.filename, temporary)
                    _verify_macro_workbook(temporary)
                except EwsRefused as error:
                    temporary.unlink(missing_ok=True)
                    reason = str(error)
                    diagnostics.record('kkp_ews.file_failed', job_id=job_id, ordinal=index,
                                       kkp_ews_failure=reason if reason in ('response', 'transient_response',
                                                                           'download', 'workbook', 'transport', 'size')
                                       else 'unknown')
                    if relative in existing:
                        raise EwsRefused('existing_unverified') from error
                    if replacing:
                        # A complete result is never replaced by a partial download.
                        raise
                except AuthBlocked:
                    temporary.unlink(missing_ok=True)
                    diagnostics.record('kkp_ews.file_failed', job_id=job_id, ordinal=index,
                                       kkp_ews_failure='session')
                    if reverified != existing.keys() or replacing:
                        raise
                    break
                else:
                    check_cancel()
                    if relative in existing:
                        if _fingerprint(temporary)[-1] != existing[relative][-1]:
                            raise EwsRefused('existing_output')
                        temporary.unlink()
                        reverified.add(relative)
                        saved.append(row)
                        progress(index, total, len(saved))
                        continue
                    if unblock:
                        unblock_delays = (_UNBLOCK_RETRY_DELAYS
                                          if unblock_failures < _MAX_UNBLOCK_RETRY_FAILURES else ())
                        try:
                            _retry_transient_lock(
                                lambda: remove_zone_identifier(temporary),
                                check_cancel, winerrors=(32,), delays=unblock_delays,
                            )
                        except OSError:
                            unblock_failures += 1
                            diagnostics.record('kkp_ews.file_failed', job_id=job_id, ordinal=index,
                                               kkp_ews_failure='unblock')
                            if on_unblock_failed is not None:
                                on_unblock_failed()
                    if row.folder not in created_folders:
                        tax_folder = staging / row.folder
                        _retry_transient_lock(tax_folder.mkdir, check_cancel)
                        _include_directories(directories, tax_folder)
                        guard.include(directories)
                        created_folders.add(row.folder)
                    _retry_transient_lock(lambda: move_no_replace(temporary, destination), check_cancel)
                    if resumed:
                        new[relative] = _fingerprint(destination)
                    saved.append(row)
                progress(index, total, len(saved))
            check_cancel()
            if reverified != existing.keys():
                raise EwsRefused('existing_unverified')
            refresh = (not resumed or monitor_state is None or
                       [(row.filename, row.tax, row.period) for row in saved] != recorded)
            if refresh:
                _write_monitor(staging / KKP_EWS_MONITOR, saved, check_cancel)
            if before_publish is not None:
                before_publish()
            check_cancel()
            current_home, current_resume, _ = _retry_scope_read(resolve_scope, check_cancel)
            if (current_home, current_resume) != (home, resume):
                raise EwsRefused('scope_changed')
            if resume is not None and _retry_scope_read(lambda: _fingerprint(resume), check_cancel) != receipt_state:
                raise EwsRefused('scope_changed')
            _case_component(scope, final.name)
            if replacing:
                _replace_ews_output(staging, final, snapshot, guard, directories, check_cancel,
                                    confirm_replacement)
            elif resumed:
                if refresh:
                    _publish_ews_additions(staging, final, existing, new, monitor_state,
                                           guard, directories, check_cancel)
            else:
                _release_tree(staging, guard, directories)
                check_cancel()
                _retry_transient_lock(lambda: move_no_replace(staging, final), check_cancel)
        finally:
            if staging.exists() and not (staging / f'.previous-{KKP_EWS_MONITOR}').exists():
                _remove_owned(staging, ident, guard, directories)
    return final, len(saved), total


def _ews_failure_code(reason):
    allowed = diagnostics.ENUMS['kkp_ews_failure']
    return reason if reason in allowed else 'unknown'


class _EwsRunGuard:
    """Boundary recording and login-required emission for one EWS run."""

    def __init__(self, *, operation, event, job_id, emit):
        self.operation = operation
        self._event = event
        self._job_id = job_id
        self._emit = emit
        self.boundary = 'input'

    def boundary_event(self, outcome, reason=None):
        fields = {'job_id': self._job_id, 'operation': self.operation,
                  'kkp_ews_boundary': self.boundary, 'kkp_ews_outcome': outcome}
        if reason is not None:
            fields['kkp_ews_failure'] = _ews_failure_code(reason)
        diagnostics.record(self._event, **fields)

    def login_required(self):
        self._emit({'job_id': self._job_id, 'type': 'login_required', 'stage': 'authentication',
                    'percent': 0,
                    'message': 'Selesaikan login Satu Kemenkeu untuk membuka kasus EWS.'})


def _execute_ews_run(guard, progress, job_id, steps, *, cancelled_message, blocked_message,
                     error_message, refused_message):
    """Run one EWS job's steps behind the shared terminal ladder."""
    try:
        return steps()
    except CaptureCancelled:
        progress.finished(False, None, status='CANCELLED', message=cancelled_message)
        return 4
    except AuthBlocked as error:
        guard.boundary_event('blocked', 'case_binding' if str(error) == 'case_binding' else 'session')
        progress.finished(False, None, status='BLOCKED', message=blocked_message)
        return 3
    except EwsRefused as error:
        guard.boundary_event('blocked', str(error))
        diagnostics.record('operation.failed', job_id=job_id, operation=guard.operation,
                           error=error, status='BLOCKED')
        progress.finished(False, None, status='BLOCKED', message=refused_message(str(error)))
        return 3
    except Exception as error:  # noqa: BLE001 - terminal ladder records and reports every failure
        guard.boundary_event('error', 'unknown')
        diagnostics.record('operation.failed', job_id=job_id, operation=guard.operation,
                           error=error, status='ERROR')
        progress.finished(False, None, status='ERROR', message=error_message)
        return 1


def _download_arguments(payload, headless, requests):
    if not isinstance(payload, dict) or set(payload) != {'account', 'unblock'}:
        raise EwsRefused('input')
    account = payload['account']
    if not isinstance(account, str) or len(account) > 256 or '\0' in account or (account and not account.strip()):
        raise EwsRefused('account')
    unblock = payload['unblock']
    if type(headless) is not bool or type(unblock) is not bool or requests is None:
        raise EwsRefused('input')
    return account, unblock


def _split_workspace_scope(payload):
    if not isinstance(payload, dict) or 'workspace_scope' not in payload:
        return payload, None
    remaining = payload.copy()
    scope = remaining.pop('workspace_scope')
    if (not isinstance(scope, list) or len(scope) != 2 or not all(isinstance(part, str) for part in scope)
            or not re.fullmatch(r'[0-9]{16}', scope[0])
            or not re.fullmatch(r'[0-9]{4}', scope[1]) or not 1900 <= int(scope[1]) <= 2100):
        raise EwsRefused('selection')
    return remaining, scope


def _cases_in_workspace(cases, scope):
    if scope is None:
        return cases
    matches = [item for item in cases if [item['tin'], item['tax_year']] == scope]
    if not matches:
        raise EwsRefused('selection')
    return matches


def _download_refused_message(code):
    return {
        'my_task_empty': 'Tidak ada kasus aktif di My Task EWS.',
        'my_task': 'Daftar kasus My Task EWS belum dapat diverifikasi.',
        'selection': 'Kasus EWS yang dipilih tidak valid.',
        'selection_response': 'Konfirmasi pilihan kasus EWS tidak valid.',
        'scope_locked': 'resume.xlsx sedang dipakai aplikasi lain. Tutup file tersebut lalu coba lagi.',
        'scope_changed': 'Lingkup resume.xlsx berubah selama unduhan KKP EWS. Coba lagi setelah hasil SPT stabil.',
        'existing_output': 'Hasil KKP EWS sebelumnya tidak cocok dengan daftar atau file asli dari kasus ini.',
        'existing_unverified': 'File lama KKP EWS belum dapat dicocokkan ulang dengan sumber EWS. Coba lagi setelah sumber tersedia.',
        'catalog': 'Katalog jenis KKP tidak tersedia, tidak valid, atau ambigu. Unduhan dibatalkan.',
        'filename_collision': 'Dua KKP EWS memiliki nama file yang sama. Unduhan dibatalkan.',
        'period': 'Periode KKP EWS tidak tersedia, tidak valid, atau ambigu. Tahun pajak tidak dapat ditentukan.',
        'taxpayer': 'NPWP 16 digit atau nama WP pada kasus EWS belum dapat diverifikasi. Folder hasil tidak dibuat.',
    }.get(code, 'Kasus, daftar, atau nama file KKP EWS belum dapat diverifikasi.')


def run_kkp_ews(payload, root, job_id, browser, emit, check_cancel, *, headless, playwright_factory,
                requests=None, storage_folder=None):
    progress = Progress(job_id, emit)
    guard = _EwsRunGuard(operation='kkp_ews', event='kkp_ews.boundary',
                         job_id=job_id, emit=emit)

    def steps():
        check_cancel()
        inputs, workspace_scope = _split_workspace_scope(payload)
        account, unblock = _download_arguments(inputs, headless, requests)
        diagnostics.record('operation.started', job_id=job_id, operation='kkp_ews',
                           headless=headless, kkp_ews_unblock=unblock)
        guard.boundary = 'browser'
        with contextlib.ExitStack() as browser_scope:
            launch, context, page = _launch_upload_browser(
                browser_scope, root, browser, headless, check_cancel, playwright_factory)
            guard.boundary = 'my_task'
            context, page = _open_my_task(launch, context, page, account, headless, check_cancel,
                                          guard.login_required)
            context, page, cases = _scan_my_task_cases(
                launch, context, page, account, check_cancel, guard.login_required)
            guard.boundary_event('verified')
            guard.boundary = 'selection'
            selected = _select_case(requests, _cases_in_workspace(cases, workspace_scope), progress)
            if selected is None:
                progress.finished(False, None, status='CANCELLED',
                                  message='Unduhan KKP EWS dihentikan.')
                return 4
            case, option = selected
            guard.boundary = 'case_open'
            open_ews_case(page, case, account, guard.login_required, check_cancel,
                          wait_seconds=20 if headless else 300, allow_manual=not headless)
            guard.boundary_event('verified')
            reader = EwsReader(page, case, check_cancel, job_id=job_id)
            guard.boundary = 'inventory'
            inventory = reader.inventory()
            guard.boundary_event('verified')
            guard.boundary = 'metadata'
            downloads = publication_folder(root, storage_folder, downloads_folder)
            scope = reader.case_scope(downloads, inventory=inventory)
            _verify_selected_scope(scope, option, workspace_scope)
            guard.boundary_event('verified')
            guard.boundary = 'publication'
            unblock_failed = 0

            def note_unblock_failed():
                nonlocal unblock_failed
                unblock_failed += 1

            output, saved, total = collect_ews(
                case, inventory, reader.save, downloads, job_id,
                check_cancel, progress.kkp_ews, scope=scope, before_publish=browser_scope.close,
                catalog=load_catalog(root), unblock=unblock, on_unblock_failed=note_unblock_failed,
                confirm_replacement=(replacement_consent(requests, lambda: progress.percent)
                                     if requests is not None else None))
            guard.boundary_event('verified')
        if saved == total:
            if not total:
                message = 'Kasus ini tidak memiliki KKP untuk jenis pajak yang didukung.'
            elif unblock_failed:
                message = ('Unduhan KKP EWS selesai, tetapi sebagian file belum dapat di-unblock otomatis. '
                           'Buka Properties lalu centang Unblock secara manual.')
            else:
                message = 'Unduhan KKP EWS selesai.'
            progress.finished(True, output, message=message)
            return 0
        if unblock_failed:
            message = ('Sebagian KKP EWS belum tersedia atau gagal diunduh, dan sebagian file belum dapat di-unblock otomatis. '
                       'Periksa monitor.xlsx lalu centang Unblock secara manual pada Properties.')
        else:
            message = 'Sebagian KKP EWS belum tersedia atau gagal diunduh. Periksa monitor.xlsx.'
        progress.finished(False, output, message=message)
        return 2

    return _execute_ews_run(
        guard, progress, job_id, steps,
        cancelled_message='Unduhan KKP EWS dihentikan.',
        blocked_message='Login atau akses kasus EWS belum terverifikasi.',
        error_message='Unduhan KKP EWS gagal. Periksa akses EWS dan folder penyimpanan.',
        refused_message=_download_refused_message)


def run_kkp_ews_upload(payload, root, job_id, browser, emit, check_cancel, *, headless,
                       playwright_factory, requests=None, storage_folder=None):
    progress = Progress(job_id, emit)
    guard = _EwsRunGuard(operation='kkp_ews_upload', event='kkp_ews_upload.boundary',
                         job_id=job_id, emit=emit)

    def steps():
        check_cancel()
        inputs, workspace_scope = _split_workspace_scope(payload)
        account, folder = _upload_arguments(inputs, headless, requests)
        diagnostics.record('operation.started', job_id=job_id, operation='kkp_ews_upload',
                           headless=headless)
        guard.boundary = 'browser'
        with contextlib.ExitStack() as browser_scope:
            launch, context, page = _launch_upload_browser(
                browser_scope, root, browser, headless, check_cancel, playwright_factory)
            guard.boundary = 'my_task'
            context, page = _open_my_task(launch, context, page, account, headless, check_cancel,
                                          guard.login_required)
            context, page, cases = _scan_my_task_cases(
                launch, context, page, account, check_cancel, guard.login_required)
            guard.boundary_event('verified')
            guard.boundary = 'selection'
            selected = _select_case(requests, _cases_in_workspace(cases, workspace_scope), progress)
            if selected is None:
                progress.finished(False, None, status='CANCELLED',
                                  message='Unggahan KKP EWS dihentikan.')
                return 4
            case, option = selected
            guard.boundary = 'case_open'
            open_ews_case(page, case, account, guard.login_required, check_cancel,
                          wait_seconds=20 if headless else 300, allow_manual=not headless)
            guard.boundary_event('verified')
            reader = EwsReader(page, case, check_cancel, job_id=job_id)
            guard.boundary = 'inventory'
            inventory = reader.inventory()
            guard.boundary_event('verified')
            guard.boundary = 'metadata'
            downloads = publication_folder(root, storage_folder, downloads_folder)
            scope = reader.case_scope(downloads, inventory=inventory)
            _verify_selected_scope(scope, option, workspace_scope)
            guard.boundary_event('verified')
            guard.boundary = 'upload_preflight'
            uploads, status_update, field_name = plan_ews_uploads(
                case, inventory, folder, downloads=downloads, scope=scope,
                catalog=load_catalog(root))
            total = len(uploads)
            diagnostics.record('kkp_ews_upload.inventory', job_id=job_id, total=total,
                               eligible=total, unsupported=0)
            guard.boundary_event('verified')
            guard.boundary = 'upload'
            if isinstance(storage_folder, dict):
                publication_folder(root, storage_folder, downloads_folder)
            if not _upload_confirmed(uploads, folder, field_name, requests, progress, scope):
                progress.finished(False, None, status='CANCELLED',
                                  message='Unggahan KKP EWS dihentikan.')
                return 4
            if isinstance(storage_folder, dict):
                publication_folder(root, storage_folder, downloads_folder)
            outcome = _upload_rows(
                reader, uploads, field_name, status_update, _required_sheet(inventory),
                job_id, progress, check_cancel)
            guard.boundary_event('verified')
            return _upload_result(progress, folder, outcome)

    return _execute_ews_run(
        guard, progress, job_id, steps,
        cancelled_message='Unggahan KKP EWS dihentikan.',
        blocked_message='Login atau akses kasus EWS belum terverifikasi.',
        error_message='Unggahan KKP EWS gagal. Periksa akses EWS dan folder KKP.',
        refused_message=_upload_refused_message)


def _upload_arguments(payload, headless, requests):
    if not isinstance(payload, dict) or set(payload) != {'account', 'folder'}:
        raise EwsRefused('input')
    account = payload['account']
    if (not isinstance(account, str) or len(account) > 256 or '\0' in account
            or (account and not account.strip())):
        raise EwsRefused('account')
    folder = payload['folder']
    if not isinstance(folder, str) or not folder or len(folder) > 4096 or '\0' in folder:
        raise EwsRefused('upload_folder')
    if requests is None:
        raise EwsRefused('input')
    if type(headless) is not bool:
        raise EwsRefused('input')
    return account, folder


def _launch_upload_browser(browser_scope, root, browser, headless, check_cancel,
                           playwright_factory):
    profile = browser_scope.enter_context(temporary_profile(root, 'login-run'))
    playwright = browser_scope.enter_context(system_ca_manager(playwright_factory()))
    check_cancel()

    def launch(hidden):
        check_cancel()
        owned = playwright.chromium.launch_persistent_context(
            str(profile), channel=browser, headless=hidden, accept_downloads=True,
            service_workers='block', chromium_sandbox=True, locale='id-ID',
            timezone_id='Asia/Jakarta')

        def close_context():
            with contextlib.suppress(Exception):
                owned.close()

        browser_scope.callback(close_context)
        return owned, owned.pages[0] if owned.pages else owned.new_page()

    context, page = launch(headless)
    return launch, context, page


def _manual_login_relaunch(launch, context, account, check_cancel, login_required):
    """Visible login relaunch, then a hidden relaunch on the same profile."""
    with contextlib.suppress(Exception):
        context.close()
    context, page = launch(False)
    open_ews_mytask(page, account, login_required, check_cancel)
    with contextlib.suppress(Exception):
        context.close()
    context, page = _relaunch_upload_hidden(launch, check_cancel)
    open_ews_mytask(page, '', login_required, check_cancel,
                    wait_seconds=20, allow_manual=False)
    return context, page


_MYTASK_AUTH_DRIFT = ('EWS session', 'case_binding', 'EWS manual login')


def _scan_my_task_cases(launch, context, page, account, check_cancel, login_required):
    """Scan My Task, recovering one expired-session drift through login.

    The EWS shell can load /mytask and only redirect an expired session to
    /auth/login after bootstrap; the scan then sees a destroyed context or a
    case-binding/session refusal. Run the bounded visible login flow once and
    rescan on the relaunched page. Verification refusals are not auth drift.

    Returns the current ``(context, page, cases)`` so callers keep ownership
    after a relaunch replaces the browser context.
    """
    try:
        cases = list_my_task_cases(page, check_cancel)
    except AuthBlocked as error:
        if str(error) not in _MYTASK_AUTH_DRIFT:
            raise
        # Recover through the context that actually owns the live page. A
        # relaunch inside _open_my_task can have replaced the context; closing
        # a stale one would close an already-closed browser while the active
        # context still holds the persistent profile lock, blocking relaunch.
        active_context = getattr(page, 'context', None) or context
        context, page = _manual_login_relaunch(
            launch, active_context, account, check_cancel, login_required)
        cases = list_my_task_cases(page, check_cancel)
    return context, page, cases


def _open_my_task(launch, context, page, account, headless, check_cancel, login_required):
    try:
        open_ews_mytask(page, account, login_required, check_cancel,
                        wait_seconds=20 if headless else 300, allow_manual=not headless)
    except EwsManualLoginRequired:
        context, page = _manual_login_relaunch(
            launch, context, account, check_cancel, login_required)
    return context, page


def _relaunch_upload_hidden(launch, check_cancel):
    for attempt in range(3):
        try:
            return launch(True)
        except Exception:
            if attempt == 2:
                raise
            check_cancel()
            time.sleep(0.5 * (attempt + 1))
    raise EwsRefused('input')


def _upload_confirmed(uploads, folder, field_name, requests, progress, scope):
    reply = requests.request('upload', {
        'folder': str(Path(folder)),
        'scope': str(scope),
        'files': [f'{row.folder}/{row.saved_name}' for row in uploads],
        'field': field_name,
    }, progress.percent)
    if (not isinstance(reply, dict) or set(reply) != {'upload'}
            or type(reply['upload']) is not bool):
        raise EwsRefused('upload_response')
    return reply['upload'] is True


def _required_sheet(inventory):
    case_type = inventory['result'].get('caseTypeEws')
    return '0_0' if case_type == 'TAX_SUPERVISORY' else None


@dataclass(frozen=True)
class _UploadOutcome:
    total: int
    confirmed: int = 0
    failed: str | None = None
    uncertain: bool = False
    cancelled: bool = False


def _verify_uploads_unchanged(uploads, required_sheet, check_cancel, job_id):
    for index, row in enumerate(uploads, 1):
        check_cancel()
        try:
            _read_upload_row(row, required_sheet)
        except EwsRefused as error:
            failed = _upload_failure_reason(str(error))
            diagnostics.record('kkp_ews_upload.file_failed', job_id=job_id, ordinal=index,
                               kkp_ews_failure=failed)
            return failed
        except OSError:
            diagnostics.record('kkp_ews_upload.file_failed', job_id=job_id, ordinal=index,
                               kkp_ews_failure='upload_file')
            return 'upload_file'
    return None


def _upload_rows(reader, uploads, field_name, status_update, required_sheet, job_id,
                 progress, check_cancel):
    total = len(uploads)
    progress.kkp_ews_upload(0, total, 0)
    try:
        failed = _verify_uploads_unchanged(uploads, required_sheet, check_cancel, job_id)
    except CaptureCancelled:
        return _UploadOutcome(total, cancelled=True)
    if failed is not None:
        return _UploadOutcome(total, failed=failed, uncertain=failed == 'upload_uncertain')
    uploaded = 0
    for index, row in enumerate(uploads, 1):
        try:
            check_cancel()
            _upload_one(reader, row, field_name, status_update, required_sheet)
        except CaptureCancelled:
            return _UploadOutcome(total, uploaded, cancelled=True)
        except AuthBlocked:
            diagnostics.record('kkp_ews_upload.file_failed', job_id=job_id, ordinal=index,
                               kkp_ews_failure='session')
            return _UploadOutcome(total, uploaded, failed='session')
        except EwsRefused as error:
            failed = _upload_failure_reason(str(error))
            diagnostics.record('kkp_ews_upload.file_failed', job_id=job_id, ordinal=index,
                               kkp_ews_failure=failed)
            return _UploadOutcome(total, uploaded, failed=failed,
                                  uncertain=failed == 'upload_uncertain')
        except OSError:
            diagnostics.record('kkp_ews_upload.file_failed', job_id=job_id, ordinal=index,
                               kkp_ews_failure='upload_file')
            return _UploadOutcome(total, uploaded, failed='upload_file')
        uploaded += 1
        progress.kkp_ews_upload(index, total, uploaded)
    return _UploadOutcome(total, uploaded)


def _read_upload_row(row, required_sheet):
    from .output import _check_directories
    from .output_windows import locked_file

    try:
        _check_directories(dict(row.directories))
        _plain_directory(row.path.parent)
        _upload_file(row.path)
        with locked_file(row.path) as stream:
            info = os.fstat(stream.fileno())
            if not 0 < info.st_size <= _MAX_WORKBOOK_BYTES:
                raise EwsRefused('upload_changed')
            data = stream.read(_MAX_WORKBOOK_BYTES + 1)
            if len(data) != info.st_size:
                raise EwsRefused('upload_changed')
    except EwsRefused:
        raise EwsRefused('upload_changed') from None
    except (OSError, ValueError):
        raise EwsRefused('upload_changed') from None
    digest = hashlib.sha256(data).hexdigest()
    if (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, digest) != row.fingerprint:
        raise EwsRefused('upload_changed')
    try:
        _verify_macro_workbook_bytes(data, required_sheet=required_sheet)
    except EwsRefused:
        raise EwsRefused('upload_changed') from None
    return data


def _upload_one(reader, row, field_name, status_update, required_sheet):
    data = _read_upload_row(row, required_sheet)
    reader.upload(row, field_name, status_update, data)


def _upload_failure_reason(reason):
    if reason == 'workbook':
        return 'upload_workbook'
    if reason in diagnostics.ENUMS['kkp_ews_failure']:
        return reason
    return 'unknown'


def _upload_changed_message():
    return 'File KKP EWS berubah setelah verifikasi. Unggahan dibatalkan.'


def _upload_ambiguous_message():
    return 'Nama file KKP EWS ambigu karena memerlukan akhiran tabrakan. Unggahan dibatalkan.'


def _upload_scope_message():
    return 'Folder KKP EWS tidak cocok dengan NPWP dan tahun pajak kasus EWS yang terverifikasi.'


def _upload_failure_message(failed):
    return {
        'upload_rejected': 'EWS menolak unggahan KKP EWS.',
        'upload_workbook': 'File KKP EWS tidak valid atau bukan workbook macro yang didukung.',
        'upload_file': 'File KKP EWS tidak dapat dibaca ulang.',
        'upload_changed': _upload_changed_message(),
    }.get(failed, 'Unggahan KKP EWS gagal. Periksa status EWS.')


def _upload_refused_message(error):
    return {
        'my_task_empty': 'Tidak ada kasus aktif di My Task EWS.',
        'my_task': 'Daftar kasus My Task EWS belum dapat diverifikasi.',
        'selection': 'Kasus EWS yang dipilih tidak valid.',
        'selection_response': 'Konfirmasi pilihan kasus EWS tidak valid.',
        'upload_folder': 'Folder KKP EWS tidak ditemukan atau tidak valid.',
        'upload_scope': _upload_scope_message(),
        'upload_ambiguous': _upload_ambiguous_message(),
        'upload_changed': _upload_changed_message(),
        'upload_state': 'Status unggah KKP EWS pada kasus ini tidak dapat diverifikasi.',
        'upload_role': 'Akun ini belum berwenang mengunggah KKP EWS pada kasus ini.',
        'upload_missing': 'File KKP EWS yang diunggah belum lengkap di folder terpilih.',
        'upload_workbook': 'File KKP EWS tidak valid atau bukan workbook macro yang didukung.',
        'upload_inventory': 'Daftar atau ID baris KKP EWS belum dapat diverifikasi.',
        'upload_pending': 'Sebagian baris KKP EWS belum memiliki file asli di kasus ini.',
        'upload_empty': 'Kasus ini tidak memiliki KKP yang didukung untuk diunggah.',
        'upload_response': 'Konfirmasi unggahan KKP EWS tidak valid.',
        'upload_uncertain': 'Status unggahan KKP EWS tidak dapat dipastikan. Periksa EWS secara baca-saja.',
    }.get(error, 'Kasus, daftar, atau file KKP EWS belum dapat diverifikasi.')


def _upload_result(progress, folder, outcome):
    output = str(Path(folder))
    if (outcome.failed is None and not outcome.uncertain and not outcome.cancelled
            and outcome.confirmed == outcome.total):
        progress.finished(True, output, message='Unggahan KKP EWS selesai.',
                          verified=outcome.confirmed, total=outcome.total)
        return 0
    if outcome.uncertain:
        progress.finished(
            False, output,
            message=(f'Status unggahan KKP EWS tidak dapat dipastikan '
                     f'({outcome.confirmed}/{outcome.total} terkonfirmasi). '
                     'Jangan unggah ulang sebelum memeriksa status EWS secara baca-saja.'),
            verified=outcome.confirmed, total=outcome.total)
        return 2
    if outcome.confirmed:
        if outcome.cancelled:
            message = (f'Unggahan KKP EWS dihentikan setelah {outcome.confirmed}/{outcome.total} '
                       'file terunggah. Periksa status EWS sebelum mengunggah ulang.')
        else:
            message = (f'Sebagian KKP EWS sudah terunggah ({outcome.confirmed}/{outcome.total}), '
                       'tetapi sebagian gagal. Periksa status EWS.')
        progress.finished(False, output, message=message,
                          verified=outcome.confirmed, total=outcome.total)
        return 2
    if outcome.cancelled:
        progress.finished(False, None, status='CANCELLED', message='Unggahan KKP EWS dihentikan.')
        return 4
    if outcome.failed == 'session':
        progress.finished(False, None, status='BLOCKED',
                          message='Login atau akses kasus EWS belum terverifikasi.')
        return 3
    progress.finished(False, None, status='BLOCKED', message=_upload_failure_message(outcome.failed))
    return 3
