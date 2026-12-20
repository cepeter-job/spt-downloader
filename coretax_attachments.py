"""Read existing corporate financial PDFs without remote document actions."""
from spt_desktop import diagnostics
import base64
from contextlib import ExitStack
import hashlib
import json
from pathlib import Path
import stat
import time
from urllib.parse import urlparse
import uuid

from coretax_browser import list_taxpayer_id, trusted_origin, verify_detail_url
from coretax_build_pins import load_role_pins
from coretax_exporter import FINANCIAL_LABELS
from coretax_financial_post import FinancialPost, verify_sources
from spt_desktop.output_windows import DirectoryGuard, locked_file

MAX_PDF_BYTES = 20 * 1024 * 1024
_DOWNLOAD_TIMEOUT_MS = 30000
_DISCOVERY_READY_SECONDS = 10
_LABELS = FINANCIAL_LABELS

def _pdf_source_pins():
    return {urlparse(url).path: digest for url, digest in load_role_pins(('cit', 'main')).items()}


_SCAN = r'''() => {
    const roots = document.querySelectorAll('.main-content');
    if (roots.length !== 1) return {controls: [], observations: []};
    const root = roots[0], labels = new Set(__LABELS__);
    const visible = el => !!el.getClientRects().length &&
        !['hidden','collapse'].includes(getComputedStyle(el).visibility) &&
        !el.closest('[hidden],[aria-hidden="true"]');
    const boundary = '.p-tabview-panel,.p-panel,p-panel,.p-accordion-tab,p-accordiontab,section,fieldset,.main-content';
    const owner = el => el.closest(boundary);
    const headings = 'label,legend,h1,h2,h3,h4,h5,h6,.p-panel-title,.p-accordion-header-text';
    const approved = el => el && visible(el) && typeof el.innerText==='string' &&
        labels.has(el.innerText.trim()) ? el.innerText : null;
    const captionRows = [['NO.','FILENAME','TINDAKAN'], ['NO.','NAMA DOKUMEN','TINDAKAN']];
    const approvedCaptions = cells => captionRows.some(row=>row.length === cells.length &&
        cells.every((cell, index)=>cell === row[index]));
    const attachmentTable = table => {
        const rows = table.tHead ? [...table.tHead.rows] : [];
        return rows.length === 1 &&
            approvedCaptions([...rows[0].cells].map(c=>c.innerText.trim()));
    };
    const forms = [...root.querySelectorAll('rshshr-citr-main-form')].filter(visible);
    const modernAttachmentTable = table => {
        const grid = table.closest('ui-grid-documents'), nui = table.closest('nui-grid');
        const prime = table.closest('p-table');
        if (forms.length !== 1 || !grid || !nui || !prime ||
            table.closest('rshshr-citr-main-form') !== forms[0] ||
            grid.parentElement.closest('ui-grid-documents,nui-grid,p-table,table,rshshr-citr-main-form') !== forms[0] ||
            nui.closest('ui-grid-documents') !== grid || prime.closest('nui-grid') !== nui ||
            grid.querySelector('ui-grid-documents,ui-grid,rshshr-citr-main-form') ||
            grid.querySelectorAll('nui-grid').length !== 1 ||
            grid.querySelectorAll('p-table').length !== 1 || grid.querySelectorAll('table').length !== 1 ||
            ![forms[0], grid, nui, prime, table].every(visible)) return false;
        const head = table.tHead, rows = head ? [...head.rows] : [];
        if (rows.length !== 2 || rows[0].classList.contains('ng-filterrow') ||
            !rows[1].classList.contains('ng-filterrow') || rows.some(row=>
                !visible(row) || row.cells.length !== 3 || row.children.length !== 3 ||
                [...row.cells].some(cell=>!visible(cell) || cell.colSpan !== 1 || cell.rowSpan !== 1))) return false;
        const captions = [['NO.','FILENAME','TINDAKAN'], ['NO.','NAMA DOKUMEN','TINDAKAN']];
        const header = [...rows[0].cells];
        if (!captions.some(caption=>header.every((cell, index)=>
                cell.innerText.trim() === caption[index] && cell.textContent.trim() === caption[index])) ||
            rows[1].textContent.trim() ||
            head.querySelector('a,button,select,textarea,[contenteditable],' +
                '[role="button"],[role="checkbox"],[role="combobox"],[role="listbox"],' +
                '[role="radio"],[role="slider"],[role="spinbutton"],[role="switch"],' +
                '[role="textbox"],[role="searchbox"],table,ui-grid-documents,ui-grid,' +
                'nui-grid,p-table,rshshr-citr-main-form,' + boundary)) return false;
        const hosts = [...head.querySelectorAll('nui-grid-filter-control')];
        const inputs = [...head.querySelectorAll('input')];
        if (hosts.length !== 1 || inputs.length !== 1) return false;
        const host = hosts[0], input = inputs[0], cells = [...rows[1].cells];
        return cells.every((cell, index)=>
                cell.querySelectorAll('nui-grid-filter-control').length === (index === 1 ? 1 : 0) &&
                cell.querySelectorAll('input').length === (index === 1 ? 1 : 0)) &&
            host.closest('th,td') === cells[1] && input.closest('nui-grid-filter-control') === host &&
            input.getAttribute('type') === 'text' && visible(host) && visible(input);
    };
    const tableLabel = table => {
        // Bind only the observed attachment-table shapes, never an arbitrary grid.
        const modern = modernAttachmentTable(table);
        if (!attachmentTable(table) && !modern) return null;
        const explicit = table.hasAttribute('aria-labelledby') || !!table.caption;
        let label = null;
        if (table.hasAttribute('aria-labelledby')) {
            const ids = table.getAttribute('aria-labelledby').trim().split(/\s+/);
            if (ids.length !== 1 || !ids[0]) return null;
            const matches = [...document.querySelectorAll('[id]')].filter(el=>el.id===ids[0]);
            if (matches.length !== 1 || !root.contains(matches[0]) || owner(matches[0]) !== owner(table)) return null;
            label = approved(matches[0]);
            // Explicit contradictory/hidden ownership cannot fall back to nearby text.
            if (table.caption && approved(table.caption)?.trim() !== label?.trim()) return null;
        } else if (table.caption) label = approved(table.caption);
        if (explicit && !modern) return label;
        // A shared accordion alone cannot let an ID reference override a local heading.
        const candidates = [];
        for (let node=table; node && node!==owner(table); node=node.parentElement) {
            if (node!==table && node.matches('table')) return null;
            for (let sibling=node.previousElementSibling; sibling; sibling=sibling.previousElementSibling) {
                if (sibling.matches('table,'+boundary) || sibling.querySelector('table,'+boundary)) return null;
                // Modern field labels must be direct siblings, not nested in an adjacent field.
                // Ascending transparent grid wrappers still reaches the field's direct label.
                if (modern && !sibling.matches(headings) && sibling.querySelector(headings)) return null;
                const found = [...(sibling.matches(headings)?[sibling]:[]), ...sibling.querySelectorAll(headings)]
                    .filter(visible);
                candidates.push(...found);
            }
            if (candidates.length) {
                if (candidates.length !== 1 || owner(candidates[0]) !== owner(table)) return null;
                const nearby = approved(candidates[0]);
                if (explicit && nearby?.trim() !== label?.trim()) return null;
                return explicit ? label : nearby;
            }
        }
        return modern ? null : label;
    };
    // Pengamatan struktur sendiri tidak mengizinkan request.
    const tables = [...root.querySelectorAll('table')].filter(visible)
        .filter(table=>attachmentTable(table) || modernAttachmentTable(table));
    const observations = [];
    // Keep diagnostic correlation separate from the replay-checked control.
    const observationIndex = new Map();
    let postObservation = null;
    for (const table of tables) {
        const candidates = [...table.querySelectorAll('a,button,input,[role="button"]')]
            .filter(visible).filter(el=>el.closest('table')===table);
        const bound = !!tableLabel(table);
        for (const el of candidates.length ? candidates : [null]) {
            if (el) observationIndex.set(el, observations.length);
            observations.push({attachment_tables: tables.length, candidate_controls: candidates.length,
                control_kind: el ? ({A:'anchor',BUTTON:'button',INPUT:'input'}[el.tagName]||'other') : 'none',
                binding_state: !el ? 'no_control' : bound ? 'bound' : 'unbound',
                href_present: !!el && el.hasAttribute('href'),
                handler_present: !!el && ['onclick','onmousedown','onpointerdown'].some(name=>el.hasAttribute(name))});
        }
    }
    // Only action-input captions belong to download-control structure. Ordinary
    // text/number fields contain taxpayer values, even when they are readonly.
    const controls = [...root.querySelectorAll(
        'a,button,input[type="button"],input[type="submit"],input[type="reset"]')].filter(visible).map(el => {
        const direct = el.innerText || el.value || el.getAttribute('aria-label') || '';
        const table = el.tagName==='A' ? el.closest('table') : null;
        // Modern header recognition grants no table-derived ordinary GET scope.
        const label = labels.has(direct.trim()) ? direct : table && attachmentTable(table) ? tableLabel(table) : null;
        if (!label) return null;
        return {label,
                href: el.tagName === 'A' ? el.getAttribute('href') : null,
                resolved_href: el.tagName === 'A' ? el.href : null,
                document_url: window.location.href,
                unsafe: el.tagName !== 'A' || el.hasAttribute('onclick') ||
                        el.hasAttribute('onmousedown') || el.hasAttribute('onpointerdown')};
    }).filter(Boolean);
    if (forms.length === 1) {
        const financialTables = tables.filter(table=>tableLabel(table));
        for (const table of tables) {
            const modern = modernAttachmentTable(table);
            // Count groups, not PDF rows; ambiguous financial groups grant no modern POST scope.
            if (modern && financialTables.length !== 1) continue;
            const label = tableLabel(table), grid = table.closest('ui-grid-documents');
            if (!label || !grid || table.closest('rshshr-citr-main-form') !== forms[0] ||
                grid.querySelectorAll('table').length !== 1) continue;
            for (const body of table.tBodies) for (const row of body.rows) {
                const cells = [...row.cells];
                const actions = [...row.querySelectorAll('a,button,input,[role="button"]')].filter(visible);
                if (!visible(row) || cells.length !== 3 || cells.some(c=>c.colSpan!==1 || c.rowSpan!==1) ||
                    !/^\d+$/.test(cells[0].innerText.trim()) ||
                    !/\.pdf$/i.test(cells[1].innerText.trim()) || actions.length !== 1) continue;
                if (modern && (row.children.length !== 3 || cells.some(c=>!visible(c)) ||
                    row.querySelector('table,ui-grid-documents,nui-grid,p-table'))) continue;
                const button = actions[0];
                if (button.tagName !== 'BUTTON' || button.getAttribute('type') !== 'button' ||
                    button.disabled || button.matches(':disabled') ||
                    button.getAttribute('aria-disabled') === 'true' || !cells[2].contains(button) ||
                    !button.classList.contains('p-button-secondary') ||
                    button.querySelectorAll('.pi.pi-download').length !== 1 ||
                    ['onclick','onmousedown','onpointerdown'].some(name=>button.hasAttribute(name))) continue;
                if (modern) {
                    if (button.hasAttribute('title') || button.getAttribute('aria-label') !== 'Unduh' ||
                        !button.classList.contains('ng-actbtn') || button.hasAttribute('href') ||
                        button.querySelectorAll('i').length !== 1 ||
                        button.querySelectorAll('i.pi.pi-download').length !== 1 ||
                        button.querySelectorAll('.pi').length !== 1) continue;
                } else if (button.getAttribute('title') !== 'Unduh' || button.hasAttribute('aria-label') ||
                    button.classList.contains('ng-actbtn')) continue;
                // WeakMap mengikat node asli; clone identik tidak mewarisi izin.
                if (!window._spt_financial_nodes) Object.defineProperty(window, '_spt_financial_nodes',
                    {value: new WeakMap(), configurable: true});
                const nodes = window._spt_financial_nodes;
                if (!nodes.has(button)) nodes.set(button, crypto.randomUUID());
                // Consumed only when there is exactly one supported control.
                postObservation = observationIndex.get(button);
                controls.push({label, method: 'POST', document_url: window.location.href,
                    button_index: [...root.querySelectorAll('button')].indexOf(button),
                    identity: nodes.get(button), row_text: row.innerText,
                    filename: cells[1].innerText});
            }
        }
    }
    if (!tables.length && !controls.length) observations.push({attachment_tables: 0,
        candidate_controls: 0, control_kind: 'none', binding_state: 'no_control',
        href_present: false, handler_present: false});
    return {controls, observations, postObservation};
}'''.replace('__LABELS__', json.dumps(sorted(_LABELS)))

