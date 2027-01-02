"""Read-only Masa structure and request bindings; never reads DOM tax values."""
import json
import re
import time

from spt_desktop import diagnostics
from coretax_json import ORIGIN, JsonSafetyError, _paginator_total
from coretax_observer_gate import record_gate
from coretax_corporate import _BUILD_HASH, _tabs, _turn_grid, _native_panel, _auto_refresh_build_pins
from coretax_masa_json import check_masa_request_identities

from coretax_masa_bindings import MAIN_SOURCE, TAX_SOURCES, TAX_ROLES, _masa_pins, FORMS

# Each online grid gets its own 120 s budget under a shared 240 s tab ceiling.
_MASA_GRID_BUDGET_SECONDS = 120
_MASA_TAB_CEILING_SECONDS = 240

# A fetch/preload entry alone does not establish the comparator's script owner.
# Keep this check and the existing bounded reader in one browser evaluation.
_REFERENCE_ORDER_BUILD_HASH = r'''async url => {
 const loaded=[...document.scripts].some(s=>s.src===url) ||
   performance.getEntriesByType('resource').some(e=>e.name===url&&e.initiatorType==='script');
 if(!loaded)return null;
 return (''' + _BUILD_HASH + r''')(url);
}'''


def _reference_order_build(page, check_cancel):
    """Hash only the already loaded reviewed vendor; absence stays optional."""
    from coretax_browser import _check_cancel
    from coretax_json import REFERENCE_ORDER_SOURCE, REFERENCE_ORDER_SHA256
    _check_cancel(check_cancel)
    try:
        digest = page.evaluate(_REFERENCE_ORDER_BUILD_HASH, REFERENCE_ORDER_SOURCE)
    except Exception:
        digest = None
    _check_cancel(check_cancel)
    return digest if digest == REFERENCE_ORDER_SHA256 else None


# Both reviewed Masa chunks load the same main bundle, which exceeds 4 MiB.
# Only that loaded, digest-verified main asset receives the larger byte budget.
_PPN_MAIN_BUILD_HASH = r'''async url => {
 const loaded=[...document.scripts].some(s=>s.src===url) ||
   performance.getEntriesByType('resource').some(e=>e.name===url);
 if(!loaded)return null;
 const response=await fetch(url,{credentials:'same-origin',redirect:'error',cache:'no-store'});
 if(!response.ok || !/javascript/i.test(response.headers.get('content-type')||''))return null;
 const bytes=await response.arrayBuffer();
 if(bytes.byteLength>5*1024*1024)return null;
 return [...new Uint8Array(await crypto.subtle.digest('SHA-256',bytes))]
   .map(x=>x.toString(16).padStart(2,'0')).join('');
}'''

