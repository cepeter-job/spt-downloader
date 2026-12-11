"""Read the inspected Appportal e-Faktur module and retain its original CSVs."""
from contextlib import contextmanager
import csv
import hashlib
from io import StringIO
from pathlib import Path
import re
import time
from urllib.parse import parse_qs, unquote_plus, urlsplit

from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout

from . import diagnostics
from .auth import AuthBlocked, _has_challenge
from .credentials import APPPORTAL_ORIGIN, LOGIN_ORIGIN, read_appportal_username, read_login
from .paths import FAKTUR_AUDIT_NAME


_LOGIN = APPPORTAL_ORIGIN + '/login/'
_LOGIN_ACTION = APPPORTAL_ORIGIN + '/login/login/loging_simpel'
_HOME = APPPORTAL_ORIGIN + '/portal/index.php'
_MODULE = '/portal/objekfakturct/'
_SEARCH = APPPORTAL_ORIGIN + _MODULE + 'hasil_oracle.php'
_ROLES = (('1', 'Penjual', 'Faktur Penjualan'), ('2', 'Pembeli', 'Faktur Pembelian'))
_STEP_NAMES = {'search': 'Pencarian', 'summary': 'Unduhan Faktur', 'detail': 'Unduhan Detil Objek Faktur'}
_SEARCH_PHASE_NAMES = {'filters': 'pemilihan filter', 'identifier': 'pengisian NPWP',
                       'request': 'pengiriman Cari', 'response': 'pemeriksaan respons',
                       'render': 'pemuatan tabel hasil'}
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


def _login_saved(page, check_cancel) -> bool:
    if page.url != _LOGIN or _has_challenge(page) or page.locator('form').count() != 1:
        return False
    form = page.locator('form#loginform')
    try:
        if form.count() != 1:
            return False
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
            return False
        user = owner.query_selector('input[name="username"]')
        password = owner.query_selector('#passwordField')
        submit = owner.query_selector('#loginsub')
        if not all(control and control.is_visible() for control in (user, password, submit)):
            return False
        check_cancel()
        username = read_appportal_username()
        if username is None:
            return False
        login = read_login(LOGIN_ORIGIN)
        if login is None or not login.password or '\0' in login.password:
            return False
        for control, value in ((user, username), (password, login.password)):
            check_cancel()
            if _has_challenge(page) or not owner.evaluate(verified, binding):
                return False
            control.fill(value, timeout=5000)
        check_cancel()
        if not _has_challenge(page) and owner.evaluate(verified, binding):
            submit.click(timeout=5000)
            return True
    except (OSError, BrowserError):
        # Browser errors from fill can contain credentials. Leave sign-in visible.
        return False
    return False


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
        if not manual_only and _login_saved(page, check_cancel) and _wait_home(page, 20, check_cancel):
            return
        if not headless and _wait_home(page, 300, check_cancel):
            return
    if headless:
        raise FakturManualLogin('Appportal memerlukan login di browser terlihat.')
    raise AuthBlocked('Login Appportal belum selesai. Buka kembali Tools untuk mencoba lagi.')


def open_faktur(page, login_required, check_cancel, *, headless=False, reuse_session=False):
    authenticate_faktur(page, login_required, check_cancel, headless=headless, reuse_session=reuse_session)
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


_SEARCH_FIELDS = ('thpj', 'masa', 'faktur', 'pkpm', 'status', 'npwp', 'kasus')


