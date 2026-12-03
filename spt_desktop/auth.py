"""Use only an inspected origin-bound sign-in form; challenges stay manual."""
from spt_desktop import diagnostics
import contextlib
import ctypes
from ctypes import wintypes
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import urlsplit
from .credentials import ALLOWED_ORIGINS,LOGIN_ORIGIN,read_login
from .paths import reject_windows_device_component

SEARCH_URL = 'https://coretax.intranet.pajak.go.id/returnsheets/id-ID/taxpayer-search'
CORETAX_ORIGIN = 'https://coretax.intranet.pajak.go.id'
HOME_PATH = '/home/id-ID/'
# Relaunching headless on a persistent profile just after closing the visible
# context can race the profile lock; a short bounded retry clears it.
_RELAUNCH_ATTEMPTS = 3
_RELAUNCH_BACKOFF = 1.5


class AuthBlocked(RuntimeError):
    pass


def _origin(url):
    parts=urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}'


def authenticated(page):
    return (_origin(page.url)==CORETAX_ORIGIN and '/returnsheets/' in urlsplit(page.url).path
            and page.locator('#ObjectPermitNumber:visible').count()==1)


def _has_challenge(page):
    challenges='[autocomplete="one-time-code"],#captcha,.g-recaptcha,.h-captcha,iframe[src*="captcha" i],input[name*="captcha" i]'
    return bool(page.locator(challenges).count())


def _submission(button):
    # Read browser-resolved properties: a base URL and empty method override can
    # change the actual destination/method even when raw attributes look safe.
    return button.evaluate('''(button)=>({
        action:button.hasAttribute('formaction')?button.formAction:button.form.action,
        method:button.hasAttribute('formmethod')?button.formMethod:button.form.method
    })''')


def _login_fields(page):
    origin=_origin(page.url)
    if origin not in ALLOWED_ORIGINS:return None
    if _has_challenge(page):return None
    forms=page.locator('form')
    if forms.count()!=1:return None
    form=forms.first
    meta=form.evaluate('(e)=>({method:e.method,action:e.action})')
    if str(meta['method']).lower()!='post' or _origin(meta['action'])!=origin:return None
    identifiers=form.locator('input[autocomplete="username"],input[type="email"],input[name="username" i],input[id="username" i]')
    passwords=form.locator('input[type="password"]')
    buttons=form.locator('button[type="submit"],input[type="submit"]')
    if identifiers.count()!=1 or passwords.count()!=1 or buttons.count()!=1:return None
    identifier,password,button=identifiers.first,passwords.first,buttons.first
    if password.get_attribute('autocomplete')=='new-password':return None
    if not all(e.is_visible() and e.is_enabled() for e in (identifier,password,button)):return None
    submission=_submission(button)
    if _origin(submission['action'])!=origin or submission['method'].lower()!='post':return None
    visible_label=button.locator('.indicator-label:visible')
    caption=visible_label.first.inner_text() if visible_label.count()==1 else button.inner_text()
    label=(button.get_attribute('aria-label') or caption or button.get_attribute('value') or '').strip().casefold()
    if label not in ('login','log in','sign in','masuk'):return None
    action=submission['action']
    segments=[part.casefold() for part in urlsplit(action).path.split('/') if part]
    login_paths={'login','log-in','signin','sign-in','logon','session','sessions','authenticate','authentication'}
    if segments and not any(part in login_paths for part in segments):return None
    if not segments and not any(part.casefold() in login_paths for part in urlsplit(page.url).path.split('/')):return None
    if any(part in {'returnsheets','registration','submit','logout','signout'} for part in segments):return None
    editable=form.locator('input,textarea,select')
    fields=0
    for index in range(editable.count()):
        field=editable.nth(index)
        if field.is_visible() and field.is_enabled() and field.get_attribute('type') not in ('submit','button'):
            if field.get_attribute('readonly') is not None:return None
            fields+=1
    if fields!=2:return None
    return origin,identifier,password,button