FIELDS = r"""(root, context={}) => {
 const group=GROUP, visible=e=>!!e.getClientRects().length;
 const owner=root.closest('.p-tabview-panel');
 const labelFor=e=>{
   const input=e.matches('input,select,textarea')?e:e.querySelector('input,select,textarea');
   for(const candidate of [e,input].filter(Boolean)){
     const label=candidate.id?root.querySelector('label[for="'+CSS.escape(candidate.id)+'"]'):null;
     if(label)return label.textContent.trim();
   }
   for(let node=e,n=0;node&&node!==root&&n<7;node=node.parentElement,n++){
     const labels=[...node.querySelectorAll('label')].filter(visible);
     if(labels.length)return labels.map(l=>l.innerText.trim()).filter(Boolean).join(' / ');
   }
   return e.getAttribute('aria-label')||e.getAttribute('formcontrolname')||e.name||e.id||'';
 };
 const columnFor=e=>{
   if(!e.closest('p-inputnumber'))return '';
   const cell=e.closest('.col-md-3');
   if(!cell||!cell.parentElement.matches('.row'))return '';
   const grid=cell.parentElement, columns=[...grid.children], amount=grid.parentElement, row=amount.parentElement;
   if(columns.length!==4||!columns.every(c=>c.matches('.col-md-3')&&visible(c))||
      !amount.matches('.col-md-5')||!row.matches('.row')||!row.parentElement.matches('.p-accordion-content'))return '';
   for(let prior=row.previousElementSibling;prior;prior=prior.previousElementSibling){
     if(!prior.matches('.row')||!visible(prior))continue;
     const header=prior.querySelector(':scope > .col-md-5 > .row');
     if(!header||header.querySelector('input,textarea,select'))continue;
     const cells=[...header.children];
     if(cells.length!==4||!cells.every(c=>c.matches('.col-md-3')&&visible(c)))continue;
     const labels=cells.map(c=>(c.innerText||'').trim());
     if(labels.some(Boolean))return labels[columns.indexOf(cell)];
   }
   return '';
 };
 // Public customFormControl bindings do not appear as DOM formcontrolname.
 // Match the reviewed host and its own static label, never generated input IDs.
 const customField=control=>{
   let binding=null;
   if(context.tax==='PPh Unifikasi'&&['INDUK','DAFTAR-I','DAFTAR-II','LAMPIRAN-I'].includes(context.form))
     binding={field:'TaxPeriodCode',label:'Masa Pajak',role:'Tax Period'};
   else if(context.tax==='PPN'&&context.form==='INDUK')
     binding={field:'Model',label:'Normal/Pembetulan',role:'Model *'};
   const row=control.closest('.form-group.row');
   if(!binding||!row||row.querySelectorAll('ui-dropdown').length!==1)return null;
   const labels=[...row.querySelectorAll(':scope > label')].filter(visible);
   if(labels.length!==1||labels[0].textContent.trim()!==binding.label||
      labels[0].getAttribute('ariaLabel')!==binding.role)return null;
   return {field:binding.field,label:binding.label,group:group(control),column_label:'',tag:control.tagName};
 };
 const ppnInduk=context.tax==='PPN'&&context.form==='INDUK';
 const candidates=[...root.querySelectorAll('ui-dropdown,p-dropdown,p-multiselect,p-radiobutton,[formcontrolname],input,textarea,select'+(ppnInduk?',p-checkbox':''))];
 const seen=new Set(), fields=[];
 for(const child of candidates){
   if(child.closest('table,[hidden],[aria-hidden="true"]')||child.closest('.p-tabview-panel')!==owner)continue;
   if(child.matches('input[type=password],input[type=hidden]'))continue;
   const calendar=ppnInduk?child.closest('p-calendar'):null;
   const checkbox=ppnInduk?child.closest('p-checkbox'):null;
   const control=calendar||checkbox||child.closest('ui-dropdown')||child.closest('[formcontrolname]')||
     child.closest('p-dropdown,p-multiselect,p-radiobutton')||child;
   if(seen.has(control)||!visible(control))continue;
   seen.add(control);
   if(control.matches('ui-dropdown')){
     const metadata=customField(control);
     if(!metadata)return null;
     fields.push(metadata);
     continue;
   }
   if(checkbox){
     // Public Ja/Wa use [formControl], so no DOM formcontrolname exists.
     // This identifies structure only; the checkbox state stays in source JSON.
     const row=checkbox.parentElement;
     const labels=[...row.querySelectorAll(':scope > label')].filter(visible);
     const inputs=checkbox.querySelectorAll('input');
     if(row.querySelectorAll('p-checkbox').length!==1||labels.length!==1||
        labels[0].textContent.trim()!=='Ganti SPT sebelumnya'||
        labels[0].getAttribute('ariaLabel')!=='Replace Previous Tax Return'||
        group(checkbox)!=='III. PENGHITUNGAN PPN KURANG BAYAR / LEBIH BAYAR'||
        checkbox.hasAttribute('formcontrolname')||checkbox.hasAttribute('name')||
        inputs.length!==1||!inputs[0].matches('input[type=checkbox]'))return null;
     fields.push({field:'ReplacementPrevious',label:'Ganti SPT sebelumnya',
       group:group(checkbox),column_label:'',tag:checkbox.tagName});
     continue;
   }
   if(calendar){
     const row=calendar.closest('.form-group.row');
     const labels=row?[...row.querySelectorAll(':scope > label')].filter(visible):[];
     if(!row||row.querySelectorAll('p-calendar').length!==1||labels.length!==1)return null;
     const label=labels[0].textContent.trim(),role=labels[0].getAttribute('ariaLabel')||'';
     let field='';
     if(label==='Tanggal Penandatanganan SPT'&&role==='')field='DateOfTaxReturnSigning';
     if(label==='Batas Waktu Penyampaian SPT'&&role==='Deadline Submission')field='DeadlineSubmission';
     if(!field)return null;
     fields.push({field,label,group:group(control),column_label:'',tag:control.tagName});
     continue;
   }
   if(control.matches('p-dropdown,p-multiselect')){
     const paginator=control.closest('.p-paginator');
     if(control.matches('p-dropdown')&&
        ((context.tax==='PPN'&&['A-1','A-2','B-1','B-2','B-3','C'].includes(context.form))||
         (context.tax==='PPh Unifikasi'&&['DAFTAR-I','DAFTAR-II','LAMPIRAN-I'].includes(context.form)))&&
        control.closest('p-paginator')&&control.closest('p-table')&&paginator&&
        paginator.querySelectorAll('.p-paginator-current').length===1)continue;
     return null;
   }
   const field=control.getAttribute('formcontrolname')||control.getAttribute('name')||control.id||'';
   const label=labelFor(control);
   const labels=[...control.parentElement.querySelectorAll(':scope > label')]
     .filter(l=>visible(l)&&l.innerText.trim()!==label&&!l.htmlFor);
   const metadata={field,label,group:group(control),column_label:labels.length===1?labels[0].innerText.trim():columnFor(control),tag:control.tagName};
   if(control.matches('p-radiobutton,input[type=radio]')){
     if(context.form!=='INDUK'||!['PPN','PPh Unifikasi'].includes(context.tax))return null;
     // Literal option attributes are reviewed UI structure, not selected values.
     // Never read the nested input's value or checked state.
     const option=control.getAttribute('value');
     let choices=null;
     if(field==='DeclarationBy')choices={'0':context.tax==='PPN'?'PKP':'Wajib Pajak','1':'Kuasa Wajib Pajak'};
     if(field==='AskedTo'&&context.tax==='PPN')choices={
       CARRY_FORWARD:'1. dikompensasikan',FAST_REFUND:'2. dikembalikan melalui pengembalian pendahuluan',
       FORWARD_REFUND:'3. dikembalikan melalui pemeriksaan'};
     if(!choices)return null;
     if(!Object.hasOwn(choices,option)||label!==choices[option])return null;
     metadata.option=option;
   }
   fields.push(metadata);
 }
 return fields;
}"""