_START = r'''async ({key, url, limit, timeout, document_url, method='GET', body, headers}) => {
    // A Python-side scope check cannot bind a later browser evaluation.
    if (window.location.href !== document_url) {
        throw new Error('Inspected financial document changed before request');
    }
    const controller = new AbortController();
    const state = {controller, reader: null, total: 0, timer: null};
    Object.defineProperty(window, key, {value: state, configurable: true});
    state.timer = setTimeout(() => controller.abort(), timeout);
    try {
        const response = await fetch(url, {method, credentials: 'same-origin', body,
            redirect: 'error', cache: 'no-store', signal: controller.signal,
            headers: headers || {Accept: 'application/pdf'}});
        const length = response.headers.get('content-length');
        const type = (response.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
        if (!response.ok || response.url !== url || response.redirected || type !== 'application/pdf' ||
            (length !== null && (!/^\d+$/.test(length) || Number(length) > limit)) || !response.body) {
            controller.abort();
            throw new Error('Unsupported financial response');
        }
        state.reader = response.body.getReader();
    } catch (error) {
        controller.abort();
        clearTimeout(state.timer);
        delete window[key];
        throw new Error('Financial PDF request was not accepted');
    }
}'''

_READ = r'''async ({key, limit}) => {
    const state = window[key];
    if (!state || !state.reader) throw new Error('Financial stream is unavailable');
    const {done, value} = await state.reader.read();
    if (done) return {done: true};
    state.total += value.byteLength;
    if (state.total > limit) {
        state.controller.abort();
        throw new Error('Financial PDF byte limit exceeded');
    }
    let binary = '';
    for (let start = 0; start < value.length; start += 32768) {
        binary += String.fromCharCode(...value.subarray(start, start + 32768));
    }
    return {done: false, data: btoa(binary)};
}'''

