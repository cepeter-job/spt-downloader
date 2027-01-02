"""PPh21 navigation and metadata only; source values remain in captured JSON."""
import re
import time

from spt_desktop import diagnostics
from coretax_json import ORIGIN, PPH21_REFERENCE_URLS, JsonSafetyError, _paginator_total
from coretax_observer_gate import record_gate
from coretax_build_pins import resolve_role_url
from coretax_corporate import _BUILD_HASH, _tabs, _turn_grid, _native_panel, _auto_refresh_build_pins
from coretax_pph21_json_bindings import BRANCH_SUMMARY_NAME, BRANCH_SUMMARY_ENDPOINT, BRANCH_SUMMARY_HEADERS
from coretax_masa_observer import (TABLE, _PPN_MAIN_BUILD_HASH, _observations, _pages, _requests,
                                   _acquire_or_reacquire, _requests_or_acquire, _MasaBindingUnavailable,
                                   _failure_gate, _masa_ignored_sequences,
                                   _reference_order_build,
                                   _MASA_GRID_BUDGET_SECONDS, _MASA_TAB_CEILING_SECONDS)

MAIN_SOURCE = ORIGIN + '/returnsheets/id-ID/main.cc3b47ac53bd3440.js'
ARTICLE_SOURCE = ORIGIN + '/returnsheets/id-ID/803.144030cf113a3ffb.js'


def _pph21_pins():
    from coretax_build_pins import load_build_pins
    urls = (resolve_role_url('main', MAIN_SOURCE), resolve_role_url('l1', ARTICLE_SOURCE))
    pins = load_build_pins()
    return {url: pins[url] for url in urls if url in pins}


def _pph21_builds(page, check_cancel):
    from coretax_browser import _check_cancel
    pins = _pph21_pins()
    for attempt in range(2):
        builds = {}
        urls = (resolve_role_url('main', MAIN_SOURCE), resolve_role_url('l1', ARTICLE_SOURCE))
        for index, url in enumerate(urls):
            _check_cancel(check_cancel)
            digest = page.evaluate(_PPN_MAIN_BUILD_HASH if index == 0 else _BUILD_HASH, url)
            _check_cancel(check_cancel)
            if not isinstance(digest, str) or not re.fullmatch(r'[0-9a-f]{64}', digest) or digest != pins.get(url):
                diagnostics.record('build.unfamiliar_build', build_source='main' if index == 0 else 'article')
                break
            builds[url] = digest
        else:
            if attempt:
                diagnostics.record('build.auto_admitted', build_source='article')
            return builds
        if attempt or not _auto_refresh_build_pins(page, check_cancel, expected_digest=None,
                                                   required_loaded_roles=('main', 'l1')):
            return None
        pins = _pph21_pins()
    return None


FORMS = {
    'Induk': ('rshshr-art2126-main-form', None, ()),
    'L-IA': ('rshshr-art2126-l1a-form', 'rshshr-art2126-l1a-grid', (('l1a', 'LIST-IA'),)),
    'L-IB': ('rshshr-art2126-l1b-form', 'rshshr-art2126-l1b-grid', (('l1b-bpa1', 'BPA1'), ('l1b-bpa2', 'BPA2'))),
    'L-II': ('rshshr-art2126-l2-form', 'rshshr-art2126-l2-grid', (('l2-bpa1', 'BPA1'), ('l2-bpa2', 'BPA2'))),
    'L-III': ('rshshr-art2126-l3-form', 'rshshr-art2126-l3-grid', (('l3-bp21', 'BP21'), ('l3-bp26', 'BP26'))),
}