PPN_LABEL_TABLE = r"""table => {
 const column=table.parentElement;
 if(table.closest('p-table,[role="grid"]')||table.tHead||table.tFoot||table.querySelector('th')||
    !column.matches('.col-md-3,.col-md-5,.col-md-7,.col-md-9')||
    !column.parentElement.matches('.row')||table.rows.length!==1)return false;
 const cells=[...table.rows[0].cells];
 if(cells.length<1||cells.length>3||cells.some(c=>c.tagName!=='TD'))return false;
 return !table.querySelector('input:not([type="checkbox"]),textarea,select,p-inputnumber,p-dropdown,p-multiselect,p-radiobutton,table');
}"""


TABLE = r"""table => {
 const group=GROUP;
 const rows=table.tHead?[...table.tHead.rows].filter(r=>![...r.cells].some(c=>c.querySelector('p-columnfilter,input,select'))):[];
 const matrix=[];
 rows.forEach((tr,ri)=>{
   matrix[ri]||=[];let ci=0;
   for(const cell of tr.cells){
     if(cell.colSpan>64||cell.rowSpan>16)throw Error('Unsupported header span');
     while(matrix[ri][ci]!==undefined)ci++;
     const label=(cell.textContent||'').replace(/\s+/g,' ').trim();
     for(let r=ri;r<ri+cell.rowSpan;r++){
       matrix[r]||=[];
       for(let c=ci;c<ci+cell.colSpan;c++)matrix[r][c]=label;
     }
     ci+=cell.colSpan;
   }
 });
 const width=Math.max(0,...matrix.map(r=>r.length));
 const headers=Array.from({length:width},(_,i)=>[...new Set(matrix.map(r=>r[i]).filter(Boolean))].join(' / '));
 return {headers,group:group(table),footer_spans:table.tFoot?[...table.tFoot.rows].map(r=>[...r.cells].map(c=>c.colSpan)):[]};
}"""


