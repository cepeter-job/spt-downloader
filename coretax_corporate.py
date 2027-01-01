"""Readonly corporate UI bindings pinned to reviewed public build bytes."""
from coretax_contract_literals import BALANCE_SHEET_SECTION, TAXPAYER_AGGREGATE_FIELD
import json
import re
import time
_paginator_clock = time.perf_counter
from coretax_build_pins import load_build_pins, resolve_role_url
from coretax_json import ORIGIN, JsonSafetyError

# A rotation renames the chunk, so the URL is resolved through the role: the
# reviewed default is used until the overlay records a new filename for it.
CIT_SOURCE_URL = resolve_role_url(
    'cit', ORIGIN + '/returnsheets/id-ID/525.4e63a9d496f5561d.js')
CIT_SOURCE_SHA256 = load_build_pins().get(CIT_SOURCE_URL)


def _current_pins():
    """Resolve the corporate roles and their digests at call time.

    The module-level constants are a reviewed snapshot taken at import. A
    redeploy the overlay follows mid-run must not leave every per-form
    validator comparing the page against a stale digest, so this re-reads the
    allowlist and re-resolves each role. The gate and the validators then agree
    on the same URLs, which is what D needs: the structure decides and the
    digest is only ever a tripwire.
    """
    from coretax_build_pins import load_build_pins
    from coretax_json import _current_corporate_reference_sources
    urls = _current_corporate_reference_sources()
    pins = load_build_pins()
    return urls, {url: pins[url] for url in urls if url in pins}
FORMS = {
 'Induk': ('rshshr-citr-main-form', 'MainFormData'),
 'L1-B': ('rshshr-citr-l1b-form', 'L1bFormData'),
 'L1-A': ('rshshr-citr-l1a-form', 'L1aFormData'),
 'L1-D': ('rshshr-citr-l1d-form', 'L1dFormData'),
 'L2': ('rshshr-citr-l2-form', 'ListOfOwnership'),
 'L3': ('rshshr-citr-l3-form', 'ListIncomeTaxWithheldByOtherParties'),
 'L4': ('rshshr-citr-l4-form', 'ListOfIncomeSubjectToFinalTaxAndNonTaxableObject'),
 'L6': ('rshshr-citr-l6-form', 'FiscalYearIncomeTax'),
 'L7': ('rshshr-citr-l7-form', 'CalculationOfFiscalLossCompensation'),
 'L8': ('rshshr-citr-l8-form', 'CalculationFacilitiesIncomeTaxRateReduction'),
 'L9': ('rshshr-citr-l9-form', 'RecapitulationFiscalDepreciationAmortization'),
 'L10-A': ('rshshr-citr-l10a-form', 'DeclarationTransactionRelatedParties'),
 'L10-B': ('rshshr-citr-l10b-form', 'L10bFormData'),
 'L10-C': ('rshshr-citr-l10c-form', 'L10cFormData'),
 'L10-D': ('rshshr-citr-l10d-form', 'L10dFormData'),
 'L11-A': ('rshshr-citr-l11a-form', 'L11AFormData'),
 'L11-B': ('rshshr-citr-l11b-form', 'L11BFormData'),
 'L11-C': ('rshshr-citr-l11c-form', 'L11CFormData'),
}
# The inspected native fifth input is not a numeric Group 5 alias.
GROUPS = ('Group 1', 'Group 2', 'Group 3', 'Group 4', 'Other Group')
GRID_ROLES = {
 'L4': (('rshshr-citr-l4-grid1', 'l4-table-a-grid', (None,)),),
 'L9': (('rshshr-citr-l9-form-grid1', 'l9-table-1-grid', GROUPS),
        ('rshshr-citr-l9-form-grid2', 'l9-table-2-grid', ('Permanent','Non-permanent')),
        ('rshshr-citr-l9-form-grid3', 'l9-table-3-grid', GROUPS)),
 'L10-A': (('rshshr-citr-l10a-form-grid1', 'l10a-grid', (None,)),),
}
_REFERENCE_REACQUIRE_TIMEOUT_MS = 8000
_BUILD_HASH = r'''async url => {
 const loaded=[...document.scripts].some(s=>s.src===url) ||
   performance.getEntriesByType('resource').some(e=>e.name===url && e.initiatorType==='script');
 if(!loaded)return null;
 const response=await fetch(url,{credentials:'same-origin',redirect:'error',cache:'no-store'});
 if(!response.ok || !/javascript/i.test(response.headers.get('content-type')||''))return null;
 const bytes=await response.arrayBuffer();
 if(bytes.byteLength>4*1024*1024)return null;
 return [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))]
   .map(x=>x.toString(16).padStart(2,'0')).join('');
}'''

# The existing structural/v1 tripwire accepts an already observed resource
# with a matching configured digest. It is not loaded-script custody and must
# never authorize a new pin or an optional stronger projection. Preserve it
# for known builds; strict script evidence is required on every refresh path.
_STRUCTURAL_BUILD_HASH = _BUILD_HASH.replace(
    "e=>e.name===url && e.initiatorType==='script'", 'e=>e.name===url')


# Same measurement as _BUILD_HASH but without the "already loaded" precondition:
# a redeploy may serve chunks this page never pulled in, and the overlay records
# what the portal currently serves rather than what this document happened to
# load. Content-type and size guards are identical.
#
# Unlike _BUILD_HASH this returns a fixed state tag instead of null on refusal,
# so the caller can name the failing asset class in a diagnostic without a
# second request: 'missing' (non-2xx), 'fallback_html' (2xx but not JS, the
# ~8 KB shell a retired chunk name serves), 'too_large' (over the byte budget).
_MEASURE_PIN_JS = r'''async url => {
 const response=await fetch(url,{credentials:'same-origin',redirect:'error',cache:'no-store'});
 if(!response.ok)return 'missing';
 if(!/javascript/i.test(response.headers.get('content-type')||''))return 'fallback_html';
 const bytes=await response.arrayBuffer();
 if(bytes.byteLength>4*1024*1024)return 'too_large';
 return [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))]
   .map(x=>x.toString(16).padStart(2,'0')).join('');
}'''

# MAIN is the one reviewed chunk above 4 MiB, so it keeps the same larger byte
# budget the loaded-asset readers already use for it. Measuring it with the
# 4 MiB guard would refuse the very asset a redeploy changes.
_MEASURE_MAIN_PIN_JS = _MEASURE_PIN_JS.replace('4*1024*1024', '5*1024*1024')

# Fixed asset states for the refresh diagnostic. States only: never a URL,
# digest or byte count, which would make the record a source fingerprint.
_REFRESH_STATES = ('alive', 'missing', 'fallback_html', 'too_large')

# Resolve only unambiguous same-role filenames using loaded script evidence,
# parsed shell script tags and the bounded live webpack id/hash map. No guessed
# numeric IDs, cross-origin candidates or directory changes are admitted. The
# caller still measures and verifies every discovered URL.
_DISCOVER_PIN_JS = r'''async urls => {
  const out = {};
  const base = document.baseURI;
  const directory = new URL('.', base);
  if (directory.origin !== location.origin) return out;
  const asset = (value) => {
    try {
      const u = new URL(value, base);
      if (u.origin !== location.origin || new URL('.', u).href !== directory.href ||
          u.search || u.hash || u.username || u.password) return null;
      return u;
    } catch { return null; }
  };
  // Do not fetch a shell at an arbitrary SPA detail-route parent. There
  // must be at least one reviewed asset in the resolved application directory.
  if (!urls.some(url => asset(url))) return out;
  const scripts = [...document.scripts].map(s => s.src).filter(Boolean);
  const loaded = [...scripts, ...performance.getEntriesByType('resource')
    .filter(e => e.initiatorType === 'script').map(e => e.name)];
  const shellScripts = [];
  const read = async (url, mime, limit) => {
    try {
      const response = await fetch(url, {credentials:'same-origin', redirect:'error',
        cache:'no-store', signal:AbortSignal.timeout(5000)});
      if (!response.ok || !mime.test(response.headers.get('content-type') || '')) return '';
      if (!response.body) return '';
      const reader = response.body.getReader(), decoder = new TextDecoder();
      let size = 0, text = '';
      try {
        while (true) {
          const {done, value} = await reader.read();
          if (done) return text + decoder.decode();
          size += value.byteLength;
          if (size > limit) { await reader.cancel(); return ''; }
          text += decoder.decode(value, {stream:true});
        }
      } finally { reader.releaseLock(); }
    } catch { return ''; }
  };
  const shell = await read(directory.href, /text\/html/i, 512*1024);
  if (shell) {
    const doc = new DOMParser().parseFromString(shell, 'text/html');
    shellScripts.push(...[...doc.querySelectorAll('script[src]')]
      .map(s => s.getAttribute('src')));
  }
  const refs = [...loaded, ...shellScripts].map(asset).filter(Boolean);
  const runtimes = [...new Set(refs.filter(u =>
    /^runtime\.[0-9a-f]{16}\.js$/.test(u.pathname.split('/').pop())).map(u => u.href))];
  const map = new Map();
  // Never guess a replacement from an ambiguous runtime generation.
  if (runtimes.length === 1) {
    const text = await read(runtimes[0], /javascript/i, 1024*1024);
    for (const m of text.matchAll(/(?:^|[,{])\s*["']?(\d{2,4})["']?\s*:\s*["']([0-9a-f]{16})["']/g)) {
      if (!map.has(m[1])) map.set(m[1], new Set());
      map.get(m[1]).add(m[2]);
    }
  }
  for (const url of urls) {
    const original = asset(url);
    if (!original) continue;
    const name = original.pathname.split('/').pop();
    const role = (name.match(/^(\d{3,4}|main|vendor)\.[0-9a-f]{16}\.js$/) || [])[1];
    if (!role) continue;
    // Article2126 moved from numeric chunk 803 to 353 in the reviewed
    // December deployment. Do not search arbitrary other numeric IDs.
    const aliases = ['803','353'].includes(role) ? ['803','353'] : [role];
    const pattern = new RegExp('^(?:' + aliases.join('|') + ')\\.[0-9a-f]{16}\\.js$');
    const candidates = new Set(refs.filter(u => pattern.test(u.pathname.split('/').pop()))
      .map(u => u.href));
    for (const id of aliases) {
      for (const hash of map.get(id) || []) {
        candidates.add(new URL(id + '.' + hash + '.js', directory).href);
      }
    }
    if (candidates.size === 1) out[url] = [...candidates][0];
  }
  return out;
}'''


def _refresh_asset_role(url):
    """Map a pinned URL to its fixed role, never echoing the URL itself."""
    from coretax_build_pins import role_for_url
    return role_for_url(url)


def _auto_refresh_build_pins(page, check_cancel=None, *, expected_digest,
                             retry_loaded=False, preserve_pins=None, required_loaded_roles=()):
    """Re-measure every pinned asset from the live page and record it locally.

    The Coretax frontend redeploys without notice; each redeploy used to break
    native capture silently until someone re-measured the JS hashes by hand and
    shipped a release. On drift we measure the assets the reviewed file already
    pins and store the result in a user-scoped overlay, so a redeploy self-heals.

    Only URLs already in the reviewed allowlist are measured and recorded, so
    this can never widen the allowlist.

    Assets are measured independently. A retired chunk name that now serves the
    ~8 KB shell no longer aborts the whole refresh: the assets that still verify
    are recorded, and each refusal is named by fixed role and state.

    Recording and admission are separate. ``expected_digest`` is the digest the
    page loaded, or None when it loaded nothing (a renamed chunk the document
    never referenced). A usable expectation must equal the re-measured CIT asset
    before the build is admitted; when the expectation is missing the verified
    assets are still recorded unless the renamed loaded asset contradicts the
    measurement. The observer checks that replacement once on the same document
    before persisting and verifies the written pin; fetch-only proof is not
    admitted. Returns
    the verified mapping when the build is admitted, otherwise None, and the
    caller then keeps the fail-closed DOM fallback.
    """
    from coretax_build_pins import load_build_pins, record_local_pins, resolve_role_url
    from coretax_browser import _check_cancel
    pins = load_build_pins()
    if not pins:
        return None
    # The merged loader retains the reviewed URL alongside the rotated one.
    # Measure the current URL exactly once per role, not both generations.
    pins = {resolve_role_url(_refresh_asset_role(url), url) for url in pins}
    cit_url = _current_pins()[0][0]
    # Follow a rename before measuring: the reviewed URL may now serve the SPA
    # shell, but the same chunk id usually still exists under a new hash.
    try:
        discovered = page.evaluate(_DISCOVER_PIN_JS, sorted(pins)) or {}
    except Exception:
        discovered = {}
    _check_cancel(check_cancel)
    if not isinstance(discovered, dict):
        discovered = {}
    measured, refused = {}, []
    for url in sorted(pins):
        _check_cancel(check_cancel)
        live = discovered.get(url) or url
        # Browser discovery is a hint, not authority. Keep the exact origin,
        # directory, role and hashed filename even if its result is malformed.
        if (not isinstance(live, str) or live.rsplit('/', 1)[0] != url.rsplit('/', 1)[0]
                or _refresh_asset_role(live) != _refresh_asset_role(url)
                or not re.fullmatch(r'(?:[0-9]{3,4}|main|vendor)\.[0-9a-f]{16}\.js',
                                    live.rsplit('/', 1)[-1])):
            live = url
        script = _MEASURE_MAIN_PIN_JS if _refresh_asset_role(url) == 'main' else _MEASURE_PIN_JS
        try:
            result = page.evaluate(script, live)
        except Exception:
            # A driver/navigation failure is this asset's refusal, not the
            # whole refresh's: the remaining assets still get measured.
            refused.append((url, 'missing'))
            continue
        if isinstance(result, str) and re.fullmatch(r'[0-9a-f]{64}', result):
            # Recorded under the live URL so the role follows the rename.
            measured[live] = result
        else:
            refused.append((url, result if result in _REFRESH_STATES else 'missing'))
    _record_refresh_refusals(refused)
    if required_loaded_roles:
        # PPh21 may be the only selected family. Do not require an unrelated
        # CIT component to be loaded, but require both positively observed
        # main and article bytes before recording a measurement.
        from spt_desktop import diagnostics
        def required_refusal(role, state):
            source = {'l1': 'article', 'l2': 'ppn_chunk', 'l3': 'unifikasi_chunk',
                      'overlay': 'overlay'}.get(role, 'main')
            diagnostics.record('build.required_role_refused', level='WARNING',
                               build_source=source, refresh_asset=role,
                               refresh_asset_state=state)
            return None

        for role in required_loaded_roles:
            candidates = [url for url in measured if _refresh_asset_role(url) == role]
            if len(candidates) != 1:
                return required_refusal(role, 'measurement_unavailable')
            url = candidates[0]
            _check_cancel(check_cancel)
            script = _BUILD_HASH.replace('4*1024*1024', '5*1024*1024') if role == 'main' else _BUILD_HASH
            try:
                digest = page.evaluate(script, url)
            except Exception:
                _check_cancel(check_cancel)
                return required_refusal(role, 'loaded_probe_error')
            _check_cancel(check_cancel)
            if digest != measured[url]:
                return required_refusal(role, 'loaded_mismatch' if isinstance(digest, str)
                                        and re.fullmatch(r'[0-9a-f]{64}', digest) else 'loaded_unavailable')
        if not record_local_pins(measured):
            return required_refusal('overlay', 'overlay_write_failed')
        current = load_build_pins()
        if not all(current.get(url) == digest for url, digest in measured.items()):
            return required_refusal('overlay', 'overlay_verify_failed')
        return measured
    # A missing/unusable expectation means this page loaded nothing we can
    # compare against (a renamed chunk). Record what does verify so the next
    # run can use it, but never admit: None == None must not admit a build.
    usable = (isinstance(expected_digest, str)
              and re.fullmatch(r'[0-9a-f]{64}', expected_digest))
    measured_cit = next((url for url in measured if _refresh_asset_role(url) == 'cit'), None)
    if measured_cit is None:
        return None
    if usable and measured[measured_cit] != expected_digest:
        # A positive mismatch must never be persisted or retried.
        return None
    if preserve_pins is not None and (
            not preserve_pins or len(measured) <= len(preserve_pins)
            or any(measured.get(url) != value for url, value in preserve_pins.items())):
        # An optional recovery is not authority to retire a known provider
        # or renew the age of an unchanged partial overlay.
        return None
    renamed = measured_cit != cit_url
    retry_digest = None
    if retry_loaded and renamed:
        # Check the successor's loaded-script evidence before touching the
        # overlay. Missing evidence can still be recorded for the next job,
        # but a positive contradiction must leave the previous overlay intact.
        _check_cancel(check_cancel)
        retry_digest = page.evaluate(_BUILD_HASH, measured_cit)
        _check_cancel(check_cancel)
        if (isinstance(retry_digest, str) and re.fullmatch(r'[0-9a-f]{64}', retry_digest)
                and retry_digest != measured[measured_cit]):
            return None
    _check_cancel(check_cancel)
    if not record_local_pins(measured):
        return None
    if retry_loaded and renamed:
        urls, current = _current_pins()
        if (urls[0] != measured_cit or retry_digest != measured[measured_cit]
                or current.get(measured_cit) != retry_digest):
            return None
    elif not usable:
        return None
    return measured


def _record_refresh_refusals(refused):
    """Name each asset that did not verify, by fixed role and state only."""
    if not refused:
        return
    from spt_desktop import diagnostics
    for url, state in refused:
        diagnostics.record('build.refresh_refused', level='WARNING',
                           build_source='corporate',
                           refresh_asset=_refresh_asset_role(url),
                           refresh_asset_state=state)


def _tabs(page):
    view = page.locator('.main-content .p-tabview').first
    tabs = view.locator(':scope > .p-tabview-nav-container > .p-tabview-nav-content > .p-tabview-nav > li > a[role=tab]')
    if not tabs.count():
        tabs = view.locator(':scope > .p-tabview-nav > li > a[role=tab]')
    return view, tabs


def _enabled_form_binding(form, tab, caption):
    """Recheck only inspected tab/panel ownership, never business controls."""
    handle = tab.element_handle()
    try:
        return form.evaluate('''(form, {tab, caption}) => {
            if (!tab || !tab.isConnected || !form.isConnected) return false;
            const li=tab.closest('li'), view=form.closest('.p-tabview');
            const panel=form.closest('.p-tabview-panel'), id=tab.getAttribute('aria-controls');
            const href=tab.getAttribute('href');
            const bounds=form.getBoundingClientRect(), style=getComputedStyle(form);
            return !!li && !!view && !!panel && tab.closest('.p-tabview')===view &&
                style.visibility==='visible' && bounds.width>0 && bounds.height>0 &&
                tab.textContent.trim()===caption && !li.classList.contains('p-disabled') &&
                tab.getAttribute('aria-disabled')!=='true' && !!id && panel.id===id &&
                [...view.querySelectorAll('[id]')].filter(e=>e.id===id).length===1 &&
                (href===null || href==='' || href==='#' || href==='#'+id);
        }''', {'tab': handle, 'caption': caption}) is True
    finally:
        if handle is not None:
            try:
                handle.dispose()
            except Exception:  # nosec B110 - Owned cleanup must not replace Stop or the original failure.
                pass


def _panel_operation_timeout(deadline, check_cancel, timeout_error):
    from coretax_browser import _check_cancel
    _check_cancel(check_cancel)
    if deadline is None:
        return None
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise timeout_error('Masa panel deadline exhausted')
    return max(1, int(remaining * 1000))