_CLOSE = r'''key => {
    const state = window[key];
    if (state) {
        state.controller.abort();
        clearTimeout(state.timer);
        if (state.reader) state.reader.cancel().catch(() => {});
        delete window[key];
    }
}'''


def _cancel(check_cancel):
    if check_cancel:
        check_cancel()


def _include_folder(guard, folder):
    expected = {}
    for path in reversed((folder, *folder.parents)):
        info = path.lstat()
        if (not stat.S_ISDIR(info.st_mode) or stat.S_ISLNK(info.st_mode)
                or getattr(info, 'st_file_attributes', 0) & 0x400):
            raise ValueError('Financial output path is not an ordinary directory')
        expected[path] = (info.st_dev, info.st_ino)
    guard.include(expected)


def _partial(label, reason):
    return {'label': label, 'relative_path': '', 'status': 'PARTIAL',
            'bytes': 0, 'hash': '', 'reason': reason}


def _release_nodes(page):
    try:
        page.evaluate('() => {delete window._spt_financial_nodes;}')
    except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
        pass


def _verify_page(page, record):
    identifier = record.get('record_id')
    if not isinstance(identifier, str) or not identifier or len(identifier) > 512:
        raise ValueError('Financial download requires an inspected return identifier')
    taxpayer = list_taxpayer_id(record.get('list_url'))
    verify_detail_url(page.url, taxpayer, identifier)