def _observations(capture, record, scope):
    events = capture.request_observations()
    check_masa_request_identities(events, record, scope)
    if any(event.get('status') in (401, 403) for event in events):
        raise JsonSafetyError('Masa HTTP authorization was rejected')
    return events


class _MasaBindingUnavailable(ValueError):
    """Known incomplete request/page binding, not a driver evaluation error."""


class _MasaRequestAbsent(_MasaBindingUnavailable):
    """No observation for the endpoint at all; direct acquisition may fire."""


def _requests(events, endpoint, record_id, *, grid=False, identity=None):
    # Keep every sequence for repeated requests. The adapter must compare their
    # response snapshots, not silently choose whichever reply arrived last.
    identity = identity or ('ReturnSheetRecordId' if grid else 'RecordId')
    if not any(event.get('url') == endpoint for event in events):
        raise _MasaRequestAbsent('No observed Masa request for endpoint')
    matches = {}
    for event in events:
        if event['url'] != endpoint:
            continue
        request = event.get('request_json')
        if (event.get('method') != 'POST' or not isinstance(request, dict)
                or request.get(identity) != record_id
                or type(event.get('status')) is not int or not 200 <= event['status'] < 300
                or type(event.get('sequence')) is not int or event['sequence'] <= 0):
            raise _MasaBindingUnavailable('Incomplete Masa request binding')
        if grid and (request.get('Filters', []) != []
                     or type(request.get('First')) is not int or request['First'] < 0
                     or type(request.get('Rows')) is not int or not 0 < request['Rows'] <= 1000):
            raise _MasaBindingUnavailable('Unsupported Masa grid scope')
        key = json.dumps(request, sort_keys=True)
        match = matches.setdefault(key, {'request_json': request, 'sequences': []})
        if event['sequence'] not in match['sequences']:
            match['sequences'].append(event['sequence'])
    if not matches:
        raise _MasaRequestAbsent('No matching observed Masa request')
    return list(matches.values())


def _pages(events, endpoint, record_id, total):
    pages = _requests(events, endpoint, record_id, grid=True)
    pages.sort(key=lambda item: item['request_json']['First'])
    expected, query = 0, None
    for page in pages:
        request = page['request_json']
        current = {k: v for k, v in request.items() if k not in ('First', 'Rows')}
        if query is not None and current != query:
            raise _MasaBindingUnavailable('Masa query changed during traversal')
        if request['First'] != expected or expected >= total and expected != 0:
            raise _MasaBindingUnavailable('Masa observed pages overlap or contain a gap')
        query = current
        page['offset'] = request['First']
        expected += request['Rows']
    if expected < total:
        raise _MasaBindingUnavailable('Incomplete Masa observed pagination')
    return pages


def _masa_ignored_sequences(capture, endpoint):
    ignored = set()
    for name in ('masa_failed_seed_sequences', 'masa_ignored_page_sequences'):
        getter = getattr(capture, name, None)
        if callable(getter):
            ignored.update(getter(endpoint))
    return ignored


def _acquire_single(capture, endpoint, body, identity, check_cancel):
    acquire = getattr(capture, 'acquire_masa_single', None)
    if not callable(acquire):
        return False
    deadline = time.monotonic() + _MASA_GRID_BUDGET_SECONDS
    return acquire(endpoint, body, identity, check_cancel, deadline) is True


def _requests_or_acquire(capture, record, scope, endpoint, body, identity, check_cancel, *, grid_identity=None, requests_fn=None):
    """Passive requests, or one direct acquire only when the endpoint is absent.

    Incomplete/pending observations raise _MasaBindingUnavailable unchanged;
    only _MasaRequestAbsent may dispatch, so a natural request is never duplicated.
    """
    fn = requests_fn or _requests
    kw = {'identity': grid_identity} if grid_identity else {}
    try:
        return fn(_observations(capture, record, scope), endpoint, record['record_id'], **kw)
    except _MasaRequestAbsent:
        if not _acquire_single(capture, endpoint, body, identity, check_cancel):
            raise
        return fn(_observations(capture, record, scope), endpoint, record['record_id'], **kw)