def _record_search_shape(body, content_type):
    """Observe structure only; never persist raw names, values or headers."""
    media_type = (content_type or '').split(';', 1)[0].strip().lower()
    encoding = {
        'application/x-www-form-urlencoded': 'form',
        'multipart/form-data': 'multipart',
        'application/json': 'json',
        'text/plain': 'text',
        '': 'missing',
    }.get(media_type, 'other')
    fields = {'faktur_post_encoding': encoding}
    if encoding == 'form':
        if len(body) > 8192:
            fields['faktur_post_shape_status'] = 'too_large'
        else:
            counts = dict.fromkeys(_SEARCH_FIELDS, 0)
            unknown = missing_equals = empty_segments = 0
            segments = body.split('&') if body else []
            for segment in segments:
                if not segment:
                    empty_segments += 1
                    continue
                name, separator, _ = segment.partition('=')
                if not separator:
                    missing_equals += 1
                    continue
                name = unquote_plus(name)
                if name in counts:
                    counts[name] += 1
                else:
                    unknown += 1
            fields.update(
                faktur_post_fields=len(segments) - empty_segments,
                faktur_post_unknown=unknown,
                faktur_post_missing_equals=missing_equals,
                faktur_post_empty_segments=empty_segments,
                **{f'faktur_post_{name}': count for name, count in counts.items()},
            )
    diagnostics.record('faktur.search_shape', **fields)


def _search(page, npwp, year, month, role, check_cancel):
    check_cancel()
    if not _same_document(page.url, _HOME):
        raise FakturRefused('Appportal document changed')
    filters = {'thpj': ('thpj', str(year)), 'masa': ('masa', month),
               'faktur': ('ddfaktur', role), 'pkpm': ('ddpkpm', '1'), 'status': ('ddsts', '2')}
    phase = 'filters'
    previous = []
    try:
        for element, value in filters.values():
            check_cancel()
            control = page.locator('#' + element)
            if control.locator('option[value="' + value + '"]').count() != 1:
                raise FakturIncomplete('Selected period or filter unavailable in Appportal')
            control.select_option(value, timeout=5000)
        phase = 'identifier'
        page.locator('#txtNPWP').fill(npwp, timeout=5000)
        expected = {key: [value] for key, (_, value) in filters.items()}
        expected['npwp'] = [npwp]
        previous = page.locator('#output #example').element_handles()
        phase = 'request'
        check_cancel()
        with page.expect_response(lambda response: response.url == _SEARCH
                                  and response.request.method == 'POST'
                                  and response.request.frame == page.main_frame, timeout=45000) as event:
            page.get_by_role('button', name='Cari', exact=True).and_(page.locator('#btnSrc')).click(timeout=5000)
        response = event.value
        check_cancel()
        phase = 'response'
        body = response.request.post_data or ''
        try:
            if diagnostics.active():
                _record_search_shape(body, response.request.header_value('content-type'))
        except Exception:  # nosec B110 - Optional diagnostics only.
            # Optional diagnostics must not change search acceptance.
            pass
        try:
            posted = parse_qs(body, keep_blank_values=True, strict_parsing=True, max_num_fields=7)
        except ValueError:
            raise FakturRefused('Unexpected Appportal search fields') from None
        # The current portal adds exactly one empty kasus field. Keep the
        # previously reviewed six-field variant, but never accept a case filter
        # or discard an unexpected empty/duplicate field before comparison.
        if 'kasus' in posted:
            expected['kasus'] = ['']
        if posted != expected or response.request.redirected_from or not _same_document(page.url, _HOME):
            raise FakturRefused('Appportal search binding changed')
        if response.status != 200 or response.headers.get('content-type', '').split(';')[0].strip().lower() != 'text/html':
            raise FakturIncomplete('Appportal search did not return the reviewed HTML results')
        phase = 'render'
        # The portal shell and its embedded module may both have a loader.
        # Observe whether any loader is still visible without selecting one ID owner.
        page.locator('#loading:visible').first.wait_for(state='hidden', timeout=10000)
        check_cancel()
        # A prior empty table carries no role label. The reviewed search replaces
        # the table, even when buyer and seller have identical empty results.
        if any(handle.evaluate('(table) => table.isConnected') for handle in previous):
            raise FakturIncomplete('Appportal still shows the table from an earlier search')
        try:
            page.locator('#output #example:visible').wait_for(state='visible', timeout=5000)
        except BrowserTimeout as error:
            raise FakturIncomplete('Expected Appportal result table was unavailable') from error
        check_cancel()
        return _result(page, npwp, year, month, role=role)
    except BrowserError as error:
        raise FakturSearchInterrupted(phase) from error
    finally:
        for handle in previous:
            handle.dispose()