def _bind_login_fields(page,fields):
    origin=fields[0]
    controls=tuple(locator.element_handle() for locator in fields[1:])
    form=controls[-1].evaluate_handle('(button)=>button.form')
    submission=_submission(controls[-1])
    def current():
        if _origin(page.url)!=origin:return False
        inspected=_login_fields(page)
        if inspected is None or inspected[0]!=origin:return False
        latest=tuple(locator.element_handle() for locator in inspected[1:])
        if _submission(latest[-1])!=submission:return False
        if not form.evaluate('(form,button)=>form.isConnected && form===button.form',latest[-1]):return False
        return all(original.evaluate('(element,current)=>element.isConnected && element===current',fresh)
                   for original,fresh in zip(controls,latest))
    return (origin,*controls),current


def try_saved_login(page,check_cancel,*,account=None):
    check_cancel()
    if account=='':return False
    fields=_login_fields(page)
    if fields is None:
        _,fields=_wait_login_ready(page,LOGIN_ORIGIN,check_cancel,5,lambda reason:None)
    if fields is None or fields[0]!=LOGIN_ORIGIN:return False
    try:
        fields,current=_bind_login_fields(page,fields)
        origin,identifier,password,button=fields
        if not current():return False
        check_cancel()
        login=read_login(origin)
        if login is None or (account is not None and login.identifier!=account):return False
        if not current():return False
        check_cancel()
        identifier.fill(login.identifier,timeout=5000)
        if not current():return False
        check_cancel()
        password.fill(login.password,timeout=5000)
        if not current():return False
        check_cancel()
        button.click(timeout=5000)
        return True
    except Exception:
        # Playwright call logs may include fill arguments; never forward this exception.
        return False


def _at_home(page):
    return _origin(page.url)==CORETAX_ORIGIN and urlsplit(page.url).path==HOME_PATH


def _open_search_from_home(page,check_cancel,timeout=30000,emit=None):
    if not _at_home(page):return False
    check_cancel()
    if emit:emit('progress','Beranda Coretax terdeteksi; membuka Pencarian WP untuk verifikasi sesi…')
    page.goto(SEARCH_URL,wait_until='domcontentloaded',timeout=timeout)
    return True


def _wait_ready(page,deadline,check_cancel,emit=None):
    opened_search=False
    while time.monotonic()<deadline:
        check_cancel()
        if authenticated(page):return True
        if not opened_search and _at_home(page):
            remaining=max(1,int((deadline-time.monotonic())*1000))
            opened_search=_open_search_from_home(page,check_cancel,timeout=min(30000,remaining),emit=emit)
            continue
        page.wait_for_timeout(200)
    return False


def _backoff(seconds, check_cancel, slice_seconds=0.25):
    """Sleep in slices so Stop is honoured during the relaunch backoff."""
    deadline = time.monotonic() + seconds
    while True:
        check_cancel()
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return
        time.sleep(min(slice_seconds, remaining))