def _gate(name):
    """Record which strict gate refused native coverage (fixed enum only)."""
    return record_gate('masa.observer_gate', 'masa_observer_gate', name)


def _reacquire_failed_seed(page, view, tab, name, record, capture, endpoint,
                           deadline, check_cancel):
    """Re-enter the tab once for one fresh natural grid seed; never retry a POST.

    Only a quarantined failed Masa grid seed (no global poison reason) may
    reacquire. The portal itself must issue the new seed request after the
    inspected tab click; acquisition then resumes from that observed seed.
    """
    pending = getattr(capture, 'masa_seed_reacquire_pending', None)
    wait_seed = getattr(capture, 'wait_masa_seed', None)
    begin = getattr(capture, 'begin_masa_seed_reacquire', None)
    if not callable(pending) or not callable(wait_seed) or not callable(begin):
        return False
    if not pending(endpoint) or not begin(endpoint):
        return _reacquire_refusal(capture, endpoint, pending, begin)
    after = 0

    def record_click_watermark():
        nonlocal after
        after = 0
        for item in capture.request_observations():
            sequence = item.get('sequence')
            if type(sequence) is int and sequence > after:
                after = sequence

    if _native_panel(page, view, tab, name, record, check_cancel, deadline=deadline,
                     before_click=record_click_watermark) is None:
        diagnostics.record('masa.seed_reacquired', masa_seed_reacquire='invalid')
        return False
    if wait_seed(endpoint, after_sequence=after, deadline=deadline,
                 check_cancel=check_cancel):
        diagnostics.record('masa.seed_reacquired', masa_seed_reacquire='reacquired')
        return True
    diagnostics.record('masa.seed_reacquired', masa_seed_reacquire='no_fresh_seed')
    return False


def _reacquire_refusal(capture, endpoint, pending, begin):
    if pending(endpoint) and not begin(endpoint):
        diagnostics.record('masa.seed_reacquired', masa_seed_reacquire='already_attempted')
    return False


def _failure_gate(capture):
    last_gate = getattr(capture, '_masa_last_gate', None)
    return last_gate if last_gate in ('budget', 'locale', 'timezone', 'stale_document') else 'grid_structure'


def _acquire_or_reacquire(page, view, tab, name, record, capture, table, endpoint,
                          max_pages, check_cancel, deadline, tab_deadline):
    if deadline is None:
        recovery_deadline = tab_deadline
    elif tab_deadline is None:
        recovery_deadline = deadline
    else:
        recovery_deadline = min(deadline, tab_deadline)
    reacquired = _reacquire_failed_seed(
        page, view, tab, name, record, capture, endpoint,
        recovery_deadline, check_cancel)
    return bool(reacquired and capture.acquire_masa_grid(
        table, record, endpoint, max_pages, check_cancel, recovery_deadline))


def _masa_builds(page, tax, check_cancel):
    """Resolve a rotated role in this process, with one loaded-asset refresh."""
    from coretax_browser import _check_cancel
    from coretax_build_pins import resolve_role_url
    for attempt in range(2):
        pins = _masa_pins(tax)
        urls = (resolve_role_url('main', MAIN_SOURCE),
                resolve_role_url(TAX_ROLES[tax], TAX_SOURCES[tax]))
        builds = {}
        for index, url in enumerate(urls):
            _check_cancel(check_cancel)
            digest = page.evaluate(_PPN_MAIN_BUILD_HASH if index == 0 else _BUILD_HASH, url)
            _check_cancel(check_cancel)
            if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest) or digest != pins.get(url):
                diagnostics.record('build.unfamiliar_build', build_source=(
                    'main' if index == 0 else 'ppn_chunk' if tax == 'PPN' else 'unifikasi_chunk'))
                break
            builds[url] = digest
        else:
            if attempt:
                diagnostics.record('build.auto_admitted', build_source=(
                    'ppn_chunk' if tax == 'PPN' else 'unifikasi_chunk'))
            return builds
        if attempt or not _auto_refresh_build_pins(page, check_cancel, expected_digest=None,
                                                   required_loaded_roles=('main', TAX_ROLES[tax])):
            return None
    return None