def _record_result_shape(cells, month, role):
    # Only bounded structural counters and fixed caption categories leave the browser.
    # Never return HTML, identity cells, arbitrary captions, URLs or token values.
    observed = cells.evaluate_all('''(cells) => ({
        count: cells.length,
        cells: cells.slice(0, 12).map((cell, index) => {
            const count = selector => Math.min(64, cell.querySelectorAll(selector).length);
            let caption = 'identity';
            if (index >= 6) {
                const text = cell.innerText.trim();
                const normalized = text.slice(0, 80).toLowerCase().replace(/\\s+/g, ' ');
                if (!text) caption = 'blank';
                else if (text === 'tidak ada data') caption = 'empty_exact';
                else if (text.length <= 80 && normalized === 'tidak ada data') caption = 'empty_variant';
                else if (text.length <= 80 && normalized === 'data tidak ditemukan') caption = 'data_not_found';
                else if (text.length <= 80 && normalized === 'tidak ditemukan') caption = 'not_found';
                else if (text.length <= 80 && normalized === 'no data') caption = 'no_data';
                else if (text.length <= 80 && normalized === 'tidak ada faktur') caption = 'no_invoice';
                else if (text.length <= 80 && normalized === 'kosong') caption = 'empty_word';
                else if (text.length <= 80 && /^hanya ada di masa (?:0[1-9]|1[0-2])(?: *, *(?:0[1-9]|1[0-2]))*[.,]?$/.test(normalized)) caption = 'other_periods';
                else if (text === 'Faktur Penjualan') caption = 'seller';
                else if (text === 'Faktur Pembelian') caption = 'buyer';
                else if (text === 'Detil Objek Faktur') caption = 'detail';
                else caption = 'other';
            }
            return {
                faktur_result_cell: index + 1,
                faktur_result_colspan: cell.colSpan,
                faktur_result_rowspan: cell.rowSpan,
                faktur_result_caption: caption,
                faktur_result_summary_self: Number(cell.matches('.tomawas1')),
                faktur_result_detail_self: Number(cell.matches('.tomawas2')),
                faktur_result_summary_nested: count('.tomawas1'),
                faktur_result_detail_nested: count('.tomawas2'),
                faktur_result_token_controls: Number(cell.hasAttribute('enwp1')) + count('[enwp1]'),
                faktur_result_title_controls: Number(cell.matches('[title="klik untuk download detil"]'))
                    + count('[title="klik untuk download detil"]'),
                faktur_result_links: count('a'),
                faktur_result_buttons: count('button, input[type="button"], input[type="submit"]')
            };
        })
    })''')
    scope = {'operation': 'faktur', 'faktur_result_role': {'1': 'seller', '2': 'buyer'}.get(role, 'unknown'),
             'faktur_result_month': int(month)}
    diagnostics.record('faktur.result_shape', **scope, faktur_result_cells=observed['count'])
    for cell in observed['cells']:
        diagnostics.record('faktur.result_cell_shape', **scope, **cell)


_OTHER_PERIODS = re.compile(r'hanya ada di masa (?:0[1-9]|1[0-2])(?: *, *(?:0[1-9]|1[0-2]))*[.,]?', re.ASCII)


def _other_period_empty(cell, month):
    # The operator confirmed an explicit list of periods containing invoices.
    # Never infer absence from arbitrary text, a contradictory list or controls.
    caption = ' '.join(cell.inner_text(timeout=5000).split()).lower()
    if len(caption) > 80 or not _OTHER_PERIODS.fullmatch(caption):
        return False
    periods = re.findall(r'[0-9]{2}', caption)
    if len(set(periods)) != len(periods) or month in periods:
        return False
    return cell.evaluate("""cell => {
        const controls = 'a,button,input,select,textarea,[role="button"],[role="link"],' +
            '.tomawas1,.tomawas2,[enwp1],[onclick],[onmousedown],[onmouseup],[onkeydown],[tabindex]';
        return cell.colSpan === 1 && cell.rowSpan === 1 &&
            !cell.matches(controls) && !cell.querySelector(controls);
    }""")


