"""Read the inspected Appportal e-Faktur module and retain its original CSVs."""
import base64
import binascii
from contextlib import contextmanager
import codecs
import csv
import hashlib
from io import StringIO, TextIOWrapper
import re
import time
from urllib.parse import urlencode, urlsplit

from playwright.sync_api import Error as BrowserError

from . import diagnostics
from .auth import AuthBlocked, _has_challenge
from .credentials import APPPORTAL_ORIGIN, LOGIN_ORIGIN, read_appportal_username, read_login
from .paths import FAKTUR_AUDIT_NAME


_LOGIN = APPPORTAL_ORIGIN + '/login/'
_LOGIN_ACTION = APPPORTAL_ORIGIN + '/login/login/loging_simpel'
_HOME = APPPORTAL_ORIGIN + '/portal/index.php'
_MODULE = '/portal/objekfakturct/'
_SEARCH_PATH = 'objekfakturct/hasil_oracle.php'
_SEARCH = APPPORTAL_ORIGIN + '/portal/' + _SEARCH_PATH
_ROLES = (('1', 'Penjual', 'Faktur Penjualan'), ('2', 'Pembeli', 'Faktur Pembelian'))
_PKPM = '1'
_STATUS = '2'
_KASUS = ''
_STEP_NAMES = {'search': 'Pencarian', 'summary': 'Unduhan Faktur', 'detail': 'Unduhan Detil Objek Faktur'}
_SEARCH_PHASE_NAMES = {'filters': 'pemeriksaan filter', 'request': 'pengiriman Cari',
                       'response': 'pemeriksaan respons'}
_SEARCH_TIMEOUT_MS = 45000
_DOWNLOAD_TIMEOUT_MS = 300000
_SEARCH_LIMIT = 1 << 20
_DOWNLOAD_LIMIT = 256 << 20
_CHUNK = 1 << 20
_POLL_MS = 100
_TOKEN = re.compile(r'[A-Za-z0-9+/=_-]{1,512}', re.ASCII)
_DISPOSITION = re.compile(r'\s*attachment\s*;\s*filename\s*=\s*+("?)([^";\r\n]++)\1\s*+;?\s*',
                           re.ASCII | re.IGNORECASE)
_FILENAME = re.compile(r'(objekfaktur|objekfakturdetil)_([0-9]{16})_tahun_([0-9]{6})_(penjual|pembeli)_semua\.csv',
                       re.ASCII)
_ROLE_FILENAMES = {'1': 'penjual', '2': 'pembeli'}
_ROUTE_FILENAMES = {'download_oracle1.php': 'objekfaktur', 'download_oracle_detil.php': 'objekfakturdetil'}
_BROWSER_FAILURES = {
    'browser_launch': 'Browser untuk Appportal tidak dapat dibuka.',
    'login_page': 'Halaman login Appportal tidak dapat dibuka.',
    'login_wait': 'Browser terputus saat menunggu login Appportal.',
    'portal_menu': 'Menu Aplikasi Konfirmasi A tidak dapat dibuka.',
    'module_menu': 'Menu Detil e-Faktur CTAS tidak dapat dibuka.',
    'module_ready': 'Formulir pencarian Detil e-Faktur CTAS tidak siap.',
    'session_read': 'Sesi Appportal dari login manual tidak dapat dibaca.',
    'session_restore': 'Sesi Appportal tidak dapat dimuat di browser background.',
    'session_check': 'Halaman Appportal tidak dapat dibuka kembali di browser background.',
    'browser_close': 'Browser Appportal terputus saat pekerjaan sedang ditutup.',
}
_HEADERS = ['NPWP', 'Nama WP', 'Jalan', 'Telp', 'Kd KLU', 'Tgl PKP',
            'Download (yang menjadi acuan adalah nilai dpp di header)']
_CSV_DELIMITERS = {',': 'comma', ';': 'semicolon', '\t': 'tab', '|': 'pipe'}


class FakturRefused(ValueError):
    """Identity or route could not be bound to the approved read-only scope."""


class FakturIncomplete(RuntimeError):
    """The portal did not deliver a complete CSV for the current scope."""


class FakturManualLogin(AuthBlocked):
    """Appportal needs the operator to sign in in a visible browser."""


class FakturTransferInterrupted(RuntimeError):
    """A direct portal request did not finish; the remaining scopes stay pending."""


class FakturSearchInterrupted(RuntimeError):
    def __init__(self, phase):
        super().__init__('Appportal search was interrupted')
        self.phase = phase


class FakturBrowserFailure(RuntimeError):
    def __init__(self, boundary):
        super().__init__(_BROWSER_FAILURES[boundary])
        self.boundary = boundary


@contextmanager
def faktur_browser_step(boundary):
    try:
        with diagnostics.measure('faktur', operation='faktur', faktur_boundary=boundary):
            yield
    except BrowserError as error:
        raise FakturBrowserFailure(boundary) from error


def _same_document(url, expected):
    return urlsplit(url)._replace(fragment='').geturl() == expected