def _panel_read_tab_binding(tab, caption, deadline, check_cancel, timeout_error):
    timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
    current_id = tab.get_attribute('aria-controls', timeout=timeout)
    allowed_href = (None, '', '#') + (('#' + current_id,) if current_id else ())
    timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
    if tab.get_attribute('href', timeout=timeout) not in allowed_href:
        return None, False
    timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
    if tab.inner_text(timeout=timeout).strip() != caption:
        return None, False
    return current_id, True


def _panel_confirm_structure(page, view, tab, panel, record, deadline,
                             check_cancel, timeout_error):
    from coretax_browser import verify_detail_url, list_taxpayer_id
    timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
    current_id = tab.get_attribute('aria-controls', timeout=timeout)
    allowed_href = (None, '', '#') + (('#' + current_id,) if current_id else ())
    timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
    if tab.get_attribute('href', timeout=timeout) not in allowed_href:
        return False
    # Native bindings still reject duplicate IDs, including nested targets.
    if current_id:
        _panel_operation_timeout(deadline, check_cancel, timeout_error)
        if view.locator('[id=' + json.dumps(current_id) + ']').count() != 1:
            return False
    timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
    owner = view.element_handle(timeout=timeout)
    try:
        timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
        direct = panel.evaluate('''(e, owner) => {
            const parent = e.parentElement;
            const panels = parent.matches('p-tabpanel') ? parent.parentElement : parent;
            return e.matches('.p-tabview-panel') && panels.matches('.p-tabview-panels') &&
                panels.parentElement === owner && e.closest('.p-tabview') === owner;
        }''', owner, timeout=timeout)
        if direct is not True:
            return False
    finally:
        owner.dispose()
    _panel_operation_timeout(deadline, check_cancel, timeout_error)
    verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
    return True


def _native_panel(page, view, tab, caption, record, check_cancel, *, deadline=None, before_click=None):
    """Tunggu binding tab terbaru, lalu pertahankan batas struktur native."""
    from playwright.sync_api import TimeoutError as PlaywrightTimeoutError
    from coretax_browser import (_check_cancel, _wait_tab_panel, wait_idle,
                                 verify_detail_url, list_taxpayer_id)
    _check_cancel(check_cancel)
    timeout_error = PlaywrightTimeoutError
    try:
        initial_id, ready = _panel_read_tab_binding(
            tab, caption, deadline, check_cancel, timeout_error)
        if not ready:
            return None
        if before_click is not None:
            before_click()
        timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
        tab.click(timeout=timeout)
        if deadline is None:
            wait_idle(page, settle=False)
        else:
            timeout = _panel_operation_timeout(deadline, check_cancel, timeout_error)
            wait_idle(page, settle=False, timeout_ms=timeout)
        verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
        panel = _wait_tab_panel(view, tab, caption, check_cancel,
                                initial_panel_id=initial_id or None, deadline=deadline)
        if not _panel_confirm_structure(
                page, view, tab, panel, record, deadline, check_cancel, timeout_error):
            return None
        return panel
    except PlaywrightTimeoutError:
        _check_cancel(check_cancel)
        if deadline is not None and time.monotonic() >= deadline:
            return None
        raise


def _turn_grid(page, table, max_pages, check_cancel, *, reverse_from_last=False, restore_first=False):
    from coretax_browser import (
        _check_cancel, wait_idle, NATIVE_PAGINATOR_INSPECT_JS,
        NATIVE_PAGINATOR_CLICK_JS, NATIVE_PAGINATOR_EDGE_JS,
    )
    from spt_desktop import diagnostics
    if type(max_pages) is not int or max_pages <= 0:
        return False
    previous_selector = '.p-paginator-prev:not([disabled]):not(.p-disabled)'
    next_selector = '.p-paginator-next:not([disabled]):not(.p-disabled)'
    first_selector = '.p-paginator-first:not([disabled]):not(.p-disabled)'
    marker = table.locator('.p-paginator-current')
    owner = table.element_handle()
    if owner is None:
        return False

    # Keep the original table owner and marker deadlines. Per-page control
    # inspection now takes one owned renderer RPC; clicking takes one more.
    # Only fixed timing categories are logged; marker text never leaves memory.
    steps = {step: [0.0, 0] for step in (
        'reset_probe', 'reset_click', 'reset_marker_wait', 'reset_overlay_wait',
        'advance_probe', 'advance_click', 'advance_marker_wait',
        'advance_overlay_wait')}
    wall_start = _paginator_clock()

    def timed(step, action):
        began = _paginator_clock()
        try:
            return action()
        finally:
            steps[step][0] += (_paginator_clock() - began) * 1000
            steps[step][1] += 1

    def inspect(selector, direction):
        # The owned p-table must remain connected and unambiguous. Do not
        # re-resolve against the document or infer a page from business rows.
        return timed(direction + '_probe',
                     lambda: owner.evaluate(NATIVE_PAGINATOR_INSPECT_JS, selector))

    def edge_marker(enabled, disabled):
        _check_cancel(check_cancel)
        return timed('advance_probe', lambda: owner.evaluate(
            NATIVE_PAGINATOR_EDGE_JS, {'enabled': enabled, 'disabled': disabled}))

    def advance(state, selector, direction):
        _check_cancel(check_cancel)
        clicked = timed(direction + '_click',
                        lambda: owner.evaluate(NATIVE_PAGINATOR_CLICK_JS,
                                               {'selector': selector, 'marker': state}))
        if clicked is not True:
            return False

        def marker_change():
            deadline = time.monotonic() + 30
            while marker.inner_text() == state:
                _check_cancel(check_cancel)
                if time.monotonic() >= deadline:
                    return False
                page.wait_for_timeout(100)
            return True

        if not timed(direction + '_marker_wait', marker_change):
            return False
        timed(direction + '_overlay_wait', lambda: wait_idle(page, settle=False))
        return True

    def reset_to_first():
        resets = set()
        for _ in range(max_pages):
            _check_cancel(check_cancel)
            previous = inspect(previous_selector, 'reset')
            if previous.get('status') == 'absent':
                break
            if previous.get('status') != 'ready' or type(previous.get('marker')) is not str:
                return False
            state = previous['marker']
            if state in resets or not advance(state, previous_selector, 'reset'):
                return False
            resets.add(state)
        # The reset must demonstrably reach the first page; no bounded
        # fallback can treat a remaining Previous control as complete.
        _check_cancel(check_cancel)
        return inspect(previous_selector, 'reset').get('status') == 'absent'

    def return_to_first(initial, last):
        _check_cancel(check_cancel)
        first = inspect(first_selector, 'reset')
        if first.get('marker') != last:
            return False
        if first.get('status') == 'absent':
            if not reset_to_first():
                return False
        elif first.get('status') != 'ready' or not advance(last, first_selector, 'reset'):
            return False
        return edge_marker('next', 'prev') == initial

    try:
        if marker.count() != 1:
            return False
        start_marker = edge_marker('prev', 'next') if reverse_from_last else None
        if start_marker is None and not reset_to_first():
            return False

        selector = next_selector if start_marker is None else previous_selector
        seen = set()
        initial = None
        for ordinal in range(max_pages):
            _check_cancel(check_cancel)
            control = inspect(selector, 'advance')
            if (control.get('status') not in ('ready', 'absent')
                    or type(control.get('marker')) is not str):
                return False
            state = control['marker']
            if state in seen or (ordinal == 0 and start_marker is not None and state != start_marker):
                return False
            if ordinal == 0:
                initial = state
            seen.add(state)
            if control['status'] == 'absent':
                if start_marker is not None:
                    return edge_marker('next', 'prev') == state
                if restore_first and ordinal > 0:
                    return return_to_first(initial, state)
                return True
            if ordinal + 1 >= max_pages or not advance(state, selector, 'advance'):
                return False
        return False
    finally:
        owner.dispose()
        wall_ms = (_paginator_clock() - wall_start) * 1000
        attributed_ms = sum(duration for duration, _ in steps.values())
        for step, (duration, count) in steps.items():
            if count:
                diagnostics.record('native.paginator_timing',
                                   native_paginator_step=step, duration_ms=duration,
                                   count=count)
        # Residual covers non-probe host checks and accounting, not network.
        diagnostics.record('native.paginator_timing',
                           native_paginator_step='other',
                           duration_ms=max(0.0, wall_ms - attributed_ms), count=1)
        diagnostics.record('native.paginator_timing',
                           native_paginator_step='total', duration_ms=wall_ms,
                           count=1)


_L1D_OMISSION_SHAPE = '''table => {
    if(!table.isConnected || table.tBodies.length!==1)return false;
    const rows=[...table.tBodies[0].rows];
    const visible=e=>!!e.getClientRects().length &&
        !['hidden','collapse'].includes(getComputedStyle(e).visibility);
    return rows.length===34 && rows.every(row=>visible(row) && row.cells.length===10 &&
        [...row.cells].every(cell=>cell.closest('table')===table &&
            cell.colSpan===1 && cell.rowSpan===1 && visible(cell)));
}'''


def _observe_l10c_history(form, tab, panel, capture, check_cancel):
    """Observe C-owned custody only; this does not authorize a body projection.

    Returns None on success, or a fixed-enum subreason naming the first failed
    predicate so a live run can be diagnosed without payloads.
    """
    from coretax_browser import _check_cancel
    if any(not callable(getattr(capture, name, None)) for name in
           ('bind_l10c_structure', 'observe_l10c_lifetime')):
        return 'capture_api'
    _check_cancel(check_cancel)
    # Source controls are inspected by identity and disabled structure, never
    # by values/checked state. Legacy/safely unsupported shapes keep fallback.
    if (form.locator('input[formcontrolname="PeriodYear"]').count() != 1
            or form.locator('input[formcontrolname="CollectorTin"]').count() != 1
            or form.locator('p-radiobutton[formcontrolname="Question"]').count() != 2):
        return 'source_controls'
    grid = form.locator('rsh-citr-l10c-grid1')
    table = grid.locator('table')
    if (grid.count() != 1 or grid.locator('ui-grid-offline').count() != 1
            or grid.locator('p-table').count() != 1 or table.count() != 1
            or form.locator('table').count() != 1):
        return 'grid_structure'
    if not capture.bind_l10c_structure(form, grid, table, tab, panel,
                                       phase='start', check_cancel=check_cancel):
        return 'bind_start_' + (getattr(capture, '_l10c_bind_reason', None) or 'unknown')
    if not capture.bind_l10c_structure(form, grid, table, tab, panel,
                                       phase='end', check_cancel=check_cancel):
        return 'bind_end_' + (getattr(capture, '_l10c_bind_reason', None) or 'unknown')
    if capture.observe_l10c_lifetime(check_cancel=check_cancel) is None:
        return 'lifetime'
    return None


def _observe_l10c_projection(page, form, tab, panel, capture, check_cancel):
    """Offer only shared passive catalogs and positively loaded exact providers."""
    from coretax_browser import _check_cancel
    from coretax_corporate_projection_l10c import L10C_HEADERS, L10C_CONTROL_KIND, l10c_controls_reviewed
    from coretax_json import CORPORATE_REFERENCE_REQUESTS
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH
    from spt_desktop import diagnostics

    def _refuse(gate):
        # Fixed-enum diagnostic: name the exact predicate that dropped the
        # L10-C projection so a live run can be diagnosed without payloads.
        diagnostics.record('corporate.l10c_detail_gate', corporate_l10c_detail_gate=gate)
        return None

    history = _observe_l10c_history(form, tab, panel, capture, check_cancel)
    if history is not None:
        return _refuse('history_' + history)
    needed = {'COUNTRY_CODE', 'TRANSACTION_TYPE'}
    catalogs = {url: kinds for url, kinds in CORPORATE_REFERENCE_REQUESTS.items() if set(kinds) <= needed}
    if set().union(*map(set, catalogs.values())) != needed:
        return _refuse('reference_catalogs')  # The independent shared producer has not been integrated.
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if (set(pins) != set(urls)
            or any(type(value) is not str or not re.fullmatch(r'[a-f0-9]{64}', value) for value in pins.values())):
        return _refuse('build_pins')
    route, builds = page.url, {}
    for url in urls:
        _check_cancel(check_cancel)
        script = _PPN_MAIN_BUILD_HASH if url == main_url else _STRUCTURAL_BUILD_HASH
        script = script.replace('s=>s.src===url', 's=>s.isConnected&&s.src===url').replace(
            'e=>e.name===url)', "e=>e.name===url&&e.initiatorType==='script')")
        digest = page.evaluate(script, url)
        _check_cancel(check_cancel)
        if type(digest) is not str or not re.fullmatch(r'[a-f0-9]{64}', digest) or digest != pins[url]:
            return _refuse('build_digests')
        builds[url] = digest
    environment = page.evaluate('''() => ({locale:navigator.language,
        timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})''')
    _check_cancel(check_cancel)
    if environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}:
        return _refuse('environment')
    metadata = form.locator('rsh-citr-l10c-grid1').locator('table').evaluate(TABLE.replace('GROUP', '()=>""'))
    if (not isinstance(metadata, dict) or metadata.get('headers') != L10C_HEADERS
            or metadata.get('footer_spans') != []):
        return _refuse('table_metadata')
    references, kinds_seen = [], set()
    observations = _reacquire_reference_observations(page, capture, list(catalogs), check_cancel)
    for url, kinds in sorted(catalogs.items()):
        sequences = sorted({event['sequence'] for event in observations if event['url'] == url
                            and event['method'] == 'GET' and event['request_json'] is None
                            and event.get('status') in (None, 200)})
        if sequences:
            references.append({'endpoint': url, 'method': 'GET', 'sequences': sequences})
            kinds_seen.update(kinds)
    if (kinds_seen != needed or page.url != route
            or capture.observe_l10c_lifetime(check_cancel=check_cancel) is None):
        return _refuse('references_or_lifetime')
    kind = L10C_CONTROL_KIND if l10c_controls_reviewed(builds) else 'corporate-l10c-v1'
    return {'kind': kind, 'builds': builds, 'route': route, **environment,
        'visibility_binding': 'current-induk-enabled-v1', 'references': references,
        'tables': [{'component': 'rsh-citr-l10c-grid1', 'headers': list(L10C_HEADERS), 'footer_spans': []}]}


def _observe_l7_negative(page, form, grid, tab, panel, capture, legacy, check_cancel):
    """Additive value-free capability; v1 survives unavailable optional proof."""
    from spt_desktop import diagnostics
    from coretax_browser import _check_cancel
    from coretax_corporate_projection_l7 import L7_OWNER_CHAIN
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH

    def gate(name):
        # Fixed enum only: this optional proof must name its own refusal stage
        # without carrying payloads, digests, routes, identifiers or values.
        diagnostics.record('corporate.l7_negative_gate', corporate_l7_negative_gate=name)
        return None

    def read(operation):
        _check_cancel(check_cancel)
        try:
            result = operation()
        except JsonSafetyError:
            _check_cancel(check_cancel)
            raise
        except Exception:
            result = None  # Driver/source unavailability never certifies a provider.
        _check_cancel(check_cancel)
        # Reconcile callback-pumped route/Document contradictions even when an
        # optional driver operation failed. Stop remains outside the catch.
        capture.observe_component_lifetime(check_cancel=check_cancel)
        return result

    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if any(not callable(getattr(capture, name, None)) for name in
           ('observe_component_lifetime', 'bind_l7_structure', 'observe_l7_lifetime')):
        return gate('protocol')  # Legacy structural callers need no new optional protocol.
    if (set(pins) != set(urls) or any(type(value) is not str
            or not re.fullmatch(r'[a-f0-9]{64}', value) for value in pins.values())):
        return gate('pins')
    if read(lambda: _enabled_form_binding(form, tab, 'L7')) is not True:
        return gate('enabled')
    table = grid.locator('table')
    if not capture.bind_l7_structure(form, grid, table, tab, panel, phase='start', check_cancel=check_cancel):
        return gate('structure_start')
    first = read(lambda: table.evaluate(TABLE.replace('GROUP', '()=>""')))
    environment = read(lambda: page.evaluate('''() => ({locale:navigator.language,
        timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})'''))
    if environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}:
        return gate('environment')
    builds = {}
    for url in urls:
        # Preserve MAIN's 5MiB reader. Only this optional capability strengthens
        # provider predicates; generic/v1 readers remain byte-for-byte separate.
        script = _PPN_MAIN_BUILD_HASH if url == main_url else _STRUCTURAL_BUILD_HASH
        script = script.replace('s=>s.src===url', 's=>s.isConnected&&s.src===url').replace(
            'e=>e.name===url)', "e=>e.name===url&&e.initiatorType==='script')")
        digest = read(lambda: page.evaluate(script, url))
        if type(digest) is not str or not re.fullmatch(r'[a-f0-9]{64}', digest) or digest != pins[url]:
            return gate('builds')
        builds[url] = digest
    last = read(lambda: table.evaluate(TABLE.replace('GROUP', '()=>""')))
    expected = legacy['tables'][0]
    if (not isinstance(first, dict) or not isinstance(last, dict)
            or any(sample.get(key) != expected[key] for sample in (first, last)
                   for key in ('headers', 'footer_spans'))):
        return gate('table')
    if page.url != legacy['route']:
        return gate('route')
    if read(lambda: _enabled_form_binding(form, tab, 'L7')) is not True:
        return gate('enabled_end')
    if not capture.bind_l7_structure(form, grid, table, tab, panel, phase='end', check_cancel=check_cancel):
        return gate('structure_end')
    if capture.observe_l7_lifetime(check_cancel=check_cancel) is None:
        return gate('lifetime')
    return {'kind': 'corporate-l7-stable-negative-v1', 'builds': builds,
            'route': legacy['route'], **environment, 'visibility_binding': 'current-induk-enabled-v1',
            'tables': [{**expected, 'owner_chain': list(L7_OWNER_CHAIN)}]}