def _result(page, npwp, year, month, *, role=None):
    section = page.locator('#output:visible')
    table = section.locator('#example:visible')
    heading = section.locator('.panel-heading:visible')
    if table.count() != 1 or heading.count() != 1:
        raise FakturIncomplete('Expected Appportal result table was unavailable')
    if ' '.join(heading.inner_text(timeout=5000).split()) != f'Hasil Pencarian : Tahun Pajak {year} Masa Pajak {month}':
        raise FakturRefused('Appportal result period changed')
    # Bind the inspected DOM captions before visual wrapping or CSS changes the text.
    if [text.strip() for text in table.locator('thead th').all_text_contents()] != _HEADERS:
        raise FakturRefused('Appportal result headers changed')
    rows = table.locator('tbody > tr')
    if rows.count() != 1:
        raise FakturRefused('Appportal taxpayer result is ambiguous')
    cells = rows.locator('td')
    count = cells.count()
    if count < 7 or cells.nth(0).inner_text(timeout=5000).strip() != npwp:
        raise FakturRefused('Appportal result does not match the requested taxpayer')
    taxpayer_name = cells.nth(1).inner_text(timeout=5000).strip()
    try:
        if diagnostics.active():
            _record_result_shape(cells, month, role)
    except Exception:  # nosec B110 - Optional diagnostics only.
        pass
    if count == 7:
        status = cells.nth(6)
        if status.inner_text(timeout=5000).strip() == 'tidak ada data' or _other_period_empty(status, month):
            return taxpayer_name, None
    if count != 8:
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


def _csv_layout(sample, caption):
    encoding = 'utf-16' if sample.startswith((b'\xff\xfe', b'\xfe\xff')) else 'utf-8-sig'
    text = sample.decode(encoding, errors='replace')
    prefix = text.lstrip()
    if not prefix or '\0' in text or prefix.startswith(('<', '{', '[')):
        raise FakturIncomplete('The portal did not deliver a CSV document')
    delimiters = _CSV_DELIMITERS
    directive_present = prefix[:4].casefold() == 'sep='
    if directive_present:
        directive, _, text = prefix.partition('\n')
        delimiter = directive[4:].rstrip('\r')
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
    return encoding, directive_present, candidates


def _validate_csv(path, *, caption=''):
    with path.open('rb') as stream:
        _csv_layout(stream.read(8192), caption)
        stream.seek(0)
        return hashlib.file_digest(stream, 'sha256').hexdigest()


@contextmanager
def open_faktur_csv(path, caption):
    with path.open('rb') as raw:
        encoding, directive_present, candidates = _csv_layout(raw.read(8192), caption)
    if len(candidates) != 1:
        raise FakturIncomplete('The portal CSV separator is ambiguous for Excel')
    delimiter, = candidates
    with path.open(encoding=encoding, newline='') as stream:
        if directive_present:
            next((line for line in stream if line.strip()), None)
        records = csv.reader(stream, delimiter=delimiter, strict=True)
        header = _csv_header(records, caption)
        if header != candidates[delimiter]:
            raise FakturIncomplete('The portal CSV header changed while reading')
        yield header, records