# Unlike the shared observer, PPh21 controls can live inside Induk tables.
# Read binding names and geometry, never table-body labels, values or state.
_FIELDS = r'''root => {
 const branchSummary=false;
 const visible=e=>!!e.getClientRects().length, group=GROUP, seen=new Set(), fields=[];
 const locationOf=e=>e.closest('.p-paginator')?'paginator':e.closest('table')?'table':'panel';
 const kindOf=e=>({INPUT:'input',TEXTAREA:'textarea',SELECT:'select','UI-DROPDOWN':'dropdown',
   'P-DROPDOWN':'dropdown','P-CHECKBOX':'checkbox','P-RADIOBUTTON':'radio','P-CALENDAR':'calendar'})[e.tagName]||'other';
 const refuse=(reason,e)=>({refusal:reason,location:locationOf(e),kind:kindOf(e)});
 // Branch ID Summary uses a plain table, not the ui-grid wrapper that
 // already excludes paginator controls in other attachments. Only ignore
 // known navigation shapes owned by its single visible table widget.
 // The reviewed L1 summary defines only NITKU as filterable. The main
 // bundle renders its filter through ui-grid-offline-filter/p-columnFilter
 // with a static text pInputText. Bind the omission to that exact owned
 // final header row, not arbitrary inputs or values inside the table.
 const branchFilter=child=>{
   const filter=child.closest('ui-grid-offline-filter');
   if(!branchSummary||!filter)return null;
   const cell=filter.closest('th'),row=cell&&cell.parentElement;
   const table=cell&&cell.closest('table'),widget=table&&table.closest('p-table');
   const grid=widget&&widget.closest('ui-grid-offline');
   const host=grid&&grid.closest('rshshr-branchid-summary-grid');
   const tables=[...root.querySelectorAll('table')].filter(visible);
   if(!host||!root.contains(host)||root.querySelectorAll('rshshr-branchid-summary-grid').length!==1||
      host.querySelectorAll('ui-grid-offline').length!==1||grid.querySelectorAll('p-table').length!==1||
      tables.length!==1||tables[0]!==table||!table.tHead||row.parentElement!==table.tHead||
      row!==table.tHead.rows[table.tHead.rows.length-1]||row.cells.length!==17||
      row.cells[1]!==cell||[...row.cells].some(c=>c.tagName!=='TH'||c.colSpan!==1||c.rowSpan!==1)||
      filter.parentElement!==cell||cell.querySelectorAll('ui-grid-offline-filter').length!==1)
     return false;
   const columnFilter=child.closest('p-columnfilter');
   const binding=child.closest('[formcontrolname],[name]');
   return child.matches('input[type=text][pinputtext]')&&!!columnFilter&&filter.contains(columnFilter)&&
     filter.querySelectorAll('p-columnfilter').length===1&&filter.querySelectorAll('input').length===1&&
     !(binding&&cell.contains(binding));
 };
 // Pinned vendor: p-table renders its default bottom paginator inside
 // the table's datatable div. p-dropdown's styleClass is applied to its
 // own inner div (not the Angular host). Only its readonly accessibility
 // input is expected; offline summary does not enable jump controls.
 const branchNavigation=child=>{
   const nav=child.closest('.p-paginator');
   if(!branchSummary||!nav)return null;
   const paginator=nav.parentElement;
   const owner=paginator&&paginator.parentElement;
   const widget=owner&&owner.parentElement;
   const grid=widget&&widget.closest('ui-grid-offline');
   const host=grid&&grid.closest('rshshr-branchid-summary-grid');
   const tables=[...root.querySelectorAll('table')].filter(visible);
   const table=tables[0],wrapper=table&&table.closest('.p-datatable-wrapper');
   if(!paginator||!paginator.matches('p-paginator')||!nav.matches('div.p-paginator-bottom')||
      !owner||!owner.matches('div.p-datatable')||!widget||!widget.matches('p-table')||
      !host||!root.contains(host)||root.querySelectorAll('rshshr-branchid-summary-grid').length!==1||
      host.querySelectorAll('ui-grid-offline').length!==1||grid.querySelectorAll('p-table').length!==1||
      tables.length!==1||!wrapper||wrapper.parentElement!==owner||
      table.closest('p-table')!==widget||table.contains(nav)||
      widget.querySelectorAll('p-paginator').length!==1||
      widget.querySelectorAll('.p-paginator').length!==1)
     return false;
   const size=child.closest('p-dropdown');
   if(!size||size.parentElement!==nav||nav.querySelectorAll('p-dropdown').length!==1||
      size.matches('[formcontrolname],[name]')||size.querySelector('[formcontrolname],[name]'))
     return false;
   const binding=child.closest('[formcontrolname],[name]');
   if(binding&&nav.contains(binding))return false;
   const markers=size.querySelectorAll(':scope > div.p-dropdown.p-paginator-rpp-options');
   if(markers.length!==1||nav.querySelectorAll('.p-paginator-rpp-options').length!==1)return false;
   const access=markers[0].querySelectorAll(':scope > div.p-hidden-accessible > input[type=text][readonly][role=combobox][aria-haspopup=listbox]');
   if(access.length!==1||size.querySelectorAll('input,textarea,select,ui-dropdown,p-dropdown,p-checkbox,p-radiobutton,p-calendar').length!==1)
     return false;
   return child===size||child===access[0];
 };
 for(const child of root.querySelectorAll('[formcontrolname],input,textarea,select,ui-dropdown,p-dropdown,p-checkbox,p-radiobutton,p-calendar')){
  if(child.closest('ui-grid,[hidden],[aria-hidden="true"]')||child.matches('input[type=hidden],input[type=password]'))continue;
  const filtering=branchFilter(child);
  if(filtering!==null){
   if(filtering===false&&visible(child))return refuse('branch_filter',child);
   if(filtering===true)continue;
  }
  const navigation=branchNavigation(child);
  if(navigation!==null){
   // Never reclassify a rejected paginator descendant as a business field.
   // Inspect ownership before visibility: a wrapper may have no own box
   // while its interactive child is visible.
   if(navigation===false&&visible(child.closest('.p-paginator')))
     return refuse('branch_navigation',child);
   continue;
  }
  const dropdown=child.closest('ui-dropdown');
  if(dropdown&&seen.has(dropdown))continue;
  const control=child.closest('[formcontrolname]')||child.closest('ui-dropdown,p-dropdown,p-checkbox,p-radiobutton,p-calendar')||child;
  if(seen.has(control)||!visible(control))continue;
  seen.add(control);
  const groupName=group(control);
  let field=control.getAttribute('formcontrolname')||control.getAttribute('name')||control.id||'',label=field;
  if(!field&&control.matches('ui-dropdown')){
   const row=control.closest('.form-group');
   if(root.tagName!=='RSHSHR-ART2126-MAIN-FORM'||groupName!=='HEADER'||!row||
      !root.contains(row)||row.querySelectorAll('ui-dropdown').length!==1)
     return {refusal:'status_owner'};
   // Allow only a unique static sibling label, directly owned by the same
   // form group or wrapped once in its own immediate child. Never inspect
   // the selected text or a label belonging to another field/dropdown.
   const labels=[...row.querySelectorAll('label')].filter(l=>!l.closest('ui-dropdown,p-dropdown'));
   if(labels.length!==1||!visible(labels[0])||labels[0].closest('[hidden],[aria-hidden="true"]'))
     return {refusal:'status_label_ambiguous'};
   const caption=labels[0],wrapper=caption.parentElement;
   if(caption.closest('.form-group')!==row||
      (wrapper!==row&&(wrapper.parentElement!==row||wrapper.contains(control)||
        [...row.querySelectorAll('input,textarea,select,[formcontrolname],p-checkbox,p-radiobutton,p-calendar,p-dropdown')]
          .some(e=>!control.contains(e)))))
     return {refusal:'status_owner'};
   if(caption.innerText.trim()!=='Status SPT')return {refusal:'status_caption'};
   if(fields.some(f=>f.field==='Status'))return {refusal:'status_duplicate'};
   field='Status';label='Status SPT';
  }
  if(!field)return refuse('unnamed_control',control);
  fields.push({field,label,group:groupName,column_label:'',tag:control.tagName});
 }
 return fields;
}'''
_BRANCH_FIELDS = _FIELDS.replace('const branchSummary=false;', 'const branchSummary=true;')