def _read_pdf(page, url, check_cancel, document_url, request=None):
    key = '_spt_financial_' + uuid.uuid4().hex
    data = bytearray()
    try:
        _cancel(check_cancel)
        arguments = {'key': key, 'url': url, 'limit': MAX_PDF_BYTES,
                     'timeout': _DOWNLOAD_TIMEOUT_MS, 'document_url': document_url}
        if request is not None:
            arguments.update(request)
        page.evaluate(_START, arguments)
        _cancel(check_cancel)
        while True:
            _cancel(check_cancel)
            chunk = page.evaluate(_READ, {'key': key, 'limit': MAX_PDF_BYTES})
            _cancel(check_cancel)
            if chunk['done']:
                break
            value = base64.b64decode(chunk['data'], validate=True)
            if len(data) + len(value) > MAX_PDF_BYTES:
                raise ValueError('Financial PDF byte limit exceeded')
            data.extend(value)
        if not data.startswith(b'%PDF-') or not data.rstrip().endswith(b'%%EOF'):
            raise ValueError('Financial response is not a complete PDF byte stream')
        return bytes(data)
    finally:
        # A destroyed/navigated document already owns cleanup of its readers;
        # never let cleanup replace cancellation or expose a browser exception.
        try:
            page.evaluate(_CLOSE, key)
        except Exception:  # nosec B110 - Owned cleanup is best effort; preserve the original outcome.
            pass