def _login_saved(page, check_cancel) -> str | None:
    if page.url != _LOGIN or _has_challenge(page) or page.locator('form').count() != 1:
        return None
    form = page.locator('form#loginform')
    try:
        if form.count() != 1:
            return None
        owner = form.element_handle(timeout=5000)
        verified = '''(form, action) => {
            if (!form.isConnected || location.href !== action.page || form.method !== 'post'
                    || form.action !== action.submit || form.elements.length !== 3) return false;
            const [user, password, submit] = form.elements;
            return user.matches('input[type="text"][name="username"]:enabled:not([readonly])')
                && password.matches('input#passwordField[type="password"][name="password"]:enabled:not([readonly])')
                && submit.matches('input#loginsub[type="submit"]:enabled')
                && submit.value.trim() === 'Login'
                && !submit.hasAttribute('formaction') && !submit.hasAttribute('formmethod');
        }'''
        binding = {'page': _LOGIN, 'submit': _LOGIN_ACTION}
        if not owner.evaluate(verified, binding):
            return None
        user = owner.query_selector('input[name="username"]')
        password = owner.query_selector('#passwordField')
        submit = owner.query_selector('#loginsub')
        if not all(control and control.is_visible() for control in (user, password, submit)):
            return None
        check_cancel()
        username = read_appportal_username()
        if username is None:
            return None
        login = read_login(LOGIN_ORIGIN)
        if login is None or not login.password or '\0' in login.password:
            return None
        for control, value in ((user, username), (password, login.password)):
            check_cancel()
            if _has_challenge(page) or not owner.evaluate(verified, binding):
                return None
            control.fill(value, timeout=5000)
        check_cancel()
        if not _has_challenge(page) and owner.evaluate(verified, binding):
            submit.click(timeout=5000)
            return username
    except (OSError, BrowserError):
        # Browser errors from fill can contain credentials. Leave sign-in visible.
        return None
    return None


def _wait_home(page, timeout, check_cancel):
    deadline = time.monotonic() + timeout
    while not _same_document(page.url, _HOME) or page.locator('form#loginform').count():
        check_cancel()
        if time.monotonic() >= deadline or page.is_closed():
            return False
        page.wait_for_timeout(250)
    check_cancel()
    return True


def authenticate_faktur(page, login_required, check_cancel, *, headless=False, reuse_session=False, manual_only=False):
    check_cancel()
    with faktur_browser_step('session_check' if reuse_session else 'login_page'):
        page.goto(_HOME if reuse_session else _LOGIN, wait_until='domcontentloaded', timeout=30000)
        at_home = _same_document(page.url, _HOME) and page.locator('form#loginform').count() == 0
    if at_home:
        return
    if reuse_session:
        raise AuthBlocked('Sesi login Appportal tidak tersedia di background. Coba dengan background dinonaktifkan.')
    if not headless:
        login_required()
    with faktur_browser_step('login_wait'):
        account = None if manual_only else _login_saved(page, check_cancel)
        if account and _wait_home(page, 20, check_cancel):
            # Only the noninteractive browser proves which account completed login.
            return account if headless else None
        if not headless and _wait_home(page, 300, check_cancel):
            return
    if headless:
        raise FakturManualLogin('Appportal memerlukan login di browser terlihat.')
    raise AuthBlocked('Login Appportal belum selesai. Buka kembali Tools untuk mencoba lagi.')


def open_faktur(page, login_required, check_cancel, *, headless=False, reuse_session=False):
    account = authenticate_faktur(page, login_required, check_cancel, headless=headless, reuse_session=reuse_session)
    check_cancel()
    # The direct PHP page has broken relative dependencies when loaded alone.
    # This menu inserts that same module under the working portal document.
    with faktur_browser_step('portal_menu'):
        page.get_by_text('APLIKASI KONFIRMASI A', exact=True).and_(page.locator('a')).click(timeout=10000)
    check_cancel()
    with faktur_browser_step('module_menu'):
        page.locator('#objekfakturct > a').filter(has_text='Detil e-Faktur CTAS').click(timeout=10000)
    check_cancel()
    with faktur_browser_step('module_ready'):
        page.locator('#btnSrc').wait_for(state='visible', timeout=15000)
    check_cancel()
    return account


def faktur_checkpoint_scope(account, npwp, year):
    return ('faktur-v2', _SEARCH, account, npwp, year, _ROLES, _PKPM, _STATUS, _KASUS)


_FILTERS_JS = '''(filters) => filters.every(([id, value]) => {
    const controls = document.querySelectorAll('#' + id);
    if (controls.length !== 1 || controls[0].tagName !== 'SELECT' || controls[0].matches(':disabled')) return false;
    const options = [...controls[0].options].filter((option) => option.value === value);
    return options.length === 1 && !options[0].matches(':disabled');
})'''