# Geometry references the catalog above; it is not another value projection.
_INDUK_TABLE = r'''table => {
 const rows=[...table.rows];
 return {row_spans:rows.map(row=>[...row.cells].map(cell=>cell.colSpan)),
   row_fields:rows.map(row=>[...row.querySelectorAll('[formcontrolname]')].map(e=>e.getAttribute('formcontrolname')))};
}'''


# Fetch only reviewed read-only catalogs. Discard streamed bytes here; the
# capture owns original response bytes, privacy checks and replay custody.
_REFERENCE_GET = r'''async url => {
 const controller=new AbortController(), timer=setTimeout(()=>controller.abort(),30000);
 let status=0;
 try {
  if(new URL(url).origin!==location.origin)return {ok:false,status};
  const response=await fetch(url,{method:'GET',mode:'same-origin',credentials:'same-origin',
    redirect:'error',cache:'no-store',headers:{'Content-Type':'application/json'},signal:controller.signal});
  status=response.status;
  const mime=(response.headers.get('content-type')||'').split(';')[0].trim().toLowerCase();
  const limit=32*1024*1024, length=response.headers.get('content-length');
  if(status!==200||(mime!=='application/json'&&!mime.endsWith('+json'))||
     (length!==null&&(!/^[0-9]+$/.test(length)||Number(length)>limit))){
    if(response.body)await response.body.cancel();
    return {ok:false,status};
  }
  if(!response.body)return {ok:false,status};
  const reader=response.body.getReader();let size=0;
  while(true){
   const chunk=await reader.read();
   if(chunk.done)break;
   size+=chunk.value.byteLength;
   if(size>limit){await reader.cancel();return {ok:false,status};}
  }
  return {ok:size>0,status};
 }catch(_){return {ok:false,status};}
 finally{clearTimeout(timer);}
}'''