def _observe_l2(page, form, tab, capture, digest, check_cancel):
    """Only exact offline owners/providers; references stay passively produced."""
    from coretax_browser import _check_cancel, CORPORATE_STRUCTURE_JS
    from coretax_corporate_projection_l2 import (L2_COMPONENTS, L2_GROUPS,
        L2_SHAREHOLDER_HEADERS, L2_SHAREHOLDER_SPANS, L2_AFFILIATE_HEADERS,
        L2_AFFILIATE_SPANS)
    from coretax_json import CORPORATE_REFERENCE_REQUESTS
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH
    _check_cancel(check_cancel)
    # Legacy synthetic/held shapes keep v1 quarantine without extra source reads.
    if not callable(getattr(capture, 'observe_component_lifetime', None)) or form.locator('table').count() != 2:
        _check_cancel(check_cancel)
        return None
    if (any(form.locator('input[formcontrolname="' + name + '"]').count() != 1
            for name in ('TaxPeriodYear', 'CollectorTin'))
            or form.locator('ui-grid-offline-body .loading-container').count()):
        _check_cancel(check_cancel)
        return None
    _check_cancel(check_cancel)
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if (set(pins) != set(urls)
            or any(type(value) is not str or not re.fullmatch(r'[0-9a-f]{64}', value)
                   for value in pins.values())
            or digest != pins[cit_url]
            or capture.observe_component_lifetime(check_cancel=check_cancel) is None):
        return None
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.isConnected && s.src === url) ||
        performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
        list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        return None
    main_digest = page.evaluate(_PPN_MAIN_BUILD_HASH, main_url)
    _check_cancel(check_cancel)
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    if main_digest != pins[main_url] or vendor_digest != pins[vendor_url]:
        return None
    tables = []
    for index, (headers, spans) in enumerate(((L2_SHAREHOLDER_HEADERS, L2_SHAREHOLDER_SPANS),
                                             (L2_AFFILIATE_HEADERS, L2_AFFILIATE_SPANS))):
        grid = form.locator(L2_COMPONENTS[index])
        if (grid.count() != 1 or not grid.is_visible() or grid.locator('ui-grid-offline').count() != 1
                or grid.locator('p-table').count() != 1 or grid.locator('table').count() != 1):
            return None
        table = grid.locator('table')
        chain = table.evaluate('''(table, selector) => {
            const form=table.closest('rshshr-citr-l2-form'), grid=table.closest(selector);
            const p=table.closest('p-table'), ui=table.closest('ui-grid-offline');
            if(!form || !grid || !p || !ui || p.closest('ui-grid-offline')!==ui ||
               ui.closest(selector)!==grid || grid.closest('rshshr-citr-l2-form')!==form ||
               p.closest(selector)!==grid)return false;
            for(let n=table.parentElement;n&&n!==form;n=n.parentElement)
                if(n.localName.endsWith('-form'))return false;
            return true;
        }''', L2_COMPONENTS[index])
        _check_cancel(check_cancel)
        structure = table.evaluate(CORPORATE_STRUCTURE_JS, 'L2')
        metadata = table.evaluate(TABLE.replace('GROUP', '()=>""'))
        _check_cancel(check_cancel)
        if (chain is not True or structure != {'form': 'L2', 'component': L2_COMPONENTS[index],
                'groups': [L2_GROUPS[index]]} or metadata['headers'] != headers or metadata['footer_spans'] != spans):
            return None
        tables.append({'component': L2_COMPONENTS[index], 'source_structure': structure,
            'headers': metadata['headers'], 'footer_spans': metadata['footer_spans']})
    references = []
    l2_urls = [url for url, kinds in CORPORATE_REFERENCE_REQUESTS.items()
               if kinds and not set(kinds) - {'COUNTRY_CODE', 'RELATED_PERSON_TYPE'}]
    observations = _reacquire_reference_observations(page, capture, l2_urls, check_cancel)
    for url, kinds in CORPORATE_REFERENCE_REQUESTS.items():
        if not kinds or set(kinds) - {'COUNTRY_CODE', 'RELATED_PERSON_TYPE'}:
            continue
        sequences = [item['sequence'] for item in observations if item['url'] == url
                     and item['method'] == 'GET' and item.get('request_json') is None
                     and item.get('status') in (None, 200)]
        if sequences:
            references.append({'endpoint': url, 'method': 'GET', 'sequences': sequences})
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if (environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}
            or capture.observe_component_lifetime(check_cancel=check_cancel) is None
            or not _enabled_form_binding(form, tab, 'L2')):
        return None
    _check_cancel(check_cancel)
    return {'kind': 'corporate-l2-owner-v2', 'builds': {cit_url: digest,
        main_url: main_digest, vendor_url: vendor_digest}, 'route': page.url,
        **environment, 'tables': tables, 'references': references}


def _observe_l11b_hydrated(page, form, tab, capture, digest, main_digest, check_cancel):
    """Optional eager-child submitted profile; structure only, no business reads."""
    from coretax_browser import _check_cancel, CORPORATE_STRUCTURE_JS
    from coretax_corporate_projection_l11b import l11b_tables, L11B_DER_KIND, l11b_controls_reviewed
    from coretax_masa_observer import TABLE, _REFERENCE_ORDER_BUILD_HASH
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if (set(pins) != set(urls)
            or any(type(value) is not str or not re.fullmatch(r'[0-9a-f]{64}', value) for value in pins.values())
            or digest != pins[cit_url] or main_digest != pins[main_url]):
        return None
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.src === url) ||
        performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
        list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        return None
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    if type(vendor_digest) is not str or vendor_digest != pins[vendor_url]:
        return None
    # All required grid sets, not merely whichever conditional grid was last
    # sampled. Both passes also retain original form identity and enabled owner.
    samples = []
    identity = form.element_handle()
    if identity is None:
        return None
    try:
        for _ in range(2):
            _check_cancel(check_cancel)
            if (identity.evaluate('(e) => e.isConnected') is not True
                    or not _enabled_form_binding(form, tab, 'L11-B')):
                return None
            present = [form.locator(f'rsh-citr-l11b-form-grid{index}').count() for index in (1, 2, 3)]
            if present not in ([1, 1, 1], [0, 0, 1]):
                return None
            expected = l11b_tables(present == [1, 1, 1])
            if form.locator('table').count() != len(expected):
                return None
            inspected = []
            for metadata in expected:
                selector = metadata['component']
                grid = form.locator(selector)
                if (not grid.is_visible() or grid.locator('table').count() != 1
                        or grid.locator('ui-grid-offline').count() != 1 or grid.locator('p-table').count() != 1):
                    return None
                table = grid.locator('table')
                owned = table.evaluate('''(table, selector) => {
                    const form=table.closest('rshshr-citr-l11b-form'), grid=table.closest(selector);
                    const ui=table.closest('ui-grid-offline'), owner=table.closest('p-table');
                    return !!form && !!grid && !!ui && !!owner &&
                        grid.closest('rshshr-citr-l11b-form')===form && ui.closest(selector)===grid &&
                        owner.closest('ui-grid-offline')===ui && owner.closest(selector)===grid &&
                        table.closest('rshshr-citr-l11b-form')===form;
                }''', selector)
                _check_cancel(check_cancel)
                if owned is not True:
                    return None
                structure = table.evaluate(CORPORATE_STRUCTURE_JS, 'L11-B')
                data = table.evaluate(TABLE.replace('GROUP', '()=>""'))
                _check_cancel(check_cancel)
                actual = {'component': selector, 'source_structure': structure,
                          'headers': data['headers'], 'footer_spans': data['footer_spans']}
                if actual != metadata:
                    return None
                inspected.append(actual)
            samples.append(inspected)
        if (samples[0] != samples[1] or identity.evaluate('(e) => e.isConnected') is not True
                or capture.observe_component_lifetime(check_cancel=check_cancel) is None):
            return None
        _check_cancel(check_cancel)
        builds = {cit_url: digest, main_url: main_digest, vendor_url: vendor_digest}
        kind = L11B_DER_KIND if l11b_controls_reviewed(builds) else 'corporate-l11b-hydrated-v2'
        return {'kind': kind, 'builds': builds,
            'route': page.url, 'part_ii': len(samples[0]) == 3, 'tables': samples[0]}
    finally:
        identity.dispose()


def _observe_l1d(page, form, capture, digest, check_cancel):
    return _observe_l1_financial(page, form, capture, digest, check_cancel, name='L1-D')


_L1A_BODY_SHAPE = '''(table, [count, width]) => {
    const visible=e=>e.getClientRects().length &&
        !['hidden','collapse'].includes(getComputedStyle(e).visibility);
    if(!table.isConnected || !visible(table) || table.tBodies.length!==1)return false;
    const rows=[...table.tBodies[0].rows];
    return rows.length===count && rows.every(row=>visible(row) && row.cells.length===width &&
        [...row.cells].every(cell=>cell.closest('table')===table &&
            cell.colSpan===1 && cell.rowSpan===1 && visible(cell)));
}'''


def _observe_l1_financial(page, form, capture, digest, check_cancel, *, name):
    """Inspect only owned structure, loaded providers and fresh lifetime."""
    from coretax_browser import _check_cancel, CORPORATE_STRUCTURE_JS
    from coretax_corporate_projection_l1d import L1D_OMISSION_LAYOUT
    from coretax_corporate_projection_l1a import L1A_COUNTS, L1A_WIDTHS, L1A_KIND
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if digest != pins.get(cit_url):
        return None
    if capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return None
    _check_cancel(check_cancel)
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.src === url) ||
        performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
        list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        return None
    main_digest = page.evaluate(_PPN_MAIN_BUILD_HASH, main_url)
    _check_cancel(check_cancel)
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    if (main_digest != pins.get(main_url)
            or vendor_digest != pins.get(vendor_url)
            or form.locator('table').count() != 3):
        return None
    tables, body_layout = [], None
    l1a = name == 'L1-A'
    form_selector = FORMS[name][0]
    for index in range(3):
        _check_cancel(check_cancel)
        selector = f'rsh-citr-l1{"a" if l1a else "d"}-grid{index + 1}'
        grid = form.locator(selector)
        if (grid.count() != 1 or not grid.is_visible()
                or grid.locator('p-table').count() != 1 or grid.locator('table').count() != 1
                or grid.locator('rshshr-citr-financial-statement-grid').count() != (1 if index == 0 else 0)):
            return None
        table = grid.locator('table')
        _check_cancel(check_cancel)
        chain = table.evaluate('''(table, {selector, financial, formSelector}) => {
            const form=table.closest(formSelector), grid=table.closest(selector);
            const owner=table.closest('p-table'), wrapper=table.closest('rshshr-citr-financial-statement-grid');
            if(!form || !grid || grid.closest(formSelector)!==form ||
               !owner || !grid.contains(owner) || owner.closest(selector)!==grid ||
               owner.closest(formSelector)!==form)return false;
            if(!financial)return wrapper===null;
            return !!wrapper && wrapper.contains(owner) && owner.closest('rshshr-citr-financial-statement-grid')===wrapper &&
                wrapper.closest(selector)===grid && wrapper.closest(formSelector)===form;
        }''', {'selector': selector, 'financial': index == 0, 'formSelector': form_selector})
        _check_cancel(check_cancel)
        if chain is not True:
            return None
        structure = table.evaluate(CORPORATE_STRUCTURE_JS, name)
        if structure != {'form': name, 'component': selector,
                         'groups': ['A. LAPORAN LABA RUGI' if index == 0 else BALANCE_SHEET_SECTION]}:
            return None
        metadata = table.evaluate(TABLE.replace('GROUP', '()=>""'))
        _check_cancel(check_cancel)
        if l1a:
            if table.evaluate(_L1A_BODY_SHAPE, [L1A_COUNTS[index], L1A_WIDTHS[index]]) is not True:
                return None
            _check_cancel(check_cancel)
            tables.append({**structure, 'headers': metadata['headers'], 'footer_spans': metadata['footer_spans'],
                           'body_rows': L1A_COUNTS[index]})
        else:
            tables.append({'component': selector, 'source_structure': structure,
                           'headers': metadata['headers'], 'footer_spans': metadata['footer_spans']})
        if index == 0 and not l1a:
            # Structural proof only: never read body text or control values.
            if table.evaluate(_L1D_OMISSION_SHAPE) is True:
                body_layout = L1D_OMISSION_LAYOUT
            _check_cancel(check_cancel)
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return None
    if body_layout is not None:
        stable = form.locator('rsh-citr-l1d-grid1 table').evaluate(_L1D_OMISSION_SHAPE)
        _check_cancel(check_cancel)
        if stable is not True:
            return None
    return {'kind': L1A_KIND if l1a else 'corporate-l1d-v1', 'builds': {
        cit_url: digest, main_url: main_digest, vendor_url: vendor_digest},
        'route': page.url, **environment, 'tables': tables,
        **({'body_layout': body_layout} if body_layout is not None else {})}


def _observe_l8(page, form, capture, digest, check_cancel):
    """Bind the single L8 structure without reading amounts or business controls."""
    from coretax_browser import _check_cancel
    from coretax_corporate_projection_l8 import L8_HEADERS, _L8_GROUP
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if digest != pins.get(cit_url):
        capture.l8_refuse('l8_digest')
        return None
    if capture.observe_l8_lifetime(check_cancel=check_cancel) is None:
        return None
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.src === url) ||
        performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
        list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        capture.l8_refuse('l8_providers')
        return None
    main_digest = page.evaluate(_PPN_MAIN_BUILD_HASH, main_url)
    _check_cancel(check_cancel)
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    grid = form.locator('rsh-citr-l8-form-grid1')
    if (main_digest != pins.get(main_url)
            or vendor_digest != pins.get(vendor_url)
            or form.locator('table').count() != 1 or grid.count() != 1 or not grid.is_visible()
            or grid.locator('p-table').count() != 1 or grid.locator('table').count() != 1):
        capture.l8_refuse('l8_structure')
        return None
    table = grid.locator('table')
    structure = table.evaluate('''table => {
        const form=table.closest('rshshr-citr-l8-form'), grid=table.closest('rsh-citr-l8-form-grid1');
        const panel=table.closest('.p-tabview-panel'), owner=table.closest('p-table');
        if(!form||!grid||!panel||!owner||form.closest('.p-tabview-panel')!==panel||
           grid.closest('rshshr-citr-l8-form')!==form||!grid.contains(owner)||
           owner.closest('rsh-citr-l8-form-grid1')!==grid)return null;
        const groups=[];
        for(let node=table.parentElement;node&&node!==form;node=node.parentElement){
            if(node.localName.startsWith('rsh')&&node!==grid)return null;
            if(!['p-panel','p-accordiontab'].includes(node.localName))continue;
            const selector=node.localName==='p-panel'?'.p-panel-title':'.p-accordion-header-text';
            let headings=[...node.querySelectorAll(selector)].filter(e=>e.closest(node.localName)===node);
            if(!headings.length&&node.localName==='p-accordiontab')
                headings=[...node.querySelectorAll('.p-accordion-header a')].filter(e=>e.closest('p-accordiontab')===node);
            if(headings.length!==1)return null;
            groups.unshift((headings[0].textContent||'').replace(/\\s+/g,' ').trim());
        }
        return {form:'L8',component:'rsh-citr-l8-form-grid1',groups};
    }''')
    _check_cancel(check_cancel)
    if structure != {'form': 'L8', 'component': 'rsh-citr-l8-form-grid1', 'groups': [_L8_GROUP]}:
        capture.l8_refuse('l8_grid_structure')
        return None
    metadata = table.evaluate(TABLE.replace('GROUP', '()=>""'))
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if (metadata['headers'] != L8_HEADERS or metadata['footer_spans'] != [[1, 1, 1]]
            or capture.observe_l8_lifetime(check_cancel=check_cancel) is None):
        if capture.l8_refusal_reason() is None:
            capture.l8_refuse('l8_metadata')
        return None
    return {'kind': 'corporate-l8-v1', 'builds': {
        cit_url: digest, main_url: main_digest, vendor_url: vendor_digest},
        'route': page.url, **environment, 'tables': [{'component': 'rsh-citr-l8-form-grid1',
            'headers': metadata['headers'], 'footer_spans': metadata['footer_spans'],
            'source_structure': structure}]}


def _l3_extra_table_layout(form):
    # Count only already-rendered structure inside the verified selected form.
    # Categorization is diagnostic; none of these outcomes grants native JSON.
    return form.evaluate("""form => {
      const tables=[...form.querySelectorAll('table')];
      const a=[...form.querySelectorAll('rsh-citr-l3-grid1 ui-grid-offline p-table table')];
      const b=[...form.querySelectorAll('rshshr-citr-l3-grid2 ui-grid p-table table')];
      if(a.length!==1 || b.length!==1 || a[0]===b[0] ||
          a[0].closest('rshshr-citr-l3-form')!==form ||
          b[0].closest('rshshr-citr-l3-form')!==form)
        return 'reviewed_pair_unproved';
      const extra=tables.filter(t=>t!==a[0] && t!==b[0]);
      if(!extra.length) return 'reviewed_pair_unproved';
      return extra.every(t=>!t.getClientRects().length ||
          ['hidden','collapse'].includes(getComputedStyle(t).visibility))
          ? 'reviewed_pair_hidden_extra' : 'reviewed_pair_visible_extra';
    }""", timeout=1000)


def _l3_visible_extra_owner(form):
    # Diagnostic-only: never admit a third table into the native projection.
    return form.evaluate("""form => {
      const a=[...form.querySelectorAll('rsh-citr-l3-grid1 ui-grid-offline p-table table')];
      const b=[...form.querySelectorAll('rshshr-citr-l3-grid2 ui-grid p-table table')];
      if(a.length!==1 || b.length!==1 || a[0]===b[0])
        return 'reviewed_pair_unproved';
      const extra=[...form.querySelectorAll('table')].filter(t=>t!==a[0] &&
        t!==b[0] && !!t.getClientRects().length &&
        !['hidden','collapse'].includes(getComputedStyle(t).visibility));
      if(!extra.length) return 'no_visible_extra';
      const owners=new Set(extra.map(t=>{
        const outer=t.parentElement?.closest('table');
        if(outer===a[0] || outer===b[0]) return 'nested_in_reviewed_table';
        if(t.closest('rsh-citr-l3-grid1,rshshr-citr-l3-grid2'))
          return 'reviewed_grid_extra';
        return 'other_form_owner';
      }));
      return owners.size===1 ? [...owners][0] : 'mixed_owners';
    }""", timeout=1000)


def _l3_standalone_layout(form):
    """Prove the pinned header-only overseas controls, never their values."""
    from coretax_corporate_projection_l3 import _L3_LAYOUT_CAPTIONS
    return form.evaluate(r'''(form, caption_sets) => {
      const a=[...form.querySelectorAll('rsh-citr-l3-grid1')];
      const b=[...form.querySelectorAll('rshshr-citr-l3-grid2')];
      const tables=[...form.querySelectorAll('table')];
      if(a.length!==1 || b.length!==1 || tables.length!==3) return false;
      const first=a[0].querySelector('table'), last=b[0].querySelector('table');
      if(tables[0]!==first || tables[2]!==last) return false;
      const table=tables[1], owner=table.closest('p-table');
      const group=a[0].closest('p-panel'), parent=a[0].closest('form');
      if(!owner || !group || !parent || parent.parentElement!==form ||
         b[0].closest('form')!==parent || table.closest('form')!==parent ||
         table.closest('rshshr-citr-l3-form')!==form ||
         table.closest('p-panel')!==group || owner.parentElement!==a[0].parentElement ||
         owner.getAttribute('responsivelayout')!=='scroll' ||
         table.closest('ui-grid,ui-grid-offline,p-dialog') ||
         table.parentElement.closest('table') || !table.getClientRects().length)
        return false;
      const wrapper=table.closest('.p-datatable');
      if(!wrapper || wrapper.closest('p-table')!==owner ||
         !['scaled-datatable','p-datatable-sm','p-datatable-gridlines',
           'p-datatable-striped','p-datatable-responsiveness'].every(c=>wrapper.classList.contains(c)) ||
         owner.querySelectorAll('table').length!==1 || table.querySelectorAll('tbody tr,tfoot tr').length)
        return false;
      const rows=[...table.querySelectorAll(':scope > thead > tr')];
      const names=['RefundDeductionCreditOverseas','TotalIncomeTaxPaidOverseas'];
      if(rows.length!==2 || table.querySelectorAll('thead').length!==1 ||
         table.querySelectorAll('p-inputnumber').length!==2 ||
         table.querySelectorAll('input').length!==2) return false;
      const texts=rows.map(row=>{
        const cells=[...row.children];
        return cells.length===2 && cells[0].localName==='th'
          ? (cells[0].textContent||'').replace(/\\s+/g,' ').trim() : null;
      });
      const captions=caption_sets.find(set=>set.length===texts.length &&
        set.every((text,index)=>text===texts[index]));
      if(!captions) return false;
      return rows.every((row,i)=>{
        const cells=[...row.children];
        if(cells.length!==2 || cells.some(c=>c.localName!=='th') ||
           cells[0].colSpan!==10 || cells[1].colSpan!==1 ||
           cells.some(c=>c.rowSpan!==1) || cells[0].getAttribute('width')!=='1099' ||
           cells[1].getAttribute('width')!=='116' || cells[0].children.length ||
           (cells[0].textContent||'').replace(/\\s+/g,' ').trim()!==captions[i]) return false;
        const controls=cells[1].querySelectorAll(':scope > p-inputnumber');
        if(controls.length!==1 || cells[1].children.length!==1 ||
           controls[0].getAttribute('formcontrolname')!==names[i]) return false;
        const inputs=controls[0].querySelectorAll('input');
        return inputs.length===1 && inputs[0].getAttribute('id')===names[i];
      });
    }''', [list(pair) for pair in _L3_LAYOUT_CAPTIONS], timeout=1000) is True