# Template contents stay inert, including resource elements. Retain only the
# observed structure, identity and controls needed to bind the two downloads.
_RESULT_JS = '''(html) => {
    const template = document.createElement('template');
    template.innerHTML = html;
    const fragment = template.content;
    const hidden = (node) => {
        for (let owner = node; owner; owner = owner.parentElement) {
            if (owner.hidden || owner.getAttribute('aria-hidden') === 'true'
                    || owner.style.display === 'none' || ['hidden', 'collapse'].includes(owner.style.visibility)
                    || owner.style.opacity === '0' || owner.style.contentVisibility === 'hidden'
                    || owner.matches('.hidden,.d-none,.invisible,.sr-only,.visually-hidden')) return true;
        }
        return false;
    };
    // Inert fragments cannot establish computed visibility. Allow only unadorned
    // inline formatting in bound text; refuse hidden or unreviewed descendants.
    const plainText = (node) => !hidden(node) && [...node.querySelectorAll('*')].every(
        (child) => /^(BR|WBR|SPAN|B|STRONG|I|EM|SMALL|U)$/.test(child.tagName)
            && child.attributes.length === 0 && !hidden(child));
    // The live response has one nested link in each owned action cell.
    // Treat an inert placeholder link solely as a caption, never as a route.
    const actionMarkup = (cell) => {
        if (hidden(cell)) return 'hidden';
        if (plainText(cell)) return 'plain';
        const links = [...cell.querySelectorAll('a')];
        if (links.length !== 1) return 'link_count';
        const link = links[0];
        const descendants = [...cell.querySelectorAll('*')];
        if (descendants.some(hidden)) return 'hidden';
        if ([...link.attributes].some((attr) => attr.name !== 'href')) return 'link_attributes';
        const href = link.getAttribute('href');
        if (href !== null && !['', '#', 'javascript:void(0)', 'javascript:void(0);',
                               'javascript:;', 'javascript:void(0) ;'].includes(href)) return 'link_target';
        if (descendants.some((child) => child !== link
                && (!/^(BR|WBR|SPAN|B|STRONG|I|EM|SMALL|U)$/.test(child.tagName)
                    || child.attributes.length !== 0))) return 'markup';
        if (link.textContent.trim() !== cell.textContent.trim()) return 'link_caption';
        return 'placeholder';
    };
    // Header-only presentation compatibility. The legacy rendered parser
    // accepted the exact seven captions; the final caption can span both actions.
    // Keep the stricter identity/status/action checks separate.
    const headerFormatting = (node) => {
        if (hidden(node) || !/^(BR|WBR|SPAN|B|STRONG|I|EM|SMALL|U|FONT)$/.test(node.tagName)) return false;
        const color = (value) => /^(#[0-9a-f]{3}(?:[0-9a-f]{3})?|black|white|red|blue|green|gray|grey|navy|maroon|orange)$/i.test(value);
        const size = (value) => /^(?:[1-9][0-9]*(?:[.][0-9]+)?(?:px|pt|em|rem|%)|small|medium|large|x-small|xx-small|x-large|xx-large|smaller|larger)$/i.test(value);
        for (const attr of node.attributes) {
            if (node.tagName === 'FONT' && attr.name === 'color' && color(attr.value)) continue;
            if (node.tagName === 'FONT' && attr.name === 'size' && /^[1-7]$/.test(attr.value)) continue;
            if (attr.name !== 'style') return false;
            // Accept only explicit visual typography, not layout, concealment,
            // event handlers, arbitrary CSS classes or custom CSS variables.
            for (const declaration of attr.value.split(';').filter((part) => part.trim())) {
                const colon = declaration.indexOf(':');
                if (colon < 0) return false;
                const property = declaration.slice(0, colon).trim().toLowerCase();
                const value = declaration.slice(colon + 1).trim().toLowerCase();
                if (property === 'color' && color(value)) continue;
                if (property === 'font-size' && size(value)) continue;
                if (property === 'font-weight' && /^(normal|bold|bolder|lighter|[1-9]00)$/.test(value)) continue;
                if (property === 'font-style' && /^(normal|italic|oblique)$/.test(value)) continue;
                if (property === 'text-decoration' && /^(none|underline)$/.test(value)) continue;
                if (property === 'text-align' && /^(left|right|center)$/.test(value)) continue;
                return false;
            }
        }
        return true;
    };
    const headings = [...fragment.querySelectorAll('.panel-heading')].filter((node) => !hidden(node)).slice(0, 2)
        .map((heading) => plainText(heading) ? heading.textContent : '');
    const tables = fragment.querySelectorAll('#example');
    if (tables.length !== 1 || tables[0].tagName !== 'TABLE' || hidden(tables[0])) {
        return {tables: 0, headings};
    }
    const table = tables[0];
    const controls = 'a,button,input,select,textarea,[role="button"],[role="link"],' +
        '.tomawas1,.tomawas2,[enwp1],[onclick],[onmousedown],[onmouseup],[onkeydown],[tabindex]';
    const rows = table.querySelectorAll(':scope > tbody > tr');
    const cells = rows.length === 1 ? [...rows[0].cells] : [];
    const headers = table.tHead?.rows;
    const headerCells = headers?.length === 1 ? [...headers[0].cells].slice(0, 8) : [];
    const headerInfo = headerCells.map((header, index) => {
        const descendants = [...header.querySelectorAll('*')];
        const reason = header.tagName !== 'TH' ? 'tag'
            : hidden(header) || descendants.some(hidden) ? 'hidden'
            : header.rowSpan !== 1 || (header.colSpan !== 1 && !(index === 6 && header.colSpan === 2)) ? 'span'
            : !descendants.every(headerFormatting) ? 'markup' : 'accepted';
        return {reason, text: reason === 'accepted' ? header.textContent : '',
                colspan: header.colSpan, rowspan: header.rowSpan,
                descendants: Math.min(64, descendants.length),
                attributes: Math.min(64, descendants.reduce((n, child) => n + child.attributes.length, 0))};
    });
    return {
        tables: 1, headings, rows: rows.length,
        headers: headerInfo.map((header) => header.text),
        headerRows: Math.min(64, headers?.length || 0),
        headerCount: Math.min(64, headers?.length === 1 ? headers[0].cells.length : 0),
        headerShape: headerInfo.map(({text, ...shape}) => shape),
        cellCount: cells.length,
        cells: cells.slice(0, 12).map((cell, index) => {
            const count = (selector) => Math.min(64, cell.querySelectorAll(selector).length);
            const action = cells.length === 8 && (index === 6 || index === 7);
            const markup = action ? actionMarkup(cell) : null;
            return {
                text: index === 0 || index === 1 || index >= 6 ? cell.textContent : '',
                classes: [...cell.classList], title: cell.getAttribute('title'),
                token: index === 6 || index === 7 ? cell.getAttribute('enwp1') : null,
                plainCell: cell.tagName === 'TD' && !hidden(cell)
                    && ((index >= 2 && index < 6) || (action
                        ? ['plain', 'placeholder'].includes(markup) : plainText(cell))),
                colSpan: cell.colSpan, rowSpan: cell.rowSpan,
                controls: cell.matches(controls) || cell.querySelector(controls) !== null,
                shape: {
                    faktur_result_summary_self: Number(cell.matches('.tomawas1')),
                    faktur_result_detail_self: Number(cell.matches('.tomawas2')),
                    faktur_result_summary_nested: count('.tomawas1'),
                    faktur_result_detail_nested: count('.tomawas2'),
                    faktur_result_token_controls: Number(cell.hasAttribute('enwp1')) + count('[enwp1]'),
                    faktur_result_title_controls: Number(cell.matches('[title="klik untuk download detil"]'))
                        + count('[title="klik untuk download detil"]'),
                    faktur_result_links: count('a'),
                    faktur_result_buttons: count('button, input[type="button"], input[type="submit"]'),
                    ...(action ? {faktur_action_markup: markup} : {}),
                },
            };
        }),
    };
}'''