def _pph21_branch_requests(capture, record, scope, check_cancel):
    """Return (requests, gate); gate is set when the observer must refuse."""
    try:
        requests = _pph21_requests_or_acquire(capture, record, scope, BRANCH_SUMMARY_ENDPOINT,
            {'ReturnSheetRecordId': record['record_id']},
            'ReturnSheetRecordId', check_cancel, grid_identity='ReturnSheetRecordId')
    except _MasaBindingUnavailable:
        return None, 'grid_structure'
    if len(requests) != 1 or requests[0]['request_json'] != {'ReturnSheetRecordId': record['record_id']}:
        return None, 'grid_structure'
    return requests, None


def _pph21_primary_requests(capture, record, scope, check_cancel):
    """Return (requests, gate); gate covers binding and manual-click refusal."""
    endpoint = ORIGIN + '/returnsheet/api/prefillreturnsheet/article-2126'
    from coretax_json_capture import _masa_primary_body
    try:
        requests = _pph21_requests_or_acquire(capture, record, scope, endpoint,
            _masa_primary_body('PPh Pasal 21/26', record['record_id']),
            'RecordId', check_cancel)
    except _MasaBindingUnavailable:
        return None, 'request_binding'
    if any(item['request_json'].get('onManualClick') is not False for item in requests):
        return None, 'reference'
    return requests, None


def _pph21_requests_or_acquire(capture, record, scope, endpoint, body, identity, check_cancel, *, grid_identity=None):
    """PPh21 seam: pass this module's ``_requests`` so existing test patches still apply."""
    return _requests_or_acquire(capture, record, scope, endpoint, body, identity, check_cancel,
                                grid_identity=grid_identity, requests_fn=_requests)


def _gate(name):
    """Record which strict gate refused native coverage (fixed enum only)."""
    return record_gate('pph21.observer_gate', 'pph21_observer_gate', name)


_FIELD_FORMS = {'Induk': 'induk', 'L-IA': 'l1a', 'L-IB': 'l1b', 'L-II': 'l2',
                'L-III': 'l3', BRANCH_SUMMARY_NAME: 'branch_summary'}
