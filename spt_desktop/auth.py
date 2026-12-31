"""Use only an inspected origin-bound sign-in form; challenges stay manual."""
import time
from functools import partial
from urllib.parse import urlsplit

from playwright.sync_api import Error as PlaywrightError

from . import diagnostics
from .credentials import ALLOWED_ORIGINS,LOGIN_ORIGIN,read_login

SEARCH_URL = 'https://coretax.intranet.pajak.go.id/returnsheets/id-ID/taxpayer-search'
CORETAX_ORIGIN = 'https://coretax.intranet.pajak.go.id'
HOME_PATH = '/home/id-ID/'
_AUTHORIZE_PATH = '/identityprovider/connect/authorize'
# Relaunching headless on a persistent profile just after closing the visible
# context can race the profile lock; a short bounded retry clears it.
_RELAUNCH_ATTEMPTS = 3
_RELAUNCH_BACKOFF = 1.5


class AuthBlocked(RuntimeError):
    pass


class CoretaxAuthorizeUnavailable(AuthBlocked):
    def __init__(self):
        super().__init__('Login Coretax gagal (HTTP 500). Coba lagi nanti.')


def _origin(url):
    parts=urlsplit(url)
    return f'{parts.scheme}://{parts.netloc}'


def _watch_authorize_failure(page, check_cancel):
    failed = False

    def observe(response):
        nonlocal failed
        if failed or response.status != 500:
            return
        url = response.url
        if _origin(url) != CORETAX_ORIGIN or urlsplit(url).path != _AUTHORIZE_PATH:
            return
        request = response.request
        if request.method != 'GET' or not request.is_navigation_request():
            return
        try:
            failed = request.frame == page.main_frame
        except PlaywrightError:
            return
        if failed:
            diagnostics.record('auth.state', reason='coretax_authorize_http_500',
                               observed_origin='coretax', method='GET', resource_type='document')

    def check_auth():
        check_cancel()
        if failed:
            raise CoretaxAuthorizeUnavailable

    page.on('response', observe)
    return check_auth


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
    # Localized home is a navigation hint only, never proof of account identity.
    # Use the same inspected Indonesian search URL from either landing page.
    return (_origin(page.url)==CORETAX_ORIGIN
            and urlsplit(page.url).path in (HOME_PATH, '/home/en-US/', '/home/en-GB/', '/home/en/'))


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
    check_cancel()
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


def _launch_owned_browser(playwright, profile, browser, check_cancel, headless):
    check_cancel()
    try:
        owned = playwright.chromium.launch_persistent_context(
            str(profile), channel=browser, headless=headless, viewport={'width': 1600, 'height': 1000},
            service_workers='block', locale='id-ID', timezone_id='Asia/Jakarta', chromium_sandbox=True,
            args=['--disable-blink-features=AutomationControlled'])
        # Only contexts created with this policy may capture/replay a PDF POST.
        owned._spt_financial_route_policy = 'service_workers_blocked'
    except Exception:
        raise AuthBlocked('Browser tidak dapat dibuka. Pastikan Edge/Chrome terpasang dan profil tidak dipakai.') from None
    try:
        page = owned.pages[0] if owned.pages else owned.new_page()
        check_auth = _watch_authorize_failure(page, check_cancel)
        try:
            page.goto(SEARCH_URL, wait_until='domcontentloaded', timeout=60000)
        except PlaywrightError:
            check_auth()
            raise
        check_auth()
        return owned, page, check_auth
    except BaseException:
        owned.close()
        raise


@diagnostics.traced('authentication')
def authenticate_owned(playwright,profile,browser,headless,emit,check_cancel,manual_timeout=300,*,account=None):
    """Return an application-owned authorized browser context for read-only capture.

    Use only approved browsers/origins and saved credentials from the protected
    store. Emit fixed login state, respect Stop and bound manual readiness by
    manual_timeout. Unproved sign-in/challenges stay manual or raise AuthBlocked;
    never bypass CAPTCHA/MFA. Caller must close the returned owned context."""
    if browser not in ('msedge','chrome'):raise AuthBlocked('Pilih Microsoft Edge atau Chrome.')
    context=None
    launch = partial(_launch_owned_browser, playwright, profile, browser, check_cancel)
    try:
        context,page,check_auth=launch(headless)
        if account and (authenticated(page) or _at_home(page)):
            raise AuthBlocked('Sesi SSO belum dapat dikaitkan dengan akun tersimpan. Gunakan mode login manual.')
        if authenticated(page):return context,page
        if _at_home(page) and _wait_ready(page,time.monotonic()+10,check_auth,emit=emit):return context,page
        if _origin(page.url) not in ALLOWED_ORIGINS:
            raise AuthBlocked('Login beralih ke origin yang tidak disetujui. Hubungi administrator.')
        attempted=try_saved_login(page,check_auth,account=account) if account is not None else try_saved_login(page,check_auth)
        check_auth()
        if attempted and _wait_ready(page,time.monotonic()+20,check_auth,emit=emit):
            # A visible browser can accept another operator's sign-in during this wait.
            if account and headless:
                context._spt_saved_login_account = account
            return context,page
        if not attempted:
            # The login readiness probe may have discovered an existing SSO
            # session while waiting for the form. Reuse it only in manual
            # account mode; the saved-account identity is still unproved.
            check_cancel()
            ready = authenticated(page)
            home = not ready and _at_home(page)
            if ready or home:
                if account:
                    raise AuthBlocked('Sesi SSO belum dapat dikaitkan dengan akun tersimpan. Gunakan mode login manual.')
                if ready or _wait_ready(page,time.monotonic()+10,check_auth,emit=emit):
                    check_auth()
                    return context,page
        if headless:
            context.close(); context=None
            context,page,check_auth=launch(False)
        emit('login_required','Selesaikan login/CAPTCHA/MFA di browser aplikasi. Maksimal 5 menit; otomatis lanjut setelah Pencarian WP terverifikasi.')
        if not _wait_ready(page,time.monotonic()+manual_timeout,check_auth,emit=emit):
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
                    context,page,check_auth=launch(True)
                    break
                except CoretaxAuthorizeUnavailable:
                    raise
                except Exception:
                    # Exception, not BaseException: a cancellation (KeyboardInterrupt)
                    # must propagate instead of being retried as a profile race.
                    context=None
                    if attempt + 1 < _RELAUNCH_ATTEMPTS:
                        _backoff(_RELAUNCH_BACKOFF * (attempt + 1), check_cancel)
            if context is None:
                diagnostics.record('auth.state', reason='headless_relaunch_failed',
                                   transport_failure='context_closed')
                context,page,check_auth=launch(False)
                # The session is already authenticated, so the visible context
                # normally reaches ready at once; only ask for a login when it
                # genuinely does not.
                if not _wait_ready(page,time.monotonic()+10,check_auth,emit=emit):
                    emit('login_required','Sesi headless tidak dapat dibuka; lanjutkan di browser terlihat.')
            elif _wait_ready(page,time.monotonic()+10,check_auth,emit=emit):
                return context,page
            else:
                context.close(); context=None
                context,page,check_auth=launch(False)
                emit('login_required','Sesi headless tidak diterima. Lanjutkan login di browser terlihat.')
            if not _wait_ready(page,time.monotonic()+manual_timeout,check_auth,emit=emit):
                raise AuthBlocked('Sesi browser terlihat belum siap.')
        return context,page
    except BaseException as error:
        if context is not None:
            try:
                if isinstance(error, PlaywrightError):
                    check_auth()
            finally:
                context.close()
        raise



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