# One owned read-only request from the portal document. The renderer keeps the
# body private until Python reads it in bounded chunks; a page timer and the
# host deadline both abort it, and close() releases it on every exit.
_TRANSFER_JS = r'''(spec) => {
    const state = {phase: 'pending', status: 0, url: '', type: '', redirected: false,
                   contentType: null, disposition: null, size: 0, bytes: null};
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), spec.timeoutMs);
    const run = async () => {
        if (location.href.split('#')[0] !== spec.document) { state.phase = 'document'; return; }
        if (new URL(spec.path, location.href).href !== spec.url) { state.phase = 'route'; return; }
        const init = {method: spec.method, mode: 'same-origin', credentials: 'same-origin', redirect: 'manual',
                      cache: 'no-store', signal: controller.signal};
        if (spec.method === 'POST') {
            init.body = spec.body;
            init.headers = {'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                            'X-Requested-With': 'XMLHttpRequest'};
        }
        const response = await fetch(spec.url, init);
        Object.assign(state, {status: response.status, url: response.url, type: response.type,
            redirected: response.redirected, contentType: response.headers.get('content-type'),
            disposition: response.headers.get('content-disposition')});
        const mediaType = (state.contentType || '').split(';', 1)[0].trim().toLowerCase();
        if (state.redirected || state.type !== 'basic' || state.url !== spec.url || state.status !== 200
                || (spec.method === 'POST' && mediaType !== 'text/html')) {
            state.phase = 'done';
            controller.abort();
            return;
        }
        const parts = [];
        if (response.body) {
            const reader = response.body.getReader();
            for (;;) {
                const {done, value} = await reader.read();
                if (done) break;
                state.size += value.byteLength;
                if (state.size > spec.limit) { state.phase = 'too_large'; controller.abort(); return; }
                parts.push(value);
            }
        }
        state.bytes = new Blob(parts);
        state.phase = 'done';
    };
    run().catch(() => {
        if (state.phase === 'pending') state.phase = controller.signal.aborted ? 'aborted' : 'failed';
    }).finally(() => clearTimeout(timer));
    return {
        state: () => ({phase: state.phase, status: state.status, url: state.url, type: state.type,
                       redirected: state.redirected, contentType: state.contentType,
                       disposition: state.disposition, size: state.size}),
        chunk: async ([offset, length]) => {
            const view = new Uint8Array(await state.bytes.slice(offset, offset + length).arrayBuffer());
            let binary = '';
            for (let index = 0; index < view.length; index += 0x8000) {
                binary += String.fromCharCode.apply(null, view.subarray(index, index + 0x8000));
            }
            return btoa(binary);
        },
        parse: async () => {
            const charset = /;\s*charset\s*=\s*["']?([^\s;"']+)/i.exec(state.contentType)?.[1] || 'utf-8';
            const text = new TextDecoder(charset, {fatal: true}).decode(await state.bytes.arrayBuffer());
            return (RESULT)(text);
        },
        close: () => { controller.abort(); state.bytes = null; },
    };
}'''.replace('RESULT', _RESULT_JS)


def _check_transfer_deadline(deadline, check_cancel):
    check_cancel()
    if time.monotonic() >= deadline:
        raise FakturTransferInterrupted('Appportal request timed out')


@contextmanager
def _transfer(page, method, path, url, body, limit, timeout_ms, check_cancel, deadline=None):
    """Run one bounded request; a download shares its deadline with file custody."""
    if deadline is None:
        deadline = time.monotonic() + timeout_ms / 1000
    _check_transfer_deadline(deadline, check_cancel)
    transfer = page.evaluate_handle(_TRANSFER_JS, {
        'document': _HOME, 'method': method, 'path': path, 'url': url, 'body': body,
        'limit': limit, 'timeoutMs': max(1, min(timeout_ms, int((deadline - time.monotonic()) * 1000)))})
    try:
        while True:
            _check_transfer_deadline(deadline, check_cancel)
            state = transfer.evaluate('(transfer) => transfer.state()')
            _check_transfer_deadline(deadline, check_cancel)
            if state['phase'] != 'pending':
                break
            page.wait_for_timeout(_POLL_MS)
        if state['phase'] in ('aborted', 'failed'):
            raise FakturTransferInterrupted('Appportal request did not complete')
        yield transfer, state
        _check_transfer_deadline(deadline, check_cancel)
    finally:
        # Abort and release without masking Stop or the original failure.
        try:
            transfer.evaluate('(transfer) => transfer.close()')
        except BrowserError:
            # A navigated or closed document has already lost the transfer.
            pass
        try:
            transfer.dispose()
        except BrowserError:
            # A disconnected browser cannot release a handle explicitly.
            pass