_FIELD_REFUSALS = frozenset({'status_owner', 'status_label_ambiguous', 'status_caption',
                             'status_duplicate', 'unnamed_control', 'branch_navigation', 'branch_filter'})


def _field_gate(name, result):
    """Only fixed structural categories, never arbitrary DOM strings."""
    reason = result.get('refusal') if type(result) is dict else None
    if type(reason) is not str or reason not in _FIELD_REFUSALS:
        reason = 'unknown'
    diagnostics.record('pph21.observer_gate', pph21_observer_gate='fields',
                       pph21_form=_FIELD_FORMS.get(name, 'unknown'),
                       pph21_field_refusal=reason,
                       pph21_field_location=result.get('location') if type(result) is dict else None,
                       pph21_control_kind=result.get('kind') if type(result) is dict else None)
    return None


def _evaluation_gate(name, stage, error):
    from playwright.sync_api import Error as BrowserError, TimeoutError as BrowserTimeout

    kind = ('timeout' if isinstance(error, (BrowserTimeout, TimeoutError)) else
            'browser' if isinstance(error, BrowserError) else 'other')
    diagnostics.record('pph21.observer_gate', pph21_observer_gate='evaluation_error',
                       pph21_form=_FIELD_FORMS.get(name, 'unknown'),
                       pph21_eval_stage=stage, pph21_eval_kind=kind)
    return None


def _reference_bindings(page, record, scope, capture, check_cancel, *, endpoints=PPH21_REFERENCE_URLS):
    from coretax_browser import _check_cancel, list_taxpayer_id, verify_detail_url
    taxpayer = list_taxpayer_id(record['list_url'])
    bindings = []
    for endpoint in endpoints:
        _check_cancel(check_cancel)
        verify_detail_url(page.url, taxpayer, record['record_id'])
        before = {event['sequence'] for event in _observations(capture, record, scope)}
        result = page.evaluate(_REFERENCE_GET, endpoint)
        events = _observations(capture, record, scope)
        _check_cancel(check_cancel)
        verify_detail_url(page.url, taxpayer, record['record_id'])
        if isinstance(result, dict) and result.get('status') in (401, 403):
            raise JsonSafetyError('PPh21 reference authorization was rejected')
        if not isinstance(result, dict) or result.get('ok') is not True or result.get('status') != 200:
            return _gate('reference')
        matches = [event for event in events if event['sequence'] not in before and event['url'] == endpoint]
        if len(matches) != 1:
            return _gate('reference')
        event = matches[0]
        if event.get('method') != 'GET' or event.get('request_json') is not None:
            raise JsonSafetyError('PPh21 reference observation contradicts its GET request')
        bindings.append({'endpoint': endpoint, 'method': 'GET', 'sequences': [event['sequence']]})
    return bindings