# One shared cache-busting GET mechanism. Native capture retains its existing
# observer-owned body custody; the comparison pilot uses a guarded, bounded
# streaming read because it holds the response directly rather than in a manifest.
_REFERENCE_REACQUIRE_JS = r"""async (urls, timeoutMs, maximum, allowed) => {
    if (!allowed() || urls.some(u => new URL(u).origin !== location.origin)) return null;
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), timeoutMs);
    try {
        return await Promise.all(urls.map(async u => {
            try {
                const r = await fetch(u, {cache:'reload', credentials:'include',
                    ...(maximum === null ? {} : {method:'GET', redirect:'error'}),
                    signal:controller.signal});
                if (maximum === null) {
                    if (r.ok) await r.text();
                    return null; // Native observer owns the packet.
                }
                const mime = (r.headers.get('content-type') || '').split(';')[0].trim().toLowerCase();
                if (r.status !== 200 || r.url !== u || r.redirected || !r.body ||
                    !(mime === 'application/json' || mime.endsWith('+json'))) return null;
                const reader = r.body.getReader();
                const decoder = new TextDecoder('utf-8', {fatal:true, ignoreBOM:true});
                let bytes = 0;
                const parts = [];
                while (true) {
                    const {done,value} = await reader.read();
                    if (done) break;
                    bytes += value.byteLength;
                    if (bytes > maximum) { controller.abort(); return null; }
                    parts.push(decoder.decode(value, {stream:true}));
                }
                parts.push(decoder.decode());
                if (controller.signal.aborted || !allowed()) return null;
                return parts.join('');
            } catch { return null; }
        }));
    } finally { clearTimeout(timer); }
}"""


def _fetch_reference_catalogs(page, urls, check_cancel, *, document=None, guard=None, scope=None, maximum=None):
    """Use the reviewed reload GET; return a body only in bound comparison mode."""
    from coretax_browser import _check_cancel

    _check_cancel(check_cancel)
    if document is None:
        page.evaluate('([urls, timeout]) => (' + _REFERENCE_REACQUIRE_JS +
                      ')(urls, timeout, null, () => true)', [urls, _REFERENCE_REACQUIRE_TIMEOUT_MS])
        _check_cancel(check_cancel)
        return None
    from coretax_json import CORPORATE_L3_REFERENCE_URLS
    if (urls != [CORPORATE_L3_REFERENCE_URLS['TAX_TYPE_BY_OTHER_PARTIES']]
            or type(maximum) is not int or not 0 < maximum <= 4 * 1024 * 1024
            or not isinstance(guard, str) or not isinstance(scope, dict)):
        return None
    started = time.monotonic()
    replies = document.evaluate(
        'async (doc, spec) => {const same = ' + guard + '; const allowed = () => same(doc, spec.scope) && '
        'navigator.language === "id-ID" && Intl.DateTimeFormat().resolvedOptions().timeZone === "Asia/Jakarta";'
        'return await (' + _REFERENCE_REACQUIRE_JS + ')(spec.urls, spec.timeout, spec.maximum, allowed);}',
        {'scope': scope, 'urls': urls, 'timeout': _REFERENCE_REACQUIRE_TIMEOUT_MS, 'maximum': maximum})
    _check_cancel(check_cancel)
    if (time.monotonic() - started > _REFERENCE_REACQUIRE_TIMEOUT_MS / 1000
            or not isinstance(replies, list) or len(replies) != 1
            or not isinstance(replies[0], str) or len(replies[0].encode('utf-8')) > maximum):
        return None
    return replies[0]


def _reacquire_reference_observations(page, capture, urls, check_cancel):
    """Reacquire allowlisted reference catalogs the SPA served from cache.

    A later return in the same job observes no fresh reference GETs (the SPA
    caches the catalogs). Reacquire only the missing allowlisted ones with a
    bounded, cache-busting, same-origin GET on the DETAIL page. An
    AbortController cancels the outstanding fetches on timeout so a late
    response is never captured, and the body is read before the timer clears
    so the completion (not just the header response) is bounded. Only
    successful captured responses count, so a failure, timeout or cancellation
    leaves the catalog absent and the caller refuses. Cancellation is
    preserved; the provider/locale/route/lifetime proof is unchanged. The
    deadline is the module-owned _REFERENCE_REACQUIRE_TIMEOUT_MS.
    """
    def _observed(items, url):
        return any(item['url'] == url and item['method'] == 'GET'
                   and item.get('request_json') is None and item.get('status') in (None, 200)
                   for item in items)
    observations = capture.request_observations()
    # Failed L10-A dispatches remain attempt-owned: later forms must not retry them.
    l10a_attempts = getattr(capture, 'l10a_catalog_attempts', lambda: ())()
    missing = [url for url in dict.fromkeys(urls)
               if url not in l10a_attempts and not _observed(observations, url)]
    if not missing:
        return observations
    _fetch_reference_catalogs(page, missing, check_cancel)
    return capture.request_observations()


def _l3b_probe_shaped(q):
    return (type(q.get('Rows')) is int and q['Rows'] in (100, 50) and q.get('First') == 0)


def _l3b_collect_probe_receipts(receipts):
    """Split exact owned probe receipts into rejected queries and the adopted query.

    Only receipt-backed outcomes count: adopted is True for the adopted probe,
    False for a recorded failed attempt. Shape alone never establishes rejection.
    """
    rejected, adopted_query = [], None
    if isinstance(receipts, list):
        for receipt in receipts:
            if not isinstance(receipt, dict):
                continue
            query = receipt.get('query')
            if not isinstance(query, dict) or not _l3b_probe_shaped(query):
                continue
            if receipt.get('adopted') is True:
                adopted_query = query
            elif receipt.get('adopted') is False:
                rejected.append(query)
    return rejected, adopted_query


def _l3b_initialization_proof(requests, sequences, adopted=None, receipts=None):
    """Separate adopted pages, rejected probes and legacy initialization.

    Rejection is never inferred from request shape: only exact owned probe
    receipts recorded by the capture (dispatched attempt with a failed
    outcome) become rejected probes, and adoption comes from the recorded
    adopted receipt. Without receipts a probe-shaped read stays legacy
    initialization evidence and the projection fails closed on its invalid
    packet, so a failed probe can never be misread as a canonical plan, an
    explicit dependency, or a validation bypass."""
    seed = next((q for q in requests if q.get('Rows') == 10 and q.get('First') == 0), None)
    non10 = [q for q in requests if q.get('Rows') != 10]
    if seed is None:
        return {'pagination_initialization': non10}

    def seq(q):
        return sequences[json.dumps(q, sort_keys=True)]

    rejected, adopted_query = _l3b_collect_probe_receipts(receipts)
    if adopted_query is None and isinstance(adopted, dict):
        adopted_query = adopted
    observed_keys = {json.dumps(q, sort_keys=True) for q in requests}
    seed_sequence = seq(seed)
    rejected = [q for q in rejected
                if json.dumps(q, sort_keys=True) in observed_keys
                and json.dumps(q, sort_keys=True) in sequences
                and seq(q) > seed_sequence]
    adopted_key = json.dumps(adopted_query, sort_keys=True) if isinstance(adopted_query, dict) else None
    if adopted_key is not None and any(json.dumps(q, sort_keys=True) == adopted_key for q in non10):
        size = adopted_query['Rows']
        pages = sorted((q for q in non10 if q.get('Rows') == size), key=lambda q: q.get('First'))
        page_keys = {json.dumps(q, sort_keys=True) for q in pages}
        rejected_keys = {json.dumps(q, sort_keys=True) for q in rejected}
        seed_key = json.dumps(seed, sort_keys=True)
        others = [q for q in requests
                  if json.dumps(q, sort_keys=True) not in rejected_keys
                  and json.dumps(q, sort_keys=True) not in page_keys
                  and json.dumps(q, sort_keys=True) != seed_key]
        # Only packets observed before the seed are legacy initialization
        # dependencies; any later unreceipted packet stays fail-closed
        # through the legacy shape below.
        legacy = [q for q in others if seq(q) < seed_sequence]
        if (all(type(q.get('First')) is int and q['First'] == index * size
                for index, q in enumerate(pages))
                and all(seq(q) > seed_sequence for q in pages)
                and len(legacy) == len(others)):
            return {'pagination_initialization': [seed, *legacy], 'rejected_probes': rejected}
        # An adopted plan contradicted by the observed inventory stays
        # fail-closed: the legacy shape below is refused by the partition.
        return {'pagination_initialization': non10, 'rejected_probes': []}
    rejected_keys = {json.dumps(q, sort_keys=True) for q in rejected}
    return {'pagination_initialization': [q for q in non10
                                          if json.dumps(q, sort_keys=True) not in rejected_keys],
            'rejected_probes': rejected}


def _observe_l3(page, form, capture, digest, record, max_pages, check_cancel, *, reason_out=None):
    """Inspect source providers/structure and turn only the owned B paginator."""
    from coretax_browser import _check_cancel, CORPORATE_STRUCTURE_JS
    from coretax_json import CORPORATE_L3_REFERENCE_URLS, CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    def refuse(reason):
        # Fixed local reasons only; never record observed request/DOM values.
        if reason_out is not None:
            reason_out['reason'] = reason
        return None

    if digest != pins.get(cit_url):
        return refuse('cit_digest')
    if capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return refuse('lifetime_start')
    _check_cancel(check_cancel)
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.src === url) ||
        performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
        list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        return refuse('script_providers')
    main_digest = page.evaluate(_PPN_MAIN_BUILD_HASH, main_url)
    _check_cancel(check_cancel)
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    if main_digest != pins.get(main_url):
        return refuse('main_digest')
    if vendor_digest != pins.get(vendor_url):
        return refuse('vendor_digest')
    count = form.locator('table').count()
    standalone = count == 3 and _l3_standalone_layout(form)
    _check_cancel(check_cancel)
    if count != 2 and not standalone:
        if reason_out is not None:
            reason_out['table_shape'] = (
                'zero' if count == 0 else 'one' if count == 1 else 'more_than_two')
            if count > 2:
                _check_cancel(check_cancel)
                reason_out['extra_layout'] = _l3_extra_table_layout(form)
                _check_cancel(check_cancel)
                if reason_out['extra_layout'] == 'reviewed_pair_visible_extra':
                    reason_out['extra_owner'] = _l3_visible_extra_owner(form)
                    _check_cancel(check_cancel)
        return refuse('table_count')
    tables = []
    for phase in range(2):
        if (form.count() != 1 or not form.is_visible() or form.locator('table').count() != count
                or standalone and not _l3_standalone_layout(form)):
            return refuse('form_shape')
        _check_cancel(check_cancel)
        observed_tables = []
        for index, selector in enumerate(('rsh-citr-l3-grid1', 'rshshr-citr-l3-grid2')):
            _check_cancel(check_cancel)
            grid, ui = form.locator(selector), 'ui-grid-offline' if index == 0 else 'ui-grid'
            other = 'ui-grid' if index == 0 else 'ui-grid-offline'
            if (grid.count() != 1 or not grid.is_visible() or grid.locator(ui).count() != 1
                    or grid.locator(other).count() or grid.locator('p-table').count() != 1
                    or grid.locator('table').count() != 1):
                return refuse('grid_shape')
            table = grid.locator('table')
            chain = table.evaluate('''(table, {selector, ui}) => {
                const form=table.closest('rshshr-citr-l3-form'), grid=table.closest(selector);
                const owner=table.closest('p-table'), wrapper=table.closest(ui);
                return !!form && !!grid && grid.closest('rshshr-citr-l3-form')===form &&
                    !!owner && !!wrapper && grid.contains(wrapper) && wrapper.contains(owner) &&
                    owner.closest(ui)===wrapper && owner.closest(selector)===grid &&
                    wrapper.closest(selector)===grid && wrapper.closest('rshshr-citr-l3-form')===form;
            }''', {'selector': selector, 'ui': ui})
            _check_cancel(check_cancel)
            if chain is not True:
                return refuse('grid_ownership')
            structure = table.evaluate(CORPORATE_STRUCTURE_JS, 'L3')
            if structure != {'form': 'L3', 'component': selector, 'groups': [
                    'A. PENGHASILAN DARI LUAR NEGERI' if index == 0 else 'B. PPh YANG DIPOTONG/DIPUNGUT PIHAK LAIN']}:
                return refuse('table_structure')
            metadata = table.evaluate(TABLE.replace('GROUP', '()=>""'))
            _check_cancel(check_cancel)
            observed_tables.append({'component': selector, 'source_structure': structure,
                           'headers': metadata['headers'], 'footer_spans': metadata['footer_spans']})
            if phase == 0 and index == 1:
                if getattr(capture, 'l3b_api_first', False):
                    # Reuse existing catalogue custody, native registry and
                    # final projection; no native output is admitted here.
                    _reacquire_reference_observations(
                        page, capture, list(CORPORATE_L3_REFERENCE_URLS.values()), check_cancel)
                    if not capture.acquire_l3b_pages(table, record, max_pages, check_cancel):
                        return refuse('api_first_unverified')
                elif not _turn_grid(page, grid.locator('p-table'), max_pages, check_cancel,
                                    reverse_from_last=True):
                    return refuse('paginator')
        if phase == 0:
            tables = observed_tables
        elif observed_tables != tables:
            return refuse('stable_table_metadata')
    requests, seen, footer = [], set(), False
    sequences = {}
    observations = capture.request_observations()
    for item in observations:
        if item['method'] != 'POST' or item['url'] not in (CORPORATE_L3_GRID_URL, CORPORATE_L3_FOOTER_URL):
            continue
        request = item.get('request_json')
        if not isinstance(request, dict) or 'ReturnSheetRecordId' not in request:
            return refuse('request_shape')
        if request['ReturnSheetRecordId'] != record['record_id']:
            raise JsonSafetyError('Observed L3 request contradicts selected return')
        if item['url'] == CORPORATE_L3_FOOTER_URL:
            if request != {'ReturnSheetRecordId': record['record_id']}:
                return refuse('footer_request')
            footer = True
            continue
        if type(request.get('First')) is not int or request['First'] < 0:
            return refuse('grid_offset')
        key = json.dumps(request, sort_keys=True)
        if key not in seen:
            requests.append(request)
            sequences[key] = item['sequence']
            seen.add(key)
    if not requests or not footer:
        return refuse('grid_or_footer_missing')
    references = []
    observations = _reacquire_reference_observations(
        page, capture, list(CORPORATE_L3_REFERENCE_URLS.values()), check_cancel)
    for url in CORPORATE_L3_REFERENCE_URLS.values():
        reference_sequences = [item['sequence'] for item in observations
            if item['url'] == url and item['method'] == 'GET' and item.get('request_json') is None
            and item.get('status') in (None, 200)]
        if not reference_sequences:
            return refuse('reference_request')
        references.append({'endpoint': url, 'method': 'GET', 'sequences': reference_sequences})
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return refuse('lifetime_end')
    return {'responses': [{'name': 'L3/domestic', 'endpoint': CORPORATE_L3_GRID_URL,
                          'requests': sorted(requests, key=lambda request: request['First'])}],
        'dependencies': [{'endpoint': CORPORATE_L3_FOOTER_URL,
                          'request_json': {'ReturnSheetRecordId': record['record_id']}}],
        'projection': {'kind': 'corporate-l3-v1', 'builds': {cit_url: digest,
            main_url: main_digest, vendor_url: vendor_digest}, 'route': page.url,
              **environment, 'tables': tables, 'references': references,
              **(_l3b_initialization_proof(requests, sequences,
                  getattr(capture, '_l3b_adopted_probe', None),
                  getattr(capture, '_l3b_probe_receipts', None))
                 if getattr(capture, 'l3b_api_first', False)
                 and any(q.get('Rows') != 10 for q in requests) else {}),
              **({'standalone_layout': 'overseas-controls-v1'} if standalone else {})}}


def corporate_reference_bindings(capture, kinds, *, check_cancel=None):
    """Collect only original admitted singleton metadata and capture-owned pins."""
    from coretax_browser import _check_cancel
    from coretax_json import CORPORATE_REFERENCE_REQUESTS

    _check_cancel(check_cancel)
    urls = {types[0]: url for url, types in CORPORATE_REFERENCE_REQUESTS.items() if len(types) == 1}
    if (not isinstance(kinds, (tuple, list)) or not kinds or len(set(kinds)) != len(kinds)
            or any(kind not in urls for kind in kinds)):
        return None
    builds = capture.observe_corporate_reference_providers(check_cancel=check_cancel)
    if builds is None:
        return None
    observations = capture.request_observations()
    _check_cancel(check_cancel)
    references = []
    for kind in kinds:
        sequences = [item['sequence'] for item in observations
            if item['url'] == urls[kind] and item['method'] == 'GET'
            and 'request_json' in item and item['request_json'] is None]
        if not sequences:
            return None
        references.append({'endpoint': urls[kind], 'method': 'GET', 'sequences': sequences})
    return {'builds': builds, 'references': references}