def _media_type(value):
    return (value or '').split(';', 1)[0].strip().lower()


def _search(page, npwp, year, month, role, check_cancel):
    check_cancel()
    if not _same_document(page.url, _HOME):
        raise FakturRefused('Appportal document changed')
    # Only scopes that the loaded module offers may be requested.
    filters = [['thpj', str(year)], ['masa', month], ['ddfaktur', role], ['ddpkpm', _PKPM], ['ddsts', _STATUS]]
    # Same fields, order and empty kasus value as the module's own Cari request.
    body = urlencode((('thpj', str(year)), ('masa', month), ('faktur', role), ('pkpm', _PKPM),
                      ('npwp', npwp), ('kasus', _KASUS), ('status', _STATUS)))
    phase = 'filters'
    try:
        if page.evaluate(_FILTERS_JS, filters) is not True:
            raise FakturIncomplete('Selected period or filter unavailable in Appportal')
        phase = 'request'
        with _transfer(page, 'POST', _SEARCH_PATH, _SEARCH, body, _SEARCH_LIMIT,
                       _SEARCH_TIMEOUT_MS, check_cancel) as (transfer, state):
            phase = 'response'
            if state['phase'] == 'document':
                raise FakturRefused('Appportal document changed')
            if state['phase'] == 'route':
                raise FakturRefused('Appportal search binding changed')
            if state['phase'] == 'too_large':
                raise FakturIncomplete('Appportal search did not return the reviewed HTML results')
            if state['redirected'] or state['type'] != 'basic' or state['url'] != _SEARCH:
                raise FakturRefused('Appportal search binding changed')
            if state['status'] != 200 or _media_type(state['contentType']) != 'text/html':
                raise FakturIncomplete('Appportal search did not return the reviewed HTML results')
            observed = transfer.evaluate('(transfer) => transfer.parse()')
        check_cancel()
        if not _same_document(page.url, _HOME):
            raise FakturRefused('Appportal search binding changed')
        return _result(observed, npwp, year, month, role=role)
    except FakturTransferInterrupted as error:
        raise FakturSearchInterrupted('request') from error
    except BrowserError as error:
        raise FakturSearchInterrupted(phase) from error


def _caption_category(index, text):
    if index < 6:
        return 'identity'
    text = text.strip()
    normalized = ' '.join(text[:80].lower().split())
    short = len(text) <= 80
    if not text:
        return 'blank'
    if text == 'tidak ada data':
        return 'empty_exact'
    words = {'tidak ada data': 'empty_variant', 'data tidak ditemukan': 'data_not_found',
             'tidak ditemukan': 'not_found', 'no data': 'no_data', 'tidak ada faktur': 'no_invoice',
             'kosong': 'empty_word'}
    if short and normalized in words:
        return words[normalized]
    if short and _OTHER_PERIODS.fullmatch(normalized):
        return 'other_periods'
    return {'Faktur Penjualan': 'seller', 'Faktur Pembelian': 'buyer',
            'Detil Objek Faktur': 'detail'}.get(text, 'other')


def _record_result_shape(cells, cell_count, month, role):
    # Only bounded structural counters and fixed caption categories leave the worker.
    # Never record HTML, identity cells, arbitrary captions, URLs or token values.
    scope = {'operation': 'faktur', 'faktur_result_role': {'1': 'seller', '2': 'buyer'}.get(role, 'unknown'),
             'faktur_result_month': int(month)}
    diagnostics.record('faktur.result_shape', **scope, faktur_result_cells=cell_count)
    for index, cell in enumerate(cells[:12]):
        diagnostics.record('faktur.result_cell_shape', **scope, faktur_result_cell=index + 1,
                           faktur_result_colspan=cell['colSpan'], faktur_result_rowspan=cell['rowSpan'],
                           faktur_result_caption=_caption_category(index, cell['text']), **cell['shape'])


_OTHER_PERIODS = re.compile(r'hanya ada di masa (?:0[1-9]|1[0-2])(?: *, *(?:0[1-9]|1[0-2]))*[.,]?', re.ASCII)


def _text(cell):
    return ' '.join(cell['text'].split())


def _flat_cell(cell):
    return cell['plainCell'] and cell['colSpan'] == 1 and cell['rowSpan'] == 1


def _other_period_empty(cell, month):
    # The operator confirmed an explicit list of periods containing invoices.
    # Never infer absence from arbitrary text, a contradictory list or controls.
    caption = _text(cell).lower()
    if len(caption) > 80 or not _OTHER_PERIODS.fullmatch(caption):
        return False
    periods = re.findall(r'[0-9]{2}', caption)
    return len(set(periods)) == len(periods) and month not in periods


def _record_header_shape(observed, month, role):
    scope = {'operation': 'faktur', 'faktur_result_role': {'1': 'seller', '2': 'buyer'}.get(role, 'unknown'),
             'faktur_result_month': int(month)}
    diagnostics.record('faktur.header_shape', **scope, faktur_header_rows=observed['headerRows'],
                       faktur_header_count=observed['headerCount'])
    for index, shape in enumerate(observed['headerShape'][:8]):
        reason = shape['reason']
        if reason == 'accepted' and (index >= len(_HEADERS)
                                     or observed['headers'][index].strip() != _HEADERS[index]):
            reason = 'caption'
        diagnostics.record('faktur.header_cell_shape', **scope, faktur_header_index=index + 1,
                           faktur_header_reason=reason, faktur_header_colspan=shape['colspan'],
                           faktur_header_rowspan=shape['rowspan'], faktur_header_descendants=shape['descendants'],
                           faktur_header_attributes=shape['attributes'])