def observe_masa_forms(page, record, scope, capture, *, max_pages=1000, check_cancel=None):
    """Bind known tabs/controls/tables to observed requests, not source values.

    Successful observation is not native eligibility: the adapter must still
    verify packet custody, source columns, reference data and every projection.
    """
    from coretax_browser import GROUP_JS, _check_cancel, list_taxpayer_id, verify_detail_url
    _check_cancel(check_cancel)
    _observations(capture, record, scope)
    try:
        tax = record['meta'].get('Jenis Pajak')
        if tax not in FORMS or type(max_pages) is not int or max_pages <= 0:
            return _gate('unsupported_tax')
        verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
        if tax == 'PPN':
            # Do not attempt L2 admission while the initial Angular shell is
            # still loading the reviewed lazy form. The complete catalog is
            # readiness only; the loaded-script hash remains mandatory.
            from coretax_browser import _ppn_catalog_ready
            if not _ppn_catalog_ready(page, check_cancel):
                return _gate('catalog')
        verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
        builds = _masa_builds(page, tax, check_cancel)
        if builds is None:
            return _gate('build_digest')
        verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
        reference_order = _reference_order_build(page, check_cancel) if tax == 'PPh Unifikasi' else None
        view, tabs = _tabs(page)
        names = [tabs.nth(i).inner_text().strip() for i in range(tabs.count())]
        if len(names) != len(set(names)) or set(names) != set(FORMS[tax]):
            return _gate('tab_set')
        environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
        forms = []
        for ordinal, name in enumerate(names):
            _check_cancel(check_cancel)
            tab = tabs.nth(ordinal)
            if tab.evaluate('(e)=>e.closest("li").classList.contains("p-disabled")||e.getAttribute("aria-disabled")==="true"'):
                return _gate('tab_disabled')
            panel = _native_panel(page, view, tab, name, record, check_cancel)
            if panel is None:
                return _gate('panel')
            selector, roles = FORMS[tax][name]
            form = panel.locator(selector) if selector else panel
            if form.count() != 1 or not form.is_visible():
                return _gate('form_root')
            fields = form.evaluate(FIELDS.replace('GROUP', GROUP_JS), {'tax': tax, 'form': name})
            if fields is None or any(not field['field'] or not field['label'] for field in fields):
                return _gate('fields')
            binding = {'name': name, 'fields': fields, 'tables': [], 'builds': dict(builds), **environment}
            if name == 'INDUK' and reference_order is not None:
                binding['reference_order_build'] = reference_order
            if tax == 'PPh Unifikasi' and name == 'INDUK':
                tree = form.locator('rshshr-spt-unifikasi-grid p-treetable table:visible')
                if tree.count() != 1:
                    return _gate('grid_structure')
                binding['tables'].append({'name': 'income-taxes', **tree.evaluate(TABLE.replace('GROUP', GROUP_JS))})
            visible_tables = form.locator('table:visible')
            layout_count = 0
            if tax == 'PPN' and name == 'INDUK':
                # The pinned Induk uses one-row Bootstrap label tables. These
                # are not source grids; other table shapes remain unsupported.
                layout_count = sum(bool(visible_tables.nth(index).evaluate(PPN_LABEL_TABLE))
                                   for index in range(visible_tables.count()))
            if visible_tables.count() - layout_count != len(roles) + len(binding['tables']):
                return _gate('grid_structure')
            direct = getattr(capture, 'masa_api_first', False)
            tab_deadline = time.monotonic() + _MASA_TAB_CEILING_SECONDS if direct else None
            for grid_selector, suffix in roles:
                deadline = (min(tab_deadline, time.monotonic() + _MASA_GRID_BUDGET_SECONDS)
                            if direct else None)
                table = form.locator(grid_selector + ' p-table')
                endpoint = ORIGIN + '/returnsheet/api/' + ('loadndvat/' if tax == 'PPN' else 'loadwtr/') + suffix + '-grid'
                initial_metadata = None
                if direct:
                    if table.count() != 1:
                        return _gate('grid_structure')
                    verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
                    physical = table.locator('table:visible')
                    marker = table.locator('.p-paginator-current')
                    if physical.count() != 1 or marker.count() != 1:
                        return _gate('grid_structure')
                    initial_metadata = physical.evaluate(TABLE.replace('GROUP', GROUP_JS))
                    if not initial_metadata['headers'] or not all(initial_metadata['headers']):
                        return _gate('table_shape')
                    acquired = capture.acquire_masa_grid(
                        table, record, endpoint, max_pages, check_cancel, deadline) or _acquire_or_reacquire(
                        page, view, tab, name, record, capture, table, endpoint,
                        max_pages, check_cancel, deadline, tab_deadline)
                    if not acquired:
                        return _gate(_failure_gate(capture))
                elif table.count() != 1 or not _turn_grid(page, table, max_pages, check_cancel):
                    return _gate('grid_structure')
                verify_detail_url(page.url, list_taxpayer_id(record['list_url']), record['record_id'])
                physical = table.locator('table:visible')
                marker = table.locator('.p-paginator-current')
                if physical.count() != 1 or marker.count() != 1:
                    return _gate('grid_structure')
                total = _paginator_total(marker.inner_text())
                if total is None:
                    return _gate('total')
                events = _observations(capture, record, scope)
                ignored = _masa_ignored_sequences(capture, endpoint)
                pages = _pages([item for item in events if item['sequence'] not in ignored],
                               endpoint, record['record_id'], total)
                metadata = physical.evaluate(TABLE.replace('GROUP', GROUP_JS))
                if (not metadata['headers'] or not all(metadata['headers'])
                        or initial_metadata is not None and metadata != initial_metadata):
                    return _gate('table_shape')
                table_binding = {'name': suffix, **metadata, 'endpoint': endpoint,
                                 'pages': pages, 'source_total': total}
                if tax == 'PPN' and suffix == 'lc':
                    # C initializes a separate footer request whose callback
                    # overrides both C and Induk totals. A grid is not its source.
                    footer_endpoint = endpoint + '/footer'
                    requests = _requests_or_acquire(capture, record, scope, footer_endpoint,
                        {'ReturnSheetRecordId': record['record_id'], 'IsNormalVAT': True},
                        'ReturnSheetRecordId', check_cancel, grid_identity='ReturnSheetRecordId')
                    if any(item['request_json'].get('IsNormalVAT') is not True for item in requests):
                        return _gate('reference')
                    table_binding['footer_source'] = {'endpoint': footer_endpoint, 'requests': requests}
                binding['tables'].append(table_binding)
            if name == 'INDUK':
                endpoint = ORIGIN + '/returnsheet/api/prefillreturnsheet/' + ('nvat' if tax == 'PPN' else 'withholding-tax')
                from coretax_json_capture import _masa_primary_body
                primary_requests = _requests_or_acquire(capture, record, scope, endpoint,
                    _masa_primary_body(tax, record['record_id']), 'RecordId', check_cancel)
                binding['primary'] = {'endpoint': endpoint, 'requests': primary_requests}
            forms.append(binding)
        if tax == 'PPh Unifikasi':
            from coretax_json import UNIFIKASI_REFERENCE_URL
            from coretax_pph21_observer import _reference_bindings
            references = _reference_bindings(page, record, scope, capture, check_cancel,
                                             endpoints=(UNIFIKASI_REFERENCE_URL,))
            if references is None:
                return _gate('reference')
            for form in forms:
                form['references'] = references
        return forms
    except JsonSafetyError:
        raise
    except _MasaBindingUnavailable:
        _check_cancel(check_cancel)
        return _gate('request_binding')
    except Exception:
        _check_cancel(check_cancel)
        return _gate('evaluation_error')
    finally:
        # Unknown structure/build cannot turn an observed contradiction into
        # ordinary fallback. The dispatch also checks again after final drain.
        _observations(capture, record, scope)