def _financial_url(page_url, control):
    href = control.get('href')
    if (control.get('unsafe') or not isinstance(href, str) or not href
            or href != href.strip() or '\\' in href or any(ord(char) < 32 for char in href)):
        raise ValueError('Financial control is not an inspected ordinary href')
    if control.get('document_url') != page_url:
        raise ValueError('Financial control belongs to a changed detail document')
    # Resolusi anchor browser memperhitungkan <base> dan normalisasi URL;
    # href mentah tetap diperiksa agar normalisasi tidak menyamarkan input terlarang.
    url = control.get('resolved_href')
    if (not isinstance(url, str) or not trusted_origin(url) or urlparse(url).fragment
            or not urlparse(url).path.lower().endswith('.pdf')):
        raise ValueError('Financial href is outside the supported PDF contract')
    return url


def _discovery_source(page_url, controls, statement):
    # Corroboration only: JSON grants no control or outbound request authority.
    # The primary decoder passes filenames as a tuple in a transient hint.
    if isinstance(statement, dict) and statement.get('document_url') == page_url and len(controls) == 1:
        control = controls[0]
        name = control.get('filename')
        if (control.get('method') == 'POST' and control.get('document_url') == page_url
                and isinstance(name, str) and statement.get('filenames') == (name,)):
            return 'financial_statement'
    return 'dom'