def _result(observed, npwp, year, month, *, role=None):
    if observed.get('tables') != 1 or len(observed.get('headings', ())) != 1:
        raise FakturIncomplete('Expected Appportal result table was unavailable')
    if ' '.join(observed['headings'][0].split()) != f'Hasil Pencarian : Tahun Pajak {year} Masa Pajak {month}':
        raise FakturRefused('Appportal result period changed')
    # Bind the source captions in their inspected order, independent of wrapping.
    if [text.strip() for text in observed['headers']] != _HEADERS:
        try:
            if diagnostics.active():
                _record_header_shape(observed, month, role)
        except Exception:  # nosec B110 - Optional diagnostics only.
            # Structural evidence must never change the original refusal.
            pass
        raise FakturRefused('Appportal result headers changed')
    if observed['rows'] != 1:
        raise FakturRefused('Appportal taxpayer result is ambiguous')
    cells = observed['cells']
    cell_count = observed['cellCount']
    if cell_count < 7 or not all(_flat_cell(cell) for cell in cells[:6]) or cells[0]['text'].strip() != npwp:
        raise FakturRefused('Appportal result does not match the requested taxpayer')
    taxpayer_name = _text(cells[1])
    try:
        if diagnostics.active():
            _record_result_shape(cells, cell_count, month, role)
    except Exception:  # nosec B110 - Optional diagnostics only.
        pass
    if cell_count == 7:
        status = cells[6]
        if (_flat_cell(status) and not status['controls']
                and (status['text'].strip() == 'tidak ada data' or _other_period_empty(status, month))):
            return taxpayer_name, None
    if cell_count != 8:
        raise FakturRefused('Appportal CSV actions are ambiguous')
    return taxpayer_name, cells


def _csv_header(records, caption):
    header = next((row for row in records if any(field.strip() for field in row)), [])
    if caption and len(header) == 1 and header[0].strip() == caption:
        header = next((row for row in records if any(field.strip() for field in row)), [])
    labels = [field.strip() for field in header if field.strip()]
    return header if len(labels) >= 2 and not labels[0].startswith(('<', '{', '[')) else []


def _csv_separator_hint(line):
    found = [name for delimiter, name in _CSV_DELIMITERS.items() if delimiter in line]
    if len(found) > 1:
        return 'multiple'
    return next(iter(found), 'none')


def _csv_encoding(stream, caption, check):
    prefix = stream.read(3)
    stream.seek(0)
    encoding = 'utf-16' if prefix.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    legacy_candidate = caption == 'Detil Objek Faktur' and not prefix.startswith(
        (b'\xef\xbb\xbf', b'\xff\xfe', b'\xfe\xff'))
    decoder = codecs.getincrementaldecoder(encoding)(
        errors='surrogateescape' if legacy_candidate else 'strict')
    invalid_utf8 = valid_non_ascii = contains_nul = False
    while True:
        if check is not None:
            check()
        chunk = stream.read(_CHUNK)
        text = decoder.decode(chunk, final=not chunk)
        contains_nul |= '\0' in text
        if legacy_candidate and not text.isascii():
            invalid_utf8 |= re.search(r'[\udc80-\udcff]', text) is not None
            valid_non_ascii |= re.search(r'[\x80-\ud7ff\ue000-\U0010ffff]', text) is not None
        if not chunk:
            break
    stream.seek(0)
    if invalid_utf8:
        if valid_non_ascii:
            raise UnicodeError('Mixed invoice CSV encoding')
        if contains_nul:
            raise UnicodeError('Legacy invoice CSV contains control characters')
        return 'cp1252'
    if contains_nul:
        raise FakturIncomplete('The portal did not deliver a CSV document')
    return encoding


def _csv_layout(sample, caption, encoding):
    # The bounded sample can end within a valid multibyte character.
    text = codecs.getincrementaldecoder(encoding)().decode(sample, final=False)
    prefix = text.lstrip()
    if not prefix or '\0' in text or prefix.startswith(('<', '{', '[')):
        raise FakturIncomplete('The portal did not deliver a CSV document')
    delimiters = _CSV_DELIMITERS
    directive_present = prefix[:4].casefold() == 'sep='
    if directive_present:
        lines = StringIO(prefix, newline='')
        delimiter = lines.readline()[4:].rstrip('\r\n')
        text = lines.read()
        if delimiter not in delimiters:
            raise FakturIncomplete('The portal CSV separator could not be recognized')
        delimiters = (delimiter,)
    candidates = {}
    for delimiter in delimiters:
        try:
            header = _csv_header(csv.reader(StringIO(text, newline=''), delimiter=delimiter, strict=True), caption)
        except csv.Error:
            continue
        if header:
            candidates[delimiter] = header
    if not candidates:
        lines = (line for line in text.splitlines() if line.strip())
        diagnostics.record('faktur.csv_header_rejected', level='WARNING', operation='faktur',
                           faktur_csv_first_separator=_csv_separator_hint(next(lines, '')),
                           faktur_csv_second_separator=_csv_separator_hint(next(lines, '')))
        raise FakturIncomplete('The portal CSV header could not be recognized')
    return directive_present, candidates