def _download(page, control, caption, route, destination, check_cancel):
    check_cancel()
    if (not control.is_visible() or control.inner_text(timeout=5000).strip() != caption
            or control.get_attribute('title', timeout=5000) != 'klik untuk download detil'
            or not control.get_attribute('enwp1', timeout=5000)):
        raise FakturRefused('The Appportal CSV control could not be verified')
    owner = control.element_handle(timeout=5000)
    expected = owner.evaluate('''(cell, route) => new URL(route + '?enwp1=' +
        cell.getAttribute('enwp1'), location.href).href''', 'objekfakturct/' + route)
    url = urlsplit(expected)
    if (f'{url.scheme}://{url.netloc}{url.path}' != APPPORTAL_ORIGIN + _MODULE + route
            or url.fragment or not url.query.removeprefix('enwp1=')
            or not url.query.startswith('enwp1=') or '&' in url.query):
        raise FakturRefused('The Appportal CSV route changed')
    received, children = [], []

    def receive(download):
        received.append(download)

    def watch(popup):
        children.append(popup)
        popup.on('download', receive)

    context = page.context
    page.on('download', receive)
    context.on('page', watch)
    pending = destination.with_suffix('.part')
    try:
        owner.click(timeout=5000)
        deadline = time.monotonic() + 60
        while not received:
            check_cancel()
            if time.monotonic() >= deadline:
                raise TimeoutError('The Appportal CSV download did not start')
            page.wait_for_timeout(250)
        check_cancel()
        if len(received) != 1 or received[0].url != expected:
            raise FakturRefused('The Appportal CSV download could not be bound to its control')
        download = received[0]
        if Path(download.suggested_filename).suffix.lower() != '.csv':
            raise FakturIncomplete('Appportal did not identify the download as CSV')
        download.save_as(str(pending))
        check_cancel()
        digest = _validate_csv(pending, caption=caption)
        pending.rename(destination)
        return digest
    finally:
        context.remove_listener('page', watch)
        page.remove_listener('download', receive)
        for popup in children:
            # Chromium closes a new target whose initial navigation becomes a
            # download. A manual close can wait indefinitely on that target.
            # The worker closes its entire owned context after capture.
            popup.remove_listener('download', receive)
        pending.unlink(missing_ok=True)


def capture_faktur(page, source, npwp, year, progress, check_cancel):
    """Search both roles per month; only a bound empty result counts as empty."""
    work = [(f'{month:02d}', *role) for month in range(1, 13) for role in _ROLES]
    audit = [(year, month, label) for month, _, label, _ in work]
    results = [('BELUM DIPROSES', '', '', '')] * len(work)
    digests = {}
    taxpayer_name = ''
    for index, (month, role, label, caption) in enumerate(work):
        check_cancel()
        summary = detail = ''
        step = 'search'
        try:
            observed_name, cells = _search(page, npwp, year, month, role, check_cancel)
            if taxpayer_name and observed_name and observed_name != taxpayer_name:
                raise FakturRefused('Appportal taxpayer name changed within the run')
            taxpayer_name = taxpayer_name or observed_name
            if cells is None:
                results[index] = ('KOSONG', '', '', '')
            else:
                prefix = f'{year}-{month}-{label}'
                unavailable = []
                for column, expected_class, action, route, name in (
                        (6, 'tomawas1', caption, 'download_oracle1.php', f'{prefix}-Faktur.csv'),
                        (7, 'tomawas2', 'Detil Objek Faktur', 'download_oracle_detil.php', f'{prefix}-Detail.csv')):
                    step = 'summary' if column == 6 else 'detail'
                    control = cells.nth(column).and_(page.locator('td.' + expected_class))
                    if control.count() != 1:
                        raise FakturRefused('Appportal CSV control ownership changed')
                    try:
                        digests[name] = _download(page, control, action, route, source / name, check_cancel)
                    except FakturIncomplete as error:
                        check_cancel()
                        diagnostics.record('capture.partial', level='WARNING', operation='faktur',
                                           faktur_step=step, error=error)
                        unavailable.append(f'{_STEP_NAMES[step]} tidak tersedia')
                        continue
                    if column == 6:
                        summary = name
                    else:
                        detail = name
                results[index] = ('PARTIAL' if unavailable else 'LENGKAP', summary, detail, '. '.join(unavailable))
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
        except (BrowserError, TimeoutError) as error:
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