@diagnostics.traced('pdf')
def download_financial_attachments(page, record, folder, check_cancel=None, *, financial_statement=None):
    """Return byte/hash metadata for observed PDFs; never swallow Stop.

    The caller must invoke this on the inspected visible corporate Induk and
    declare returned files in its scoped checkpoint/export manifest. No file is
    automatically authorized for public Downloads just because it exists here.
    """
    _cancel(check_cancel)
    if not isinstance(record, dict):
        raise ValueError('Financial capture requires an inspected return record')
    _verify_page(page, record)
    folder = Path(folder)
    if '..' in folder.parts:
        raise ValueError('Financial output cannot contain parent traversal')
    folder = folder.absolute()
    results = []
    sources = None
    post_pins = {}
    with ExitStack() as lifecycle, DirectoryGuard() as guard:
        lifecycle.callback(_release_nodes, page)
        _include_folder(guard, folder)
        scanned = page.evaluate(_SCAN)
        _cancel(check_cancel)
        # Lazy Angular grids can render after the tab's loading overlay
        # clears. Rescan briefly while no attachment table/control is
        # observed at all; present-but-unbound tables are definitive
        # refusals and are never polled further.
        deadline = time.monotonic() + _DISCOVERY_READY_SECONDS
        while (not scanned['controls']
               and not any(o.get('attachment_tables') for o in scanned['observations'])
               and time.monotonic() < deadline):
            page.wait_for_timeout(500)
            _cancel(check_cancel)
            _verify_page(page, record)
            scanned = page.evaluate(_SCAN)
            _cancel(check_cancel)
        controls = [item for item in scanned['controls'] if item['label'].strip() in _LABELS]
        discovery_source = _discovery_source(page.url, controls, financial_statement)
        for index, observation in enumerate(scanned['observations']):
            if observation['binding_state'] != 'no_control':
                source = discovery_source if index == scanned.get('postObservation') else 'dom'
                observation = {**observation, 'pdf_discovery_source': source}
            diagnostics.record('pdf.discovery', phase='pdf', **observation)
        if not controls:
            diagnostics.record('pdf.partial', phase='pdf', level='WARNING')
            return [_partial('', 'No supported financial PDF control was observed')]
        for control in controls:
            _cancel(check_cancel)
            label = control['label']
            try:
                with ExitStack() as operation:
                    _verify_page(page, record)
                    transport = None
                    if control.get('method') == 'POST':
                        if sources is None:
                            try:
                                post_pins = _pdf_source_pins()
                                sources = verify_sources(page, post_pins,
                                    control['document_url'], check_cancel)
                            except Exception:
                                sources = False
                                raise
                        if sources is False:
                            raise ValueError('Financial source build is not supported')
                        transport = operation.enter_context(FinancialPost(page, record, control,
                            post_pins, sources, _SCAN, _verify_page, check_cancel))
                        url = transport.url
                        data = _read_pdf(page, url, check_cancel, control['document_url'],
                                         request=transport.request())
                        identity = transport.identity()
                    else:
                        url = _financial_url(page.url, control)
                        data = _read_pdf(page, url, check_cancel, control['document_url'])
                        identity = url

                    def check_scope():
                        _cancel(check_cancel)
                        _verify_page(page, record)
                        if transport is not None:
                            transport.verified()

                    check_scope()
                    record_key = hashlib.sha256(record['record_id'].encode('utf-8')).hexdigest()[:32]
                    # POST mengikat URL dan hash body, tanpa menyimpan header/ID.
                    url_key = hashlib.sha256(identity.encode('utf-8')).hexdigest()
                    name = f'LK_{record_key}_{url_key}.pdf'
                    target = folder / name
                    if target.exists():
                        # Retry hanya menerima byte identik; tidak mengganti file lama.
                        with locked_file(target) as existing:
                            digest, size = hashlib.sha256(), 0
                            for chunk in iter(lambda: existing.read(1048576), b''):
                                check_scope()
                                size += len(chunk)
                                if size > len(data):
                                    raise ValueError('Existing financial PDF differs from the inspected response')
                                digest.update(chunk)
                            check_scope()
                            if size != len(data) or digest.hexdigest() != hashlib.sha256(data).hexdigest():
                                raise ValueError('Existing financial PDF differs from the inspected response')
                    else:
                        created = None
                        try:
                            check_scope()
                            with target.open('xb') as stream:
                                created = target.lstat()
                                check_scope()
                                stream.write(data)
                                stream.flush()
                                check_scope()
                        except BaseException:
                            # Bersihkan inode milik kita saja, tanpa menutupi Stop.
                            if created is not None:
                                try:
                                    current = target.lstat()
                                    if (current.st_dev, current.st_ino) == (created.st_dev, created.st_ino):
                                        target.unlink()
                                except OSError:
                                    pass
                            raise
                    results.append({'label': label, 'relative_path': target.relative_to(folder).as_posix(),
                                    'status': 'COMPLETE', 'bytes': len(data),
                                    'hash': hashlib.sha256(data).hexdigest()})
            except Exception as error:
                diagnostics.record('pdf.partial', phase='pdf', level='WARNING', error=error)
                _cancel(check_cancel)
                results.append(_partial(label, 'Observed financial PDF could not be verified or saved'))
    _cancel(check_cancel)
    return results