def _validate_csv(path, *, caption='', check=None):
    with path.open('rb') as stream:
        with _faktur_csv_records(stream, caption, check) as (header, records):
            for row in records:
                if check is not None:
                    check()
                if len(row) != len(header) and any(field.strip() for field in row):
                    raise FakturIncomplete('Invoice record width differs from its header')
        stream.seek(0)
        if check is None:
            return hashlib.file_digest(stream, 'sha256').hexdigest()
        digest = hashlib.sha256()
        while True:
            check()
            chunk = stream.read(_CHUNK)
            check()
            if not chunk:
                return digest.hexdigest()
            digest.update(chunk)


@contextmanager
def open_faktur_csv(path, caption, *, check=None):
    with path.open('rb') as raw, _faktur_csv_records(raw, caption, check) as result:
        yield result


@contextmanager
def _faktur_csv_records(raw, caption, check):
    try:
        encoding = _csv_encoding(raw, caption, check)
        directive_present, candidates = _csv_layout(raw.read(8192), caption, encoding)
        if len(candidates) != 1:
            raise FakturIncomplete('The portal CSV separator is ambiguous for Excel')
        delimiter, = candidates
        raw.seek(0)
        stream = TextIOWrapper(raw, encoding=encoding, newline='')
        try:
            lines = _checked_csv_lines(stream, check) if check is not None else stream
            if encoding == 'cp1252':
                lines = _legacy_detail_lines(lines)
            if directive_present:
                next((line for line in lines if line.strip()), None)
            records = csv.reader(lines, delimiter=delimiter, strict=True)
            header = _csv_header(records, caption)
            if header != candidates[delimiter]:
                raise FakturIncomplete('The portal CSV header changed while reading')
            if encoding == 'cp1252' and (not all(field.isascii() for field in header)
                                          or header.count('NO_FAKTUR') != 1):
                raise UnicodeError('Legacy encoding is unavailable for this invoice layout')
            yield header, records
        finally:
            # Capture hashes the original stream after text validation.
            stream.detach()
    except UnicodeError as error:
        diagnostics.record('faktur.csv_encoding_rejected', level='WARNING', operation='faktur')
        raise FakturIncomplete('The portal CSV encoding could not be verified') from error
    except csv.Error as error:
        raise FakturIncomplete('The portal CSV records could not be read') from error


def _checked_csv_lines(lines, check):
    # One logical CSV record can span many physical lines.
    iterator = iter(lines)
    while True:
        check()
        line = next(iterator, None)
        if line is None:
            return
        # Stop can also arrive during the read, before legacy screening.
        check()
        yield line