@diagnostics.traced('authentication')
def authenticate_owned(playwright,profile,browser,headless,emit,check_cancel,manual_timeout=300,*,account=None):
    """Return an application-owned authorized browser context for read-only capture.

    Use only approved browsers/origins and saved credentials from the protected
    store. Emit fixed login state, respect Stop and bound manual readiness by
    manual_timeout. Unproved sign-in/challenges stay manual or raise AuthBlocked;
    never bypass CAPTCHA/MFA. Caller must close the returned owned context."""
    if browser not in ('msedge','chrome'):raise AuthBlocked('Pilih Microsoft Edge atau Chrome.')
    context=None
    def launch(hidden):
        check_cancel()
        try:
            owned=playwright.chromium.launch_persistent_context(str(profile),channel=browser,
                headless=hidden,viewport={'width':1600,'height':1000},service_workers='block',
                locale='id-ID',timezone_id='Asia/Jakarta')
            # Only contexts created with this policy may capture/replay a PDF POST.
            owned._spt_financial_route_policy = 'service_workers_blocked'
        except Exception:
            raise AuthBlocked('Browser tidak dapat dibuka. Pastikan Edge/Chrome terpasang dan profil tidak dipakai.') from None
        try:
            page=owned.pages[0] if owned.pages else owned.new_page()
            page.goto(SEARCH_URL,wait_until='domcontentloaded',timeout=60000)
            return owned,page
        except BaseException:
            owned.close()
            raise
    try:
        context,page=launch(headless)
        if account and (authenticated(page) or _at_home(page)):
            raise AuthBlocked('Sesi SSO belum dapat dikaitkan dengan akun tersimpan. Gunakan mode login manual.')
        if authenticated(page):return context,page
        if _at_home(page) and _wait_ready(page,time.monotonic()+10,check_cancel,emit=emit):return context,page
        if _origin(page.url) not in ALLOWED_ORIGINS:
            raise AuthBlocked('Login beralih ke origin yang tidak disetujui. Hubungi administrator.')
        attempted=try_saved_login(page,check_cancel,account=account) if account is not None else try_saved_login(page,check_cancel)
        if attempted and _wait_ready(page,time.monotonic()+20,check_cancel,emit=emit):return context,page
        if account and not attempted and (authenticated(page) or _at_home(page)):
            raise AuthBlocked('Sesi SSO belum dapat dikaitkan dengan akun tersimpan. Gunakan mode login manual.')
        if headless:
            context.close(); context=None
            context,page=launch(False)
        emit('login_required','Selesaikan login/CAPTCHA/MFA di browser aplikasi. Maksimal 5 menit; otomatis lanjut setelah Pencarian WP terverifikasi.')
        if not _wait_ready(page,time.monotonic()+manual_timeout,check_cancel,emit=emit):
            raise AuthBlocked('Login manual belum selesai; tekan Mulai untuk mencoba lagi.')
        if headless:
            # The visible session is authenticated at this point. Relaunching
            # headless on the same persistent profile can fail while the
            # profile is still being released after close, and that used to
            # abort the whole job and discard a working login. Retry briefly,
            # then fall back to a visible context rather than failing.
            context.close(); context=None
            for attempt in range(_RELAUNCH_ATTEMPTS):
                try:
                    context,page=launch(True)
                    break
                except Exception:
                    # Exception, not BaseException: a cancellation (KeyboardInterrupt)
                    # must propagate instead of being retried as a profile race.
                    context=None
                    if attempt + 1 < _RELAUNCH_ATTEMPTS:
                        _backoff(_RELAUNCH_BACKOFF * (attempt + 1), check_cancel)
            if context is None:
                diagnostics.record('auth.state', reason='headless_relaunch_failed',
                                   transport_failure='context_closed')
                context,page=launch(False)
                # The session is already authenticated, so the visible context
                # normally reaches ready at once; only ask for a login when it
                # genuinely does not.
                if not _wait_ready(page,time.monotonic()+10,check_cancel,emit=emit):
                    emit('login_required','Sesi headless tidak dapat dibuka; lanjutkan di browser terlihat.')
            elif _wait_ready(page,time.monotonic()+10,check_cancel,emit=emit):
                return context,page
            else:
                context.close(); context=None
                context,page=launch(False)
                emit('login_required','Sesi headless tidak diterima. Lanjutkan login di browser terlihat.')
            if not _wait_ready(page,time.monotonic()+manual_timeout,check_cancel,emit=emit):
                raise AuthBlocked('Sesi browser terlihat belum siap.')
        return context,page
    except BaseException:
        if context is not None:context.close()
        raise


_SESSION_MAGIC = b'SPTSESSION1\n'
# Optional entropy binds the blob to this application as well as the Windows
# user, so a copy stolen by another local process is not directly decryptable.
_SESSION_ENTROPY = b'spt-downloader:session:v1'
_CRYPTPROTECT_UI_FORBIDDEN = 0x1


class _DataBlob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_ubyte))]