def _observe_l11a(page, form, capture, digest, record, max_pages, check_cancel, *, reason_out=None):
    """Five structural owners and four owned paginators; no DOM business reads."""
    from coretax_browser import _check_cancel, CORPORATE_STRUCTURE_JS
    from coretax_corporate_projection_l11a import (_L11A_OWNERS, _L11A_GROUPS, _L11A_ENTERTAINMENT_ONLY)
    from coretax_json import (CORPORATE_L11A_GRID_URLS, CORPORATE_L11A_REFERENCE_URLS,
                              CORPORATE_REFERENCE_REQUESTS)
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    def refuse(reason):
        if reason_out is not None:
            reason_out['reason'] = reason
        return None

    if not digest or digest != pins.get(cit_url):
        return refuse('cit_digest')
    if capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return refuse('lifetime_start')
    _check_cancel(check_cancel)
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.src === url) ||
        performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
        list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        return refuse('script_providers')
    main_digest = page.evaluate(_PPN_MAIN_BUILD_HASH, main_url)
    _check_cancel(check_cancel)
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    if not main_digest or main_digest != pins.get(main_url):
        return refuse('main_digest')
    if not vendor_digest or vendor_digest != pins.get(vendor_url):
        return refuse('vendor_digest')
    tables = []
    for phase in range(2):
        if form.count() != 1 or not form.is_visible() or form.locator('table').count() != 5:
            return refuse('table_count')
        observed_tables = []
        for index, selector in enumerate(_L11A_OWNERS):
            _check_cancel(check_cancel)
            grid, ui = form.locator(selector), 'ui-grid-offline' if index == 3 else 'ui-grid'
            other = 'ui-grid' if index == 3 else 'ui-grid-offline'
            if (grid.count() != 1 or not grid.is_visible() or grid.locator(ui).count() != 1
                    or grid.locator(other).count() or grid.locator('p-table').count() != 1
                    or grid.locator('table').count() != 1):
                return refuse('grid_ownership')
            table = grid.locator('table')
            chain = table.evaluate('''(table, {selector, ui}) => {
                const form=table.closest('rshshr-citr-l11a-form'), grid=table.closest(selector);
                const owner=table.closest('p-table'), wrapper=table.closest(ui);
                return !!form && !!grid && grid.closest('rshshr-citr-l11a-form')===form &&
                    !!owner && !!wrapper && grid.contains(wrapper) && wrapper.contains(owner) &&
                    owner.closest(ui)===wrapper && owner.closest(selector)===grid &&
                    wrapper.closest(selector)===grid && wrapper.closest('rshshr-citr-l11a-form')===form;
            }''', {'selector': selector, 'ui': ui})
            _check_cancel(check_cancel)
            if chain is not True:
                return refuse('grid_ownership')
            structure = table.evaluate(CORPORATE_STRUCTURE_JS, 'L11-A')
            if structure != {'form': 'L11-A', 'component': selector, 'groups': _L11A_GROUPS[index]}:
                return refuse('table_structure')
            metadata = table.evaluate(TABLE.replace('GROUP', '()=>""'))
            _check_cancel(check_cancel)
            observed_tables.append({'component': selector, 'source_structure': structure,
                'headers': metadata['headers'], 'footer_spans': metadata['footer_spans']})
        if phase == 0:
            tables = observed_tables
            direct = getattr(capture, 'l3b_api_first', False)
            deadline = time.monotonic() + 120 if direct else None
            endpoints = dict(zip((0, 1, 2, 4), CORPORATE_L11A_GRID_URLS, strict=True))
            for index, selector in enumerate(_L11A_OWNERS):
                if index == 3:
                    continue
                owner = form.locator(selector + ' p-table')
                if direct:
                    if not capture.acquire_reviewed_grid(owner, record, endpoints[index], max_pages,
                                                        check_cancel, deadline):
                        return refuse('paginator')
                elif not _turn_grid(page, owner, max_pages, check_cancel):
                    return refuse('paginator')
        elif observed_tables != tables:
            return refuse('stable_table_metadata')
    observations = _corporate_filter_reviewed_pages(
        capture, CORPORATE_L11A_GRID_URLS, capture.request_observations())
    responses = []
    for url in CORPORATE_L11A_GRID_URLS:
        requests, seen = [], set()
        for item in observations:
            if item['url'] != url or item['method'] != 'POST':
                continue
            request = item.get('request_json')
            if not isinstance(request, dict) or 'ReturnSheetRecordId' not in request:
                return refuse('request_shape')
            if request['ReturnSheetRecordId'] != record['record_id']:
                raise JsonSafetyError('Observed L11-A request contradicts selected return')
            if type(request.get('First')) is not int or request['First'] < 0:
                return refuse('grid_offset')
            key = json.dumps(request, sort_keys=True)
            if key not in seen:
                requests.append(request)
                seen.add(key)
        if not requests:
            return refuse('grid_request_missing')
        responses.append({'name': 'L11-A/' + url.rsplit('/', 1)[-1], 'endpoint': url,
                          'requests': sorted(requests, key=lambda request: request['First'])})
    references, kinds_seen = [], set()
    for url, kinds in CORPORATE_REFERENCE_REQUESTS.items():
        if any(kind not in CORPORATE_L11A_REFERENCE_URLS for kind in kinds):
            continue
        sequences = [item['sequence'] for item in observations
            if item['url'] == url and item['method'] == 'GET' and item.get('request_json') is None]
        if sequences:
            kinds_seen.update(kinds)
            references.append({'endpoint': url, 'method': 'GET', 'sequences': sequences})
    if kinds_seen and kinds_seen != set(CORPORATE_L11A_REFERENCE_URLS):
        return refuse('reference_request_missing')
    # The projector decides from the original pages whether the catalog-free offer is eligible.
    kind = 'corporate-l11a-v1' if references else _L11A_ENTERTAINMENT_ONLY
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return refuse('lifetime_end')
    return {'responses': responses,
        'projection': {'kind': kind, 'builds': {cit_url: digest,
            main_url: main_digest, vendor_url: vendor_digest}, 'route': page.url,
            **environment, 'tables': tables, 'references': references}}


def _l4_tables(form):
    """Bind both rendered L4 owners without reading body/footer values."""
    from coretax_corporate_projection_l4 import l4_tables
    from coretax_masa_observer import TABLE
    expected = l4_tables()
    if form.locator('table').count() != 2:
        return None
    result = []
    for item, host in zip(expected, ('ui-grid', 'ui-grid-offline')):
        grid = form.locator(item['component'])
        if (grid.count() != 1 or grid.locator(host).count() != 1
                or grid.locator('p-table').count() != 1 or grid.locator('table').count() != 1):
            return None
        table = grid.locator('table')
        if not table.evaluate('''(e, {component, host}) => {
            const grid=e.closest(component), wrapper=e.closest(host), p=e.closest('p-table');
            return e.isConnected && !!grid && !!wrapper && !!p &&
                p.closest(host)===wrapper && wrapper.closest(component)===grid &&
                e.closest('rshshr-citr-l4-form')===grid.closest('rshshr-citr-l4-form');
        }''', {'component': item['component'], 'host': host}):
            return None
        metadata = table.evaluate(TABLE.replace('GROUP', '()=>""'))
        if (not isinstance(metadata, dict) or metadata.get('headers') != item['headers']
                or metadata.get('footer_spans') != item['footer_spans']):
            return None
        result.append({'component': item['component'], 'headers': metadata['headers'],
                       'footer_spans': metadata['footer_spans']})
    return result


def _l4_populated_projection(page, form, capture, digest, tables, record, scope, check_cancel):
    """Offer a catalog-backed proof only for the verified L4 form."""
    from coretax_browser import _check_cancel, _check_corporate_request_identities
    from coretax_corporate_projection_l4 import L4_CATALOG_KINDS, L4_REACQUIRED_KIND
    from coretax_json import CORPORATE_L4_REFERENCE_URLS
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if (set(pins) != set(urls) or any(type(value) is not str or not re.fullmatch(r'[a-f0-9]{64}', value)
                              for value in pins.values()) or pins[cit_url] != digest):
        return None
    if not callable(getattr(capture, 'observe_corporate_reference_providers', None)):
        return None
    observations = capture.request_observations()
    seen = {item['url'] for item in observations if item['method'] == 'GET'
            and 'request_json' in item and item['request_json'] is None}
    missing = set(CORPORATE_L4_REFERENCE_URLS.values()) - seen
    acquire = getattr(capture, 'acquire_l4_catalogs', None)
    # The extra populated-owner gate is for active acquisition. The passive
    # path retains its independent original-packet projection contract.
    if missing:
        if (not callable(acquire) or record.get('meta', {}).get('Model SPT') != 'Normal'
                or record.get('source_status') != 'SPT Dilaporkan'):
            return None
        # Inspect only the flat row structure of the two already bound owners.
        # The original source packets still prove row values and counts later.
        populated = form.evaluate('''(form, tables) => form.isConnected && tables.some(({component, headers}) => {
          const matches = form.querySelectorAll(component + ' table');
          if (matches.length !== 1) return false;
          return [...matches[0].tBodies].some(body => [...body.rows].some(row =>
            !row.classList.contains('p-datatable-emptymessage') && row.getClientRects().length > 0 &&
            row.cells.length === headers.length &&
            [...row.cells].every(cell => cell.colSpan === 1 && cell.rowSpan === 1)));
        })''', tables)
        _check_cancel(check_cancel)
        if populated is not True:
            return None
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}:
        return None
    acquired = {}
    if missing:
        if capture.observe_corporate_reference_providers(check_cancel=check_cancel) != pins:
            return None
        _check_corporate_request_identities(capture.request_observations(), record, scope)
        acquired = acquire(form, check_cancel=check_cancel)
        if acquired is None:
            return None
    shared = corporate_reference_bindings(capture, L4_CATALOG_KINDS, check_cancel=check_cancel)
    _check_cancel(check_cancel)
    if shared is None or shared['builds'] != pins:
        return None
    # The enabled Induk-owned form is the authoritative selector owner; an
    # absent outer flag is proven by that binding, never by an outer copy.
    return {'kind': L4_REACQUIRED_KIND if acquired else 'corporate-l4-populated-v2',
            'builds': dict(shared['builds']), 'route': page.url,
            **environment, 'tables': tables, 'references': shared['references'],
            'visibility_binding': 'current-induk-enabled-v1'}

_L10A_STRUCTURE = r'''form => {
 const fs='rshshr-citr-l10a-form', gs='rshshr-citr-l10a-form-grid1';
 const panel=form.closest('.p-tabview-panel');
 if(!panel || panel.querySelectorAll(fs).length!==1 || !form.isConnected)return false;
 for(const name of ['PeriodYear','CollectorTin']){
   const inputs=form.querySelectorAll('input[formcontrolname="'+name+'"]');
   if(inputs.length!==1||inputs[0].getAttribute('type')!=='text'||
      inputs[0].closest(fs)!==form||inputs[0].closest(gs)||!inputs[0].closest('form'))return false;
 }
 const one=(root,selector)=>{const all=root.querySelectorAll(selector);return all.length===1?all[0]:null};
 const grid=one(form,gs), ui=grid&&one(grid,'ui-grid'), pt=ui&&one(ui,'p-table'), table=pt&&one(pt,'table');
 if(!grid||!ui||!pt||!table||form.querySelectorAll('table').length!==1||
    grid.closest(fs)!==form||ui.closest(gs)!==grid||pt.closest('ui-grid')!==ui||
    table.closest('p-table')!==pt||table.closest(fs)!==form)return false;
 for(let n=table.parentElement;n&&n!==form;n=n.parentElement)
   if(n.localName.endsWith('-form'))return false;
 return true;
}'''


def _l10a_table(form, tab):
    from coretax_masa_observer import TABLE
    if not _enabled_form_binding(form, tab, 'L10-A') or form.evaluate(_L10A_STRUCTURE) is not True:
        return None
    metadata = form.locator('rshshr-citr-l10a-form-grid1 table').evaluate(TABLE.replace('GROUP', '()=>""'))
    from coretax_corporate_projection_l10a import L10A_HEADERS
    if metadata['headers'] != L10A_HEADERS or metadata['footer_spans'] != []:
        return None
    return {'component': 'rshshr-citr-l10a-form-grid1', 'headers': metadata['headers'],
        'footer_spans': [], 'source_structure': {'form': 'L10-A', 'owner_chain': [
            'rshshr-citr-l10a-form', 'rshshr-citr-l10a-form-grid1', 'ui-grid', 'p-table', 'table'],
            'header_controls': ['PeriodYear', 'CollectorTin']}}


def _observe_l10a_populated(page, form, tab, capture, before, record, scope, check_cancel):
    from coretax_browser import _check_cancel, _check_corporate_request_identities
    from coretax_corporate_projection_l10a import L10A_LABELS, L10A_REACQUIRED_KIND
    from coretax_json import CORPORATE_L10A_ACQUISITION_URLS, CORPORATE_L10_REFERENCE_URLS
    _check_cancel(check_cancel)
    if before is None or not callable(getattr(capture, 'observe_corporate_reference_providers', None)):
        return None
    kinds = tuple(L10A_LABELS.values())
    observations = capture.request_observations()
    seen = {item['url'] for item in observations if item['method'] == 'GET'
            and 'request_json' in item and item['request_json'] is None}
    missing = {CORPORATE_L10_REFERENCE_URLS[kind] for kind in kinds} - seen
    if missing and (not missing <= set(CORPORATE_L10A_ACQUISITION_URLS)
            or not callable(getattr(capture, 'acquire_l10a_catalogs', None))
            or record.get('meta', {}).get('Model SPT') != 'Normal'
            or record.get('source_status') != 'SPT Dilaporkan'
            or record.get('source_fields', {}).get('ReturnSheetStatusCode') != 'SUBMITTED'):
        return None
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}:
        return None
    acquired = {}
    if missing:
        if _l10a_table(form, tab) != before:
            return None
        handles = []
        try:
            grid = form.locator('rshshr-citr-l10a-form-grid1')
            handles.append(form.element_handle(timeout=1000))
            handles.append(tab.element_handle(timeout=1000))
            handles.append(grid.element_handle(timeout=1000))
            handles.append(grid.locator('table').element_handle(timeout=1000))
            _check_cancel(check_cancel)
            if (not all(handles)
                    or capture.observe_corporate_reference_providers(check_cancel=check_cancel) != _current_pins()[1]):
                return None
            _check_corporate_request_identities(capture.request_observations(), record, scope)
            acquired = capture.acquire_l10a_catalogs(form, original_form=handles[0], tab=handles[1],
                grid=handles[2], table=handles[3], columns=len(before['headers']), check_cancel=check_cancel)
        finally:
            for handle in handles:
                if handle is not None:
                    try:
                        handle.dispose()
                    except Exception:  # nosec B110 - Disposal must not mask Stop or capture refusal.
                        pass
        if acquired is None:
            return None
    references = corporate_reference_bindings(capture, kinds, check_cancel=check_cancel)
    # Call-time allowlist: the shared producer resolves pins per call.
    if references is None or references['builds'] != _current_pins()[1]:
        return None
    after = _l10a_table(form, tab)
    _check_cancel(check_cancel)
    if before != after or capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return None
    return {'kind': L10A_REACQUIRED_KIND if acquired else 'corporate-l10a-populated-v1', **references, 'route': page.url,
            **environment, 'tables': [after],
            'visibility_binding': 'current-induk-enabled-v1'}


def _l4_footer_requests(observations, *, record_id, period):
    """Collect distinct proven L4 footer requests (None when absent).

    A caller reports unknown shapes as unavailable (None); identity or year
    contradictions are fatal, mirroring the grid page checks they track.
    """
    footer_url = ORIGIN + '/returnsheet/api/loadcit/l4-table-a-grid/footer'
    found, seen = [], set()
    for event in observations:
        if event['url'] != footer_url or event['method'] != 'POST':
            continue
        request = event['request_json']
        if not isinstance(request, dict) or 'ReturnSheetRecordId' not in request:
            return None
        if request['ReturnSheetRecordId'] != record_id:
            raise JsonSafetyError('Observed footer belongs to a different selected return')
        if not set(request) <= {'ReturnSheetRecordId', 'PeriodYear'}:
            return None
        if 'PeriodYear' in request:
            if period is None:
                return None
            if request['PeriodYear'] != period[-4:]:
                raise JsonSafetyError('Observed footer year contradicts selected period')
        key = json.dumps(request, sort_keys=True)
        if key not in seen:
            seen.add(key)
            found.append(request)
    return found or None


def _l9_tables(form, check_cancel):
    """Read only the exact twelve owners, captions, headers and footer spans."""
    from coretax_browser import _check_cancel, CORPORATE_STRUCTURE_JS
    from coretax_corporate_projection_l9 import l9_grid_structure, L9_GRID_HEADERS, L9_GRID_SPANS
    from coretax_masa_observer import TABLE
    if form.locator('table').count() != 12:
        return None
    tables = []
    for selector, _, groups in GRID_ROLES['L9']:
        grids = form.locator(selector)
        if grids.count() != len(groups):
            return None
        for index in range(len(groups)):
            _check_cancel(check_cancel)
            grid = grids.nth(index)
            if (not grid.is_visible() or grid.locator('ui-grid').count() != 1
                    or grid.locator('p-table').count() != 1 or grid.locator('table').count() != 1):
                return None
            table = grid.locator('table')
            chain = table.evaluate('''(table, selector) => {
                const form=table.closest('rshshr-citr-l9-form'), grid=table.closest(selector);
                const ui=table.closest('ui-grid'), owner=table.closest('p-table');
                return !!form && !!grid && !!ui && !!owner &&
                    grid.closest('rshshr-citr-l9-form')===form &&
                    ui.closest(selector)===grid && ui.closest('rshshr-citr-l9-form')===form &&
                    owner.closest('ui-grid')===ui && ui.contains(owner) && grid.contains(owner);
            }''', selector)
            _check_cancel(check_cancel)
            if chain is not True:
                return None
            structure = table.evaluate(CORPORATE_STRUCTURE_JS, 'L9')
            expected = l9_grid_structure(len(tables))
            alternatives = [expected]
            if len(tables) in (4, 11):
                alternatives.append({**expected, 'groups': [expected['groups'][0], 'LAINNYA']})
            if structure not in alternatives:
                return None
            metadata = table.evaluate(TABLE.replace('GROUP', '()=>""'))
            _check_cancel(check_cancel)
            if metadata['headers'] != L9_GRID_HEADERS or metadata['footer_spans'] != L9_GRID_SPANS:
                return None
            tables.append({'component': selector, 'source_structure': structure,
                'headers': metadata['headers'], 'footer_spans': metadata['footer_spans']})
    return tables