def _legacy_detail_lines(stream):
    for line in stream:
        if re.search(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', line):
            raise UnicodeError('Legacy invoice CSV contains control characters')
        yield line


def _bind_filename(disposition, route, npwp, year, month, role):
    """Bind the server-declared attachment name to the requested scope."""
    match = _DISPOSITION.fullmatch(disposition or '')
    if match is None or not match.group(2).strip().lower().endswith('.csv'):
        raise FakturIncomplete('Appportal did not identify the download as CSV')
    name = _FILENAME.fullmatch(match.group(2).strip())
    if name is None:
        raise FakturIncomplete('Appportal CSV filename was not recognized')
    if name.groups() != (_ROUTE_FILENAMES[route], npwp, f'{year}{month}', _ROLE_FILENAMES[role]):
        raise FakturRefused('The Appportal CSV belongs to a different scope')


def _bind_control(cell, action_class, caption):
    if action_class not in cell['classes']:
        raise FakturRefused('Appportal CSV control ownership changed')
    if (not _flat_cell(cell) or _text(cell) != caption or cell['title'] != 'klik untuk download detil'
            or cell['shape']['faktur_result_token_controls'] != 1
            or cell['shape']['faktur_result_title_controls'] != 1
            or cell['shape']['faktur_result_summary_nested'] or cell['shape']['faktur_result_detail_nested']
            or {'tomawas1', 'tomawas2'}.issubset(cell['classes'])):
        raise FakturRefused('The Appportal CSV control could not be verified')
    token = cell.get('token')
    # Same relative route the module opens for this control; the token is never decoded or built.
    if not token or not _TOKEN.fullmatch(token):
        raise FakturRefused('The Appportal CSV route changed')
    return token


def _download(page, token, caption, route, destination, check_cancel, *, npwp, year, month, role):
    check_cancel()
    deadline = time.monotonic() + _DOWNLOAD_TIMEOUT_MS / 1000

    def check():
        _check_transfer_deadline(deadline, check_cancel)

    path = 'objekfakturct/' + route + '?enwp1=' + token
    expected = APPPORTAL_ORIGIN + _MODULE + route + '?enwp1=' + token
    pending = destination.with_suffix('.part')
    owns_pending = False
    try:
        with _transfer(page, 'GET', path, expected, None, _DOWNLOAD_LIMIT,
                       _DOWNLOAD_TIMEOUT_MS, check_cancel, deadline) as (transfer, state):
            check()
            if state['phase'] == 'document':
                raise FakturRefused('Appportal document changed')
            if state['phase'] == 'route':
                raise FakturRefused('The Appportal CSV route changed')
            if state['redirected'] or state['type'] != 'basic' or state['url'] != expected:
                raise FakturRefused('The Appportal CSV download could not be bound to its control')
            if state['status'] != 200:
                raise FakturIncomplete('Appportal did not deliver the CSV')
            _bind_filename(state['disposition'], route, npwp, year, month, role)
            if state['phase'] == 'too_large':
                raise FakturIncomplete('The Appportal CSV exceeds the supported size')
            with pending.open('xb') as stream:
                owns_pending = True
                offset = 0
                while offset < state['size']:
                    check()
                    length = min(_CHUNK, state['size'] - offset)
                    encoded = transfer.evaluate('(transfer, range) => transfer.chunk(range)', [offset, length])
                    check()
                    try:
                        data = base64.b64decode(encoded, validate=True)
                    except (TypeError, binascii.Error):
                        raise FakturIncomplete('The Appportal CSV transfer was unreadable') from None
                    if len(data) != length:
                        raise FakturIncomplete('The Appportal CSV transfer was truncated')
                    check()
                    stream.write(data)
                    check()
                    offset += len(data)
        check()
        digest = _validate_csv(pending, caption=caption, check=check)
        check()
        pending.rename(destination)
        return digest
    finally:
        if owns_pending:
            pending.unlink(missing_ok=True)


def capture_faktur(page, source, npwp, year, progress, check_cancel, *, checkpoint=None):
    """Search both roles per month; only a bound empty result counts as empty."""
    work = [(f'{month:02d}', *role) for month in range(1, 13) for role in _ROLES]
    audit = [(year, month, label) for month, _, label, _ in work]
    filenames = [(f'{year}-{month}-{label}-Faktur.csv', f'{year}-{month}-{label}-Detail.csv')
                 for _, month, label in audit]
    results = [('BELUM DIPROSES', '', '', '')] * len(work)
    digests = {}
    taxpayer_name = ''
    if checkpoint is not None:
        taxpayer_name, digests = checkpoint.prepare(filenames, _DOWNLOAD_LIMIT, check_cancel)
        for index, (summary, detail) in enumerate(filenames):
            if summary in digests and detail in digests:
                results[index] = ('LENGKAP', summary, detail, 'Dilanjutkan dari checkpoint terverifikasi')
    for index, (month, role, _, caption) in enumerate(work):
        check_cancel()
        if results[index][0] == 'LENGKAP':
            progress(index + 1, len(work))
            continue
        summary = detail = ''
        step = 'search'
        try:
            observed_name, cells = _search(page, npwp, year, month, role, check_cancel)
            if taxpayer_name and observed_name and observed_name != taxpayer_name:
                if checkpoint is not None:
                    checkpoint.retire()
                raise FakturRefused('Appportal taxpayer name changed within the run')
            taxpayer_name = taxpayer_name or observed_name
            if cells is None:
                results[index] = ('KOSONG', '', '', '')
            else:
                summary_name, detail_name = filenames[index]
                unavailable = []
                detail_caption = 'Detil Objek Faktur'
                summary_token = _bind_control(cells[6], 'tomawas1', caption)
                detail_token = _bind_control(cells[7], 'tomawas2', detail_caption)
                for step, token, action, route, name in (
                        ('summary', summary_token, caption, 'download_oracle1.php', summary_name),
                        ('detail', detail_token, detail_caption, 'download_oracle_detil.php', detail_name)):
                    try:
                        digests[name] = _download(page, token, action, route, source / name, check_cancel,
                                                  npwp=npwp, year=year, month=month, role=role)
                    except FakturIncomplete as error:
                        check_cancel()
                        diagnostics.record('capture.partial', level='WARNING', operation='faktur',
                                           faktur_step=step, error=error)
                        unavailable.append(f'{_STEP_NAMES[step]} tidak tersedia')
                        continue
                    if step == 'summary':
                        summary = name
                    else:
                        detail = name
                results[index] = ('PARTIAL' if unavailable else 'LENGKAP', summary, detail, '. '.join(unavailable))
                if checkpoint is not None and summary and detail:
                    checkpoint.record_pair(taxpayer_name, {summary: digests[summary], detail: digests[detail]})
        except FakturIncomplete as error:
            check_cancel()
            diagnostics.record('capture.partial', level='WARNING', operation='faktur', faktur_step=step, error=error)
            results[index] = ('PARTIAL', summary, detail, f'{_STEP_NAMES[step]} tidak tersedia')
        except FakturSearchInterrupted as error:
            check_cancel()
            diagnostics.record('capture.partial', level='WARNING', operation='faktur', faktur_step=step,
                               faktur_search_phase=error.phase, error=error.__cause__)
            results[index] = ('PARTIAL', summary, detail, f'Pencarian terhenti saat {_SEARCH_PHASE_NAMES[error.phase]}')
            break
        except (BrowserError, TimeoutError, FakturTransferInterrupted) as error:
            check_cancel()
            diagnostics.record('capture.partial', level='WARNING', operation='faktur', faktur_step=step, error=error)
            results[index] = ('PARTIAL', summary, detail, f'{_STEP_NAMES[step]} terhenti')
            break
        progress(index + 1, len(work))
    check_cancel()
    report = source / FAKTUR_AUDIT_NAME
    with report.open('x', encoding='utf-8-sig', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(('NPWP', 'Tahun', 'Masa', 'Peran', 'Status', 'Faktur', 'Detil Objek Faktur', 'Keterangan'))
        for scope, result in zip(audit, results, strict=True):
            writer.writerow((npwp, *scope, *result))
    with report.open('rb') as stream:
        digests[FAKTUR_AUDIT_NAME] = hashlib.file_digest(stream, 'sha256').hexdigest()
    return all(result[0] in ('LENGKAP', 'KOSONG') for result in results), digests, taxpayer_name