def _dpapi_protect(data):
    """Encrypt ``data`` to a Windows user-bound blob (DPAPI)."""
    if sys.platform != 'win32':
        raise OSError('Windows DPAPI user-bound encryption is required')
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    crypt.CryptProtectData.argtypes = [ctypes.POINTER(_DataBlob), wintypes.LPCWSTR,
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    crypt.CryptProtectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.restype = wintypes.HANDLE
    source = (ctypes.c_ubyte * len(data)).from_buffer_copy(data)
    entropy = (ctypes.c_ubyte * len(_SESSION_ENTROPY)).from_buffer_copy(_SESSION_ENTROPY)
    blob_in = _DataBlob(len(data), source)
    ent = _DataBlob(len(_SESSION_ENTROPY), entropy)
    blob_out = _DataBlob()
    try:
        if not crypt.CryptProtectData(ctypes.byref(blob_in), 'SPTDownloader session',
                ctypes.byref(ent), None, None, _CRYPTPROTECT_UI_FORBIDDEN,
                ctypes.byref(blob_out)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel.LocalFree(blob_out.pbData)
        ctypes.memset(source, 0, len(data))


def _dpapi_unprotect(blob):
    """Decrypt a Windows user-bound blob produced by :func:`_dpapi_protect`."""
    if sys.platform != 'win32':
        raise OSError('Windows DPAPI user-bound encryption is required')
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    crypt.CryptUnprotectData.argtypes = [ctypes.POINTER(_DataBlob), ctypes.c_void_p,
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
        wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    crypt.CryptUnprotectData.restype = wintypes.BOOL
    kernel.LocalFree.argtypes = [wintypes.HANDLE]
    kernel.LocalFree.restype = wintypes.HANDLE
    source = (ctypes.c_ubyte * len(blob)).from_buffer_copy(blob)
    entropy = (ctypes.c_ubyte * len(_SESSION_ENTROPY)).from_buffer_copy(_SESSION_ENTROPY)
    blob_in = _DataBlob(len(blob), source)
    ent = _DataBlob(len(_SESSION_ENTROPY), entropy)
    blob_out = _DataBlob()
    try:
        if not crypt.CryptUnprotectData(ctypes.byref(blob_in), None, ctypes.byref(ent),
                None, None, _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(blob_out)):
            raise ctypes.WinError(ctypes.get_last_error())
        return ctypes.string_at(blob_out.pbData, blob_out.cbData)
    finally:
        if blob_out.pbData:
            kernel.LocalFree(blob_out.pbData)
        ctypes.memset(source, 0, len(blob))


def _validate_session_state(state):
    """Validate the supported storage-state schema; never echo credential values."""
    if not isinstance(state, dict) or not isinstance(state.get('cookies'), list):
        raise ValueError('Browser storage state is unavailable or malformed')
    if not state['cookies']:
        raise ValueError('Browser storage state carries no session cookies')
    for cookie in state['cookies']:
        if not isinstance(cookie, dict):
            raise ValueError('Browser storage state cookie is malformed')
        if (not isinstance(cookie.get('name'), str) or not cookie['name']
                or not isinstance(cookie.get('value'), str)
                or not isinstance(cookie.get('domain'), str)
                or not isinstance(cookie.get('path'), str)):
            raise ValueError('Browser storage state cookie is malformed')
    origins = state.get('origins', [])
    if not isinstance(origins, list):
        raise ValueError('Browser storage state origins are malformed')
    for entry in origins:
        if (not isinstance(entry, dict) or not isinstance(entry.get('origin'), str)
                or entry['origin'] not in ALLOWED_ORIGINS
                or not isinstance(entry.get('localStorage'), list)):
            raise ValueError('Browser storage state carries an unapproved origin')
    return state


def export_session(page, target, *, check_cancel=None):
    """Seal an authenticated, application-owned session to a user-bound file.

    ``page`` must be the live authenticated page: this refuses an
    unauthenticated page or one outside the approved Coretax origins, so the
    helper cannot be turned into a general-purpose credential exporter.

    The session is encrypted with Windows DPAPI (user + application bound) and
    written atomically; the file is useless on another machine or user account.
    It is a bearer credential: never log it, never commit it. Restore it with
    :func:`import_session` into a persistent context; do not pass it to
    ``launch_persistent_context`` (that argument does not exist).

    ``check_cancel`` (Stop) is honoured before the browser read, after it, and
    before the atomic swap. A crash or Stop leaves any previous file intact.
    """
    if check_cancel is not None:
        check_cancel()
    if not authenticated(page) or _origin(page.url) not in ALLOWED_ORIGINS:
        raise ValueError('Session export requires a verified, approved sign-in')
    state = _validate_session_state(page.context.storage_state())
    if check_cancel is not None:
        check_cancel()
    destination = Path(target)
    if destination.name in ('.', '..') or not destination.name:
        raise ValueError('Session export target must be a file path')
    reject_windows_device_component(destination.name)
    sealed = _SESSION_MAGIC + _dpapi_protect(
        json.dumps(state, ensure_ascii=False).encode('utf-8'))
    folder = destination.parent if destination.parent != Path('') else Path('.')
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(dir=str(folder), prefix='.spt-session-', suffix='.tmp')
    try:
        with os.fdopen(fd, 'wb') as handle:
            handle.write(sealed)
            handle.flush()
            os.fsync(handle.fileno())
        if check_cancel is not None:
            check_cancel()
        os.replace(temporary, destination)
    except BaseException:
        # Best-effort cleanup must not mask the original failure or a Stop.
        with contextlib.suppress(OSError):
            os.unlink(temporary)
        raise
    return destination


def import_session(context, target, *, check_cancel=None):
    """Restore a sealed session into an application-owned persistent context.

    Fails closed if the file is not a sealed session for this user and
    application. The caller must still verify ``authenticated(page)`` afterwards;
    this does not bypass the normal authentication boundary.
    """
    if check_cancel is not None:
        check_cancel()
    blob = Path(target).read_bytes()
    if not blob.startswith(_SESSION_MAGIC):
        raise ValueError('Session file is not a sealed SPT session')
    state = _validate_session_state(json.loads(_dpapi_unprotect(blob[len(_SESSION_MAGIC):])))
    if check_cancel is not None:
        check_cancel()
    context.add_cookies(state['cookies'])
    return context


def _wait_login_ready(page, expected_origin, check_cancel, timeout, observe):
    """Wait for an observable login/session, not a momentarily stable entry URL."""
    deadline = time.monotonic() + timeout
    while True:
        check_cancel()
        initial_origin = _origin(page.url)
        if initial_origin not in ALLOWED_ORIGINS:
            return 'origin_blocked', None
        if authenticated(page):
            return 'existing_session', None
        if _at_home(page):
            return 'existing_home', None
        if _has_challenge(page):
            return 'challenge', None
        fields = _login_fields(page)
        if fields is None and page.locator('form').count():
            # A form can appear between observations; unsafe forms are not retried.
            check_cancel()
            fields = _login_fields(page)
            if fields is None:
                return 'unsafe_form', None
        if fields is not None:
            if fields[0] != initial_origin or _origin(page.url) != initial_origin:
                return 'form_changed', None
            observe('login_form_ready')
            return 'login_form_ready', fields
        current = _origin(page.url)
        if current not in ALLOWED_ORIGINS:
            return 'origin_blocked', None
        path = urlsplit(page.url).path
        entry_shell = current == CORETAX_ORIGIN and path in (
            '/returnsheets/id-ID/', '/returnsheets/id-ID/taxpayer-search')
        satu_shell = current == ALLOWED_ORIGINS[0] and path == '/login'
        if not (entry_shell or satu_shell or current == expected_origin):
            return 'unsafe_form', None
        observe('waiting_redirect' if entry_shell else 'waiting_form')
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            return 'readiness_timeout', None
        page.wait_for_timeout(min(200, max(1, int(remaining * 1000))))