def _observe_l9(page, form, capture, digest, check_cancel):
    """Additive details proof; no transport registration or active catalog call."""
    from coretax_browser import _check_cancel
    from coretax_corporate_projection_l9 import L9_REFERENCE_KINDS
    from coretax_json import CORPORATE_REFERENCE_REQUESTS
    from coretax_masa_observer import _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH
    from spt_desktop import diagnostics

    def _refuse(gate):
        # Fixed-enum diagnostic: name the exact predicate that dropped the
        # details proof so a live run can be diagnosed without payloads.
        diagnostics.record('corporate.l9_detail_gate', corporate_l9_detail_gate=gate)
        return None

    _check_cancel(check_cancel)
    # Missing shared producer support keeps the old recap-only fallback without
    # fetching a catalog, probing browser cache, or granting a new request class.
    admitted = {kinds[0] for kinds in CORPORATE_REFERENCE_REQUESTS.values() if len(kinds) == 1}
    if not set(L9_REFERENCE_KINDS) <= admitted:
        return _refuse('reference_kinds_not_admitted')
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if (set(pins) != set(urls)
            or any(type(value) is not str or not re.fullmatch(r'[a-f0-9]{64}', value) for value in pins.values())
            or pins[cit_url] != digest):
        return _refuse('build_pins')
    references, observed_kinds = [], set()
    l9_urls = [endpoint for endpoint, kinds in CORPORATE_REFERENCE_REQUESTS.items()
               if len(kinds) == 1 and kinds[0] in L9_REFERENCE_KINDS]
    observations = _reacquire_reference_observations(page, capture, l9_urls, check_cancel)
    for endpoint, kinds in CORPORATE_REFERENCE_REQUESTS.items():
        if len(kinds) != 1 or kinds[0] not in L9_REFERENCE_KINDS:
            continue
        sequences = [event['sequence'] for event in observations
            if event['url'] == endpoint and event['method'] == 'GET' and event['request_json'] is None
            and event.get('status') in (None, 200)]
        if not sequences:
            continue
        if kinds[0] in observed_kinds:
            return _refuse('duplicate_reference_kind')
        observed_kinds.add(kinds[0])
        references.append({'endpoint': endpoint, 'method': 'GET', 'sequences': sequences})
    if observed_kinds != set(L9_REFERENCE_KINDS):
        return _refuse('reference_kinds_incomplete')
    if capture.observe_component_lifetime(check_cancel=check_cancel) is None:
        return _refuse('component_lifetime')
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.src===url) ||
        performance.getEntriesByType('resource').some(e => e.name===url))''', list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        return _refuse('providers')
    main_digest = page.evaluate(_PPN_MAIN_BUILD_HASH, main_url)
    _check_cancel(check_cancel)
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    if main_digest != pins[main_url] or vendor_digest != pins[vendor_url]:
        return _refuse('provider_digests')
    environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    _check_cancel(check_cancel)
    if environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}:
        return _refuse('environment')
    tables = _l9_tables(form, check_cancel)
    if tables is None:
        return _refuse('tables')
    return {'kind': 'corporate-l9-details-v1', 'builds': dict(pins), 'route': page.url,
            **environment, 'tables': tables, 'references': references}


_INDUK_SUBMITTED_STRUCTURE_JS = '''(form, controls) => {
        // induk-submitted-controls: read bindings/visibility only, never input values.
        if(form.localName!=='rshshr-citr-main-form'||!form.isConnected)return false;
        const bound=controls.every(name=>{
            const nodes=[...form.querySelectorAll('p-inputnumber')].filter(e=>
                e.getAttribute('formcontrolname')===name);
            if(nodes.length!==1||nodes[0].id!==name||
                nodes[0].closest('rshshr-citr-main-form')!==form||
                nodes[0].getAttribute('mode')!=='decimal'||!nodes[0].getClientRects().length)return false;
            const inputs=nodes[0].querySelectorAll('input');
            return inputs.length===1&&inputs[0].disabled===true&&
                (name!=='TotalApprovalInstallment'||inputs[0].readOnly===true);
        });
        const radios=[...form.querySelectorAll('p-radiobutton')].filter(e=>
            e.getAttribute('formcontrolname')==='IsApprovalInstallment');
        return bound&&radios.length===2&&radios.every(e=>{
            const inputs=e.querySelectorAll('input[type=radio]');
            return e.closest('rshshr-citr-main-form')===form&&inputs.length===1&&inputs[0].disabled===true;
        });
    }'''


def _admit_induk_rate(form, capture, pins, independent, lifetime, check_cancel, gate):
    from coretax_browser import _check_cancel
    rate_owner = form.evaluate('''form => {
        // The reviewed ordinary CIT template instantiates p-dropdown (220),
        // not the ui-dropdown wrapper used for a different field.
        const nodes = [...form.querySelectorAll('p-dropdown,ui-dropdown')].filter(
            e=>e.id==='TaxRate'||e.getAttribute('name')==='TaxRate');
        if(nodes.length!==1)return 'rate_wrapper_count';
        const node=nodes[0];
        if(node.localName!=='p-dropdown'||node.closest('rshshr-citr-main-form')!==form||
           node.closest('ui-dropdown'))return 'rate_wrapper_owner';
        if(node.id!=='TaxRate'||node.getAttribute('name')!=='TaxRate')return 'rate_wrapper_name';
        if(!node.getClientRects().length)return 'rate_wrapper_visibility';
        if(node.getAttribute('optionlabel')!=='CodeDescription'||
           node.getAttribute('optionvalue')!=='Code')return 'rate_option_binding';
        return 'rate_structure_ok';
    }''')
    _check_cancel(check_cancel)
    if rate_owner == 'rate_structure_ok':
        if lifetime(check_cancel=check_cancel) is None:
            gate('rate_lifetime')
        else:
            provider = getattr(capture, 'observe_corporate_reference_providers', None)
            if callable(provider) and provider(check_cancel=check_cancel) == pins:
                independent['controls'].append('TaxRate')
                gate('rate_admitted')
            else:
                gate('rate_provider_receipt')
    else:
        gate(rate_owner if rate_owner in ('rate_wrapper_count', 'rate_wrapper_owner',
            'rate_wrapper_name', 'rate_wrapper_visibility', 'rate_dropdown_count',
            'rate_dropdown_owner', 'rate_option_binding') else 'rate_structure_unknown')


def _admit_induk_fiscal(form, independent, lifetime, check_cancel, gate):
    from coretax_browser import _check_cancel
    from coretax_corporate_projection import INDUK_FISCAL_FIELDS
    names = [name for _, name, _ in INDUK_FISCAL_FIELDS]
    fiscal_owner = form.evaluate('''(form, names) => {
        // Induk D7/D9 ownership only; no display values.
        return names.every(name=>{
            const nodes=[...form.querySelectorAll('p-inputnumber')].filter(e=>
                e.getAttribute('formcontrolname')===name);
            if(nodes.length!==1||nodes[0].id!==name||
                nodes[0].closest('rshshr-citr-main-form')!==form||
                nodes[0].getAttribute('mode')!=='decimal'||!nodes[0].getClientRects().length)return false;
            const inputs=nodes[0].querySelectorAll('input');
            return inputs.length===1&&inputs[0].disabled===true;
        });
    }''', names)
    _check_cancel(check_cancel)
    if fiscal_owner is not True:
        gate('fiscal_structure')
    elif lifetime(check_cancel=check_cancel) is None:
        gate('fiscal_lifetime')
    else:
        independent['controls'].extend(names)
        gate('fiscal_admitted')


def _admit_induk_amendment(form, independent, lifetime, check_cancel, gate):
    from coretax_browser import _check_cancel
    from coretax_corporate_projection import INDUK_AMENDMENT_CONTROLS
    amendment_owner = form.evaluate('''(form, names) => {
        // Amount ownership is independent of the conditional replacement UI.
        for(const name of names){
            const nodes=[...form.querySelectorAll('p-inputnumber')].filter(e=>
                e.getAttribute('formcontrolname')===name);
            if(nodes.length!==1)return 'amendment_amount_count';
            if(nodes[0].id!==name||nodes[0].closest('rshshr-citr-main-form')!==form||
               nodes[0].getAttribute('mode')!=='decimal'||!nodes[0].getClientRects().length)
                return 'amendment_amount_owner';
            const inputs=nodes[0].querySelectorAll('input');
            if(inputs.length!==1||inputs[0].disabled!==true)return 'amendment_amount_disabled';
        }
        const candidates=[...form.querySelectorAll(
            '[formcontrolname="ReplacementPrevious"],[id="ReplacementPrevious"],'+
            '[name="ReplacementPrevious"],[aria-label="Replace Previous Tax Return"],'+
            '[arialabel="Replace Previous Tax Return"],.checkbox-up')];
        const labels=[...form.querySelectorAll('label')].filter(e=>
            e.textContent.trim()==='Ganti SPT sebelumnya');
        if(candidates.length===0&&labels.length===0)return 'amendment_replacement_absent';
        const boxes=candidates.filter(e=>e.localName==='p-checkbox'&&e.classList.contains('checkbox-up'));
        if(boxes.length!==1||labels.length!==1)return 'amendment_replacement_unknown';
        const box=boxes[0],label=labels[0],inputs=box.querySelectorAll('input[type=checkbox]');
        if(box.closest('rshshr-citr-main-form')!==form||label.closest('rshshr-citr-main-form')!==form||
           label.parentElement!==box.parentElement||candidates.some(e=>e!==box&&!box.contains(e)&&e!==label)||
           !box.getClientRects().length||!label.getClientRects().length||
           inputs.length!==1||inputs[0].disabled!==true)return 'amendment_replacement_unknown';
        return 'amendment_replacement_visible';
    }''', list(INDUK_AMENDMENT_CONTROLS[:2]))
    _check_cancel(check_cancel)
    if amendment_owner not in ('amendment_replacement_absent', 'amendment_replacement_visible',
                                'amendment_replacement_unknown'):
        gate(amendment_owner if amendment_owner in ('amendment_amount_count',
            'amendment_amount_owner', 'amendment_amount_disabled') else 'amendment_structure')
    elif lifetime(check_cancel=check_cancel) is None:
        gate('amendment_lifetime')
    else:
        independent['controls'].extend(INDUK_AMENDMENT_CONTROLS[:2])
        if amendment_owner == 'amendment_replacement_absent':
            independent['controls'].append('ReplacementPrevious:absent')
        elif amendment_owner == 'amendment_replacement_visible':
            independent['controls'].append('ReplacementPrevious:visible')
        gate(amendment_owner)
        gate('amendment_admitted')


def _admit_induk_accounting_method(form, independent, lifetime, check_cancel, gate):
    from coretax_browser import _check_cancel
    from coretax_corporate_projection import INDUK_CAPTION_KIND
    owner = form.evaluate('''form => {
        const nodes = [...form.querySelectorAll('p-dropdown,ui-dropdown')].filter(
            e=>e.id==='AccountingMethod'||e.getAttribute('name')==='AccountingMethod');
        if(nodes.length!==1)return 'accounting_method_wrapper_count';
        const node=nodes[0];
        if(node.localName!=='p-dropdown'||node.closest('rshshr-citr-main-form')!==form||
           node.closest('ui-dropdown'))return 'accounting_method_wrapper_owner';
        if(node.id!=='AccountingMethod'||node.getAttribute('name')!=='AccountingMethod')
            return 'accounting_method_wrapper_name';
        const style=getComputedStyle(node);
        const rects=[...node.getClientRects()];
        let transparent=false;
        for(let element=node;element;element=element.parentElement){
            if(parseFloat(getComputedStyle(element).opacity)===0){
                transparent=true;break;
            }
        }
        if(style.display==='none'||style.visibility!=='visible'||transparent||
           !rects.some(rect=>rect.width>0&&rect.height>0))
            return 'accounting_method_wrapper_visibility';
        if(node.getAttribute('optionlabel')!=='CodeDescription'||
           node.getAttribute('optionvalue')!=='Code')return 'accounting_method_option_binding';
        return 'accounting_method_structure_ok';
    }''')
    _check_cancel(check_cancel)
    if owner != 'accounting_method_structure_ok':
        gate(owner if owner in (
            'accounting_method_wrapper_count', 'accounting_method_wrapper_owner',
            'accounting_method_wrapper_name', 'accounting_method_wrapper_visibility',
            'accounting_method_option_binding') else 'accounting_method_structure_unknown')
        return
    if lifetime(check_cancel=check_cancel) is None:
        gate('accounting_method_lifetime')
        return
    independent['kind'] = INDUK_CAPTION_KIND
    independent['controls'].append('AccountingMethod')
    gate('accounting_method_admitted')


def _observe_induk_submitted(page, form, capture, digest, check_cancel):
    """Optional amount capability: source/provider/structure only, never values."""
    from coretax_browser import _check_cancel
    from coretax_corporate_projection import (INDUK_INACTIVE_FIELDS,
        INDUK_INACTIVE_SELECTORS, INDUK_LIVE_KIND)
    from coretax_corporate_projection_induk import (INDUK_SUBMITTED_FIELDS,
        induk_rate_reviewed)
    from coretax_masa_observer import _PPN_MAIN_BUILD_HASH, _REFERENCE_ORDER_BUILD_HASH
    from spt_desktop import diagnostics

    def gate(reason):
        diagnostics.record('corporate.induk_control_gate', corporate_induk_control_gate=reason)

    _check_cancel(check_cancel)
    lifetime = getattr(capture, 'observe_component_lifetime', None)
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if (not callable(lifetime) or set(pins) != set(urls)
            or any(type(value) is not str or not re.fullmatch(r'[a-f0-9]{64}', value)
                   for value in pins.values()) or digest != pins[cit_url]):
        gate('base_pins')
        return None
    controls = [name for _, name, _ in INDUK_SUBMITTED_FIELDS]
    structure = form.evaluate(_INDUK_SUBMITTED_STRUCTURE_JS, controls)
    _check_cancel(check_cancel)
    if structure is not True:
        gate('base_structure')
        return None
    if lifetime(check_cancel=check_cancel) is None:
        gate('base_lifetime')
        return None
    providers = page.evaluate('''urls => urls.every(url =>
        [...document.scripts].some(s => s.src === url) ||
        performance.getEntriesByType('resource').some(e => e.name === url && e.initiatorType === 'script'))''',
        list(urls))
    _check_cancel(check_cancel)
    if providers is not True:
        gate('base_loaded_providers')
        return None
    main_digest = page.evaluate(_PPN_MAIN_BUILD_HASH, main_url)
    _check_cancel(check_cancel)
    vendor_digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, vendor_url)
    _check_cancel(check_cancel)
    if main_digest != pins[main_url] or vendor_digest != pins[vendor_url]:
        gate('base_provider_digests')
        return None
    environment = page.evaluate('''() => ({locale:navigator.language,
        timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})''')
    _check_cancel(check_cancel)
    if environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}:
        gate('base_environment')
        return None
    if lifetime(check_cancel=check_cancel) is None:
        gate('base_lifetime')
        return None
    proof = {'kind': 'corporate-induk-submitted-v2', 'builds': dict(pins),
             'route': page.url, **environment, 'controls': controls}
    # Additional v3 permission is optional. Observe disabled ownership, never
    # business input values; missing/enabled controls retain the v2 boundary.
    extra = form.evaluate('''(form, expected) => {
        const {selectors, amounts} = expected;
        const bound=amounts.every(name=>{
            const nodes=[...form.querySelectorAll('p-inputnumber')].filter(e=>
                e.getAttribute('formcontrolname')===name);
            if(nodes.length!==1||nodes[0].id!==name||
               nodes[0].closest('rshshr-citr-main-form')!==form||
               nodes[0].getAttribute('mode')!=='decimal'||!nodes[0].getClientRects().length)return false;
            const inputs=nodes[0].querySelectorAll('input');
            return inputs.length===1&&inputs[0].disabled===true;
        });
        return bound&&selectors.every(name=>{
            const radios=[...form.querySelectorAll('p-radiobutton')].filter(e=>
                e.getAttribute('formcontrolname')===name);
            return radios.length===2&&radios.every(e=>{
                const inputs=e.querySelectorAll('input[type=radio]');
                return e.closest('rshshr-citr-main-form')===form&&
                    inputs.length===1&&inputs[0].disabled===true;
            });
        });
    }''', {'selectors': list(INDUK_INACTIVE_SELECTORS),
           'amounts': [name for _, name, _ in INDUK_INACTIVE_FIELDS]})
    _check_cancel(check_cancel)
    if extra is not True:
        gate('inactive_structure')
        return proof
    if lifetime(check_cancel=check_cancel) is None:
        gate('inactive_lifetime')
        return proof
    proof['kind'] = 'corporate-induk-submitted-v3'
    proof['controls'] = controls + [name for _, name, _ in INDUK_INACTIVE_FIELDS]
    if not induk_rate_reviewed(pins):
        gate('reviewed_tuple')
        return proof

    # Exact loaded providers and v3 ownership already prove C2/C3/E16's
    # structural boundary. D11's additional receipt is independent.
    independent = {**proof, 'kind': INDUK_LIVE_KIND,
                   'controls': list(proof['controls'])}
    gate('dependent_admitted')
    _admit_induk_rate(form, capture, pins, independent, lifetime, check_cancel, gate)
    _admit_induk_fiscal(form, independent, lifetime, check_cancel, gate)
    _admit_induk_amendment(form, independent, lifetime, check_cancel, gate)
    _admit_induk_accounting_method(form, independent, lifetime, check_cancel, gate)

    # A final lifetime failure must never authorize an enhanced descriptor.
    if lifetime(check_cancel=check_cancel) is None:
        gate('final_lifetime')
        return proof
    proof = independent
    return proof
def _observe_l10b(page, form, tab, panel, capture, check_cancel):
    """No display controls: prove the original enabled source owner instead."""
    from coretax_browser import _check_cancel
    from coretax_corporate_projection_l10b import L10B_KIND, _l10b_pins
    from coretax_masa_observer import _REFERENCE_ORDER_BUILD_HASH
    if any(not callable(getattr(capture, name, None)) for name in
           ('observe_component_lifetime', 'bind_l10b_structure', 'observe_l10b_lifetime')):
        return None
    _check_cancel(check_cancel)
    if (capture.observe_component_lifetime(check_cancel=check_cancel) is None
            or not _enabled_form_binding(form, tab, 'L10-B')
            or not capture.bind_l10b_structure(form, tab, panel, phase='start', check_cancel=check_cancel)):
        return None
    route, builds = page.url, {}
    for url in _current_pins()[0]:
        builds[url] = page.evaluate(_REFERENCE_ORDER_BUILD_HASH.replace('4*1024*1024', '5*1024*1024'), url)
        _check_cancel(check_cancel)
    if not _l10b_pins(builds):
        return None
    if (page.url != route or not _enabled_form_binding(form, tab, 'L10-B')
            or not capture.bind_l10b_structure(form, tab, panel, phase='end', check_cancel=check_cancel)
            or capture.observe_l10b_lifetime(check_cancel=check_cancel) is None):
        return None
    _check_cancel(check_cancel)
    # The independently rechecked enabled L10-B owner is the selector authority;
    # an absent outer flag is proven by that binding, never by an outer copy.
    return {'kind': L10B_KIND, 'builds': builds, 'route': route,
            'visibility_binding': 'current-induk-enabled-v1'}
def _observe_l10d_originals(page, form, tab, capture, digest, check_cancel, *, panel=None):
    """Optional current-owner offer, expressly not a final-selection capability."""
    from coretax_browser import _check_cancel
    from coretax_corporate_l10d import KIND, approved_builds, current_providers
    from coretax_masa_observer import _REFERENCE_ORDER_BUILD_HASH
    providers = current_providers()
    pins = load_build_pins()
    expected = {url: pins.get(url) for url in providers}
    if (not approved_builds(expected) or digest != expected[providers[0]]
            or not callable(getattr(capture, 'observe_component_lifetime', None))):
        return None
    _check_cancel(check_cancel)
    if (not _enabled_form_binding(form, tab, 'L10-D')
            or capture.observe_component_lifetime(check_cancel=check_cancel) is None):
        return None
    bind_history = getattr(capture, 'bind_l10d_structure', None)
    history_started = panel is not None and callable(bind_history) and bind_history(
        form, tab, panel, phase='start', check_cancel=check_cancel)
    builds = {}
    for url in providers:
        # MAIN exceeds 4 MiB. Keep its existing reviewed 5 MiB reader bound,
        # while retaining script-provider and hash checks in the same RPC.
        script = (_REFERENCE_ORDER_BUILD_HASH.replace('4*1024*1024', '5*1024*1024')
                  if url == providers[1] else _REFERENCE_ORDER_BUILD_HASH)
        builds[url] = page.evaluate(script, url)
        _check_cancel(check_cancel)
    if not approved_builds(builds):
        return None
    enabled = _enabled_form_binding(form, tab, 'L10-D')
    _check_cancel(check_cancel)
    lifetime = capture.observe_component_lifetime(check_cancel=check_cancel)
    _check_cancel(check_cancel)
    if not enabled or lifetime is None:
        return None
    if history_started:
        bind_history(form, tab, panel, phase='end', check_cancel=check_cancel)
    # The enabled L10-D owner was rechecked twice above; an absent outer flag is
    # therefore proven by that binding, never by an outer copy.
    return {'kind': KIND, 'builds': builds, 'route': page.url,
            'owner_binding': 'observed-enabled-after-induk-v1',
            'visibility_binding': 'current-induk-enabled-v1'}


def _positive_sha256(value):
    return (isinstance(value, str) and len(value) == 64
            and all(c in '0123456789abcdef' for c in value))


def _corporate_digest_admissible(digest, approved_digest, pins, cit_url):
    return (_positive_sha256(digest) and _positive_sha256(approved_digest)
            and digest in (approved_digest, pins.get(cit_url)))


def _corporate_refresh_build(page, record, selected, cit_url, digest, check_cancel):
    from coretax_browser import _check_cancel, list_taxpayer_id, verify_detail_url
    from coretax_json import _check_corporate_route
    from spt_desktop import diagnostics
    # A redeploy is the common cause, so try to re-measure the pinned
    # assets from this authenticated page before giving up. This runs
    # when the loaded digest is missing as well as when it mismatches:
    # a renamed chunk leaves nothing to compare, and the verified
    # assets are still recorded for the next run. Admission still
    # requires the re-measured CIT asset to equal a positive 64-hex
    # digest this page loaded, and structural validation below remains
    # the real gate on the build.
    original_cit_url = cit_url
    # The v1 structural digest is only a tripwire. A resource fetched
    # or preloaded but never loaded as script cannot authorize drift.
    if isinstance(digest, str) and re.fullmatch(r'[0-9a-f]{64}', digest):
        strict_digest = page.evaluate(_BUILD_HASH, cit_url)
        _check_cancel(check_cancel)
        digest = strict_digest
    refreshed = _auto_refresh_build_pins(page, check_cancel,
                                         expected_digest=digest,
                                         retry_loaded=True)
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    if cit_url != original_cit_url:
        if refreshed is None:
            # No positively verified retry: keep the existing structural
            # refusal/fallback behavior; do not promote a fetch-only pin.
            digest = None
        else:
            # The replacement was checked exactly once before the write;
            # never re-measure it a second time or infer it from a fetch.
            digest = (refreshed.get(cit_url)
                      if refreshed.get(cit_url) == pins.get(cit_url) else None)
    admitted = (refreshed is not None and isinstance(digest, str)
                and re.fullmatch(r'[0-9a-f]{64}', digest)
                and digest == refreshed.get(cit_url) == pins.get(cit_url))
    verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
    _check_corporate_route(page.url, selected)
    _check_cancel(check_cancel)
    diagnostics.record('build.auto_admitted' if admitted else 'build.contract_drift',
                       level='WARNING', build_source='corporate')
    return digest, urls, pins


def _corporate_partial_refresh_build(page, record, selected, cit_url, digest, urls, pins, check_cancel):
    from coretax_browser import _check_cancel, list_taxpayer_id, verify_detail_url
    from coretax_build_pins import claim_partial_refresh
    from coretax_json import _check_corporate_route
    from spt_desktop import diagnostics
    _check_cancel(check_cancel)
    previous = claim_partial_refresh()
    if previous:
        _check_cancel(check_cancel)
        strict_digest = page.evaluate(_BUILD_HASH, cit_url)
        _check_cancel(check_cancel)
        # Optional recovery must not use the weaker structural proof.
        refreshed = (_auto_refresh_build_pins(
            page, check_cancel, expected_digest=strict_digest, preserve_pins=previous)
            if strict_digest == digest else None)
        verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
        _check_corporate_route(page.url, selected)
        _check_cancel(check_cancel)
        if refreshed is not None:
            urls, pins = _current_pins()
            cit_url, main_url, vendor_url = urls
            if pins.get(cit_url) != digest or refreshed.get(cit_url) != digest:
                digest = None
            else:
                diagnostics.record('build.partial_refreshed', build_source='corporate')
    return digest, urls, pins


def _corporate_admit_build(page, record, selected, approved_digest, check_cancel):
    from coretax_browser import _check_cancel
    urls, pins = _current_pins()
    cit_url, main_url, vendor_url = urls
    digest = page.evaluate(_STRUCTURAL_BUILD_HASH, cit_url)
    _check_cancel(check_cancel)
    # Both digests must be positive 64-hex SHAs; None == None must
    # never admit a build (missing pin + missing asset).
    if not _corporate_digest_admissible(digest, approved_digest, pins, cit_url):
        digest, urls, pins = _corporate_refresh_build(
            page, record, selected, cit_url, digest, check_cancel)
        cit_url, main_url, vendor_url = urls
    elif digest == pins.get(cit_url):
        # A healthy CIT can coexist with an unresolved L1 (or another
        # reviewed role). Offer bounded repair without forcing a drift
        # event or replacing the established proof if no progress is made.
        digest, urls, pins = _corporate_partial_refresh_build(
            page, record, selected, cit_url, digest, urls, pins, check_cancel)
        cit_url, main_url, vendor_url = urls
    return digest, cit_url, main_url, vendor_url, pins


class _CorporateObserveState:
    # Privacy-safe per-stage timings for the observe-performance follow-up.
    # Records stage name, form ordinal, and duration only — never values,
    # URLs, digests, or page state. Emitted exactly once on success or
    # refusal so even a slow failing stage keeps its measured time.
    def __init__(self, diagnostics):
        self._diagnostics = diagnostics
        self.stage = 'build'
        self.ordinal = None
        self._segments = []
        self._segment_start = time.monotonic()
        self._emitted = False

    def advance(self, new_stage):
        self._segments.append((self.stage, (time.monotonic() - self._segment_start) * 1000,
                               self.ordinal))
        self.stage, self._segment_start = new_stage, time.monotonic()

    def emit_timings(self):
        # Exactly-once: close the running segment, then flush every measured
        # one. A refusal sees the failing stage's elapsed time; a second
        # call is a no-op so unavailable/error paths can't duplicate rows.
        if self._emitted:
            return
        self._segments.append((self.stage, (time.monotonic() - self._segment_start) * 1000,
                               self.ordinal))
        self._emitted = True
        for seg_stage, duration_ms, seg_ordinal in self._segments:
            fields = {'corporate_observer_stage': seg_stage,
                      'duration_ms': duration_ms}
            if seg_ordinal is not None:
                fields['form_ordinal'] = seg_ordinal
            self._diagnostics.record('corporate.observe_timing', **fields)

    def unavailable(self, error=None, *, reason=None, l3_reason=None, l3_table_shape=None,
                    l3_extra_layout=None, l3_extra_owner=None, l11a_reason=None,
                    missing_forms=None):
        # A finite stage and an observed ordinal, never tab text, values,
        # URL, source body or exception message. Does not grant JSON admission.
        # Emit already-measured stage segments so even a late refusal keeps
        # the bounded, value-free performance trail.
        self.emit_timings()
        if reason is None:
            # A bare refusal still names its stage-derived class, so no corporate
            # gate collapses into an unexplained whole-record DOM fallback.
            reason = {'build': 'build_unfamiliar', 'tabs': 'tabs_missing',
                      'tab': 'tab_unrecognized', 'panel': 'panel_unavailable',
                      'form': 'form_unavailable', 'grid': 'grid_structure',
                      'induk': 'induk_order'}.get(self.stage, 'observation_error')
        self._diagnostics.record('corporate.observe_unavailable', level='WARNING',
                                 corporate_observer_stage=self.stage,
                                 form_ordinal=self.ordinal, corporate_refusal_reason=reason,
                                 corporate_l3_reason=l3_reason,
                                 corporate_l3_table_shape=l3_table_shape,
                                 corporate_l3_extra_layout=l3_extra_layout,
                                 corporate_l3_extra_owner=l3_extra_owner,
                                 corporate_l11a_reason=(l11a_reason or 'observation_error')
                                 if self.stage == 'l11a' else None,
                                 corporate_missing_forms=missing_forms,
                                 error=error)
        return None


class _CorporateFormContext:
    def __init__(self, *, page, record, scope, capture, max_pages, check_cancel, cancel,
                 check_route, state, selected, digest, cit_url, main_url, vendor_url, pins,
                 name, names, tab, panel, form, binding):
        self.page = page
        self.record = record
        self.scope = scope
        self.capture = capture
        self.max_pages = max_pages
        self.check_cancel = check_cancel
        self.cancel = cancel
        self.check_route = check_route
        self.state = state
        self.selected = selected
        self.digest = digest
        self.cit_url = cit_url
        self.main_url = main_url
        self.vendor_url = vendor_url
        self.pins = pins
        self.name = name
        self.names = names
        self.tab = tab
        self.panel = panel
        self.form = form
        self.binding = binding
        self.l10a_before = None
        self.l9_deadline = None


def _corporate_tab_disabled(tab, check_cancel):
    from coretax_browser import DETAIL_PANEL_TIMEOUT, _read_tab_control, time
    return _read_tab_control(
        lambda timeout: tab.evaluate(
            '(e)=>e.closest("li").classList.contains("p-disabled")||e.getAttribute("aria-disabled")==="true"',
            timeout=timeout),
        check_cancel,
        time.monotonic() + DETAIL_PANEL_TIMEOUT)


def _observe_form_induk(ctx):
    if ctx.name != 'Induk':
        return None
    ctx.binding['primary'] = {'endpoint':ORIGIN+'/returnsheet/api/prefillreturnsheet/corporate-income',
        'request_json':{'RecordId':ctx.record['record_id'], 'OnManualClick':False}}
    # ``digest`` already passed the positive 64-hex pin equality
    # above, so the proof carries exactly that admitted digest.
    # The legacy proof needs only literal text; the optional amount
    # proof below owns its separate source/environment requirements.
    ctx.binding['projection'] = {'kind': 'corporate-induk-v1',
        'builds': {ctx.cit_url: ctx.digest}, 'route': ctx.page.url}
    submitted = _observe_induk_submitted(ctx.page, ctx.form, ctx.capture, ctx.digest, ctx.check_cancel)
    if submitted is not None:
        from coretax_corporate_projection import INDUK_CAPTION_KIND, INDUK_LIVE_KIND
        ctx.binding['projection'] = submitted
        # Only the reviewed v9-owned dropdown can authorize this
        # optional singleton request. Any observed passive request
        # suppresses dispatch, including an unfinished one.
        acquire_rate = getattr(ctx.capture, 'acquire_induk_rate_catalog', None)
        if (submitted.get('kind') in (INDUK_LIVE_KIND, INDUK_CAPTION_KIND)
                and 'TaxRate' in submitted['controls'] and callable(acquire_rate)):
            acquired = acquire_rate(ctx.form, check_cancel=ctx.check_cancel)
            if acquired is None:
                submitted['controls'].remove('TaxRate')
            elif acquired:
                index = submitted['controls'].index('TaxRate')
                submitted['controls'][index] = 'TaxRate:acquired'
    return None


def _observe_form_l4_setup(ctx):
    if ctx.name != 'L4':
        return None
    # Only the reconciled empty two-block subset can project until
    # both runtime catalogs have independent original-byte custody.
    tables = _l4_tables(ctx.form)
    ctx.cancel(ctx.check_cancel)
    if tables is None:
        return {}
    ctx.binding['projection'] = {'kind': 'corporate-l4-v1',
        'builds': {ctx.cit_url: ctx.digest}, 'route': ctx.page.url, 'tables': tables}
    return None


def _observe_form_l10a_setup(ctx):
    if ctx.name != 'L10-A':
        return None
    # Preserve empty-v1 independently. Upgrade only after exact
    # owned table checks and original catalog/provider custody.
    fields = ctx.record.get('source_fields', {})
    route = ORIGIN + '/returnsheets/id-ID/corporate-income-tax-return/' + '/'.join(
        str(value) for value in (fields.get(TAXPAYER_AGGREGATE_FIELD), ctx.record['record_id'],
            fields.get('TaxTypeCode'), fields.get('AggregateIdentifier'))) + '?view=true'
    if ctx.page.url == route:
        ctx.binding['projection'] = {'kind': 'corporate-l10a-empty-v1',
            'builds': {ctx.cit_url: ctx.digest}, 'route': ctx.page.url}
        if ('Induk' in ctx.names and fields.get('TaxTypeCode') == 'ICT_RCIT'
                and callable(getattr(ctx.capture, 'observe_corporate_reference_providers', None))):
            ctx.l10a_before = _l10a_table(ctx.form, ctx.tab)
            ctx.cancel(ctx.check_cancel)
    return None


def _observe_form_l6(ctx):
    if ctx.name != 'L6':
        return None
    # Same admitted pin; the sheet is a literal scalar form with no
    # grid, paginator or reference request of its own.
    ctx.binding['projection'] = {'kind': 'corporate-l6-v1',
        'builds': {ctx.cit_url: ctx.digest}, 'route': ctx.page.url}
    return None


def _observe_form_l2(ctx):
    if ctx.name != 'L2':
        return None
    projection = (_observe_l2(ctx.page, ctx.form, ctx.tab, ctx.capture, ctx.digest, ctx.check_cancel)
                  if 'Induk' in ctx.names else None)
    # A failed stronger proof never grants new permission. The old
    # v1 whole-owner quarantine still refuses populated bodies.
    ctx.binding['projection'] = projection or {'kind': 'corporate-l2-v1',
        'builds': {ctx.cit_url: ctx.digest}, 'route': ctx.page.url}
    return None


def _observe_form_l9(ctx):
    if ctx.name != 'L9':
        return None
    # Observer-approved bytes are not automatically a reviewed
    # numerical projector build (synthetic/legacy callers differ).
    # Call-time allowlist: the gate may have just re-measured the
    # bundle, so an import-time snapshot would refuse here.
    if ctx.pins.get(ctx.cit_url) == ctx.digest:
        locale = ctx.page.evaluate('() => navigator.language')
        ctx.cancel(ctx.check_cancel)
        # The reviewed projector only admits the id-ID corporate
        # locale. Any other locale keeps L9 an unprojected dump
        # instead of claiming a projection it cannot verify.
        if locale == 'id-ID':
            ctx.binding['projection'] = {'kind': 'corporate-l9-v1', 'locale': locale,
                'builds': {ctx.cit_url: ctx.digest}, 'route': ctx.page.url}
            if 'Induk' in ctx.names:
                detailed = _observe_l9(ctx.page, ctx.form, ctx.capture, ctx.digest, ctx.check_cancel)
                if detailed is not None and _enabled_form_binding(ctx.form, ctx.tab, ctx.name):
                    ctx.binding['projection'] = detailed
    return None


def _corporate_l11b_pins_valid(ctx, main_digest):
    if set(ctx.pins) < {ctx.cit_url, ctx.main_url}:
        return False
    if any(type(value) is not str or not re.fullmatch(r'[0-9a-f]{64}', value)
           for value in (ctx.digest, main_digest, *ctx.pins.values())):
        return False
    return ctx.digest == ctx.pins.get(ctx.cit_url) and main_digest == ctx.pins.get(ctx.main_url)


def _observe_form_l11b(ctx):
    if ctx.name != 'L11-B':
        return None
    from coretax_masa_observer import _PPN_MAIN_BUILD_HASH
    # The unconditional offline grid uses the reviewed main-bundle
    # Number renderer. No business values or new endpoint reads.
    main_digest = ctx.page.evaluate(_PPN_MAIN_BUILD_HASH, ctx.main_url)
    ctx.cancel(ctx.check_cancel)
    if not _corporate_l11b_pins_valid(ctx, main_digest):
        return {}
    ctx.binding['projection'] = {'kind': 'corporate-l11b-v1',
        'builds': {ctx.cit_url: ctx.digest, ctx.main_url: main_digest}, 'route': ctx.page.url}
    lifetime = getattr(ctx.capture, 'observe_component_lifetime', None)
    if callable(lifetime) and lifetime(check_cancel=ctx.check_cancel) is not None:
        if 'Induk' not in ctx.names:
            return {}
        strong = _observe_l11b_hydrated(ctx.page, ctx.form, ctx.tab, ctx.capture,
                                        ctx.digest, main_digest, ctx.check_cancel)
        if strong is None:
            return {}
        ctx.binding['projection'] = strong
    return None


def _observe_form_l10b(ctx):
    if ctx.name != 'L10-B':
        return None
    if 'Induk' not in ctx.names:
        return {}
    proof = _observe_l10b(ctx.page, ctx.form, ctx.tab, ctx.panel, ctx.capture, ctx.check_cancel)
    ctx.cancel(ctx.check_cancel)
    ctx.check_route(ctx.page.url, ctx.selected)
    if proof is None:
        return {}
    ctx.binding['projection'] = proof
    return None


def _observe_form_l10d(ctx):
    if ctx.name == 'L10-D' and 'Induk' in ctx.names:
        # Preserve legacy evidence-leaf behavior when this optional
        # offer is unavailable. The unchanged dump gate still refuses
        # native output, whether or not originals were retained.
        original_offer = _observe_l10d_originals(ctx.page, ctx.form, ctx.tab, ctx.capture,
                                                 ctx.digest, ctx.check_cancel, panel=ctx.panel)
        if original_offer is not None:
            ctx.binding['original_custody'] = original_offer
    return None


def _observe_form_l3(ctx):
    if ctx.name != 'L3':
        return None
    ctx.state.advance('l3')
    if 'Induk' not in ctx.names:
        return {'l3_reason': 'induk_order'}
    l3_diagnostic = {}
    inspected = _observe_l3(ctx.page, ctx.form, ctx.capture, ctx.digest, ctx.record, ctx.max_pages,
                            ctx.check_cancel, reason_out=l3_diagnostic)
    if inspected is None:
        return {'l3_reason': l3_diagnostic.get('reason'),
                'l3_table_shape': l3_diagnostic.get('table_shape'),
                'l3_extra_layout': l3_diagnostic.get('extra_layout'),
                'l3_extra_owner': l3_diagnostic.get('extra_owner')}
    ctx.binding.update(inspected)
    return None


def _observe_form_l11a(ctx):
    if ctx.name != 'L11-A':
        return None
    ctx.state.advance('l11a')
    if 'Induk' not in ctx.names:
        return {'l11a_reason': 'induk_order'}
    l11a_diagnostic = {}
    inspected = _observe_l11a(ctx.page, ctx.form, ctx.capture, ctx.digest, ctx.record, ctx.max_pages,
                              ctx.check_cancel, reason_out=l11a_diagnostic)
    if inspected is None:
        return {'l11a_reason': l11a_diagnostic.get('reason')}
    ctx.binding.update(inspected)
    return None


def _observe_form_visibility(ctx):
    if ctx.name in ('L3', 'L11-A'):
        ctx.cancel(ctx.check_cancel)
        enabled = _enabled_form_binding(ctx.form, ctx.tab, ctx.name)
        ctx.cancel(ctx.check_cancel)
        ctx.check_route(ctx.page.url, ctx.selected)
        if not enabled:
            return {'l3_reason': 'visibility_changed', 'l11a_reason': 'visibility_changed'}
        ctx.binding['projection']['visibility_binding'] = 'current-induk-enabled-v1'
    return None


def _observe_form_l1(ctx):
    if ctx.name in ('L1-A', 'L1-D'):
        ctx.state.advance('l1a' if ctx.name == 'L1-A' else 'l1d')
        if 'Induk' not in ctx.names:
            return {}
        ctx.cancel(ctx.check_cancel)
        if not _enabled_form_binding(ctx.form, ctx.tab, ctx.name):
            return {}
        projection = (_observe_l1d(ctx.page, ctx.form, ctx.capture, ctx.digest, ctx.check_cancel)
                      if ctx.name == 'L1-D'
                      else _observe_l1_financial(ctx.page, ctx.form, ctx.capture, ctx.digest,
                                                 ctx.check_cancel, name=ctx.name))
        ctx.cancel(ctx.check_cancel)
        ctx.check_route(ctx.page.url, ctx.selected)
        if projection is None or not _enabled_form_binding(ctx.form, ctx.tab, ctx.name):
            return {}
        projection['visibility_binding'] = 'current-induk-enabled-v1'
        ctx.binding['projection'] = projection
    return None


def _observe_form_l8(ctx):
    if ctx.name != 'L8':
        return None
    ctx.state.advance('l8')
    if 'Induk' not in ctx.names:
        return {'reason': 'induk_order'}
    projection = _observe_l8(ctx.page, ctx.form, ctx.capture, ctx.digest, ctx.check_cancel)
    if projection is None:
        return {'reason': ctx.capture.l8_refusal_reason() or 'observation_error'}
    ctx.binding['projection'] = projection
    return None


def _observe_form_l7(ctx):
    if ctx.name != 'L7':
        return None
    ctx.state.advance('l7')
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH
    if 'Induk' not in ctx.names or ctx.pins.get(ctx.cit_url) != ctx.digest:
        return {}
    main_digest = ctx.page.evaluate(_PPN_MAIN_BUILD_HASH, ctx.main_url)
    ctx.cancel(ctx.check_cancel)
    if main_digest != ctx.pins.get(ctx.main_url):
        return {}
    grid = ctx.form.locator('rsh-citr-l7-grid1')
    if (grid.count() != 1 or grid.locator('p-table').count() != 1
            or grid.locator('table').count() != 1 or ctx.form.locator('table').count() != 1):
        return {}
    metadata = grid.locator('table').evaluate(TABLE.replace('GROUP', '()=>""'))
    locale = ctx.page.evaluate('() => navigator.language')
    ctx.binding['projection'] = {'kind': 'corporate-l7-v1', 'builds': {
        ctx.cit_url: ctx.digest, ctx.main_url: main_digest}, 'route': ctx.page.url, 'locale': locale,
        'tables': [{'component': 'rsh-citr-l7-grid1', 'headers': metadata['headers'],
                    'footer_spans': metadata['footer_spans']}]}
    strong = _observe_l7_negative(ctx.page, ctx.form, grid, ctx.tab, ctx.panel, ctx.capture,
                                  ctx.binding['projection'], ctx.check_cancel)
    if strong is not None:
        ctx.binding['raw_negative_projection'] = strong
    return None


def _corporate_l11c_grid_valid(form, grid):
    return (grid.count() == 1 and grid.locator('ui-grid-offline').count() == 1
            and grid.locator('p-table').count() == 1 and grid.locator('table').count() == 1
            and form.locator('table').count() == 1)


def _corporate_l11c_references(capture, endpoint):
    references = []
    sequences = [e['sequence'] for e in capture.request_observations()
        if e['url'] == endpoint and e['method'] == 'GET'
        and e['request_json'] is None]
    if sequences:
        references.append({'endpoint': endpoint,
                           'method': 'GET', 'sequences': sequences})
    return references


def _observe_form_l11c(ctx):
    if ctx.name != 'L11-C':
        return None
    ctx.state.advance('l11c')
    from coretax_json import CORPORATE_COUNTRY_REFERENCE_URL
    from coretax_masa_observer import TABLE, _PPN_MAIN_BUILD_HASH
    if 'Induk' not in ctx.names or ctx.pins.get(ctx.cit_url) != ctx.digest:
        return {}
    main_digest = ctx.page.evaluate(_PPN_MAIN_BUILD_HASH, ctx.main_url)
    ctx.cancel(ctx.check_cancel)
    vendor_digest = ctx.page.evaluate(_STRUCTURAL_BUILD_HASH, ctx.vendor_url)
    ctx.cancel(ctx.check_cancel)
    if (main_digest != ctx.pins.get(ctx.main_url)
            or vendor_digest != ctx.pins.get(ctx.vendor_url)):
        return {}
    grid = ctx.form.locator('rshshr-citr-l11c-form-grid1')
    if not _corporate_l11c_grid_valid(ctx.form, grid):
        return {}
    metadata = grid.locator('table').evaluate(TABLE.replace('GROUP', '()=>""'))
    environment = ctx.page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
    references = _corporate_l11c_references(ctx.capture, CORPORATE_COUNTRY_REFERENCE_URL)
    ctx.binding['projection'] = {'kind': 'corporate-l11c-v1', 'builds': {
        ctx.cit_url: ctx.digest, ctx.main_url: main_digest, ctx.vendor_url: vendor_digest},
        'route': ctx.page.url, **environment, 'references': references,
        'tables': [{'component': 'rshshr-citr-l11c-form-grid1', 'headers': metadata['headers'],
                    'footer_spans': metadata['footer_spans']}]}
    return None


def _observe_form_l10c(ctx):
    if ctx.name == 'L10-C' and 'Induk' in ctx.names:
        projection = _observe_l10c_projection(ctx.page, ctx.form, ctx.tab, ctx.panel,
                                              ctx.capture, ctx.check_cancel)
        if projection is not None:
            ctx.binding['projection'] = projection
    return None


def _observe_form_setup(ctx):
    for handler in (
            _observe_form_induk,
            _observe_form_l4_setup,
            _observe_form_l10a_setup,
            _observe_form_l6,
            _observe_form_l2,
            _observe_form_l9,
            _observe_form_l11b,
            _observe_form_l10b,
            _observe_form_l10d,
            _observe_form_l3,
            _observe_form_l11a,
            _observe_form_visibility,
            _observe_form_l1,
            _observe_form_l8,
            _observe_form_l7,
            _observe_form_l11c,
            _observe_form_l10c):
        refusal = handler(ctx)
        if refusal is not None:
            return refusal
    return None


def _corporate_l9_group_reset(ctx):
    return (ctx.name == 'L9' and getattr(ctx.capture, 'l3b_api_first', False)
            and ctx.binding.get('projection', {}).get('kind') == 'corporate-l9-details-v1')


def _corporate_acquire_or_turn_grid(ctx, table, endpoint):
    direct = getattr(ctx.capture, 'l3b_api_first', False)
    if ctx.name == 'L10-A' and direct:
        return not (ctx.l10a_before is None or not ctx.capture.acquire_reviewed_grid(
            table, ctx.record, endpoint, ctx.max_pages, ctx.check_cancel, time.monotonic()+120))
    if ctx.name == 'L4' and direct:
        return bool(ctx.capture.acquire_reviewed_grid(
            table, ctx.record, endpoint, ctx.max_pages, ctx.check_cancel, time.monotonic()+120))
    return _turn_grid(ctx.page, table, ctx.max_pages, ctx.check_cancel, restore_first=ctx.name == 'L9')


def _corporate_l4_grid_request_valid(ctx, request):
    if 'PeriodYear' not in request:
        return False
    period = ctx.record.get('source_fields', {}).get('TaxPeriodCode')
    # DOM listing fallback has no native period binding.
    # Caller request/response checks still reject conflicts
    # before allowing whole-DOM fallback; do not invent one.
    if period is None:
        return False
    if request['PeriodYear'] != period[-4:]:
        raise JsonSafetyError('Observed grid year contradicts selected period')
    return True


def _corporate_grid_page_bounds_valid(request):
    first, rows = request.get('First'), request.get('Rows')
    return (type(first) is int and first >= 0 and type(rows) is int and rows > 0)


def _corporate_grid_request_page(ctx, event, endpoint, group):
    request = event['request_json']
    if event['url'] != endpoint or event['method'] != 'POST' or not isinstance(request,dict):
        return None
    if 'ReturnSheetRecordId' not in request:
        return False
    if request['ReturnSheetRecordId'] != ctx.record['record_id']:
        raise JsonSafetyError('Observed grid belongs to a different selected return')
    if group is not None and request.get('GroupType') != group:
        return None
    if ctx.name == 'L4' and not _corporate_l4_grid_request_valid(ctx, request):
        return False
    if not _corporate_grid_page_bounds_valid(request):
        return False
    return {'request_json':request,'offset':request.get('First')}


def _corporate_collect_grid_pages(ctx, endpoint, group):
    pages, seen = [], set()
    observations = _corporate_filter_reviewed_pages(
        ctx.capture, (endpoint,), ctx.capture.request_observations())
    for event in observations:
        page = _corporate_grid_request_page(ctx, event, endpoint, group)
        if page is None:
            continue
        if page is False:
            return None
        key = json.dumps(page['request_json'],sort_keys=True)
        if key not in seen:
            seen.add(key)
            pages.append(page)
    return pages


def _corporate_filter_reviewed_pages(capture, endpoints, observations):
    getter = getattr(capture, 'reviewed_grid_ignored_sequences', None)
    if not callable(getter):
        return observations
    ignored = {}
    for endpoint in endpoints:
        sequences = getter(endpoint)
        if sequences:
            ignored[endpoint] = set(sequences)
    if not ignored:
        return observations
    return [item for item in observations
            if item.get('sequence') not in ignored.get(item.get('url'), ())]


def _corporate_append_l4_footer(ctx, endpoint):
    footer_requests = _l4_footer_requests(
        ctx.capture.request_observations(), record_id=ctx.record['record_id'],
        period=ctx.record.get('source_fields', {}).get('TaxPeriodCode'))
    if not footer_requests:
        return False
    ctx.binding.setdefault('dependencies', []).extend(
        {'endpoint': endpoint + '/footer', 'request_json': request}
        for request in footer_requests)
    return True


def _observe_form_grid(ctx, l9_group_reset, grid_selector, suffix, index, group, grids):
    table = grids.nth(index).locator('p-table')
    if l9_group_reset:
        endpoint = ORIGIN+'/returnsheet/api/loadcit/'+suffix
        if table.count() != 1:
            return {}
        acquired = ctx.capture.acquire_l9_group(table, ctx.record, endpoint, group,
            grid_selector, index, ctx.max_pages, ctx.check_cancel, ctx.l9_deadline)
        if acquired is None:
            return {}
        ctx.binding['grids'].append({'name': ctx.name+'/'+suffix+'/'+group,
            'endpoint': endpoint, 'pages': acquired['pages']})
        ctx.binding.setdefault('dependencies', []).extend(acquired['initialization'])
        return None
    # L9 groups share the portal's saved page by grid family.
    # Leave that state at the first page after an owned traversal.
    if table.count() != 1:
        return {}
    endpoint = ORIGIN+'/returnsheet/api/loadcit/'+suffix
    if not _corporate_acquire_or_turn_grid(ctx, table, endpoint):
        return {}
    pages = _corporate_collect_grid_pages(ctx, endpoint, group)
    if not pages:
        return {}
    label = ctx.name+'/'+suffix+(('/'+group) if group else '')
    ctx.binding['grids'].append({'name':label,'endpoint':endpoint,
        'pages':sorted(pages,key=lambda item:item['offset'])})
    if ctx.name == 'L4' and not _corporate_append_l4_footer(ctx, endpoint):
        return {}
    return None


def _observe_form_grids(ctx):
    ctx.state.advance('grid')
    l9_group_reset = _corporate_l9_group_reset(ctx)
    if l9_group_reset:
        from coretax_l9_pagination import MODE
        ctx.binding['projection']['group_pagination'] = MODE
        ctx.l9_deadline = time.monotonic() + 120
    for grid_selector, suffix, groups in GRID_ROLES.get(ctx.name, ()):
        grids = ctx.form.locator(grid_selector)
        if grids.count() != len(groups):
            return {}
        for index, group in enumerate(groups):
            refusal = _observe_form_grid(ctx, l9_group_reset, grid_selector, suffix,
                                         index, group, grids)
            if refusal is not None:
                return refusal
    return None


def _observe_form_l4_after_grids(ctx):
    if ctx.name != 'L4':
        return None
    final_tables = _l4_tables(ctx.form)
    ctx.cancel(ctx.check_cancel)
    if final_tables != ctx.binding['projection']['tables']:
        return {}
    if 'Induk' in ctx.names:
        enabled = _enabled_form_binding(ctx.form, ctx.tab, ctx.name)
        ctx.cancel(ctx.check_cancel)
        if enabled:
            populated = _l4_populated_projection(
                ctx.page, ctx.form, ctx.capture, ctx.digest, final_tables,
                ctx.record, ctx.scope, ctx.check_cancel)
            ctx.cancel(ctx.check_cancel)
            if populated is not None:
                enabled_end = _enabled_form_binding(ctx.form, ctx.tab, ctx.name)
                ctx.cancel(ctx.check_cancel)
                latest_tables = _l4_tables(ctx.form)
                ctx.cancel(ctx.check_cancel)
                ctx.check_route(ctx.page.url, ctx.selected)
                if not enabled_end or latest_tables != final_tables:
                    return {}
                ctx.binding['projection'] = populated
    return None


def _observe_form_l10a_after_grids(ctx):
    if ctx.name == 'L10-A' and ctx.l10a_before is not None:
        strong = _observe_l10a_populated(ctx.page, ctx.form, ctx.tab, ctx.capture,
                                         ctx.l10a_before, ctx.record, ctx.scope, ctx.check_cancel)
        ctx.cancel(ctx.check_cancel)
        ctx.check_route(ctx.page.url, ctx.selected)
        if strong is not None:
            ctx.binding['projection'] = strong
    return None


def _observe_form_l9_after_grids(ctx):
    if ctx.name == 'L9' and ctx.binding.get('projection', {}).get('kind') == 'corporate-l9-details-v1':
        ctx.cancel(ctx.check_cancel)
        if (not _enabled_form_binding(ctx.form, ctx.tab, ctx.name)
                or _l9_tables(ctx.form, ctx.check_cancel) != ctx.binding['projection']['tables']
                or ctx.capture.observe_component_lifetime(check_cancel=ctx.check_cancel) is None):
            return {}
        ctx.cancel(ctx.check_cancel)
        ctx.check_route(ctx.page.url, ctx.selected)
    return None


def _observe_form_after_grids(ctx):
    for handler in (_observe_form_l4_after_grids,
                    _observe_form_l10a_after_grids,
                    _observe_form_l9_after_grids):
        refusal = handler(ctx)
        if refusal is not None:
            return refusal
    return None


def _observe_corporate_form(ctx):
    refusal = _observe_form_setup(ctx)
    if refusal is not None:
        return None, refusal
    refusal = _observe_form_grids(ctx)
    if refusal is not None:
        return None, refusal
    refusal = _observe_form_after_grids(ctx)
    if refusal is not None:
        return None, refusal
    return ctx.binding, None


def _observe_corporate_tab(page, view, tabs, ordinal, record, scope, capture, max_pages,
                           check_cancel, state, selected, digest, cit_url, main_url,
                           vendor_url, pins, names, cancel, check_route):
    cancel(check_cancel)
    state.advance('tab')
    state.ordinal = ordinal
    tab = tabs.nth(ordinal)
    disabled = _corporate_tab_disabled(tab, check_cancel)
    if disabled:
        # A disabled FORMS panel still binds its JSON root path: the
        # adapter admits it only when the source value is exactly
        # null/absent (inert empty form), never for stored objects.
        disabled_name = tab.inner_text().strip()
        if disabled_name not in FORMS or disabled_name in names:
            return None, {}
        names.add(disabled_name)
        return {'name': disabled_name,
                'paths': [[FORMS[disabled_name][1]]],
                'disabled': True,
                'grids': [], 'responses': [], 'dependencies': []}, None
    name = tab.inner_text().strip()
    if name not in FORMS or name in names:
        return None, {}
    names.add(name)
    state.advance('panel')
    panel = _native_panel(page, view, tab, name, record, check_cancel)
    if panel is None:
        return None, {'reason': 'panel_unavailable'}
    check_route(page.url, selected)
    selector, root = FORMS[name]
    state.advance('form')
    form = panel.locator(selector)
    if form.count() != 1 or not form.is_visible():
        return None, {'reason': 'form_unavailable'}
    binding = {'name':name, 'paths':[[root]], 'grids':[]}
    ctx = _CorporateFormContext(
        page=page, record=record, scope=scope, capture=capture,
        max_pages=max_pages, check_cancel=check_cancel, cancel=cancel,
        check_route=check_route, state=state, selected=selected,
        digest=digest, cit_url=cit_url, main_url=main_url,
        vendor_url=vendor_url, pins=pins, name=name, names=names,
        tab=tab, panel=panel, form=form, binding=binding)
    return _observe_corporate_form(ctx)


def _corporate_finalize_forms(forms, names, digest):
    # The shipped, hash-pinned build exposes a tab only for the forms
    # the return actually carries data for. L1-B, L8 and the
    # data-conditional sheets below are rendered only when the return
    # has data for them (confirmed absent from CurrentFormData on a
    # live return whose prefill omits their root keys), so their
    # absence is legitimate and must not force a whole-record DOM
    # fallback. L10-A/L10-B/L10-C join that set: a live Amendment
    # return carries no L10-A/B/C data and renders no such tabs.
    # Every other reviewed form must be visible: an absent required
    # tab with an omitted JSON root would not produce an uncovered
    # evidence row, so downstream evidence matching alone cannot
    # prove completeness.
    data_conditional = {'L1-A', 'L1-B', 'L8', 'L4', 'L7', 'L10-A', 'L10-B',
                        'L10-C', 'L10-D', 'L11-A', 'L11-C'}
    missing = set(FORMS) - data_conditional - names
    # Submitted BC01 shows L1-A instead of L1-D. Defer just this
    # missing-tab check when L1-A was positively observed; the
    # adapter still requires inert L1-D and verified L1-A projection.
    if 'L1-D' in missing and any(
            binding['name'] == 'L1-A' and 'projection' in binding for binding in forms):
        missing.remove('L1-D')
    # Reviewed-build integrity only, deliberately NOT a completeness
    # gate: the DOM fallback reads the same page, so a tab this build
    # does not render is missing from both sources -- refusing native
    # here would be a false refusal, not a fail-open fix. Completeness
    # of the *projection* is the contract check in the hybrid path.
    if digest == CIT_SOURCE_SHA256 and missing:
        return None, {'reason': 'incomplete_coverage',
                      'missing_forms': ','.join(sorted(missing))}
    # Only L1-B and L8 are reviewed as legitimately absent with an
    # inert path-only binding. Their bindings remain strictly
    # null/missing-inert.
    for absent in ('L1-B', 'L8'):
        if absent not in names:
            names.add(absent)
            forms.append({'name': absent,
                          'paths': [[FORMS[absent][1]]],
                          'disabled': True,
                          'grids': [], 'responses': [], 'dependencies': []})
    return forms, None


def observe_forms(page, record, scope, capture, *, approved_digest, max_pages=1000, check_cancel=None):
    from coretax_browser import CaptureCancelled, _check_cancel, list_taxpayer_id, verify_detail_url
    from coretax_json import _check_corporate_route, _corporate_selected
    from spt_desktop import diagnostics
    state = _CorporateObserveState(diagnostics)
    unavailable = state.unavailable
    _check_cancel(check_cancel)
    verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
    selected = _corporate_selected(record, scope)
    _check_corporate_route(page.url, selected)
    try:
        digest, cit_url, main_url, vendor_url, pins = _corporate_admit_build(
            page, record, selected, approved_digest, check_cancel)
        state.advance('tabs')
        view, tabs = _tabs(page)
        if not tabs.count():
            return unavailable(reason='tabs_missing')
        forms, names = [], set()
        for ordinal in range(tabs.count()):
            binding, refusal = _observe_corporate_tab(
                page, view, tabs, ordinal, record, scope, capture, max_pages,
                check_cancel, state, selected, digest, cit_url, main_url,
                vendor_url, pins, names, _check_cancel, _check_corporate_route)
            if refusal is not None:
                return unavailable(**refusal)
            forms.append(binding)
        state.emit_timings()
        if 'Induk' in names:
            forms, refusal = _corporate_finalize_forms(forms, names, digest)
            if refusal is not None:
                return unavailable(**refusal)
            return forms
        state.stage = 'induk'
        return unavailable()
    except (JsonSafetyError, CaptureCancelled):
        raise
    except Exception as error:
        _check_cancel(check_cancel)
        return unavailable(error)

def capture_financial(page, *, record, folder, check_cancel=None, financial_statement=None):
    from coretax_browser import _check_cancel, wait_idle
    from coretax_attachments import download_financial_attachments
    _check_cancel(check_cancel)
    _, tabs = _tabs(page)
    candidates = [tabs.nth(i) for i in range(tabs.count()) if tabs.nth(i).inner_text().strip()=='Induk']
    if len(candidates)!=1:
        return {'attachments':[], 'capture_complete':False,
            'errors':[{'object':'Induk/Laporan Keuangan','message':'No unique inspected corporate Induk'}]}
    candidates[0].click()
    wait_idle(page)
    options = {'financial_statement': financial_statement} if financial_statement is not None else {}
    attachments = download_financial_attachments(page, record, folder, check_cancel=check_cancel, **options)
    _check_cancel(check_cancel)
    errors = [{'object':'Induk/Laporan Keuangan','message':'Financial PDF control is unsupported or incomplete'}
              for item in attachments if item['status']!='COMPLETE']
    return {'attachments':attachments,'capture_complete':bool(attachments) and not errors,'errors':errors}