def observe_pph21_forms(page, record, scope, capture, *, max_pages=1000, check_cancel=None):
    """Observe all five forms; this alone never grants native export coverage."""
    from coretax_browser import GROUP_JS, _check_cancel, list_taxpayer_id, verify_detail_url
    _check_cancel(check_cancel)
    _observations(capture, record, scope)
    name, stage = None, 'initial'
    try:
        if record.get('meta', {}).get('Jenis Pajak') != 'PPh Pasal 21/26' or type(max_pages) is not int or max_pages <= 0:
            return _gate('unsupported_tax')
        taxpayer = list_taxpayer_id(record['list_url'])
        verify_detail_url(page.url, taxpayer, record['record_id'])
        stage = 'build'
        builds = _pph21_builds(page, check_cancel)
        if builds is None:
            return _gate('build_digest')
        verify_detail_url(page.url, taxpayer, record['record_id'])
        stage = 'reference_order'
        reference_order = _reference_order_build(page, check_cancel)
        stage = 'tabs'
        view, tabs = _tabs(page)
        canonical = {name.upper(): name for name in (*FORMS, BRANCH_SUMMARY_NAME)}
        names = [canonical.get(tabs.nth(i).inner_text().strip().upper()) for i in range(tabs.count())]
        if len(names) != len(set(names)) or set(names) not in (set(FORMS), {*FORMS, BRANCH_SUMMARY_NAME}):
            return _gate('tab_set')
        stage = 'environment'
        environment = page.evaluate('() => ({locale:navigator.language,timezone:Intl.DateTimeFormat().resolvedOptions().timeZone})')
        if environment != {'locale': 'id-ID', 'timezone': 'Asia/Jakarta'}:
            return _gate('environment')
        forms = []
        for ordinal, name in enumerate(names):
            stage = 'tab'
            _check_cancel(check_cancel)
            tab = tabs.nth(ordinal)
            if tab.evaluate('(e)=>e.closest("li").classList.contains("p-disabled")||e.getAttribute("aria-disabled")==="true"'):
                return _gate('tab_disabled')
            caption = tab.inner_text().strip()
            if canonical.get(caption.upper()) != name:
                return _gate('tab_caption')
            stage = 'panel'
            panel = _native_panel(page, view, tab, caption, record, check_cancel)
            if panel is None:
                return _gate('panel')
            if name == BRANCH_SUMMARY_NAME:
                # The directly owned panel is the scope. Only structural
                # metadata is read: the body cells remain JSON-only.
                stage = 'branch_table'
                physical = panel.locator('table:visible')
                if physical.count() != 1 or panel.locator('.p-tabview:visible').count():
                    return _gate('grid_structure')
                metadata = physical.evaluate(TABLE.replace('GROUP', GROUP_JS))
                if (metadata['headers'] != BRANCH_SUMMARY_HEADERS
                        or metadata['group'] != 'HEADER' or metadata['footer_spans'] != []):
                    return _gate('table_shape')
                count = physical.evaluate('''table => {
                    const rows=[...table.tBodies].flatMap(body=>[...body.rows]);
                    if(rows.length===1 && rows[0].classList.contains('p-datatable-emptymessage'))return 0;
                    if(rows.some(row=>row.cells.length!==17 ||
                        [...row.cells].some(cell=>cell.colSpan!==1||cell.rowSpan!==1||cell.querySelector('table'))))return null;
                    return rows.length;
                }''')
                if type(count) is not int:
                    return _gate('table_shape')
                stage = 'fields'
                fields = panel.evaluate(_BRANCH_FIELDS.replace('GROUP', GROUP_JS))
                if not isinstance(fields, list):
                    return _field_gate(name, fields)
                stage = 'branch_request'
                requests, gate_name = _pph21_branch_requests(capture, record, scope, check_cancel)
                if gate_name:
                    return _gate(gate_name)
                forms.append({'name': name, 'fields': fields, 'builds': dict(builds), **environment,
                              'tables': [{'name': 'branchid-summary', **metadata,
                                          'endpoint': BRANCH_SUMMARY_ENDPOINT, 'requests': requests,
                                          'source_total': count}]})
                continue
            stage = 'form_root'
            selector, container, roles = FORMS[name]
            root = panel.locator(selector)
            if root.count() != 1 or not root.is_visible():
                return _gate('form_root')
            stage = 'fields'
            fields = root.evaluate(_FIELDS.replace('GROUP', GROUP_JS))
            if not isinstance(fields, list):
                return _field_gate(name, fields)
            binding = {'name': name, 'fields': fields, 'tables': [], 'builds': dict(builds), **environment}
            if name == 'Induk' and reference_order is not None:
                binding['reference_order_build'] = reference_order
            if not roles:
                stage = 'induk_tables'
                if root.locator('ui-grid').count():
                    return _gate('grid_structure')
                tables = root.locator('table:visible')
                for index in range(tables.count()):
                    physical = tables.nth(index)
                    binding['tables'].append({'name': 'Tabel ' + str(index + 1),
                        **physical.evaluate(TABLE.replace('GROUP', GROUP_JS)), **physical.evaluate(_INDUK_TABLE)})
                stage = 'primary_request'
                endpoint = ORIGIN + '/returnsheet/api/prefillreturnsheet/article-2126'
                requests, gate_name = _pph21_primary_requests(capture, record, scope, check_cancel)
                if gate_name:
                    return _gate(gate_name)
                binding['primary'] = {'endpoint': endpoint, 'requests': requests}
            else:
                stage = 'grid_structure'
                wrapper = root.locator(container)
                if wrapper.count() != 1 or root.locator('ui-grid').count() != len(roles):
                    return _gate('grid_structure')
                grids = wrapper.locator('ui-grid')
                if grids.count() != len(roles) or root.locator('table:visible').count() != len(roles):
                    return _gate('grid_structure')
                direct = getattr(capture, 'masa_api_first', False)
                tab_deadline = time.monotonic() + _MASA_TAB_CEILING_SECONDS if direct else None
                for index, (suffix, group) in enumerate(roles):
                    deadline = (min(tab_deadline, time.monotonic() + _MASA_GRID_BUDGET_SECONDS)
                                if direct else None)
                    stage = 'grid_navigation'
                    table = grids.nth(index).locator('p-table')
                    endpoint = ORIGIN + '/returnsheet/api/loadarticle2126/' + suffix + '-grid'
                    initial_metadata = None
                    if direct:
                        if table.count() != 1:
                            return _gate('grid_structure')
                        verify_detail_url(page.url, taxpayer, record['record_id'])
                        stage = 'grid_metadata'
                        physical, marker = table.locator('table:visible'), table.locator('.p-paginator-current')
                        if physical.count() != 1 or marker.count() != 1:
                            return _gate('grid_structure')
                        initial_metadata = physical.evaluate(TABLE.replace('GROUP', GROUP_JS))
                        if (initial_metadata['group'] != group or not initial_metadata['headers']
                                or not all(initial_metadata['headers'])):
                            return _gate('table_shape')
                        stage = 'grid_navigation'
                        acquired = capture.acquire_masa_grid(
                            table, record, endpoint, max_pages, check_cancel, deadline) or _acquire_or_reacquire(
                            page, view, tab, caption, record, capture, table, endpoint,
                            max_pages, check_cancel, deadline, tab_deadline)
                        if not acquired:
                            return _gate(_failure_gate(capture))
                    elif table.count() != 1 or not _turn_grid(page, table, max_pages, check_cancel):
                        return _gate('grid_structure')
                    verify_detail_url(page.url, taxpayer, record['record_id'])
                    stage = 'grid_metadata'
                    physical, marker = table.locator('table:visible'), table.locator('.p-paginator-current')
                    if physical.count() != 1 or marker.count() != 1:
                        return _gate('grid_structure')
                    total = _paginator_total(marker.inner_text())
                    if total is None:
                        return _gate('total')
                    metadata = physical.evaluate(TABLE.replace('GROUP', GROUP_JS))
                    if (metadata['group'] != group or not metadata['headers'] or not all(metadata['headers'])
                            or initial_metadata is not None and metadata != initial_metadata):
                        return _gate('table_shape')
                    stage = 'grid_requests'
                    events = _observations(capture, record, scope)
                    ignored = _masa_ignored_sequences(capture, endpoint)
                    pages = _pages([item for item in events if item['sequence'] not in ignored],
                                   endpoint, record['record_id'], total)
                    binding['tables'].append({'name': suffix, **metadata, 'endpoint': endpoint,
                                               'pages': pages, 'source_total': total})
            forms.append(binding)
        name, stage = 'Induk', 'reference_bindings'
        references = _reference_bindings(page, record, scope, capture, check_cancel)
        if references is None:
            return _gate('reference_bindings')
        next(form for form in forms if form['name'] == 'Induk')['references'] = references
        return forms
    except JsonSafetyError:
        raise
    except Exception as exc:
        _check_cancel(check_cancel)
        return _evaluation_gate(name, stage, exc)
    finally:
        _observations(capture, record, scope)
